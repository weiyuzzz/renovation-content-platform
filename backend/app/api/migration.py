"""Manual import of normalized drafts. Does not require a live Feishu tenant."""
from hashlib import sha256
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.access import content_session
from app.services.common import DomainError, payload_hash
from app.services.imports import import_feishu, preflight_feishu

router = APIRouter(tags=["Draft import"])


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mapping_version: Literal["draft-v1"]
    source_table: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._:-]+$")
    records: list[Any] = Field(min_length=1, max_length=200)
    preview_hash: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")


@router.get("/migration/feishu/sample")
def template(request: Request):
    with content_session(request) as (_, actor):
        actor.require_operator()
        return {
            "mapping_version": "draft-v1", "source_table": "",
            "records": [{"source_key": "", "ip_key": "", "title": "", "content": {
                "content_provider": None, "construction_phase": None, "main_content": None,
                "opening": None, "middle": None, "ending": None, "compliance_checklist": [],
                "platform_copy": {"douyin": None, "xiaohongshu": None, "wechat_moments": None},
                "cover_title_reference": None,
                "alternative_titles": {"douyin": [], "xiaohongshu": [], "wechat_moments": []},
                "video_tag_references": [],
            }}],
        }


@router.post("/migration/feishu/{operation}")
def migrate(operation: Literal["preflight", "apply"], body: Batch, request: Request):
    with content_session(request) as (connection, actor):
        actor.require_operator()
        if body.source_table == "rehearsal-only" and request.app.state.settings.environment in {"staging", "production"}:
            raise DomainError(422, "REHEARSAL_ONLY", "此模板仅限本地演练，请使用实际来源表标识。")
        namespace = "table-" + sha256(body.source_table.encode()).hexdigest()
        report, rows = preflight_feishu(connection, actor, body.records, namespace)
        # Keep the hash stable for an identical retry after a successful commit.
        fingerprint = payload_hash({
            "actor": actor.id, "source": namespace, "records": body.records,
            "ip_ids": [row["ip_id"] for row in report["rows"]],
        })
        result = {"mode": "account", "mapping_version": body.mapping_version, "source": "manual",
                  "preview_hash": fingerprint, **report}
        if operation == "preflight":
            return result
        if report["counts"]["error"]:
            return JSONResponse(status_code=422, content={
                **result, "error": {"code": "PREFLIGHT_FAILED", "message": "请修正报告中的错误再导入。"},
            })
        if body.preview_hash != fingerprint:
            raise DomainError(409, "STALE_IMPORT", "数据或 IP 映射已变化，请重新预检。")
        return {**result, **import_feishu(connection, actor, rows, namespace=namespace)}
