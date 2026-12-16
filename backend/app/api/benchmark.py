from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.external.competitor import CompetitorImport
from app.api.access import content_session
from app.services import benchmark, scripting
from app.services.common import DomainError
from app.services.imports import import_competitor

router = APIRouter(tags=["benchmark"])
TopicStatus = Literal["pending", "scheduled", "discarded"]
Source = Literal["seed", "mock", "manual"]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class AnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_ip_id: UUID
    hook_type: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    structure: list[Note] = Field(min_length=1, max_length=20)
    tempo: Note
    conversion_action: Note
    conclusion: Note


class TopicInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    description: Note | None = None


class TopicStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: TopicStatus


@router.get("/benchmark")
def catalog(request: Request, q: Annotated[str, Query(max_length=180)] = "", source: Source | None = None,
            account_id: UUID | None = None, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    with content_session(request) as (connection, actor):
        return {**benchmark.catalog(connection, actor, q.strip(), source, str(account_id) if account_id else None,
                                    offset, limit),
                "ips": scripting.scoped_ips(connection, actor)}


@router.post("/benchmark/import")
def ingest(body: CompetitorImport, request: Request):
    with content_session(request) as (connection, actor):
        actor.require_operator()
        if body.source == "mock" and not request.app.state.is_mock:
            raise DomainError(422, "MANUAL_ONLY", "独立工作台仅接受人工导入。")
        if (body.source == "manual") != (body.data is not None):
            raise DomainError(422, "INVALID_IMPORT_SOURCE", "人工来源需提交 JSON，模拟来源使用内置夹具。")
        data = body.data
        if data is None:
            from app.api.mock import competitor
            data = competitor.read_dataset()
        return {"source": body.source, **import_competitor(connection, actor, data, body.source)}


@router.get("/benchmark/videos/{video_id}")
def video(video_id: UUID, request: Request):
    with content_session(request) as (connection, actor):
        return {"item": benchmark.video_detail(connection, actor, str(video_id))}


@router.get("/benchmark/videos/{video_id}/analyses")
def list_analyses(video_id: UUID, request: Request):
    with content_session(request) as (connection, actor):
        return {"items": benchmark.analyses(connection, actor, str(video_id))}


@router.post("/benchmark/videos/{video_id}/analyses", status_code=201)
def save_analysis(video_id: UUID, body: AnalysisInput, request: Request):
    with content_session(request) as (connection, actor):
        return benchmark.create_analysis(connection, actor, str(video_id), body)


@router.get("/topics")
def topics(request: Request, status: TopicStatus | None = None, ip_id: UUID | None = None):
    with content_session(request) as (connection, actor):
        result = {"items": benchmark.list_topics(connection, actor, status, str(ip_id) if ip_id else None),
                  "ips": scripting.scoped_ips(connection, actor)}
        if hasattr(request.app.state, "suggestion_box"):
            from app.services.model_usage import enabled_ips
            result["model_ips"] = enabled_ips(connection, actor)
        return result


@router.post("/benchmark/analyses/{analysis_id}/topics", status_code=201)
def save_topic(analysis_id: UUID, body: TopicInput, request: Request):
    with content_session(request) as (connection, actor):
        return benchmark.create_topic(connection, actor, str(analysis_id), body)


@router.put("/topics/{topic_id}/status")
def update_topic(topic_id: UUID, body: TopicStatusInput, request: Request):
    with content_session(request) as (connection, actor):
        return benchmark.change_topic_status(connection, actor, str(topic_id), body.status)


@router.post("/topics/{topic_id}/script")
def draft_from_topic(topic_id: UUID, request: Request):
    with content_session(request) as (connection, actor):
        return benchmark.topic_draft(connection, actor, str(topic_id))
