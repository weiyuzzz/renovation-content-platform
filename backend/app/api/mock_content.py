from contextlib import contextmanager
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select

from app.api.mock_access import mock_transaction
from app.api.mock_workspace import workspace_session
from app.contracts.script import DraftUpdate, ScanRequest, Scope, ScriptCommand, ScriptDraft
from app.persistence import tables as db
from app.services import scripting
from app.services.common import DomainError, utc_naive
from app.services.publication import reschedule, schedule

router = APIRouter(prefix="/mock/workspace", tags=["Mock content operations"])


class NewSchedule(BaseModel):
    version_id: UUID
    scheduled_at: AwareDatetime


class ScheduleMove(BaseModel):
    scheduled_at: AwareDatetime
    expected_revision: int = Field(ge=1)


@contextmanager
def content_session(request):
    with mock_transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection, write=request.method != "GET")
        yield connection, actor


@router.get("/scripts")
def list_scripts(
    request: Request, q: Annotated[str, Query(max_length=180)] = "",
    status: Annotated[str, Query(max_length=24)] = "", ip_id: UUID | None = None,
):
    with content_session(request) as (connection, actor):
        return {"ips": scripting.scoped_ips(connection, actor),
                "items": scripting.script_list(connection, actor, q.strip(), status, str(ip_id) if ip_id else None)}


@router.get("/scripts/{script_id}")
def read_script(request: Request, script_id: UUID):
    with content_session(request) as (connection, actor):
        return scripting.detail(connection, actor, str(script_id))


@router.post("/scripts", status_code=201)
def create_script(body: ScriptDraft, request: Request):
    with content_session(request) as (connection, actor):
        key = scripting.save_draft(connection, actor, body)
        return scripting.detail(connection, actor, key)


@router.put("/scripts/{script_id}")
def update_script(script_id: UUID, body: DraftUpdate, request: Request):
    with content_session(request) as (connection, actor):
        key = scripting.save_draft(connection, actor, body, str(script_id))
        return scripting.detail(connection, actor, key)


@router.get("/compliance/words")
def compliance_words(request: Request, scope: Scope = "general"):
    with content_session(request) as (connection, actor):
        word_set, terms = scripting.current_word_set(connection, actor, scope)
        return {"word_version": word_set["version_no"], "items": [dict(term) for term in terms]}


@router.post("/scripts/{script_id}/compliance")
def check_script(script_id: UUID, body: ScanRequest, request: Request):
    with content_session(request) as (connection, actor):
        row = scripting.script_record(connection, actor, str(script_id), write=True)
        scripting.require_revision(row, body.expected_revision)
        return scripting.scan(connection, actor, row, body.scope)


@router.post("/scripts/{script_id}/transitions")
def change_script(script_id: UUID, body: ScriptCommand, request: Request):
    with content_session(request) as (connection, actor):
        check = scripting.command(connection, actor, str(script_id), body)
        if check:
            message = ("含高风险词，已阻止提交。" if check["outcome"] == "blocked"
                       else "中风险命中需要填写说明。")
            return JSONResponse(status_code=409, content={
                "error": {"code": "COMPLIANCE_BLOCKED", "message": message}, "check": check,
            })
        return scripting.detail(connection, actor, str(script_id))


@router.get("/schedule")
def calendar(request: Request, start: AwareDatetime, end: AwareDatetime):
    start_at, end_at = utc_naive(start), utc_naive(end)
    if not timedelta(0) < end_at - start_at <= timedelta(days=31):
        raise DomainError(422, "INVALID_RANGE", "请选择 31 天以内的有效时间范围。")
    with content_session(request) as (connection, actor):
        plans = connection.execute(select(
            db.plan.c.id, db.plan.c.ip_id, db.plan.c.scheduled_at, db.plan.c.status, db.plan.c.revision,
            db.version.c.script_id, db.version.c.title, db.version.c.version_no,
        ).join(db.version, db.version.c.id == db.plan.c.version_id).where(
            db.plan.c.seed_namespace == actor.seed_namespace, scripting.visibility(actor, db.plan.c.ip_id),
            db.plan.c.scheduled_at >= start_at, db.plan.c.scheduled_at < end_at,
            db.plan.c.status.in_(("scheduled", "published")),
        ).order_by(db.plan.c.scheduled_at, db.plan.c.id)).mappings()
        candidates = []
        if "operator" in actor.roles:
            candidates = [dict(row) for row in connection.execute(select(
                db.version.c.id.label("version_id"), db.version.c.title, db.version.c.version_no,
                db.script.c.ip_id, db.ip.c.canonical_name.label("ip_name"),
            ).select_from(db.script.join(
                db.version, (db.version.c.script_id == db.script.c.id)
                & (db.version.c.version_no == db.script.c.current_version_no),
            ).join(db.ip, db.ip.c.id == db.script.c.ip_id)).where(
                db.script.c.seed_namespace == actor.seed_namespace, db.script.c.status == "approved",
                db.ip.c.status != "paused",
            ).order_by(db.version.c.title)).mappings()]
        return {"ips": scripting.scoped_ips(connection, actor), "candidates": candidates,
                "items": [{**plan, "scheduled_at": plan["scheduled_at"].isoformat() + "Z"} for plan in plans]}


@router.post("/schedule", status_code=201)
def create_schedule(body: NewSchedule, request: Request):
    with content_session(request) as (connection, actor):
        return schedule(connection, actor, str(body.version_id), body.scheduled_at)


@router.patch("/schedule/{plan_id}")
def move_schedule(plan_id: UUID, body: ScheduleMove, request: Request):
    with content_session(request) as (connection, actor):
        return reschedule(connection, actor, str(plan_id), body.scheduled_at, body.expected_revision)
