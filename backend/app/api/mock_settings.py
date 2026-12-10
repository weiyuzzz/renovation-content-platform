from datetime import UTC
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import case, select

from app.api.mock_content import content_session
from app.contracts.script import Scope
from app.persistence import tables as db
from app.services import scripting, word_library
from app.services.common import DomainError, utc_naive
from app.services.workspace_users import USER_ACTIONS, access_snapshot

router = APIRouter(prefix="/mock/workspace", tags=["Mock settings"])


class WordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    term: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    risk: Literal["high", "medium", "low"]
    category: Literal["absolute", "promise", "competitor"]
    platform_scope: Scope
    enabled: bool = True


class PublishWords(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    terms: list[WordInput] | None = Field(default=None, max_length=1000)
    restore_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def one_source(self):
        if (self.terms is None) == (self.restore_version is None):
            raise ValueError("发布词条和回滚来源只能选择一项。")
        return self


@router.get("/settings/word-versions")
def word_versions(request: Request, version: int | None = Query(None, ge=1)):
    with content_session(request) as (connection, actor):
        versions = word_library.word_versions(connection, actor)
        if not versions:
            raise DomainError(503, "WORD_SET_UNAVAILABLE", "未找到可用合规词库。")
        active = versions[0]["version_no"]
        return {"versions": versions, "active_version": active,
                "items": word_library.terms_at(connection, actor, version if version is not None else active)}


@router.post("/settings/word-versions", status_code=201)
def publish_words(body: PublishWords, request: Request):
    with content_session(request) as (connection, actor):
        return word_library.publish(connection, actor, body.expected_version,
                                    [term.model_dump() for term in body.terms or []], body.restore_version)


@router.get("/settings/audit")
def audit_log(request: Request, actor_id: UUID | None = None, action: str = Query("", max_length=64),
              object_id: str = Query("", max_length=128), start: AwareDatetime | None = None,
              end: AwareDatetime | None = None, offset: int = Query(0, ge=0)):
    with content_session(request) as (connection, actor):
        if not actor.roles.intersection({"operator", "owner"}):
            raise DomainError(403, "FORBIDDEN", "当前账号不可查询全局审计。")
        if start and end and start >= end:
            raise DomainError(422, "INVALID_RANGE", "结束时间必须晚于开始时间。")
        audit = db.audit
        access_event = audit.c.action.in_(USER_ACTIONS)
        statement = select(
            audit.c.id, audit.c.actor_id, db.user.c.display_name, audit.c.action, audit.c.object_type,
            audit.c.object_id, audit.c.created_at, audit.c.outcome,
            case((access_event, audit.c.before_json), else_=None).label("access_before"),
            case((access_event, audit.c.after_json), else_=None).label("access_after"),
        ).join(db.user, db.user.c.id == audit.c.actor_id).where(
            audit.c.seed_namespace == actor.seed_namespace, db.user.c.seed_namespace == actor.seed_namespace,
        )
        for condition in (
            audit.c.actor_id == str(actor_id) if actor_id else None,
            audit.c.action == action.strip() if action.strip() else None,
            audit.c.object_id == object_id.strip() if object_id.strip() else None,
            audit.c.created_at >= utc_naive(start) if start else None,
            audit.c.created_at < utc_naive(end) if end else None,
        ):
            if condition is not None:
                statement = statement.where(condition)
        rows = connection.execute(statement.order_by(audit.c.created_at.desc(), audit.c.id.desc())
                                  .limit(51).offset(offset)).mappings().all()
        users = [dict(row) for row in connection.execute(select(db.user.c.id, db.user.c.display_name).where(
            db.user.c.seed_namespace == actor.seed_namespace,
        ).order_by(db.user.c.display_name, db.user.c.id)).mappings()]
        items = []
        for row in rows[:50]:
            item = dict(row)
            before, after = item.pop("access_before"), item.pop("access_after")
            if after is not None:
                item["access_change"] = {"before": access_snapshot(before) if before else None,
                                         "after": access_snapshot(after)}
            items.append({**item, "created_at": row["created_at"].replace(tzinfo=UTC)})
        return {"has_more": len(rows) > 50, "users": users, "items": items}


@router.get("/scripts/{script_id}/compliance-history")
def compliance_history(script_id: UUID, request: Request, scope: Scope | None = None,
                       offset: int = Query(0, ge=0)):
    with content_session(request) as (connection, actor):
        scripting.script_record(connection, actor, str(script_id))
        check = db.compliance_check
        statement = select(
            check.c.id, check.c.scope, check.c.purpose, check.c.outcome, check.c.matches,
            check.c.created_at, check.c.draft_revision, db.word_set.c.version_no.label("word_version"),
        ).join(db.word_set, db.word_set.c.id == check.c.word_set_id).where(
            check.c.seed_namespace == actor.seed_namespace, db.word_set.c.seed_namespace == actor.seed_namespace,
            check.c.script_id == str(script_id),
        )
        if scope:
            statement = statement.where(check.c.scope == scope)
        rows = connection.execute(statement.order_by(check.c.created_at.desc(), check.c.id.desc())
                                  .limit(51).offset(offset)).mappings().all()
        return {"has_more": len(rows) > 50, "items": [
            {**row, "created_at": row["created_at"].replace(tzinfo=UTC)} for row in rows[:50]
        ]}
