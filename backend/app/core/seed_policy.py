from sqlalchemy import Engine

from app.core.config import Settings

DATASET = "p0-demo-v1"


def mock_data_allowed(settings: Settings) -> bool:
    if settings.environment not in {"development", "testing"} or not settings.enable_mock_data:
        return False
    return bool(settings.db_name and settings.isolated_name(settings.db_name, "_"))


def require_mock_data(settings: Settings) -> None:
    _require_mock_opt_in(settings)
    settings.validate_startup()


def _require_mock_opt_in(settings: Settings) -> None:
    if not mock_data_allowed(settings):
        raise PermissionError(
            "Mock data requires explicit opt-in and an isolated database "
            "ending in _dev (development) or _test (testing)."
        )


def require_seed_target(settings: Settings, engine: Engine) -> None:
    _require_mock_opt_in(settings)
    url = engine.url
    if url == settings.database_url:
        settings.validate_startup()
    elif settings.isolated_preview(url):
        settings.validate_startup(preview_database=url)
    else:
        raise PermissionError("Seed database target does not match the isolated environment configuration.")
