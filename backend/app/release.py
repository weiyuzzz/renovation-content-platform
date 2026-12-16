"""Fail closed before starting the protected account workspace. No automatic migrations."""
import argparse
from datetime import datetime, timezone
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.core.config import Settings
from app.core.database import make_engine
from app.core.object_store import ObjectStore


def validate(settings):
    settings.validate_startup()
    endpoint = urlsplit(settings.minio_endpoint)
    if (settings.environment not in ("production", "staging") or endpoint.scheme != "https"
            or not endpoint.hostname or endpoint.username is not None or endpoint.query or endpoint.fragment
            or endpoint.path not in ("", "/")):
        raise ValueError("Protected mode and dedicated HTTPS storage required")


def schema(settings):
    engine = make_engine(settings.database_url)
    try:
        with engine.connect() as conn:
            heads = MigrationContext.configure(conn).get_current_heads()
            target = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "migrations")).get_heads()
            if not heads or set(heads) != set(target):
                raise ValueError("Migrations pending")
    finally:
        engine.dispose()


def bucket(settings):
    storage = ObjectStore(settings, probe=True)
    try:
        storage.s3.head_bucket(Bucket=storage.bucket)
    finally:
        storage.s3.close()


def ready(host, port):
    conn = HTTPConnection(host, port, timeout=4)
    try:
        conn.request("GET", "/api/v1/ready")
        response = conn.getresponse()
        if response.status != 200 or json.loads(response.read(2048)) != {
            "status": "ready", "checks": {"database": "ok"}
        }:
            raise ValueError("Service unavailable")
    finally:
        conn.close()


def inspect(mode):
    start = monotonic()
    checks = {}
    def check(name, fn):
        try:
            fn()
            checks[name] = "ok"
        except Exception:
            checks[name] = "failed"

    if mode == "health":
        check("api", lambda: ready("127.0.0.1", 8000))
    else:
        try:
            settings = Settings()
            validate(settings)
            checks["config"] = "ok"
        except Exception:
            checks["config"] = "failed"
        if mode != "config" and checks["config"] == "ok":
            check("mysql_schema", lambda: schema(settings))
            check("minio", lambda: bucket(settings))
            if mode in ("monitor", "watch"):
                check("web_api", lambda: ready("web", 8080))
    ok = all(value == "ok" for value in checks.values())
    print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(), checks=checks,
                          elapsed_ms=int((monotonic() - start) * 1000),
                          status="ok" if ok else "alert")), flush=True)
    return ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("config", "check", "serve", "health", "monitor", "watch"))
    mode = parser.parse_args().mode
    if mode == "watch":
        while True:
            inspect(mode)
            sleep(60)
    if not inspect(mode):
        return 1
    if mode == "serve":
        os.execlp("python", "python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0",
                  "--port", "8000", "--no-access-log")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
