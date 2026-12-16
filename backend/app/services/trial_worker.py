"""Single-process, consent-bound read-only checks for the local SQLite trial."""
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

from sqlalchemy import select

from app.api.access import now
from app.persistence import tables as db
from app.services import connection_trial, schedules, trial_sessions
from app.services.common import DomainError, add
from app.services.identity import load_identity


def operator(conn, session):
    s = db.user_session.c
    user = conn.scalar(select(s.user_id).where(
        s.token_hash == session, s.seed_namespace.is_(None), s.expires_at > now()))
    if not user:
        raise trial_sessions.invalid()
    actor, _ = load_identity(conn, user, None, growth=True)
    actor.require_operator()
    return actor


class Worker(Thread):
    def __init__(self, state):
        super().__init__(daemon=True, name="trial-preflight")
        self.state = state
        self.sessions = state.trial_sessions
        self.stopping = Event()

    def stop(self):
        self.stopping.set()
        self.join(timeout=2)

    def run(self):
        while not self.stopping.wait(1):
            for key, job in self.sessions.due():
                if self.stopping.is_set():
                    return
                try:
                    if schedules.claim(self.state.engine, job):
                        self.execute(key, job)
                except Exception:
                    # Database unavailable. Back off, then reclaim after the lease expires.
                    job.due = monotonic() + 10

    def check(self, key, job):
        with self.sessions.channel(key) as row:
            if self.stopping.is_set() or row.schedule is not job or row.mode != job.mode or job.paused:
                raise trial_sessions.invalid()

    def execute(self, key, job):
        session, provider = key
        meta = dict(mode=job.mode)
        mode = "mock" if job.mode == "mock" else "online"

        def validate():
            with self.state.engine.connect() as conn:
                operator(conn, session)
                schedules.validate(conn, job)
                self.check(key, job)

        try:
            with self.sessions.reading(key, mode, self.state.trial_credentials) as (_, config):
                try:
                    data = trial_sessions.fetch_sample(provider, mode, config, "none", meta, validate)
                    self.complete(key, job, meta, data)
                except DomainError as error:
                    if error.code == "AUTH_CHANGED" or error.status in (401, 403):
                        raise
                    self.complete(key, job, dict(meta, code=error.code))
        except DomainError as error:
            if error.code != "BUSY":
                self.pause(key, job, error.code)
        except Exception:
            # Isolate jobs. Never include platform payloads or database details in status.
            self.pause(key, job, "CHECK_FAILED")

    def pause(self, key, job, code):
        with self.state.engine.begin() as conn:
            schedules.finish(conn, job, dict(code=code), True)
        with self.sessions.channel(key) as row:
            if row.schedule is job:
                job.paused, job.result = True, dict(code=code)

    def complete(self, key, job, meta, data=None):
        session, provider = key
        with self.state.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            actor = operator(conn, session)
            schedules.validate(conn, job)
            self.check(key, job)
            if data:
                namespace, rows, more = data
                report = connection_trial.inspect_rows(conn, actor, provider, namespace, rows)
                meta.update(count=report["ready"], total=len(rows), blocked=report["blocked"], more=more)
            schedules.finish(conn, job, meta, "code" in meta or meta.get("blocked", False))
            add(conn, db.audit, actor, actor_id=actor.id, action=f"trial.{provider}.scheduled",
                object_type="trial", object_id=str(uuid4()), request_id=str(uuid4()),
                outcome="failed" if "code" in meta else "success", after_json=meta)
        with self.sessions.channel(key) as row:
            if row.schedule is job:
                job.result = meta
                job.paused = "code" in meta or meta.get("blocked", False)
                job.due = monotonic() + job.minutes * 60
