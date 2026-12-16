"""Opt-in trial routes. Clients select a recorded match, never a writable JSON path."""
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select

from app.api.access import content_session
from app.services import rewrite, scripting
from app.persistence import tables as db
from app.services.common import DomainError

router = APIRouter(prefix="/scripts", tags=["Offline compliance guidance"])


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    check_id: str = Field(pattern=r"^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
    expected_revision: int = Field(ge=1)
    index: int = Field(ge=0)
    occurrence: int = Field(ge=0, default=0)


class Change(Selection):
    confirmed: StrictBool
    replacement: str = Field(min_length=1, max_length=160, pattern=r"^[^\r\n]+$")


@router.post("/{script_id}/rewrite/preview")
def preview(script_id: UUID, body: Selection, request: Request):
    with content_session(request) as (conn, actor):
        return rewrite.resolve(conn, actor, str(script_id), body)[1]


@router.post("/{script_id}/rewrite/apply")
def apply(script_id: UUID, body: Change, request: Request):
    if not body.replacement.strip():
        raise DomainError(422, "EMPTY", "请输入替换内容。")
    with content_session(request) as (conn, actor):
        return rewrite.apply(conn, actor, str(script_id), body)


@router.get("/{script_id}/rewrite/history")
def history(script_id: UUID, request: Request):
    with content_session(request) as (conn, actor):
        script = scripting.script_record(conn, actor, str(script_id), write=True)
        log = db.audit.c
        rows = conn.execute(select(log.created_at, log.action, log.after_json).where(
            log.seed_namespace == actor.seed_namespace, log.ip_id == script["ip_id"],
            log.object_type == "script", log.object_id == script["id"], log.outcome == "success",
            log.action.in_(("assistant.accept", "assistant.rewrite")),
        ).order_by(log.created_at.desc(), log.id.desc()).limit(20)).mappings()
        allowed = ("field", "category", "risk", "word_version", "scope", "revision", "outcome", "remaining", "adapter", "template")
        return {"items": [dict(created_at=row["created_at"], action=row["action"],
                               **{key: row["after_json"][key] for key in allowed if key in row["after_json"]})
                          for row in rows]}
