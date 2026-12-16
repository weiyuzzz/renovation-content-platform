"""Local-only personal connection lab. No submitted data or credentials in the activity log."""
from contextlib import contextmanager
from datetime import timedelta
import shutil
from hashlib import sha256
import json
from typing import Literal
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, literal_column, select
from starlette.concurrency import run_in_threadpool

from app.api.access import COOKIE, content_session, fingerprint, now
from app.external import trial_readers
from app.persistence import tables as db
from app.services import connection_trial, schedules, trial_files, trial_sessions
from app.services.common import DomainError, add, audit, find_ref, payload_hash

Provider = Literal["feishu", "douyin"]
router = APIRouter(prefix="/growth/connections", tags=["Local connection lab"])


def install(api, prefix):
    api.state.trial_sessions = trial_sessions.Sessions()
    api.state.trial_origin = None
    api.state.trial_box = Fernet(Fernet.generate_key())
    api.state.trial_credentials = trial_readers.Credentials()
    api.include_router(router, prefix=prefix)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: StrictBool


class Apply(Confirmation):
    ticket: str = Field(min_length=1, max_length=3_000_000)


@contextmanager
def operation(request, action):
    with content_session(request) as (_, actor):
        actor.require_operator()
    try:
        meta = {}
        yield meta
    except DomainError as error:
        if error.status not in (401, 403):
            with content_session(request) as (conn, current):
                current.require_operator()
                add(conn, db.audit, current, actor_id=current.id, action=action, object_type="trial",
                    object_id=str(uuid4()), outcome="failed", request_id=str(uuid4()), after_json={"code": error.code, **meta})
        raise


@router.get("")
def status(request: Request):
    with content_session(request) as (conn, actor):
        actor.require_operator()
        a = db.audit.c
        logs = conn.execute(select(a.created_at, a.action, a.outcome, a.after_json).where(
            a.actor_id == actor.id, a.object_type == "trial").order_by(a.created_at.desc(), literal_column("rowid").desc()).limit(10))
        saved = find_ref(conn, actor, *connection_trial.DEMO_REF)
        state = request.app.state
        channels = {p: state.trial_sessions.status(key(request, p), state.trial_credentials, state.trial_origin)
                    for p in ("feishu", "douyin")}
        for provider, channel in channels.items():
            channel["saved"] = schedules.saved(conn, actor, provider) if not channel["schedule"] else None
        failures = conn.scalar(select(func.count()).select_from(db.audit).where(
            a.actor_id == actor.id, a.object_type == "trial", a.outcome == "failed",
            a.created_at >= now() - timedelta(days=1)))
        free = shutil.disk_usage(state.settings.directory).free // (1024 * 1024)
        return dict(available={p: ch["available"] for p, ch in channels.items()}, channels=channels,
                    health=dict(failures=failures, free_mb=free, low_disk=free < 128),
                    script_id=saved["internal_id"] if saved else None, logs=[dict(r) for r in logs.mappings()])


