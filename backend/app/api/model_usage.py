from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.access import content_session
from app.external.model import RESERVE_FEN
from app.persistence import tables as db
from app.services import model_usage as usage, scripting, studio
from app.services.common import DomainError
from app.services.publication import lock_record

router = APIRouter(prefix="/topics/model", tags=["Simulated model usage"])


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    daily_calls: int = Field(ge=0, le=1000)
    budget_fen: int = Field(ge=0, le=100000)
    revision: int = Field(ge=0)


def members(conn, actor, ip_id, user_id):
    scripting.require_access(actor, ip_id, write=True)
    lock_record(conn, actor, db.ip, ip_id)
    users = usage.eligible(conn, actor, ip_id)
    if user_id not in {u["id"] for u in users}:
        raise DomainError(404, "NO_WRITER", "找不到可授权的编导或操盘手。")
    return users


@router.get("/{ip_id}")
def overview(request: Request, ip_id: UUID, user_id: UUID | None = None):
    with content_session(request) as (conn, actor):
        ip, user = str(ip_id), str(user_id) if user_id else actor.id
        users = members(conn, actor, ip, user)
        grant = usage.lookup(conn, actor, user, ip)
        today = usage.day()
        result = dict(users=users, user_id=user, day=today, reserve_fen=RESERVE_FEN, recent=[],
                      policy=dict(enabled=False, daily_calls=10, budget_fen=50, revision=0),
                      usage=dict(calls=0, spent_fen=0, tokens=0))
        if grant:
            result["policy"] = {key: grant[key] for key in Policy.model_fields}
            result["usage"] = usage.totals(conn, grant["id"], today)
            call, topic, script = db.model_call, db.topic, db.script
            rows = conn.execute(select(call.c.created_at, call.c.state, call.c.cost_fen, call.c.input_tokens,
                call.c.output_tokens, call.c.reason, call.c.adapter, topic.c.title,
                script.c.id.label("script_id"), script.c.status, script.c.revision).select_from(
                    call.join(topic, topic.c.id == call.c.topic_id).outerjoin(script,
                        (script.c.id == call.c.script_id) & (script.c.ip_id == ip)
                        & (script.c.seed_namespace == actor.seed_namespace))
                ).where(call.c.policy_id == grant["id"], topic.c.target_ip_id == ip,
                        topic.c.seed_namespace == actor.seed_namespace, call.c.seed_namespace == actor.seed_namespace
                ).order_by(call.c.created_at.desc(), call.c.id.desc()).limit(20)).mappings()
            result["recent"] = [dict(row, created_at=row["created_at"].isoformat() + "Z") for row in rows]
        return result


@router.put("/{ip_id}/{user_id}")
def configure(request: Request, ip_id: UUID, user_id: UUID, body: Policy):
    with content_session(request) as (conn, actor):
        actor.require_operator()
        members(conn, actor, str(ip_id), str(user_id))
        usage.save(conn, actor, str(ip_id), str(user_id), body)
        return {"revision": body.revision + 1}


@router.get("/{ip_id}/studio")
def studio_settings(request: Request, ip_id: UUID):
    with content_session(request) as (conn, actor):
        ip = str(ip_id)
        scripting.require_access(actor, ip, write=True)
        profile = lock_record(conn, actor, db.ip, ip)
        active = studio.current(conn, actor, ip)
        plan = studio.direction(profile, active["settings"])
        return dict(active=active, history=studio.history(conn, actor, ip),
                    plan=plan, prompt=studio.prompt(plan))


@router.put("/{ip_id}/studio/publish")
def save_studio(request: Request, ip_id: UUID, body: studio.Publish):
    with content_session(request) as (conn, actor):
        actor.require_operator()
        lock_record(conn, actor, db.ip, str(ip_id))
        return studio.publish(conn, actor, str(ip_id), body)


@router.post("/{ip_id}/studio/evaluate")
def evaluate(request: Request, ip_id: UUID, body: studio.Template):
    from app.contracts.script import ScriptContent
    from app.external.draft_suggestions import Brief, OfflineGenerator
    from app.services.common import audit

    with content_session(request) as (conn, actor):
        ip = str(ip_id)
        scripting.require_access(actor, ip, write=True)
        profile = lock_record(conn, actor, db.ip, ip)
        plan = studio.direction(profile, body.model_dump())
        results = []
        for scene in ("防水", "瓷砖", "收纳", "工地"):
            brief = Brief(scene=scene, tone="口语" if "口语" in profile["voice"] else "讲解")
            fields = studio.personalize(ScriptContent.model_validate_json(OfflineGenerator().generate(brief)), plan)
            _, matches, outcome = scripting.assess(conn, actor, dict(title=scene, draft_content=fields.model_dump()), "general")
            results.append(dict(scene=scene, sample=fields.main_content,
                                quality=studio.quality(fields, profile, "review" if matches else outcome)))
        audit(conn, actor, "studio.evaluate", "ip_account", ip, ip_id=ip, after=dict(samples=len(results)))
        return dict(prompt=studio.prompt(plan), results=results)
