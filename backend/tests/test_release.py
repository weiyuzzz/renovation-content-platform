import json
from secrets import token_urlsafe

import pytest
from sqlalchemy import create_engine, text

from app import release


@pytest.fixture
def protected(monkeypatch):
    values = dict(ENVIRONMENT="staging", DB_NAME="demo_staging", DB_HOST="mysql.invalid",
                  DB_USER="fixture", DB_PASSWORD=token_urlsafe(24), MINIO_BUCKET="demo-staging",
                  MINIO_ENDPOINT="https://store.invalid", MINIO_ACCESS_KEY="fixture",
                  MINIO_SECRET_KEY=token_urlsafe(24))
    for key, value in values.items():
        monkeypatch.setenv("APP_" + key, value)
    return values


def test_release_config(protected, monkeypatch, capsys):
    assert release.inspect("config")
    for key, value in (("ENVIRONMENT", "testing"), ("ENVIRONMENT", "production"),
                       ("ENABLE_MOCK_DATA", "true"), ("MINIO_ENDPOINT", "http://store.invalid"),
                       ("DB_USER", "root"), ("MINIO_ENDPOINT", "")):
        with monkeypatch.context() as m:
            m.setenv("APP_" + key, value)
            assert not release.inspect("config")
    output = capsys.readouterr().out
    assert protected["DB_PASSWORD"] not in output and protected["MINIO_SECRET_KEY"] not in output


def test_release_schema(protected, monkeypatch):
    def database(revision):
        engine = create_engine("sqlite://")
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
            conn.execute(text("INSERT INTO alembic_version VALUES (:rev)"), dict(rev=revision))
        monkeypatch.setattr(release, "make_engine", lambda _: engine)
    database("20261218_model_usage")
    with pytest.raises(ValueError):
        release.schema(release.Settings())
    database(release.ScriptDirectory(str(release.Path(release.__file__).resolve().parents[1] / "migrations")).get_current_head())
    release.schema(release.Settings())


def test_release_monitor(protected, monkeypatch, capsys):
    monkeypatch.setattr(release, "schema", lambda _: None)
    class Http:
        status = 200
        database = "ok"
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("web", 8080, 4)
        def request(self, method, path):
            assert method == "GET" and path == "/api/v1/ready"
        def getresponse(self):
            return self
        def read(self, size):
            return json.dumps(dict(status="ready", checks=dict(database=self.database)))
        def close(self):
            pass
    monkeypatch.setattr(release, "HTTPConnection", Http)
    def probe(self, Bucket):
        assert Bucket == "demo-staging"
    monkeypatch.setattr("botocore.client.BaseClient._make_api_call",
                        lambda self, operation_name, api_params: probe(self, **api_params)
                        if operation_name == "HeadBucket" else pytest.fail(operation_name))
    assert release.inspect("monitor")
    Http.database = "skipped"
    assert not release.inspect("monitor")
    def failure(_):
        raise RuntimeError(protected["MINIO_SECRET_KEY"])
    monkeypatch.setattr(release, "bucket", failure)
    assert not release.inspect("monitor")
    out = capsys.readouterr().out
    assert protected["MINIO_SECRET_KEY"] not in out
    record = json.loads(out.splitlines()[-1])
    assert record["status"] == "alert" and record["checks"] == {
        "config": "ok", "web_api": "failed", "mysql_schema": "ok", "minio": "failed"}
