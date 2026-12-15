"""Local-only personal connection lab. No submitted data or credentials in the activity log."""
from contextlib import contextmanager
from hashlib import sha256
import json
from typing import Literal
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import literal_column, select
from starlette.concurrency import run_in_threadpool

from app.api.access import content_session
from app.external import trial_readers
from app.persistence import tables as db
from app.services import connection_trial, trial_files
from app.services.common import DomainError, add, audit, find_ref, payload_hash

Provider = Literal["feishu", "douyin"]
router = APIRouter(prefix="/growth/connections", tags=["Local connection lab"])


def install(api, prefix):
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
        yield
    except DomainError as error:
        if error.status not in (401, 403):
            with content_session(request) as (conn, current):
                current.require_operator()
                add(conn, db.audit, current, actor_id=current.id, action=action, object_type="trial",
                    object_id=str(uuid4()), outcome="failed", request_id=str(uuid4()), after_json={"code": error.code})
        raise


@router.get("")
def status(request: Request):
    with content_session(request) as (conn, actor):
        actor.require_operator()
        a = db.audit.c
        logs = conn.execute(select(a.created_at, a.action, a.outcome, a.after_json).where(
            a.actor_id == actor.id, a.object_type == "trial").order_by(a.created_at.desc(), literal_column("rowid").desc()).limit(10))
        saved = find_ref(conn, actor, *connection_trial.DEMO_REF)
        return dict(available=request.app.state.trial_credentials.available(),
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


def preview(request, provider, mode, namespace, rows, more):
    encoded = json.dumps(rows, ensure_ascii=False).encode()
    if len(encoded) > 2_000_000:
        raise DomainError(413, "TOO_LARGE", "数据过大，请缩小范围。")
    with content_session(request) as (conn, actor):
        report = connection_trial.inspect_rows(conn, actor, provider, namespace, rows)
        ticket = None
        if report["ready"] and not report["blocked"]:
            data = dict(session=session_key(request, actor), provider=provider, mode=mode,
                        namespace=namespace, rows=rows, digest=payload_hash(report))
            ticket = request.app.state.trial_box.encrypt(json.dumps(data, ensure_ascii=False).encode()).decode()
        audit(conn, actor, f"trial.{provider}.{mode}", "trial", str(uuid4()),
              after=dict(count=report["ready"], blocked=report["blocked"]))
        return {**report, "ticket": ticket, "more": more}


@router.post("/{provider}/preview")
async def read(request: Request, provider: Provider, mode: Literal["file", "online"] = "file",
               table: str = Query("personal", pattern=r"^[a-zA-Z0-9._:-]{1,128}$")):
    with operation(request, f"trial.{provider}.{mode}"):
        if mode == "online":
            namespace, rows, more = await run_in_threadpool(
                trial_readers.read, provider, request.app.state.trial_credentials)
        else:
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
        args = conn, actor, provider, data["namespace"], data["rows"]
        if payload_hash(connection_trial.inspect_rows(*args)) != data["digest"]:
            raise DomainError(409, "STALE", "数据已变更，请重新预检。")
        result = connection_trial.inspect_rows(*args, apply=True, mode=data["mode"])
        audit(conn, actor, f"trial.{provider}.apply", "trial", str(uuid4()),
              after=dict(count=result["ready"], mode=data["mode"]))
        return dict(created=result["ready"])
