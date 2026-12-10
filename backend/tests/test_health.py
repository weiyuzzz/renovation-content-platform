from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.main import create_app


def settings_with_database() -> Settings:
    return Settings(
        _env_prefix="S0_TEST_", environment="testing",
        db_host="localhost",
        db_user="test_user",
        db_password="fixture-password",
        db_name="health_test",
        check_database=True,
    )


def test_liveness_does_not_depend_on_database() -> None:
    app = create_app(Settings(_env_prefix="S0_TEST_", environment="testing", check_database=True))
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "content-platform-api"}


def test_readiness_with_database_explicitly_disabled() -> None:
    app = create_app(Settings(_env_prefix="S0_TEST_", environment="testing", check_database=False))
    with TestClient(app) as client:
        response = client.get("/api/v1/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "skipped"}}


def test_readiness_when_database_not_configured() -> None:
    app = create_app(Settings(_env_prefix="S0_TEST_", environment="testing", check_database=True))
    with TestClient(app) as client:
        response = client.get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "checks": {"database": "not_configured"},
    }


@pytest.mark.parametrize("healthy", [True, False], ids=["connected", "offline"])
def test_readiness_with_configured_database(healthy: bool) -> None:
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    if not healthy:
        engine.connect.side_effect = OperationalError(None, None, RuntimeError("private error"))

    with patch("app.main.make_engine", return_value=engine):
        with TestClient(create_app(settings_with_database())) as client:
            response = client.get("/api/v1/ready")

    engine.dispose.assert_called_once()
    if healthy:
        assert response.status_code == 200
        assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
        assert str(connection.execute.call_args.args[0]) == "SELECT 1"
    else:
        assert response.status_code == 503
        assert response.json() == {
            "status": "unavailable",
            "checks": {"database": "unavailable"},
        }
        assert "private error" not in response.text
