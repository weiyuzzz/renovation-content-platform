from datetime import date
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.api.access import COOKIE, content_session, fingerprint
from app.api.benchmark import TopicInput
from app.persistence import tables as db
from app.services import benchmark, discovery, scripting
from app.services.common import DomainError, audit, payload_hash
from app.services.dashboard_metrics import TrialRules
from app.services.publication import lock_record

router = APIRouter(prefix="/topics/discovery", tags=["Offline editorial planning"])


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: StrictBool


def preview(request, conn, actor, ip_id, end):
    scripting.require_access(actor, ip_id, write=True)
    ip = lock_record(conn, actor, db.ip, ip_id)
    settings = request.app.state.settings
    rules = TrialRules(breakout_min_samples=settings.dashboard_breakout_min_samples,
                       breakout_multiplier=settings.dashboard_breakout_multiplier)
    report = discovery.observations(conn, actor, ip, end, rules)
    ideas, has_sources = discovery.candidates(conn, actor, ip, report)
    for idea in ideas:
        idea["key"] = payload_hash(dict(session=fingerprint(request, request.cookies[COOKIE]), actor=actor.id,
            ip_id=ip_id, profile={k: ip[k] for k in ("voice", "positioning", "audience", "avoid_topics", "must_topics")},
            end=end.isoformat(), version=discovery.VERSION, idea=idea))
    return dict(report=report, ideas=ideas, has_sources=has_sources)


@router.post("/{ip_id}")
def suggest(request: Request, ip_id: UUID, end: date):
    with content_session(request) as (conn, actor):
        result = preview(request, conn, actor, str(ip_id), end)
        audit(conn, actor, "assistant.discovery", "ip_account", str(ip_id), ip_id=str(ip_id),
              after=dict(version=discovery.VERSION, hits=result["report"]["hits"], suggestions=len(result["ideas"])))
        return result


@router.post("/{ip_id}/accept")
def adopt(request: Request, ip_id: UUID, end: date, body: Selection):
    with content_session(request) as (conn, actor):
        if not body.confirmed:
            raise DomainError(422, "CONFIRM", "请核对建议后确认入池。")
        result = preview(request, conn, actor, str(ip_id), end)
        idea = next((i for i in result["ideas"] if i["key"] == body.key), None)
        if not idea:
            raise DomainError(409, "STALE", "建议已变化或已入池，请重新查看。")
        topic = benchmark.create_topic(conn, actor, idea["analysis_id"],
                                       TopicInput(title=idea["title"], description=idea["description"]))
        audit(conn, actor, "assistant.recommend", "topic", topic["id"], ip_id=str(ip_id),
              after=dict(version=discovery.VERSION, analysis_id=idea["analysis_id"]))
        return topic
