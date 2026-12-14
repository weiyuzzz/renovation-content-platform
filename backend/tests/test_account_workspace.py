from datetime import datetime, timedelta
import json
from pathlib import Path
from secrets import token_urlsafe
from unittest.mock import patch
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.api.profiles import ProfileInput
from app.bootstrap import bootstrap
from app.main import create_app
from app.persistence import tables as db
from seeds.rehearsal import prepare

ROOT = "/api/v1/workspace"
FIXTURE = Path(__file__).resolve().parents[2] / "tests/fixtures/draft-v1.json"
MIGRATE = ROOT + "/migration/feishu"
LOGIN = ROOT + "/auth/login"


def login(client, password, username="operator"):
    result = client.post(LOGIN, json={"username": username, "password": password})
    assert result.status_code == 200
    assert password not in result.text
    return {"X-CSRF-Token": result.json()["csrf_token"]}


@pytest.fixture
def workspace(tmp_path):
    password = token_urlsafe(24)
    config = prepare(tmp_path, password)
    with TestClient(create_app(config)) as client:
        yield client, password


def test_account_separation_and_bootstrap(workspace):
    client, password = workspace
    paths = client.get("/openapi.json").json()["paths"]
    assert LOGIN in paths and not any("/mock/" in path for path in paths)
    assert client.get("/api/v1/runtime").json()["mode"] == "account"
    assert client.get(ROOT + "/ips", headers={"X-Mock-User-Id": "operator"}).status_code == 401
    assert client.get(ROOT + "/accounts").status_code == 404
    assert client.post(LOGIN, json={"account_id": "1"}).status_code == 422
    wrong = client.post(LOGIN, json={"username": "operator", "password": "incorrect"})
    assert wrong.status_code == 401
    headers = login(client, password)
    assert client.post(ROOT + "/auth/logout").status_code == 403
    assert client.post(ROOT + "/benchmark/import", headers=headers, json={"source": "mock"}).status_code == 422
    assert client.post(ROOT + "/auth/logout", headers=headers).status_code == 204
    assert client.get(ROOT + "/auth/session").status_code == 401
    with client.app.state.engine.begin() as connection:
        assert password not in connection.scalar(select(db.user.c.password_hash))
        with pytest.raises(ValueError):
            bootstrap(connection, "operator", password)


def test_independent_ip_grants_media_and_revocation(workspace):
    client, password = workspace
    operator = login(client, password)
    first, second = client.get(ROOT + "/ips").json()["items"]
    users = ROOT + "/settings/users"
    body = dict(username="author", display_name="编导", enabled=True, roles=["author"], ip_ids=[first["id"]])
    assert client.post(users, headers=operator, json=body).status_code == 422
    secret = token_urlsafe(20)
    saved = client.post(users, headers=operator, json={**body, "password": secret})
    assert saved.status_code == 201 and secret not in saved.text
    account = saved.json()
    payload = (Path(__file__).parents[1] / "mocks/media/mock-cover.png").read_bytes()
    metadata = dict(ip_id=second["id"], kind="image", filename="cover.png", tags=["验收"])
    with patch("app.core.media_store.thumbnail", side_effect=lambda _, src, dst, mime: dst.write_bytes(b"thumbnail")):
        reply = client.post(ROOT + "/materials", content=payload, headers={
            **operator, "Content-Type": "image/png", "X-Material-Metadata": quote(json.dumps(metadata)),
        })
        assert reply.status_code == 201
    material, = client.get(ROOT + "/materials").json()["items"]
    assert material["file_url"].startswith(ROOT)
    assert client.get(material["file_url"]).content == payload
    with TestClient(create_app(client.app.state.settings)) as author:
        headers = login(author, secret, "author")
        assert author.get(ROOT + "/ips").json()["items"] == [first]
        assert author.get(ROOT + "/ips/" + second["id"]).status_code == 404
        assert author.get(material["file_url"]).status_code == 404
        assert author.get(ROOT + "/materials").json()["total"] == 0
        assert author.get(users).status_code == 403
        assert author.post(MIGRATE + "/preflight", headers=headers, json=json.loads(FIXTURE.read_text())).status_code == 403
        body.pop("username")
        url = users + "/" + account["id"]
        change = {**body, "ip_ids": [second["id"]], "expected_revision": account["revision"]}
        updated = client.put(url, headers=operator, json=change).json()
        assert updated["session_revoked"]
        assert author.get(ROOT + "/auth/session").status_code == 401
        login(author, secret, "author")
        assert author.get(material["file_url"]).content == payload
        reset = {**change, "expected_revision": updated["revision"], "password": token_urlsafe(20)}
        assert client.put(url, headers=operator, json=reset).json()["session_revoked"]
        assert author.get(ROOT + "/auth/session").status_code == 401
        assert author.post(LOGIN, json={"username": "author", "password": secret}).status_code == 401
    assert secret not in client.get(ROOT + "/settings/audit").text


def test_same_file_in_two_empty_workspaces(tmp_path):
    ids = set()
    for directory in ("one", "two"):
        password = token_urlsafe(18)
        settings = prepare(tmp_path / directory, password)
        with TestClient(create_app(settings)) as client:
            headers = login(client, password)
            batch = json.loads(FIXTURE.read_text())
            first, = batch["records"]
            invalid = [first, {**first, "source_key": "other", "ip_key": "unknown"}]
            def run(operation, data):
                return client.post(MIGRATE + "/" + operation, headers=headers, json=data)
            broken = run("apply", {**batch, "records": invalid})
            assert broken.status_code == 422 and broken.json()["counts"]["error"] == 1
            assert not client.get(ROOT + "/scripts").json()["items"]
            assert run("apply", batch).status_code == 409
            report = run("preflight", batch).json()
            assert report["counts"]["ready"] == 1
            ids.add(report["by_ip"][0]["ip_id"])
            prepared = {**batch, "preview_hash": report["preview_hash"]}
            changed = {**prepared, "records": [{**first, "title": "different"}]}
            assert run("apply", changed).status_code == 409
            assert run("apply", prepared).json()["created"] == 1
            assert run("apply", prepared).json()["skipped"] == 1
            assert run("preflight", changed).json()["rows"][0]["issues"][0]["code"] == "IMPORT_CONFLICT"
            assert len(client.get(ROOT + "/scripts").json()["items"]) == 1
        assert prepare(tmp_path / directory, "").database_url == settings.database_url
    assert len(ids) == 2


