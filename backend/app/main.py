from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import URL

from app.api.health import router as health_router
from app.core.config import Settings
from app.core.database import make_engine
from app.core.seed_policy import mock_data_allowed
from app.services.common import DomainError


def create_app(settings: Settings | None = None, *, preview_database: URL | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        config.validate_startup(preview_database=preview_database)
        if mock_data_allowed(config) and config.minio_endpoint:
            from app.core.object_store import ObjectStore

            app.state.object_store = ObjectStore(config)
        url = (preview_database or config.database_url) if config.check_database else None
        engine = make_engine(url) if url is not None else None
        app.state.engine = engine
        try:
            yield
        finally:
            if engine is not None:
                engine.dispose()

    api = FastAPI(title="家装多IP内容投放管理平台", version="0.1.0", lifespan=lifespan)
    api.state.settings = config
    api.state.object_store = None
    api.state.check_database = config.check_database
    api.include_router(health_router, prefix="/api/v1")

    @api.exception_handler(DomainError)
    async def domain_error(request: Request, error: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status,
            content={
                "mode": "mock",
                "error": {"code": error.code, "message": str(error)},
            },
            headers={"X-Integration-Mode": "mock"},
        )

    if mock_data_allowed(config):
        from app.api.mock import router as mock_router
        from app.api.mock_content import router as content_router
        from app.api.mock_material import router as material_router
        from app.api.mock_multipart import router as multipart_router
        from app.api.mock_workspace import router as workspace_router

        @api.middleware("http")
        async def mark_mock(request: Request, call_next):
            response = await call_next(request)
            if request.url.path.startswith("/api/v1/mock/"):
                response.headers["X-Integration-Mode"] = "mock"
            return response

        api.include_router(mock_router, prefix="/api/v1")
        api.include_router(workspace_router, prefix="/api/v1")
        api.include_router(content_router, prefix="/api/v1")
        api.include_router(material_router, prefix="/api/v1")
        api.include_router(multipart_router, prefix="/api/v1")
    return api


app = create_app()
