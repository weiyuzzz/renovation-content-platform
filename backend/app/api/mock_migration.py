from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.mock import feishu
from app.api.mock_content import content_session
from app.services.imports import import_feishu, preflight_feishu

router = APIRouter(prefix="/mock/workspace", tags=["Mock history migration"])
MappingVersion = Literal["fixture-v1"]


class MigrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mapping_version: MappingVersion
    records: list[Any] | None = Field(default=None, min_length=1, max_length=200)


@router.get("/migration/feishu/sample")
def sample(request: Request):
    with content_session(request) as (_, actor):
        actor.require_operator()
        return {"mapping_version": "fixture-v1",
                "records": [record.model_dump(mode="json") for record in feishu.read_scripts()]}


@router.post("/migration/feishu/{operation}")
def run_migration(operation: Literal["preflight", "apply"], body: MigrationInput, request: Request):
    with content_session(request) as (connection, actor):
        actor.require_operator()
        if body.records is None:
            source, namespace = "mock", "mock-scripts"
            records = [record.model_dump(mode="json") for record in feishu.read_scripts()]
        else:
            source, namespace = "manual", "manual-feishu-fixture-v1"
            records = body.records
        report, validated = preflight_feishu(connection, actor, records, namespace)
        response = {"mode": "mock", "source": source, "mapping_version": body.mapping_version, **report}
        if operation == "preflight":
            return response
        if report["counts"]["error"]:
            return JSONResponse(status_code=422, content={
                **response, "error": {"code": "PREFLIGHT_FAILED", "message": "请修正报告中的错误再导入。"},
            })
        return {**response, **import_feishu(connection, actor, validated, namespace=namespace)}
