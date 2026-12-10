import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, insert, select, update
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.main import create_app
from app.persistence import tables as db
from seeds.dataset import fixture_id
from seeds.runner import dataset_counts, initialize

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
OPERATOR = {"X-Mock-User-Id": fixture_id("user", 1)}
AUTHOR = {"X-Mock-User-Id": fixture_id("user", 3)}
OTHER_AUTHOR = {"X-Mock-User-Id": fixture_id("user", 4)}
BASE = "/api/v1/mock"


def config(environment="testing", enabled=True, name="content_platform_test"):
    return Settings(_env_prefix="P0_FIXTURE_", environment=environment, enable_mock_data=enabled,
                    db_name=name, db_host="localhost", db_user="fixture", db_password="fixture-password")


@pytest.fixture
def data_engine():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")

    db.metadata.create_all(engine)
    initialize(config(), engine)
    yield engine
    engine.dispose()


@pytest.fixture
def client(data_engine):
    with patch("app.main.make_engine", return_value=data_engine):
        with TestClient(create_app(config())) as running:
            yield running


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(("environment", "enabled", "name"), [
    ("production", True, "content_platform_test"),
    ("production", False, "content_platform"),
    ("testing", False, "content_platform_test"),
    ("development", True, "content_platform"),
])
def test_seed_and_mock_disabled_outside_development_scope(environment, enabled, name):
    settings = config(environment, enabled, name)
    with pytest.raises(PermissionError):
        initialize(settings, None, reset=True)
    with patch("app.main.make_engine") as mock_engine:
        with TestClient(create_app(settings)) as app:
            assert app.get(f"{BASE}/feishu/scripts", headers=OPERATOR).status_code == 404
            assert "/api/v1/mock/feishu/scripts" not in app.get("/openapi.json").json()["paths"]
        mock_engine.return_value.dispose.assert_called_once()


def test_exact_seed_counts_and_reset_keeps_unrelated_records(data_engine):
    expected = {
        "user_account": 10, "role": 5, "ip_account": 11, "script": 100,
        "script_review": 30, "script_version": 30, "material": 50, "benchmark_account": 20,
        "benchmark_video": 100, "topic": 50, "publish_plan": 100, "published_video": 100,
        "video_metric_snapshot": 300, "forbidden_word": 9, "audit_log": 469,
    }
    first = initialize(config(), data_engine)
    assert {name: first[name] for name in expected} == expected
    with data_engine.begin() as cx:
        bodies = cx.scalars(select(db.script.c.draft_content)).all()
        assert all(len(body) == 11 for body in bodies)
        assert {point for point in cx.scalars(select(db.metric.c.milestone))} == {1, 3, 7}
        assert set(cx.scalars(select(db.word.c.risk))) == {"high", "medium", "low"}
        assert cx.scalar(select(db.metric.c.id).where(db.metric.c.views.is_(None)).limit(1))
        cx.execute(insert(db.role).values(id="outside-seed", code="unrelated_dev", name="Unrelated"))
    assert initialize(config(), data_engine, reset=True) == first
    with data_engine.connect() as cx:
        assert cx.scalar(select(db.role.c.id).where(db.role.c.code == "unrelated_dev")) == "outside-seed"


def test_feishu_mock_read_import_idempotent_and_rollback(client, data_engine):
    listing = client.get(f"{BASE}/feishu/scripts", headers=OPERATOR)
    assert listing.headers["X-Integration-Mode"] == "mock"
    data = listing.json()
    assert data["mode"] == "mock" and len(data["items"]) == 5
    url = f"{BASE}/imports/feishu"
    assert client.post(url, headers=AUTHOR, json={}).status_code == 403
    assert client.post(url, headers=OPERATOR, json={}).json()["created"] == 5
    assert client.post(url, headers=OPERATOR, json={}).json()["skipped"] == 5
    first = data["items"][0]
    assert client.post(url, headers=OPERATOR, json={"records": [first, first]}).status_code == 409
    assert client.post(url, headers=OPERATOR, json={"records": [{**first, "title": "冲突标题"}]}).status_code == 409
    rows = [{**first, "source_key": "would-create"}, {**first, "source_key": "bad", "ip_key": "missing"}]
    assert client.post(url, headers=OPERATOR, json={"records": rows}).status_code == 422
    with data_engine.connect() as cx:
        assert dataset_counts(cx)["script"] == 105
        draft = cx.execute(select(db.script).where(db.script.c.title == first["title"])).mappings().one()
        assert draft["status"] == "draft" and draft["current_version_no"] is None