@router.get("/{provider}/template")
def template(request: Request, provider: Provider):
    with content_session(request) as (_, actor):
        actor.require_operator()
        return Response(trial_files.template(provider), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{provider}.csv"'})


@router.post("/demo")
def demo(request: Request, body: Confirmation):
    with operation(request, "trial.demo"), content_session(request) as (conn, actor):
        if not body.confirmed:
            raise DomainError(422, "CONFIRM", "请先确认生成演练样例。")
        result = connection_trial.demo(conn, actor, request.app.state.settings)
        audit(conn, actor, "trial.demo", "trial", str(uuid4()), after=dict(count=int(not result["replayed"])))
        return result


def session_key(request, actor):
    return payload_hash({"actor": actor.id, "csrf": request.headers["X-CSRF-Token"]})


def preview(request, provider, mode, namespace, rows, more, revision=None, attempts=1):
    encoded = json.dumps(rows, ensure_ascii=False).encode()
    if len(encoded) > 2_000_000:
        raise DomainError(413, "TOO_LARGE", "数据过大，请缩小范围。")
    with content_session(request) as (conn, actor):
        actor.require_operator()
        check_revision(request, provider, revision)
        report = connection_trial.inspect_rows(conn, actor, provider, namespace, rows)
        ticket = None
        if report["ready"] and not report["blocked"]:
            data = dict(session=session_key(request, actor), provider=provider, mode=mode, revision=revision,
                        namespace=namespace, rows=rows, digest=payload_hash(report))
            ticket = request.app.state.trial_box.encrypt(json.dumps(data, ensure_ascii=False).encode()).decode()
        audit(conn, actor, f"trial.{provider}.{mode}", "trial", str(uuid4()),
              after=dict(count=report["ready"], blocked=report["blocked"], attempts=attempts))
        return {**report, "ticket": ticket, "more": more, "attempts": attempts}


@router.post("/{provider}/preview")
async def read(request: Request, provider: Provider, mode: Literal["file", "online", "mock"] = "file",
               failure: Literal["none", "once", "always"] = "none",
               table: str = Query("personal", pattern=r"^[a-zA-Z0-9._:-]{1,128}$")):
    with operation(request, f"trial.{provider}.{mode}") as meta:
        if failure != "none" and mode != "mock":
            raise DomainError(422, "MODE", "只有模拟同步可以注入超时。")
        if mode != "file":
            return await run_in_threadpool(synchronize, request, provider, mode, failure, meta)
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 1_000_000:
                raise DomainError(413, "TOO_LARGE", "文件不能超过 1 MB。")
            raw.extend(chunk)
        rows = await run_in_threadpool(trial_files.parse, bytes(raw), provider)
        namespace, more = "table-" + sha256(table.encode()).hexdigest(), False
        return await run_in_threadpool(preview, request, provider, mode, namespace, rows, more)


@router.post("/apply")
def apply(request: Request, body: Apply):
    with operation(request, "trial.apply"), content_session(request) as (conn, actor):
        actor.require_operator()
        if not body.confirmed:
            raise DomainError(422, "CONFIRM", "请先确认写入演练库。")
        try:
            data = json.loads(request.app.state.trial_box.decrypt(body.ticket.encode(), ttl=300))
        except InvalidToken:
            raise DomainError(409, "EXPIRED", "预检凭证无效或已过期，请重新预检。") from None
        if data["session"] != session_key(request, actor):
            raise DomainError(403, "SESSION", "请使用当前账号重新预检。")
        provider = data["provider"]
        check_revision(request, provider, data["revision"])
        args = conn, actor, provider, data["namespace"], data["rows"]
        if payload_hash(connection_trial.inspect_rows(*args)) != data["digest"]:
            raise DomainError(409, "STALE", "数据已变更，请重新预检。")
        result = connection_trial.inspect_rows(*args, apply=True, mode=data["mode"])
        audit(conn, actor, f"trial.{provider}.apply", "trial", str(uuid4()),
              after=dict(count=result["ready"], mode=data["mode"]))
        return dict(created=result["ready"])


def key(request, provider):
    return fingerprint(request, request.cookies[COOKIE]), provider


class Authorization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    simulate: StrictBool


class Callback(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    state: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")
    code: str = Field(max_length=2048, repr=False)


@router.post("/{provider}/authorize")
def authorize(request: Request, provider: Provider, body: Authorization):
    action = f"trial.{provider}.authorize"
    state = request.app.state
    with operation(request, action), content_session(request) as (conn, actor):
        actor.require_operator()
        url = state.trial_sessions.start(key(request, provider), state.trial_credentials, state.trial_origin, body.simulate)
        audit(conn, actor, action, "trial", str(uuid4()), after=dict(simulate=body.simulate))
        return dict(url=url)


@router.post("/{provider}/complete")
def complete(request: Request, provider: Provider, body: Callback):
    action = f"trial.{provider}.complete"
    state = request.app.state
    with operation(request, action):
        channel = key(request, provider)
        deadline, redirect = state.trial_sessions.consume(channel, body.state, body.code)
        config, ttl = (trial_readers.exchange(state.trial_credentials, provider, redirect, body.code)
                       if redirect else (None, 1800))
        with content_session(request) as (conn, actor):
            actor.require_operator()
            mode = state.trial_sessions.finish(channel, body.state, deadline, config, ttl)
            schedules.forget(conn, actor, provider)
            audit(conn, actor, action, "trial", str(uuid4()), after=dict(mode=mode))
            return dict(mode=mode)


@router.post("/{provider}/disconnect")
def disconnect(request: Request, provider: Provider, body: Confirmation):
    action = f"trial.{provider}.disconnect"
    with operation(request, action), content_session(request) as (conn, actor):
        actor.require_operator()
        if not body.confirmed:
            raise DomainError(422, "CONFIRM", "请确认断开本次登录的授权。")
        with request.app.state.trial_sessions.channel(key(request, provider)) as row:
            row.reset("off")
            schedules.forget(conn, actor, provider)
        audit(conn, actor, action, "trial", str(uuid4()), after=dict(mode="off"))
        return dict(mode="off")


class Event(Confirmation):
    scenario: Literal["first", "return", "missing", "conflict"]


@router.post("/wecom/events")
def wecom(request: Request, body: Event):
    with operation(request, "trial.wecom.events"), content_session(request) as (conn, actor):
        actor.require_operator()
        if not body.confirmed:
            raise DomainError(422, "CONFIRM", "请确认模拟企微回调。")
        outcome = connection_trial.callback(conn, actor, request.app.state.settings, body.scenario)
        audit(conn, actor, "trial.wecom.events", "trial", str(uuid4()),
              after=dict(count=int(outcome != "replayed"), result=outcome))
        return dict(result=outcome)


def check_revision(request, provider, revision):
    if revision:
        with request.app.state.trial_sessions.channel(key(request, provider)) as row:
            row.check(revision)


def synchronize(request, provider, mode, failure, meta):
    state = request.app.state
    with state.trial_sessions.reading(key(request, provider), mode, state.trial_credentials) as (revision, config):
        def validate():
            with content_session(request) as (_, actor):
                actor.require_operator()
                check_revision(request, provider, revision)
        result = trial_sessions.fetch_sample(provider, mode, config, failure, meta, validate)
        return preview(request, provider, mode, *result, revision, meta["attempts"])


class ScheduleInput(Confirmation):
    grant: str = Field(max_length=64)
    mode: Literal["mock", "oauth", "off"]
    minutes: Literal[5, 15] = 5


@router.post("/{provider}/schedule")
def schedule(request: Request, provider: Provider, body: ScheduleInput):
    sessions = request.app.state.trial_sessions
    action = f"trial.{provider}.schedule"
    with operation(request, action), content_session(request) as (conn, actor):
        actor.require_operator()
        if not body.confirmed:
            raise DomainError(422, "CONFIRM", "请确认定时预检。")
        with sessions.channel(key(request, provider)) as row:
            if row.revision != body.grant:
                raise trial_sessions.invalid()
            if body.mode == "off":
                schedules.forget(conn, actor, provider)
                row.schedule = None
            else:
                if row.mode != body.mode:
                    raise trial_sessions.invalid()
                if row.schedule and not row.schedule.paused:
                    raise DomainError(409, "RUNNING", "请先停止当前任务。")
                row.schedule = schedules.save(conn, actor, key(request, provider), row, body.minutes)
            audit(conn, actor, action, "trial", str(uuid4()), after=dict(mode=body.mode, minutes=body.minutes))
            return dict(active=row.schedule is not None)
