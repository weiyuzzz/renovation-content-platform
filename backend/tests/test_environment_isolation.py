from pathlib import Path
from subprocess import run
from sys import executable
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, insert, select
from starlette.requests import Request

from app.api.mock_workspace import key_hash
from app.core.config import Settings
from app.core.object_store import ObjectStore
from app.main import create_app
from app.persistence import tables
from seeds.runner import initialize


def settings(environment="production", **overrides):
    defaults = {
        "environment": environment,
        "db_name": {
            "production": "content_platform", "staging": "content_platform_staging",
            "development": "content_platform_dev", "testing": "content_platform_test",
        }[environment],
        "db_host": "database.invalid", "db_user": "service_user", "db_password": "fixture-password",
    }
    return Settings(_env_prefix="ISOLATION_TEST_", **(defaults | overrides))


@pytest.mark.parametrize(("configuration", "message"), [
    (Settings(_env_prefix="ISOLATION_TEST_"), "APP_ENVIRONMENT"),
    (settings(enable_mock_data=True), "Mock data"),
    (settings(db_name="content_platform_test"), "APP_DB_NAME"),
    (settings(db_name="content_platform-dev-copy"), "APP_DB_NAME"),
    (settings(db_password="minioadmin"), "APP_DB_PASSWORD"),
    (settings(db_user="root"), "non-root"),
    (settings(check_database=False), "database checks"),
    (settings(minio_bucket="content-materials-dev"), "APP_MINIO_BUCKET"),
    (settings(minio_endpoint="http://objects.invalid"), "APP_MINIO_BUCKET"),
    (settings("staging", db_name="content_platform_prod"), "APP_DB_NAME"),
    (settings("staging", enable_mock_data=True), "Mock data"),
    (settings("development", minio_bucket="assets-test"), "APP_MINIO_BUCKET"),
    (settings("testing", minio_bucket="assets-dev"), "APP_MINIO_BUCKET"),
])
def test_startup_rejects_cross_environment_before_creating_clients(configuration, message):
    with patch("app.main.make_engine") as engine, patch("app.core.object_store.boto3.client") as s3:
        with pytest.raises(RuntimeError, match=message) as error, TestClient(create_app(configuration)):
            pass
        engine.assert_not_called()
        s3.assert_not_called()
        assert "minioadmin" not in str(error.value)


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_protected_environment_exposes_no_mock_routes(environment):
    with patch("app.main.make_engine"), TestClient(create_app(settings(environment))) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert not any("/mock/" in path for path in client.get("/openapi.json").json()["paths"])
        assert client.get("/api/v1/mock/workspace/accounts").status_code == 404
        assert client.get("/api/v1/mock/workspace/materials/example/file").status_code == 404


def test_mock_store_bucket_media_and_session_scopes_are_distinct(tmp_path):
    credentials = {
        "minio_endpoint": "http://objects.invalid", "minio_access_key": "fixture-identity",
        "minio_secret_key": "fixture-object-secret", "mock_material_directory": tmp_path,
        "enable_mock_data": True,
    }
    dev = settings("development", **credentials)
    testing = settings("testing", **credentials)
    with patch("app.core.object_store.boto3.client"), patch("app.main.make_engine"):
        for config, bucket in [(dev, "content-materials-dev"), (testing, "content-materials-test")]:
            app = create_app(config)
            with TestClient(app):
                assert isinstance(app.state.object_store, ObjectStore)
                app.state.object_store.begin("fixture-id", "image/png")
                assert app.state.object_store.s3.create_multipart_upload.call_args.kwargs["Bucket"] == bucket

    dev.mock_media_path.mkdir(exist_ok=True)
    (dev.mock_media_path / "sentinel").write_text("development")
    testing.mock_media_path.mkdir()
    assert not (testing.mock_media_path / "sentinel").exists()
    assert (dev.mock_media_path / "sentinel").read_text() == "development"

    def hash_for(config):
        return key_hash(Request({"type": "http", "app": create_app(config)}), "same-token")

    assert hash_for(dev) != hash_for(testing)
    keyed = settings("testing", **credentials, mock_session_key="fixture-unique-session-key")
    assert hash_for(keyed) != hash_for(testing)


def test_seed_reset_cannot_reach_another_database(tmp_path):
    development = create_engine(f"sqlite:///{tmp_path / 'isolated_dev.sqlite'}")
    test_db = create_engine(f"sqlite:///{tmp_path / 'isolated_test.sqlite'}")
    for engine in (development, test_db):
        tables.metadata.create_all(engine)
    try:
        initialize(settings("development", enable_mock_data=True), development)
        with development.begin() as connection:
            connection.execute(insert(tables.role).values(id="sentinel", code="sentinel", name="sentinel"))
        test_settings = settings("testing", enable_mock_data=True)
        with pytest.raises(PermissionError, match="target"):
            initialize(test_settings, development, reset=True)
        assert initialize(test_settings, test_db) == initialize(test_settings, test_db, reset=True)
        with development.connect() as connection:
            assert connection.scalar(select(tables.role.c.id).where(tables.role.c.id == "sentinel")) == "sentinel"
    finally:
        development.dispose()
        test_db.dispose()


@pytest.mark.parametrize("command", ["init", "reset"])
def test_seed_cli_rejects_production_before_migration(command, monkeypatch):
    monkeypatch.setenv("APP_ENVIRONMENT", "production")
    monkeypatch.setenv("APP_ENABLE_MOCK_DATA", "true")
    result = run([executable, "-m", "seeds", command], cwd=Path(__file__).resolve().parents[1],
                 capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "isolated database" in result.stderr


def test_local_preview_can_boot_without_mysql_credentials(tmp_path):
    preview = URL.create("sqlite", database=str(tmp_path / "preview_dev.sqlite"))
    config = Settings(_env_prefix="ISOLATION_TEST_", environment="development",
                      enable_mock_data=True, db_name="preview_dev")
    engine = create_engine(preview)
    try:
        tables.metadata.create_all(engine)
        initialize(config, engine)
    finally:
        engine.dispose()
    with TestClient(create_app(config, preview_database=preview)) as client:
        assert client.get("/api/v1/ready").status_code == 200
        assert client.get("/api/v1/mock/workspace/accounts").json()["items"]
    with patch("app.main.make_engine") as engine_factory:
        invalid = URL.create("sqlite", database=str(tmp_path / "content_test.sqlite"))
        with pytest.raises(RuntimeError, match="SQLite preview"), TestClient(create_app(config, preview_database=invalid)):
            pass
        engine_factory.assert_not_called()