def test_account_draft_to_dashboard_and_rebind(workspace):
    client, password = workspace
    headers = login(client, password)
    words = ROOT + "/settings/word-versions"
    term = client.get(words).json()["items"][0]
    for terms in ([], [{**term, "enabled": False}], [{**term, "platform_scope": "local_ads"}]):
        assert client.post(words, headers=headers, json={"terms": terms, "expected_version": 2}).status_code == 422
    assert client.post(words, headers=headers, json={"restore_version": 1, "expected_version": 2}).status_code == 422
    first, _ = client.get(ROOT + "/ips").json()["items"]
    draft = json.loads(FIXTURE.read_text())["records"][0]
    draft.pop("source_key")
    draft.pop("ip_key")
    draft["ip_id"] = first["id"]
    script = client.post(ROOT + "/scripts", headers=headers, json={**draft, "title": term["term"]}).json()
    url = ROOT + "/scripts/" + script["id"]
    def command(action, revision):
        return client.post(url + "/transitions", headers=headers, json={"action": action, "expected_revision": revision})
    assert command("submit", 1).status_code == 409
    assert client.put(url, headers=headers, json={**draft, "expected_revision": 1}).status_code == 200
    assert command("submit", 2).json()["status"] == "pending_review"
    version = command("approve", 3).json()["versions"][0]
    date = "2025-09-20"
    published = datetime.fromisoformat(date + "T12:00:00+08:00")
    plan = client.post(ROOT + "/schedule", headers=headers, json={
        "version_id": version["id"], "scheduled_at": published.isoformat(),
    }).json()
    publication = ROOT + "/schedule/" + plan["id"] + "/publication"
    original = client.get(publication).json()["accounts"][0]
    body = {
        "advertise": True,
        "platform_account_id": original["id"], "external_video_id": "rehearsal-001",
        "published_at": published.isoformat(), "url": "https://douyin.example/001",
    }
    video = client.post(publication, headers=headers, json=body).json()
    key = client.get(publication).json()["video"]["ad_request_id"]
    assert key and client.post(publication, headers=headers, json=body).json()["replayed"]
    assert client.get(publication).json()["video"]["ad_request_id"] == key
    assert client.post(publication, headers=headers, json={**body, "advertise": False}).status_code == 409
    metrics = ROOT + "/published-videos/" + video["id"] + "/metrics/"
    for milestone, days, expected in [(1, 1, 200), (3, 3, 200), (7, 1, 422), (7, 8, 422), (7, 7, 200)]:
        reply = client.put(metrics + str(milestone), headers=headers, json={
            "observed_at": (published + timedelta(days=days)).isoformat(), "views": 100,
        })
        assert reply.status_code == expected
    profile = {key: first[key] for key in ProfileInput.model_fields}
    for handle in (None, "replacement"):
        assert client.put(ROOT + "/ips/" + first["id"], headers=headers,
                          json={**profile, "douyin_handle": handle}).status_code == 200
    assert client.get(publication).json()["video"]["handle"] == original["handle"]
    def dashboard():
        return client.get(ROOT + "/dashboard", params={"ip_id": first["id"], "start": date, "end": date}).json()
    stats = dashboard()
    trial = stats["trial_metrics"]["ips"][0]
    assert trial["accounts"][0]["handle"] == original["handle"]
    assert trial["average"] == "100.00" and stats["playback"][-1]["views"] == "100"
    with client.app.state.engine.begin() as connection:
        connection.execute(update(db.metric).where(db.metric.c.milestone == 7).values(observed_at=datetime(2025, 9, 28)))
    stats = dashboard()
    assert stats["playback"][-1]["recorded"] == stats["trial_metrics"]["ips"][0]["recorded"] == 0


def test_clean_database_initial_rules_and_cooldown(tmp_path):
    from app.core.database import make_engine
    from seeds.rehearsal import Rehearsal

    settings = Rehearsal(_env_prefix="ACCOUNT_TEST_", directory=tmp_path, db_name="accounts_test",
                         environment="testing", enable_mock_data=False)
    engine = make_engine(settings.database_url)
    db.metadata.create_all(engine)
    password = token_urlsafe(24)
    with engine.begin() as conn:
        bootstrap(conn, "operator", password)
    engine.dispose()
    with TestClient(create_app(settings)) as client:
        for _ in range(5):
            assert client.post(LOGIN, json={"username": "operator", "password": "wrong"}).status_code == 401
        assert client.post(LOGIN, json={"username": "operator", "password": password}).status_code == 401
        with client.app.state.engine.begin() as conn:
            conn.execute(update(db.user).values(blocked_until=datetime(2020, 1, 1)))
        headers = login(client, password)
        assert client.get(ROOT + "/ips").json()["items"] == []
        assert client.get(ROOT + "/compliance/words").status_code == 409
        rules = {"expected_version": 1, "terms": [
            {"term": "演练", "risk": "high", "category": "promise", "platform_scope": "general"},
        ]}
        assert client.post(ROOT + "/settings/word-versions", headers=headers, json=rules).status_code == 201
        assert client.get(ROOT + "/compliance/words").status_code == 200