def test_competitor_mock_and_manual_import(client, data_engine):
    listing = client.get(f"{BASE}/competitor", headers=OPERATOR).json()
    assert listing["mode"] == "mock"
    assert (len(listing["accounts"]), len(listing["videos"])) == (20, 100)
    url = f"{BASE}/imports/competitor"
    response = client.post(url, headers=OPERATOR, json={}).json()
    assert (response["source"], response["accounts_created"], response["videos_created"]) == ("mock", 20, 100)
    request = load_fixture("competitor-manual.json")
    response = client.post(url, headers=OPERATOR, json=request)
    assert response.json()["source"] == "manual" and response.json()["videos_created"] == 1
    assert client.post(url, headers=OPERATOR, json=request).json()["videos_skipped"] == 1
    request["data"]["accounts"][0]["source_key"] = "would-create"
    request["data"]["videos"][0]["account_key"] = "missing"
    assert client.post(url, headers=OPERATOR, json=request).status_code == 422
    request["data"]["videos"][0]["views"] = -1
    assert client.post(url, headers=OPERATOR, json=request).status_code == 422
    with data_engine.connect() as cx:
        assert dataset_counts(cx)["benchmark_account"] == 41
        assert dataset_counts(cx)["benchmark_video"] == 201


def test_manual_douyin_publication_and_playback(client, data_engine):
    fixture = load_fixture("publication.json")
    candidate = client.get(f"{BASE}/schedule-candidates", headers=OPERATOR).json()["items"][0]
    schedule = {"version_id": candidate["version_id"], "scheduled_at": fixture["scheduled_at"]}
    response = client.post(f"{BASE}/publish-plans", headers=OPERATOR, json=schedule)
    assert response.status_code == 201
    plan_id = response.json()["id"]
    assert client.post(f"{BASE}/publish-plans", headers=OPERATOR, json=schedule).status_code == 409
    url = f"{BASE}/publish-plans/{plan_id}/publication"
    entry = {**fixture["entry"], "platform_account_id": candidate["platform_account_id"]}
    assert client.post(url, headers=AUTHOR, json=entry).status_code == 403

    wrong_ip = next(account for number in (1, 2)
                    if (account := fixture_id("platform_account", number)) != candidate["platform_account_id"])
    assert client.post(url, headers=OPERATOR, json={**entry, "platform_account_id": wrong_ip}).status_code == 422

    with data_engine.begin() as cx:
        cx.execute(update(db.plan).where(db.plan.c.id == plan_id).values(status=fixture["illegal_plan_state"]))
    assert client.post(url, headers=OPERATOR, json=entry).status_code == 409
    with data_engine.begin() as cx:
        cx.execute(update(db.plan).where(db.plan.c.id == plan_id).values(status="scheduled"))

    publication = client.post(url, headers=OPERATOR, json=entry)
    assert publication.status_code == 201
    assert publication.json()["source"] == "manual"
    assert client.post(url, headers=OPERATOR, json=entry).json()["replayed"]
    assert client.post(url, headers=OPERATOR, json={**entry, "external_video_id": "replaced"}).status_code == 409

    playback_url = f"{BASE}/published-videos/{publication.json()['id']}/metrics"
    for milestone in (1, 3, 7):
        playback = client.put(f"{playback_url}/{milestone}", headers=OPERATOR, json=fixture["playback"])
        assert playback.json()["milestone"] == milestone
    assert client.put(f"{playback_url}/1", headers=OPERATOR, json=fixture["playback"]).json()["replayed"]
    assert client.put(f"{playback_url}/2", headers=OPERATOR, json=fixture["playback"]).status_code == 422
    oversized = {**fixture["playback"], "views": 1 << 63}
    assert client.put(f"{playback_url}/1", headers=OPERATOR, json=oversized).status_code == 422
    early = {**fixture["playback"], "observed_at": fixture["early_observation"]}
    assert client.put(f"{playback_url}/1", headers=OPERATOR, json=early).status_code == 422
    with data_engine.connect() as cx:
        assert dataset_counts(cx)["audit_log"] == 474


def test_media_is_decodable_fixture_and_respects_ip_scope(client):
    photo_path = f"{BASE}/materials/{fixture_id('material', 1)}/file"
    response = client.get(photo_path, headers=AUTHOR)
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert response.headers["content-type"] == "image/png"
    assert client.get(photo_path, headers=OTHER_AUTHOR).status_code == 404
    assert client.get(photo_path, headers={"X-Mock-User-Id": fixture_id("user", 10)}).status_code == 401
    video = client.get(f"{BASE}/materials/{fixture_id('material', 3)}/file", headers=OPERATOR)
    assert b"ftyp" in video.content[:32]
    assert video.headers["content-type"] == "video/mp4"
