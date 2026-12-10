from collections.abc import Iterator
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app.core.seed_policy import DATASET
from app.external.competitor import CompetitorDataset, CompetitorReader
from app.external.douyin import PlaybackEntry, PublicationEntry
from app.external.feishu import FeishuScript, FeishuScriptReader
from app.persistence import tables as db
from app.services.common import Actor, DomainError
from app.services.imports import import_competitor, import_feishu
from app.services.publication import record_playback, register, schedule
from mocks.competitor import MockCompetitorReader
from mocks.feishu import MockFeishuScriptReader
from mocks.media_catalog import MEDIA_DIR, MEDIA_TYPES

router = APIRouter(prefix="/mock", tags=["Mock development only"])
feishu: FeishuScriptReader = MockFeishuScriptReader()
competitor: CompetitorReader = MockCompetitorReader()


class FeishuImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[FeishuScript] | None = Field(default=None, max_length=1000)


class CompetitorImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["mock", "manual"] = "mock"
    data: CompetitorDataset | None = None


class PlanEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_id: UUID
    scheduled_at: AwareDatetime


def mock_session(
    request: Request,
    user_id: Annotated[UUID, Header(alias="X-Mock-User-Id")],
) -> Iterator[tuple[Connection, Actor]]:
    engine = request.app.state.engine
    if engine is None:
        raise HTTPException(503, "Mock database is unavailable.")
    try:
        with engine.begin() as connection:
            marker = connection.scalar(select(db.seed_dataset.c.name).where(
                db.seed_dataset.c.name == DATASET,
            ).with_for_update(read=True))
            if marker is None:
                raise DomainError(409, "SEED_REQUIRED", "请先初始化开发种子。")
            identity = str(user_id)
            enabled = connection.scalar(select(db.user.c.enabled).where(
                db.user.c.id == identity, db.user.c.seed_namespace == DATASET,
            ))
            if not enabled:
                raise HTTPException(401, "Unknown or disabled mock identity.")

            roles = connection.scalars(select(db.role.c.code).join(
                db.user_role, db.user_role.c.role_id == db.role.c.id,
            ).where(
                db.user_role.c.user_id == identity, db.user_role.c.seed_namespace == DATASET,
                db.role.c.seed_namespace == DATASET,
            ))
            ips = connection.scalars(select(db.ip_grant.c.ip_id).where(
                db.ip_grant.c.user_id == identity, db.ip_grant.c.seed_namespace == DATASET,
            ))
            yield connection, Actor(identity, frozenset(roles), frozenset(ips), DATASET)
    except IntegrityError as error:
        raise DomainError(409, "DATA_CONFLICT", "写入与现有测试数据冲突。") from error


MockSession = Annotated[tuple[Connection, Actor], Depends(mock_session, scope="function")]


@router.get("/feishu/scripts")
def read_feishu(session: MockSession):
    _, actor = session
    actor.require_operator()
    return {"mode": "mock", "items": feishu.read_scripts()}


@router.post("/imports/feishu")
def apply_feishu(body: FeishuImport, session: MockSession):
    connection, actor = session
    records = feishu.read_scripts() if body.records is None else body.records
    return {"mode": "mock", "source": "mock", **import_feishu(connection, actor, records)}


@router.get("/competitor")
def read_competitor(session: MockSession):
    _, actor = session
    actor.require_operator()
    return {"mode": "mock", **competitor.read_dataset().model_dump(mode="json")}


@router.post("/imports/competitor")
def apply_competitor(body: CompetitorImport, session: MockSession):
    connection, actor = session
    actor.require_operator()
    if body.source == "manual" and body.data is None:
        raise DomainError(422, "MISSING_IMPORT_DATA", "人工导入需要提交 JSON 数据。")
    if body.source == "mock" and body.data is not None:
        raise DomainError(422, "UNEXPECTED_IMPORT_DATA", "Mock 模式从模拟适配器读取。")
    records = competitor.read_dataset() if body.data is None else body.data
    return {"mode": "mock", "source": body.source, **import_competitor(connection, actor, records, body.source)}


@router.get("/schedule-candidates")
def schedule_candidates(session: MockSession):
    connection, actor = session
    actor.require_operator()
    statement = select(
        db.version.c.id.label("version_id"), db.script.c.title, db.ip.c.id.label("ip_id"),
        db.platform_account.c.id.label("platform_account_id"),
    ).select_from(
        db.script.join(db.version, db.version.c.script_id == db.script.c.id)
        .join(db.ip, db.ip.c.id == db.script.c.ip_id)
        .join(db.platform_account, db.platform_account.c.ip_id == db.ip.c.id)
    ).where(
        db.script.c.seed_namespace == DATASET, db.version.c.seed_namespace == DATASET,
        db.ip.c.seed_namespace == DATASET, db.platform_account.c.seed_namespace == DATASET,
        db.script.c.status == "approved", db.version.c.version_no == db.script.c.current_version_no,
        db.ip.c.status != "paused", db.platform_account.c.platform == "douyin", db.platform_account.c.active,
    ).order_by(db.script.c.title)
    return {"mode": "mock", "items": [dict(row) for row in connection.execute(statement).mappings()]}


@router.post("/publish-plans", status_code=201)
def create_schedule(body: PlanEntry, session: MockSession):
    connection, actor = session
    return {"mode": "mock", **schedule(connection, actor, str(body.version_id), body.scheduled_at)}


@router.post("/publish-plans/{plan_id}/publication")
def register_publication(plan_id: UUID, body: PublicationEntry, session: MockSession, response: Response):
    connection, actor = session
    result = register(connection, actor, str(plan_id), body)
    response.status_code = 200 if result["replayed"] else 201
    return {"mode": "mock", **result}


@router.put("/published-videos/{video_id}/metrics/{milestone}")
def add_playback(video_id: UUID, milestone: int, body: PlaybackEntry, session: MockSession):
    connection, actor = session
    return {"mode": "mock", **record_playback(connection, actor, str(video_id), milestone, body)}


@router.get("/materials/{material_id}/file")
def get_test_material(material_id: UUID, session: MockSession):
    connection, actor = session
    row = connection.execute(select(db.material).where(
        db.material.c.id == str(material_id), db.material.c.seed_namespace == DATASET,
    )).mappings().one_or_none()
    if row is None or not actor.can_read_ip(row["ip_id"]) or row["object_key"] not in MEDIA_TYPES:
        raise DomainError(404, "MATERIAL_NOT_AVAILABLE", "测试素材不存在或不可获取。")
    filename = row["object_key"]
    return FileResponse(MEDIA_DIR / filename, media_type=MEDIA_TYPES[filename],
                        headers={"X-Integration-Mode": "mock"})
