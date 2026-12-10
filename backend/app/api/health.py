from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["content-platform-api"] = "content-platform-api"


class ReadyChecks(BaseModel):
    database: Literal["ok", "skipped", "not_configured", "unavailable"]


class ReadyResponse(BaseModel):
    status: Literal["ready", "unavailable"]
    checks: ReadyChecks


@router.get("/health")
def health() -> HealthResponse:
    return HealthResponse()


@router.get("/ready", response_model=ReadyResponse, responses={503: {"model": ReadyResponse}})
def ready(request: Request) -> ReadyResponse | JSONResponse:
    if not request.app.state.check_database:
        checks = ReadyChecks(database="skipped")
    else:
        engine: Engine | None = request.app.state.engine
        if engine is None:
            checks = ReadyChecks(database="not_configured")
        else:
            try:
                with engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
                checks = ReadyChecks(database="ok")
            except SQLAlchemyError:
                checks = ReadyChecks(database="unavailable")

    if checks.database in ("not_configured", "unavailable"):
        result = ReadyResponse(status="unavailable", checks=checks)
        return JSONResponse(status_code=503, content=result.model_dump())

    return ReadyResponse(status="ready", checks=checks)
