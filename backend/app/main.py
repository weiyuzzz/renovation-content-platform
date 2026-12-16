from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import URL

from app.api.health import router as health_router
from app.core.config import Settings
from app.core.database import make_engine
from app.core.seed_policy import mock_data_allowed
from app.services.common import DomainError


def create_app(settings: Settings | None = None, *, ai_preview: bool = False, preview_database: URL | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    if preview_database is not None and not mock_data_allowed(config):
        raise ValueError("The preview database requires an isolated mock environment.")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        config.validate_startup(preview_database=preview_database)
        if config.minio_endpoint:
            from app.core.object_store import ObjectStore

            app.state.object_store = ObjectStore(config)
        url = (preview_database or config.database_url) if config.check_database else None
        engine = make_engine(url) if url is not None else None
        app.state.engine = engine
        worker = None
        if hasattr(app.state, "trial_sessions"):
            from app.services.trial_worker import Worker
            from app.services.schedules import restore
            restore(engine, app.state.trial_sessions)
            worker = Worker(app.state)
            worker.start()
        try:
            yield
        finally:
            if worker:
                worker.stop()
            if engine is not None:
                engine.dispose()

    api = FastAPI(title="家装多IP内容投放管理平台", version="3.0.0-alpha.1", lifespan=lifespan)
    @api.middleware("http")
    async def private_workspace(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/v1/"):
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    api.state.settings = config
    api.state.object_store = None
    api.state.check_database = config.check_database
    api.include_router(health_router, prefix="/api/v1")

    from app.api import access, benchmark, content, material, multipart, profiles, settings as settings_api, users

    is_mock = mock_data_allowed(config)
    api.state.growth = not is_mock and config.environment in ("development", "testing")
    if api.state.growth:
        from app.api import growth
        api.include_router(growth.router, prefix=access.PATH)
    connections_enabled = (api.state.growth and config.environment == "testing"
                           and getattr(config, "connection_lab", False)
                           and config.database_url.get_backend_name() == "sqlite")
    if connections_enabled:
        from app.api import connections
        connections.install(api, access.PATH)
    ai_enabled = connections_enabled and ai_preview
    if ai_enabled:
        from app.api import assistant
        assistant.install(api, access.PATH)
    api.state.is_mock = is_mock
    api.state.mode = "mock" if is_mock else "account"

    @api.get("/api/v1/runtime")
    def runtime():
        return JSONResponse({"mode": api.state.mode, "environment": config.environment, "growth": api.state.growth,
                             "connections": connections_enabled, "ai_preview": ai_enabled},
                            headers={"Cache-Control": "no-store"})

    @api.exception_handler(DomainError)
    async def domain_error(request: Request, error: DomainError):
        return JSONResponse(status_code=error.status, content={
            "mode": api.state.mode, "error": {"code": error.code, "message": str(error)},
        })

    @api.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, error: RequestValidationError):
        # Never reflect a submitted password, document or other field values.
        return JSONResponse(status_code=422, content={
            "error": {"code": "INVALID_INPUT", "message": "请核对必填项、字段格式和长度。"},
            "detail": [{"loc": item["loc"], "type": item["type"]} for item in error.errors()],
        })

    prefix = "/api/v1/mock/workspace" if is_mock else access.PATH
    for module in (profiles, content, material, multipart, users, settings_api, benchmark):
        api.include_router(module.router, prefix=prefix)

    if is_mock:
        from app.api import mock, mock_migration, mock_workspace

        @api.middleware("http")
        async def mark_mock(request: Request, call_next):
            response = await call_next(request)
            if request.url.path.startswith("/api/v1/mock/"):
                response.headers["X-Integration-Mode"] = "mock"
            return response

        for module in (mock, mock_workspace, mock_migration):
            api.include_router(module.router, prefix="/api/v1")
    else:
        from app.api import migration
        api.include_router(access.router, prefix=prefix)
        api.include_router(migration.router, prefix=prefix)
    return api


app = create_app()
