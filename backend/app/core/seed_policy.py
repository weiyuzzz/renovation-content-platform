from app.core.config import Settings

DATASET = "p0-demo-v1"


def mock_data_allowed(settings: Settings) -> bool:
    if settings.environment == "production" or not settings.enable_mock_data:
        return False
    suffix = "_dev" if settings.environment == "development" else "_test"
    return bool(settings.db_name and settings.db_name.endswith(suffix))


def require_mock_data(settings: Settings) -> None:
    if not mock_data_allowed(settings):
        raise PermissionError(
            "Mock data requires explicit opt-in and an isolated database "
            "ending in _dev (development) or _test (testing)."
        )
