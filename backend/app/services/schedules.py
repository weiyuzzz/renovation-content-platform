"""Durable scheduling metadata. Never persist OAuth grants, raw samples or login tokens."""
from datetime import timedelta
from time import monotonic
from uuid import uuid4

from sqlalchemy import delete, or_, select, update

from app.api.access import now
from app.persistence import tables as db
from app.services import trial_sessions
from app.services.common import DomainError, add
from app.services.identity import load_identity

task = db.preflight


def owned(actor, provider):
    return (task.c.user_id == actor.id) & (task.c.provider == provider) & task.c.seed_namespace.is_(None)


def forget(conn, actor, provider):
    conn.execute(delete(task).where(owned(actor, provider)))


def save(conn, actor, key, row, minutes):
    token_hash, provider = key
    login = conn.scalar(select(db.user_session.c.id).where(
        db.user_session.c.user_id == actor.id, db.user_session.c.token_hash == token_hash))
    forget(conn, actor, provider)
    job = trial_sessions.Schedule(row.mode, minutes)
    job.key = add(conn, task, actor, user_id=actor.id, session_id=login, provider=provider, minutes=minutes,
                  mode=row.mode, paused=False, due_at=now(), expires_at=now() + timedelta(
                      seconds=max(0, row.deadline - monotonic())))
    return job


def restore(engine, sessions):
    # A restart cannot recreate provider consent. Only local samples can resume automatically.
    s = db.user_session.c
    with engine.connect() as conn:
        rows = conn.execute(select(task, s.token_hash).join(db.user_session,
            (task.c.session_id == s.id) & (task.c.user_id == s.user_id)).where(
                task.c.mode == "mock", task.c.expires_at > now(), s.expires_at > now(),
                task.c.seed_namespace.is_(None), s.seed_namespace.is_(None))).mappings()
        for job in rows:
            try:
                actor, _ = load_identity(conn, job["user_id"], None, growth=True)
                actor.require_operator()
            except DomainError:
                continue
            with sessions.channel((job["token_hash"], job["provider"])) as row:
                row.reset("mock")
                row.deadline = monotonic() + (job["expires_at"] - now()).total_seconds()
                row.schedule = trial_sessions.Schedule("mock", job["minutes"],
                    due=monotonic() + max(0, (job["due_at"] - now()).total_seconds()),
                    result=job["result"], paused=job["paused"], key=job["id"])


def saved(conn, actor, provider):
    row = conn.execute(select(task.c.minutes, task.c.mode, task.c.result).where(owned(actor, provider))).mappings().first()
    return dict(row) if row else None


def claim(engine, job):
    lease = str(uuid4())
    with engine.begin() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        changed = conn.execute(update(task).where(
            task.c.id == job.key, ~task.c.paused, task.c.due_at <= now(), task.c.expires_at > now(),
            or_(task.c.lease_until.is_(None), task.c.lease_until <= now())
        ).values(lease=lease, lease_until=now() + timedelta(seconds=90)))
        if changed.rowcount:
            job.lease = lease
            return True
        row = conn.execute(select(task).where(task.c.id == job.key)).mappings().first()
        if not row or row["expires_at"] <= now():
            job.paused = True
        else:
            job.paused, job.result = row["paused"], row["result"]
            job.due = monotonic() + max(1, (row["due_at"] - now()).total_seconds())
        return False


def validate(conn, job):
    if not conn.scalar(select(task.c.id).where(task.c.id == job.key, task.c.lease == job.lease,
            task.c.lease_until > now(), task.c.expires_at > now(), ~task.c.paused)):
        raise trial_sessions.invalid()


def finish(conn, job, result, paused):
    conn.execute(update(task).where(task.c.id == job.key, task.c.lease == job.lease).values(
        paused=paused, result=result, due_at=now() + timedelta(minutes=job.minutes), lease=None, lease_until=None))
