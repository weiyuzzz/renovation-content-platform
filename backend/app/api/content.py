from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select

from app.api.access import content_session
from app.contracts.script import DraftUpdate, ScanRequest, Scope, ScriptCommand, ScriptDraft
from app.external.douyin import PlaybackEntry, PublicationEntry
from app.persistence import tables as db
from app.services import analytics, scripting
from app.services.dashboard_metrics import TrialRules
from app.services.common import DomainError, utc_naive
from app.services.publication import record_playback, register, reschedule, schedule

router = APIRouter(tags=["content operations"])
MILESTONES = (1, 3, 7)


class NewSchedule(BaseModel):
    version_id: UUID
    scheduled_at: AwareDatetime


class ScheduleMove(BaseModel):
    scheduled_at: AwareDatetime
    expected_revision: int = Field(ge=1)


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
            db.version.c.seed_namespace == actor.seed_namespace,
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
                db.version.c.seed_namespace == actor.seed_namespace, db.ip.c.seed_namespace == actor.seed_namespace,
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


@router.get("/schedule/{plan_id}/publication")
def publication_detail(plan_id: UUID, request: Request):
    with content_session(request) as (connection, actor):
        namespace = actor.seed_namespace
        plan = connection.execute(select(
            db.plan.c.id, db.plan.c.status, db.plan.c.scheduled_at, db.plan.c.ip_id,
            db.version.c.title, db.version.c.version_no, db.version.c.script_id,
            db.ip.c.canonical_name.label("ip_name"),
        ).select_from(db.plan.join(db.version, db.version.c.id == db.plan.c.version_id)
                      .join(db.ip, db.ip.c.id == db.plan.c.ip_id)).where(
            db.plan.c.id == str(plan_id), db.plan.c.seed_namespace == namespace,
            db.version.c.seed_namespace == namespace, db.ip.c.seed_namespace == namespace,
        )).mappings().one_or_none()
        if plan is None or plan["status"] not in ("scheduled", "published"):
            raise DomainError(404, "NOT_FOUND", "找不到此排期。")
        scripting.require_access(actor, plan["ip_id"])
        accounts = []
        if "operator" in actor.roles and plan["status"] == "scheduled":
            accounts = [dict(row) for row in connection.execute(select(
                db.platform_account.c.id, db.platform_account.c.handle,
            ).where(
                db.platform_account.c.ip_id == plan["ip_id"], db.platform_account.c.seed_namespace == namespace,
                db.platform_account.c.platform == "douyin", db.platform_account.c.active.is_(True),
            ).order_by(db.platform_account.c.handle)).mappings()]
        video = connection.execute(select(
            select(db.ad_request.c.id).where(
                db.ad_request.c.video_id == db.video.c.id, db.ad_request.c.seed_namespace == namespace,
            ).scalar_subquery().label("ad_request_id"),
            db.video.c.id, db.video.c.published_at, db.video.c.url, db.video.c.source,
            db.platform_account.c.handle, db.external_ref.c.external_id.label("external_video_id"),
        ).select_from(db.video.join(
            db.platform_account, db.platform_account.c.id == db.video.c.platform_account_id,
        ).outerjoin(db.external_ref, (
            (db.external_ref.c.internal_id == db.video.c.id)
            & (db.external_ref.c.namespace == db.video.c.platform_account_id)
            & (db.external_ref.c.provider == "douyin") & (db.external_ref.c.object_type == "video")
            & (db.external_ref.c.seed_namespace == namespace)
        ))).where(
            db.video.c.plan_id == plan["id"], db.video.c.seed_namespace == namespace,
            db.platform_account.c.seed_namespace == namespace,
        )).mappings().one_or_none()
        snapshots = {}
        if video:
            rows = connection.execute(select(
                db.metric.c.milestone, db.metric.c.observed_at, db.metric.c.source,
                db.metric.c.views, db.metric.c.likes, db.metric.c.comments, db.metric.c.completion_rate,
            ).where(db.metric.c.video_id == video["id"], db.metric.c.seed_namespace == namespace)).mappings()
            for row in rows:
                # Decimal strings preserve both BIGINT counters and fractional rates in browser clients.
                snapshots[row["milestone"]] = {
                    **row, "observed_at": row["observed_at"].isoformat() + "Z",
                    **{key: str(row[key]) if row[key] is not None else None
                       for key in ("views", "likes", "comments", "completion_rate")},
                }
        return {
            "plan": {**plan, "scheduled_at": plan["scheduled_at"].isoformat() + "Z"}, "accounts": accounts,
            "video": {**video, "published_at": video["published_at"].isoformat() + "Z"} if video else None,
            "metrics": [{"milestone": day, "snapshot": snapshots.get(day)} for day in MILESTONES],
        }


@router.post("/schedule/{plan_id}/publication", status_code=201)
def register_publication(plan_id: UUID, body: PublicationEntry, request: Request, response: Response):
    with content_session(request) as (connection, actor):
        result = register(connection, actor, str(plan_id), body)
        if result["replayed"]:
            response.status_code = 200
        return result


@router.put("/published-videos/{video_id}/metrics/{milestone}")
def save_playback(video_id: UUID, milestone: int, body: PlaybackEntry, request: Request):
    with content_session(request) as (connection, actor):
        return record_playback(connection, actor, str(video_id), milestone, body)


@router.get("/dashboard")
def dashboard(request: Request, start: date, end: date, ip_id: UUID | None = None):
    settings = request.app.state.settings
    with content_session(request) as (connection, actor):
        return analytics.dashboard(
            connection, actor, start, end, str(ip_id) if ip_id else None,
            trial_rules=TrialRules(
                settings.dashboard_alert_threshold_pct,
                settings.dashboard_breakout_min_samples,
                settings.dashboard_breakout_multiplier,
            ),
        )
