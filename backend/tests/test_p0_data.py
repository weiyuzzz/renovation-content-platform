from datetime import datetime, timedelta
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
        if enabled:
            with pytest.raises(RuntimeError), TestClient(create_app(settings)):
                pass
            mock_engine.assert_not_called()
        else:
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
    assert "lead_key_rotation" not in first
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


def playback_at(fixture, day):
    published = datetime.fromisoformat(fixture["entry"]["published_at"])
    return {**fixture["playback"], "observed_at": (published + timedelta(days=day)).isoformat()}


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
        playback = client.put(f"{playback_url}/{milestone}", headers=OPERATOR, json=playback_at(fixture, milestone))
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


def test_workspace_session_csrf_scope_and_ip_audit(client, data_engine):
    root = f"{BASE}/workspace"
    first_ip = fixture_id("ip_account", 1)
    second_ip = fixture_id("ip_account", 2)
    assert client.get(f"{root}/ips").status_code == 401
    demo = client.get(f"{root}/accounts").json()
    assert [account["role"] for account in demo["items"]] == ["operator", "owner", "author"]

    def login(identity):
        return client.post(f"{root}/auth/login", json={"account_id": identity})

    author = login(fixture_id("user", 3))
    assert author.status_code == 200
    assert "HttpOnly" in author.headers["set-cookie"]
    assert "SameSite=strict" in author.headers["set-cookie"]
    assert client.get(f"{root}/ips/{first_ip}").status_code == 200
    assert client.get(f"{root}/ips/{second_ip}").status_code == 404
    assert len(client.get(f"{root}/ips").json()["items"]) == 3

    request = {
        "canonical_name": "【测试】API 档案验收",
        "positioning": "测试定位", "voice": "现场说明", "audience": "准备开工的业主",
        "avoid_topics": ["客户隐私"], "must_topics": ["工序"],
        "owner_id": fixture_id("user", 3), "status": "active",
        "weekly_minimum": 2, "douyin_handle": "mock-api-workspace-profile",
    }
    author_csrf = {"X-CSRF-Token": author.json()["csrf_token"]}
    assert client.post(f"{root}/ips", headers=author_csrf, json=request).status_code == 403

    operator = login(fixture_id("user", 1))
    assert operator.status_code == 200
    assert client.post(f"{root}/ips", json=request).status_code == 403
    csrf = {"X-CSRF-Token": operator.json()["csrf_token"]}
    created = client.post(f"{root}/ips", headers=csrf, json=request)
    assert created.status_code == 201
    assert created.json()["douyin_handle"] == "mock-api-workspace-profile"
    assert client.post(f"{root}/ips", headers=csrf, json=request).status_code == 409
    ip_id = created.json()["id"]
    revised = client.put(f"{root}/ips/{ip_id}", headers=csrf, json={**request, "status": "paused"})
    assert revised.status_code == 200 and revised.json()["status"] == "paused"

    cookie = client.cookies.get("renovation_mock_workspace")
    assert client.post(f"{root}/auth/logout", headers=csrf).status_code == 204
    assert client.get(f"{root}/auth/session", headers={"Cookie": f"renovation_mock_workspace={cookie}"}).status_code == 401
    with data_engine.connect() as cx:
        actions = cx.scalars(select(db.audit.c.action).where(db.audit.c.object_id == ip_id)).all()
        assert set(actions) == {"ip.create", "ip.update"}


def test_workspace_is_not_registered_in_production(data_engine):
    with patch("app.main.make_engine", return_value=data_engine):
        with TestClient(create_app(config("production", False, "content_platform"))) as app:
            assert app.get(f"{BASE}/workspace/accounts").status_code == 404
            assert f"{BASE}/workspace/auth/login" not in app.get("/openapi.json").json()["paths"]


def test_script_compliance_review_versions_and_scheduling(client, data_engine):
    root = f"{BASE}/workspace"
    from mocks.content import example_script

    def login(number):
        reply = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", number)})
        assert reply.status_code == 200
        return {"X-CSRF-Token": reply.json()["csrf_token"]}

    def command(key, revision, headers, action, **extra):
        return client.post(f"{root}/scripts/{key}/transitions", headers=headers,
                           json={"action": action, "expected_revision": revision, **extra})

    author = login(3)
    eligible_ip = fixture_id("ip_account", 1)
    denied_ip = fixture_id("ip_account", 2)
    assert client.get(f"{root}/scripts/{fixture_id('script', 2)}").status_code == 404
    draft = {"ip_id": eligible_ip, "title": "【测试】脚本审核端到端",
             "content": example_script(1).model_dump(mode="json")}
    draft["content"]["main_content"] = "测试最高承诺；测试排名领先；测试优先选择"
    assert client.post(f"{root}/scripts", headers=author, json={**draft, "ip_id": denied_ip}).status_code == 404
    response = client.post(f"{root}/scripts", headers=author, json=draft)
    assert response.status_code == 201
    key = response.json()["id"]
    denied = command(key, 1, author, "submit", medium_reason="说明也不能跳过高风险")
    assert denied.status_code == 409 and denied.json()["check"]["outcome"] == "blocked"
    assert {match["risk"] for match in denied.json()["check"]["matches"]} == {"high", "medium", "low"}
    assert client.get(f"{root}/scripts/{key}").json()["versions"] == []
    with data_engine.connect() as cx:
        assert cx.scalar(select(db.compliance_check.c.id).where(
            db.compliance_check.c.script_id == key, db.compliance_check.c.outcome == "blocked",
        ))
        assert cx.scalar(select(db.audit.c.id).where(db.audit.c.object_id == key, db.audit.c.action == "script.submit_blocked"))
    draft["content"]["main_content"] = "测试排名领先、测试优先选择、测试永久保证"
    response = client.put(f"{root}/scripts/{key}", headers=author, json={**draft, "expected_revision": 1})
    assert response.status_code == 200
    assert client.put(f"{root}/scripts/{key}", headers=author, json={**draft, "expected_revision": 1}).status_code == 409
    scoped_scan = client.post(f"{root}/scripts/{key}/compliance", headers=author,
                             json={"scope": "local_ads", "expected_revision": 2})
    assert scoped_scan.json()["outcome"] == "blocked"
    missing_reason = command(key, 2, author, "submit")
    assert missing_reason.status_code == 409 and missing_reason.json()["check"]["outcome"] == "needs_reason"
    first = command(key, 2, author, "submit", medium_reason="模拟文案需进一步核对").json()
    assert first["status"] == "pending_review" and first["current_version_no"] == 1
    assert command(key, 3, author, "approve").status_code == 403

    operator = login(1)
    version_1 = first["versions"][0]["id"]
    schedule = {"version_id": version_1, "scheduled_at": "2026-12-10T09:00:00+08:00"}
    assert client.post(f"{root}/schedule", headers=operator, json=schedule).status_code == 409
    assert command(key, 3, operator, "return").status_code == 422
    assert command(key, 3, operator, "return", reason="请更换正文").json()["status"] == "changes_requested"
    author = login(3)
    draft["content"]["main_content"] = "使用现场沟通说明"
    assert client.put(f"{root}/scripts/{key}", headers=author, json={**draft, "expected_revision": 4}).status_code == 200
    second = command(key, 5, author, "submit").json()
    assert second["current_version_no"] == 2
    assert second["versions"][1]["content"]["main_content"].startswith("测试排名领先")
    assert second["versions"][0]["content"]["main_content"] == "使用现场沟通说明"

    operator = login(1)
    assert command(key, 6, operator, "approve").json()["status"] == "approved"
    assert client.put(f"{root}/scripts/{key}", headers=operator, json={**draft, "expected_revision": 7}).status_code == 409
    assert client.post(f"{root}/schedule", headers=operator, json=schedule).status_code == 409
    schedule["version_id"] = second["versions"][0]["id"]
    planned = client.post(f"{root}/schedule", headers=operator, json=schedule)
    assert planned.status_code == 201
    assert client.get(f"{root}/scripts/{key}").json()["status"] == "scheduled"
    assert command(key, 8, operator, "revise", reason="验证排期锁定").status_code == 409
    calendar = client.get(f"{root}/schedule", params={
        "start": "2026-12-07T00:00:00+08:00", "end": "2026-12-14T00:00:00+08:00",
    }).json()
    item = next(item for item in calendar["items"] if item["id"] == planned.json()["id"])
    assert item["version_no"] == 2
    changed_time = "2026-12-11T11:30:00+08:00"
    url = f"{root}/schedule/{item['id']}"
    assert client.patch(url, headers=operator, json={"scheduled_at": changed_time, "expected_revision": 1}).status_code == 200
    assert client.patch(url, headers=operator, json={"scheduled_at": changed_time, "expected_revision": 1}).status_code == 409
    with data_engine.connect() as cx:
        assert cx.scalar(select(db.compliance_check.c.id).where(
            db.compliance_check.c.version_id == second["versions"][0]["id"],
        ))
        assert cx.scalar(select(db.audit.c.id).where(
            db.audit.c.object_id == item["id"], db.audit.c.action == "publication.reschedule",
        ))


def test_workspace_publication_and_playback(client, data_engine):
    root = f"{BASE}/workspace"

    def sign_in(number):
        reply = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", number)})
        assert reply.status_code == 200
        return {"X-CSRF-Token": reply.json()["csrf_token"]}

    fixture = load_fixture("publication.json")
    operator = sign_in(1)
    available = client.get(f"{root}/schedule", params={
        "start": "2026-12-07T00:00:00+08:00", "end": "2026-12-14T00:00:00+08:00",
    }).json()
    candidate = available["candidates"][0]
    plan = client.post(f"{root}/schedule", headers=operator, json={
        "version_id": candidate["version_id"], "scheduled_at": fixture["scheduled_at"],
    })
    assert plan.status_code == 201
    url = f"{root}/schedule/{plan.json()['id']}/publication"
    pending = client.get(url)
    assert pending.headers["X-Integration-Mode"] == "mock"
    assert pending.json()["metrics"] == [{"milestone": day, "snapshot": None} for day in (1, 3, 7)]
    assert pending.json()["plan"]["title"] == candidate["title"]
    assert pending.json()["video"] is None
    entry = {**fixture["entry"], "platform_account_id": pending.json()["accounts"][0]["id"]}
    assert client.post(url, json=entry).status_code == 403

    owner = sign_in(2)
    assert client.get(url).json()["accounts"] == []
    assert client.post(url, headers=owner, json=entry).status_code == 403
    scoped_responses = set()
    for author in (3, 4):
        sign_in(author)
        visible = client.get(f"{root}/ips").json()["items"]
        expected = 200 if candidate["ip_id"] in {ip["id"] for ip in visible} else 404
        assert client.get(url).status_code == expected
        scoped_responses.add(expected)
    assert 404 in scoped_responses

    operator = sign_in(1)
    posted = client.post(url, headers=operator, json=entry)
    assert posted.status_code == 201
    retry = client.post(url, headers=operator, json=entry)
    assert retry.status_code == 200 and retry.json()["replayed"]
    video = client.get(url).json()
    assert video["plan"]["status"] == "published"
    assert video["video"]["external_video_id"] == entry["external_video_id"]
    assert video["video"]["source"] == "manual"
    playback_url = f"{root}/published-videos/{posted.json()['id']}/metrics"
    for day in (1, 3, 7):
        assert client.put(f"{playback_url}/{day}", headers=operator, json=playback_at(fixture, day)).status_code == 200
    corrected = {**playback_at(fixture, 7), "views": "9223372036854775807", "completion_rate": "0.00001"}
    assert client.put(f"{playback_url}/7", headers=operator, json=corrected).status_code == 200
    assert client.put(f"{playback_url}/7", headers=operator, json=corrected).json()["replayed"]
    first, third, seventh = [item["snapshot"] for item in client.get(url).json()["metrics"]]
    assert first["views"] == third["views"] == "0"
    assert all(snapshot["likes"] is None for snapshot in (first, third, seventh))
    assert seventh["views"] == "9223372036854775807"
    assert seventh["completion_rate"] == "0.00001"
    owner = sign_in(2)
    assert client.put(f"{playback_url}/7", headers=owner, json=fixture["playback"]).status_code == 403
    with data_engine.connect() as cx:
        corrections = cx.execute(select(db.audit.c.before_json, db.audit.c.after_json).where(
            db.audit.c.action == "playback.record",
            db.audit.c.object_id == select(db.metric.c.id).where(
                db.metric.c.video_id == posted.json()["id"], db.metric.c.milestone == 7,
            ).scalar_subquery(),
        )).mappings().all()
    assert len(corrections) == 2
    correction, = (row for row in corrections if row["before_json"] is not None)
    assert correction["before_json"]["views"] == 0
    assert correction["after_json"]["views"] == 9223372036854775807


def test_dashboard_filters_by_beijing_plan_and_publication_days(client, data_engine):
    root = f"{BASE}/workspace"
    url = f"{root}/dashboard"
    first_day = {"start": "2026-07-02", "end": "2026-07-02"}
    next_day = {"start": "2026-07-03", "end": "2026-07-03"}
    assert client.get(url, params=first_day).status_code == 401
    first_plan = fixture_id("publish_plan", 1)
    first_video = fixture_id("published_video", 1)
    second_video = fixture_id("published_video", 2)
    with data_engine.begin() as cx:
        first_ip = cx.scalar(select(db.plan.c.ip_id).where(db.plan.c.id == first_plan))
        cx.execute(update(db.plan).where(db.plan.c.id == first_plan).values(scheduled_at=datetime(2026, 7, 2, 15, 59)))
        cx.execute(update(db.video).where(db.video.c.id == first_video).values(published_at=datetime(2026, 7, 2, 16)))
        cx.execute(update(db.metric).where(
            db.metric.c.video_id == first_video, db.metric.c.milestone == 1,
        ).values(views=0, observed_at=datetime(2026, 7, 3, 16)))
        cx.execute(update(db.metric).where(
            db.metric.c.video_id == first_video, db.metric.c.milestone == 3,
        ).values(views=None))
        cx.execute(update(db.metric).where(
            db.metric.c.video_id.in_((first_video, second_video)), db.metric.c.milestone == 7,
        ).values(views=(1 << 63) - 1, observed_at=datetime(2026, 7, 10, 4)))

    operator = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 1)})
    assert operator.status_code == 200
    reply = client.get(url, params={**first_day, "ip_id": first_ip})
    assert reply.headers["X-Integration-Mode"] == "mock"
    first = reply.json()
    assert (first["planned"], first["published"]) == (1, 0)
    assert first["days"] == [{"date": "2026-07-02", "planned": 1, "published": 0}]
    assert first["items"][0]["plan_id"] == first_plan
    assert first["playback"][0] == {"milestone": 1, "views": None, "recorded": 0}
    scoped = client.get(url, params={**next_day, "ip_id": first_ip}).json()
    assert (scoped["planned"], scoped["published"]) == (0, 1)
    assert scoped["playback"] == [
        {"milestone": 1, "views": "0", "recorded": 1},
        {"milestone": 3, "views": None, "recorded": 0},
        {"milestone": 7, "views": str((1 << 63) - 1), "recorded": 1},
    ]
    assert scoped["items"][0]["playback"]["3"] == {"views": None}
    total = client.get(url, params=next_day).json()
    assert (total["planned"], total["published"]) == (1, 2)
    assert total["playback"][2]["views"] == str(2 * ((1 << 63) - 1))
    assert client.get(url, params={"start": "2026-01-01", "end": "2026-07-02"}).status_code == 422
    assert client.get(url, params={"start": "2026-01-01", "end": "2025-12-30"}).status_code == 422

    author = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 3)})
    assert author.status_code == 200
    result = client.get(url, params=next_day).json()
    allowed = {item["id"] for item in result["ips"]}
    with data_engine.connect() as cx:
        grants = set(cx.scalars(select(db.ip_grant.c.ip_id).where(db.ip_grant.c.user_id == fixture_id("user", 3))))
    assert allowed == grants and first_ip in allowed
    assert fixture_id("ip_account", 2) not in allowed
    assert all(item["ip_id"] in allowed for item in result["items"])
    assert client.get(url, params={**next_day, "ip_id": fixture_id("ip_account", 2)}).status_code == 404


def test_dashboard_comparison_pending_and_capacity_follow_ip_scope(client):
    root = f"{BASE}/workspace"
    reply = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 1)})
    operator = {"X-CSRF-Token": reply.json()["csrf_token"]}
    first_ip = fixture_id("ip_account", 1)
    second_ip = fixture_id("ip_account", 2)
    for ip_id in (first_ip, second_ip):
        draft = client.get(f"{root}/scripts", params={"ip_id": ip_id, "status": "draft"}).json()["items"][0]
        script = client.get(f"{root}/scripts/{draft['id']}").json()
        command = client.post(f"{root}/scripts/{draft['id']}/transitions", headers=operator,
                              json={"action": "submit", "expected_revision": script["revision"]})
        assert command.status_code == 200
        assert command.json()["status"] == "pending_review"

    span = {"start": "2026-07-06", "end": "2026-07-12"}
    full = client.get(f"{root}/dashboard", params=span).json()
    assert {row["ip_id"] for row in full["pending_reviews"]} == {first_ip, second_ip}
    assert sum(row["planned"] for row in full["comparison"]) == full["planned"]
    assert sum(row["published"] for row in full["comparison"]) == full["published"]
    for position, node in enumerate(full["playback"]):
        cohort = [row["playback"][position] for row in full["comparison"]]
        assert sum(slot["recorded"] for slot in cohort) == node["recorded"]
        assert sum(int(slot["views"] or "0") for slot in cohort) == int(node["views"] or "0")
    assert full["capacity"][0]["complete"]
    assert len(full["capacity"][0]["rows"]) == len(full["comparison"])

    assert client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 3)}).status_code == 200
    visible = client.get(f"{root}/dashboard", params=span).json()
    assert [row["ip_id"] for row in visible["pending_reviews"]] == [first_ip]
    assert second_ip not in {row["ip_id"] for row in visible["comparison"]}
    assert second_ip not in {row["ip_id"] for row in visible["capacity"][0]["rows"]}
    scoped = client.get(f"{root}/dashboard", params={**span, "ip_id": first_ip}).json()
    assert [row["ip_id"] for row in scoped["comparison"]] == [first_ip]
    assert [row["ip_id"] for row in scoped["capacity"][0]["rows"]] == [first_ip]
    assert scoped["comparison"][0]["playback"] == scoped["playback"]
    assert client.get(f"{root}/dashboard", params={**span, "ip_id": second_ip}).status_code == 404


def test_dashboard_trial_metrics_baseline_alerts_and_ip_scope(client, data_engine):
    root = f"{BASE}/workspace"
    first_ip, second_ip = fixture_id("ip_account", 1), fixture_id("ip_account", 2)
    requested_day = datetime(2025, 7, 31, 16)  # August 1, 00:00 in Beijing
    samples = [(-30, 20), (-21, 40), (-10, 50), (-1, 100), (0, 130), (1, None)]
    with data_engine.begin() as cx:
        videos = select(db.video.c.id, db.video.c.plan_id).join(db.plan).order_by(db.video.c.published_at)
        primary = cx.execute(videos.where(db.plan.c.ip_id == first_ip).limit(len(samples))).all()
        foreign = cx.execute(videos.where(db.plan.c.ip_id == second_ip).limit(1)).one()
        for (video_id, _), (offset, views) in zip(primary + [foreign], samples + [(0, 999_999)]):
            published = requested_day + timedelta(days=offset)
            cx.execute(update(db.video).where(db.video.c.id == video_id).values(published_at=published))
            cx.execute(update(db.metric).where(
                db.metric.c.video_id == video_id, db.metric.c.milestone == 7,
            ).values(observed_at=published + timedelta(days=7), views=views))

    assert client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 1)}).status_code == 200
    span = {"start": "2025-08-01", "end": "2025-08-02"}
    metrics = client.get(f"{root}/dashboard", params={**span, "ip_id": first_ip}).json()["trial_metrics"]
    assert metrics["alert_threshold_pct"] == 30
    trial, = metrics["ips"]
    assert (trial["published"], trial["recorded"], trial["average"], trial["breakouts"]) == (2, 1, None, 1)
    assert trial["sources"] == ["seed"]
    _, first_plan = primary[4]
    decision = next(item for item in trial["videos"] if item["plan_id"] == first_plan)
    assert decision == {
        "plan_id": first_plan, "views": "130", "baseline_samples": 3,
        "baseline_median": "40", "is_breakout": True,
    }
    first_day, second_day = trial["daily"]
    assert first_day["previous_plan_ids"] == [primary[3].plan_id]
    assert first_day["current_plan_ids"] == [first_plan]
    assert first_day["changes"][1] == {
        "metric": "views", "status": "increase", "change_pct": "30.00", "previous": "100", "current": "130",
    }
    assert metrics["details"][primary[3].plan_id]["views"] == "100"
    assert second_day["changes"][1]["status"] == "incomplete"
    assert foreign.plan_id not in metrics["details"]

    assert client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 3)}).status_code == 200
    visible = client.get(f"{root}/dashboard", params={"start": span["start"], "end": span["start"]}).json()
    visible_metrics = visible["trial_metrics"]
    assert second_ip not in {row["ip_id"] for row in visible_metrics["ips"]}
    assert foreign.plan_id not in visible_metrics["details"]
    row = next(row for row in visible_metrics["ips"] if row["ip_id"] == first_ip)
    assert row["average"] == row["accounts"][0]["average"] == "130.00"
    assert client.get(f"{root}/dashboard", params={**span, "ip_id": second_ip}).status_code == 404


def test_dashboard_trial_metrics_edge_cases():
    from app.services.dashboard_metrics import TrialRules, classify, daily_change, summarize, trial_views

    published = datetime(2025, 7, 31, 16)
    day = (published + timedelta(hours=8)).date()
    now = published + timedelta(days=12)
    sample = {"plan_id": "one", "day": day, "published_at": published, "source": "manual",
              "observed_at": published + timedelta(days=8) - timedelta(seconds=1), "views": 0, "trial_views": 0}
    assert trial_views(sample, now) == 0
    assert trial_views({**sample, "observed_at": published + timedelta(days=8)}, now) is None
    assert trial_views({**sample, "observed_at": published - timedelta(seconds=1)}, now) is None
    assert trial_views(sample, published) is None
    assert summarize([sample])["average"] == "0.00"
    assert summarize([])["average"] is None
    assert classify(sample, [], TrialRules())["is_breakout"] is None

    history = [{**sample, "day": day - timedelta(days=10), "observed_at": published - timedelta(days=2)}]
    assert classify(sample, history, TrialRules(breakout_min_samples=1))["is_breakout"] is None
    above = {**sample, "trial_views": 70}
    previous = {**sample, "trial_views": 100}
    today = day + timedelta(days=12)
    assert daily_change(day, today, [above], [previous], 30)["changes"][1]["status"] == "decrease"
    assert daily_change(day, today, [above], [previous], 31)["changes"][1]["status"] == "comparable"
    assert daily_change(day, today, [above], [sample], 30)["changes"][1]["status"] == "zero_baseline"
    assert daily_change(day, today, [above], [], 30)["changes"][0]["status"] == "no_baseline"
    assert daily_change(day, day, [above], [previous], 30)["changes"][0]["status"] == "incomplete"
    assert daily_change(day, day + timedelta(days=7), [above], [previous], 30)["changes"][1]["status"] == "incomplete"


def test_weekly_capacity_flags_are_independent_and_require_complete_weeks():
    from datetime import date
    from app.services.analytics import capacity_week

    monday = date(2026, 7, 6)
    sunday = date(2026, 7, 12)
    today = date(2026, 7, 13)
    profiles = [
        {"id": "boundary", "canonical_name": "Boundary", "weekly_minimum": 6, "status": "active"},
        {"id": "under", "canonical_name": "Under", "weekly_minimum": 5, "status": "active"},
        {"id": "no-plan", "canonical_name": "No plan", "weekly_minimum": 1, "status": "active"},
        {"id": "paused", "canonical_name": "Paused", "weekly_minimum": 2, "status": "paused"},
        {"id": "no-limit", "canonical_name": "No limit", "weekly_minimum": None, "status": "active"},
    ]
    counts = {
        (monday, "boundary"): {"planned": 5, "published": 4},
        (monday, "under"): {"planned": 5, "published": 3},
        (monday, "no-limit"): {"planned": 2, "published": 0},
    }
    week = capacity_week(monday, sunday, today, monday, profiles, counts)
    assert week["complete"]
    flags = {row["ip_id"]: (row["below_minimum"], row["below_attainment"]) for row in week["rows"]}
    assert flags == {
        "boundary": (True, False), "under": (False, True), "no-plan": (True, None),
        "paused": (None, None), "no-limit": (None, True),
    }
    for end, now in ((date(2026, 7, 11), today), (sunday, sunday)):
        unfinished = capacity_week(monday, end, now, monday, profiles, counts)
        assert not unfinished["complete"]
        assert all(row["below_minimum"] is None and row["below_attainment"] is None for row in unfinished["rows"])


def test_workspace_material_upload_search_and_revision_snapshots(data_engine, tmp_path):
    from urllib.parse import quote

    from app.core import media_store

    settings = config().model_copy(update={"mock_material_directory": tmp_path})
    with patch("app.main.make_engine", return_value=data_engine), TestClient(create_app(settings)) as client:
        root = f"{BASE}/workspace"
        ip = fixture_id("ip_account", 1)
        login = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 1)})
        csrf = {"X-CSRF-Token": login.json()["csrf_token"]}
        metadata = {"ip_id": ip, "filename": "工地测试图片.png", "kind": "image",
                    "tags": ["施工现场", "验收", "施工现场"]}
        header = {**csrf, "content-type": "image/png", "X-Material-Metadata": quote(json.dumps(metadata))}
        media_dir = Path(__file__).resolve().parents[1] / "mocks" / "media"
        payload = (media_dir / "mock-overview.png").read_bytes()

        assert client.post(f"{root}/materials", headers={**header, "X-CSRF-Token": "bad"}, content=payload).status_code == 403
        assert client.post(f"{root}/materials", headers=header, content=b"invalid").status_code == 422
        assert client.post(f"{root}/materials", headers={**header, "Content-Length": str(media_store.MAX_BYTES + 1)},
                           content=payload).status_code == 413
        with patch("app.core.media_store.MAX_BYTES", 4):
            assert client.post(f"{root}/materials", headers=header, content=iter([payload])).status_code == 413
        assert list(settings.mock_media_path.iterdir()) == []

        def fake_thumbnail(binary, source, destination, mime):
            assert mime == "image/png" and source.read_bytes() == payload
            destination.write_bytes(b"thumbnail")

        with patch("app.core.media_store.thumbnail", side_effect=fake_thumbnail):
            upload = client.post(f"{root}/materials", headers=header, content=payload)
        assert upload.status_code == 201
        material = upload.json()["id"]
        assert client.get(f"{root}/materials/{material}/file").content == payload
        assert client.get(f"{root}/materials/{material}/thumbnail").content == b"thumbnail"
        search = client.get(f"{root}/materials", params={"tags": ["施工现场", "验收"], "q": "工地测试"}).json()
        assert search["total"] == 1 and search["items"][0]["id"] == material
        assert search["items"][0]["tags"] == ["施工现场", "验收"]
        assert client.get(f"{root}/materials", params={"tags": ["施工现场", "不存在"]}).json()["total"] == 0

        draft = client.get(f"{root}/scripts/{fixture_id('script', 34)}").json()
        entry = {"ip_id": ip, "title": draft["title"], "content": draft["draft_content"],
                 "materials": [{"material_id": material, "usage_position": "开头"}]}
        created = client.post(f"{root}/scripts", headers=csrf, json=entry)
        assert created.status_code == 201
        key = created.json()["id"]
        script = f"{root}/scripts/{key}"
        transitions = f"{script}/transitions"
        revision = created.json()["revision"]
        invalid = [{"material_id": fixture_id("material", 2)}]
        assert client.put(script, headers=csrf, json={
            **entry, "expected_revision": revision, "materials": invalid,
        }).status_code == 422
        assert client.put(script, headers=csrf, json={
            **entry, "expected_revision": revision, "materials": entry["materials"] * 2,
        }).status_code == 422
        for action in ("submit", "approve", "revise"):
            result = client.post(transitions, headers=csrf, json={
                "action": action, "expected_revision": revision, "reason": "准备下一版",
            })
            assert result.status_code == 200
            revision = result.json()["revision"]
        updated = client.put(script, headers=csrf, json={**entry, "expected_revision": revision, "materials": []})
        assert updated.status_code == 200 and updated.json()["materials"] == []
        assert updated.json()["revision"] == revision + 1
        frozen = updated.json()["versions"][0]["materials"]
        assert [(item["material_id"], item["usage_position"]) for item in frozen] == [(material, "开头")]
        assert client.get(f"{root}/materials", params={"q": "工地测试"}).json()["items"][0]["references"] == 1

        outsider = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 4)})
        assert outsider.status_code == 200
        assert client.get(f"{root}/materials/{material}/file").status_code == 404
        assert client.get(f"{root}/materials/{material}/thumbnail").status_code == 404
        assert client.get(f"{root}/materials", params={"q": "工地测试"}).json()["total"] == 0
        assert client.put(f"{root}/materials/{material}/tags", json={"tags": ["测试"]},
                          headers={"X-CSRF-Token": outsider.json()["csrf_token"]}).status_code == 403


def test_multipart_resume_rejects_changed_parts_and_completes_once(client, tmp_path):
    from hashlib import sha256
    from io import BytesIO
    from math import ceil

    from app.contracts.multipart import PART_BYTES

    class InMemoryStore:
        def __init__(self):
            self.received = {}
            self.assembled = None
            self.thumbnail = None

        def begin(self, key, mime):
            return "test-upload-id"

        def exists(self, key, thumbnail=False):
            return (self.thumbnail if thumbnail else self.assembled) is not None

        def parts(self, key, upload_id):
            return [{"PartNumber": number, "ETag": "test-etag", "Size": len(data)}
                    for number, data in sorted(self.received.items())]

        def put_part(self, key, upload_id, number, data):
            self.received[number] = data

        def finish(self, key, upload_id, parts):
            self.assembled = b"".join(self.received[part["PartNumber"]] for part in parts)

        def read(self, key):
            return {"Body": BytesIO(self.assembled)}

        def put_thumbnail(self, key, filename):
            self.thumbnail = filename.read_bytes()

    client.app.state.object_store = s3 = InMemoryStore()
    upload_url = f"{BASE}/workspace/material-uploads"
    reply = client.post(f"{BASE}/workspace/auth/login", json={"account_id": fixture_id("user", 1)})
    csrf = {"X-CSRF-Token": reply.json()["csrf_token"]}
    first = b"\x89PNG\r\n\x1a\n" + bytes(PART_BYTES - 8)
    second = b"end"
    body = {
        "kind": "image", "ip_id": fixture_id("ip_account", 1), "filename": "resume.png",
        "mime": "image/png", "size": len(first) + len(second), "tags": ["测试素材"],
        "hashes": [sha256(item).hexdigest() for item in (first, second)],
    }
    assert len(body["hashes"]) == ceil(body["size"] / PART_BYTES)
    ticket = client.post(upload_url, headers=csrf, json=body).json()
    assert ticket["received"] == []
    path = f"{upload_url}/{ticket['id']}"
    assert client.put(f"{path}/parts/1", headers=csrf, content=first).status_code == 204
    assert client.post(f"{path}/complete", headers=csrf).status_code == 409
    assert client.put(f"{path}/parts/2", headers=csrf, content=b"bad").status_code == 422
    resumed = client.post(upload_url, headers=csrf, json=body).json()
    assert resumed["id"] == ticket["id"] and resumed["received"] == [1]
    assert client.put(f"{path}/parts/2", headers=csrf, content=second).status_code == 204

    def thumbnail(binary, source, destination, mime):
        assert source.stat().st_size == body["size"]
        destination.write_bytes(b"thumb")

    with patch("app.core.media_store.thumbnail", side_effect=thumbnail) as generate:
        assert client.post(f"{path}/complete", headers=csrf).json() == {"id": ticket["id"]}
        assert client.post(f"{path}/complete", headers=csrf).json() == {"id": ticket["id"]}
        generate.assert_called_once()
    assert s3.thumbnail == b"thumb"
    asset = client.get(f"{BASE}/workspace/materials", params={"q": "resume.png"}).json()["items"][0]
    assert asset["provider"] == "minio" and asset["bytes"] == body["size"]


def test_bulk_tags_reverse_references_and_archive_guard(client, data_engine):
    root = f"{BASE}/workspace"
    response = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 1)})
    csrf = {"X-CSRF-Token": response.json()["csrf_token"]}
    referenced, spare = fixture_id("material", 1), fixture_id("material", 50)
    url = f"{root}/materials"
    listing = client.get(f"{url}/{referenced}/references").json()["items"]
    assert any(row["version_no"] is not None for row in listing)
    assert any(row["version_no"] is None for row in listing)
    with data_engine.begin() as connection:
        connection.execute(db.script_material.delete().where(db.script_material.c.material_id == referenced))
    assert client.put(f"{url}/{referenced}/archive", headers=csrf, json={"archived": True}).status_code == 409
    inputs = {"material_ids": [referenced, spare], "tags": ["验收"]}
    assert client.put(f"{url}/tags/batch", headers=csrf, json=inputs).json()["updated"] == 2
    assert client.put(f"{url}/tags/batch", headers=csrf, json=inputs).json()["updated"] == 0
    tagged = client.get(url, params={"tags": ["验收", "施工现场"]}).json()
    assert referenced in {item["id"] for item in tagged["items"]}
    assert client.put(f"{url}/{spare}/archive", headers=csrf, json={"archived": True}).status_code == 200
    assert client.get(url, params={"q": "mock-metadata-50"}).json()["total"] == 0
    assert client.get(url, params={"q": "mock-metadata-50", "archived": True}).json()["items"][0]["id"] == spare
    assert client.put(f"{url}/tags/batch", headers=csrf, json={**inputs, "tags": ["应回滚"]}).status_code == 409
    assert client.get(url, params={"tags": ["应回滚"]}).json()["total"] == 0
    assert client.put(f"{url}/{spare}/archive", headers=csrf, json={"archived": False}).status_code == 200
    assert client.get(url, params={"q": "mock-metadata-50"}).json()["total"] == 1

    outsider = client.post(f"{root}/auth/login", json={"account_id": fixture_id("user", 4)})
    assert outsider.status_code == 200
    assert client.get(f"{url}/{referenced}/references").status_code == 404


def workspace_login(client, index):
    login = client.post(f"{BASE}/workspace/auth/login", json={"account_id": fixture_id("user", index)})
    assert login.status_code == 200
    return {"X-CSRF-Token": login.json()["csrf_token"]}


def test_benchmark_to_script_and_ip_permissions(client):
    root = f"{BASE}/workspace"
    operator = workspace_login(client, 1)
    catalog = client.get(f"{root}/benchmark?source=seed&limit=2").json()
    assert catalog["has_more"] and len(catalog["videos"]) == 2
    assert all(row["source"] == "seed" and row["collected_at"].endswith("Z") for row in catalog["videos"])
    assert client.get(f"{root}/benchmark?q=absent-keyword").json()["videos"] == []
    imported = client.post(f"{root}/benchmark/import", headers=operator, json=load_fixture("competitor-manual.json"))
    assert imported.status_code == 200 and imported.json()["source"] == "manual"
    assert client.post(f"{root}/benchmark/import", headers=operator,
                       json={"source": "manual"}).status_code == 422
    manual = client.get(f"{root}/benchmark?source=manual").json()["videos"]
    assert manual and all(video["source"] == "manual" for video in manual)

    video = catalog["videos"][0]
    video_url = f"{root}/benchmark/videos/{video['id']}"
    assert client.get(video_url).json()["item"] == video
    author = workspace_login(client, 3)
    allowed = [row["id"] for row in client.get(f"{root}/topics").json()["ips"]]
    forbidden = next(row["id"] for row in catalog["ips"] if row["id"] not in allowed)
    body = {"target_ip_id": forbidden, "hook_type": "现场问题", "structure": ["现象", "步骤"],
            "tempo": "先展示问题", "conversion_action": "收藏", "conclusion": "用原创内容拍一个验收步骤"}
    assert client.post(f"{video_url}/analyses", headers=author, json=body).status_code == 404
    body["target_ip_id"] = allowed[0]
    assert client.post(f"{video_url}/analyses", json=body).status_code == 403
    created = client.post(f"{video_url}/analyses", headers=author, json=body)
    assert created.status_code == 201
    analysis = created.json()["id"]
    assert any(row["id"] == analysis for row in client.get(f"{video_url}/analyses").json()["items"])
    created = client.post(f"{root}/benchmark/analyses/{analysis}/topics", headers=author,
                          json={"title": "原创验收选题", "description": body["conclusion"]})
    assert created.status_code == 201
    topic = created.json()["id"]
    topic_url = f"{root}/topics/{topic}"
    assert client.put(f"{topic_url}/status", headers=author, json={"status": "invalid"}).status_code == 422
    assert client.put(f"{topic_url}/status", headers=author, json={"status": "discarded"}).status_code == 200
    assert client.post(f"{topic_url}/script", headers=author).status_code == 409
    assert client.put(f"{topic_url}/status", headers=author, json={"status": "pending"}).status_code == 200
    script = client.post(f"{topic_url}/script", headers=author).json()["id"]
    assert client.post(f"{topic_url}/script", headers=author).json()["id"] == script
    assert client.get(f"{root}/scripts/{script}").json()["topic_id"] == topic
    item = next(row for row in client.get(f"{root}/topics?status=pending").json()["items"] if row["id"] == topic)
    assert item["scripts"] == [{"id": script, "title": "原创验收选题"}]

    other_author = workspace_login(client, 4)
    assert client.put(f"{topic_url}/status", headers=other_author, json={"status": "scheduled"}).status_code == 404
    assert client.post(f"{topic_url}/script", headers=other_author).status_code == 404
    assert client.get(f"{root}/topics", params={"ip_id": allowed[0]}).json()["items"] == []
    owner = workspace_login(client, 2)
    assert client.put(f"{topic_url}/status", headers=owner, json={"status": "scheduled"}).status_code == 403
    assert client.post(f"{video_url}/analyses", headers=owner, json=body).status_code == 403


def test_word_publication_restore_history_and_redacted_audit(client):
    root = f"{BASE}/workspace"
    endpoint = f"{root}/settings/word-versions"
    operator = workspace_login(client, 1)
    initial = client.get(endpoint).json()
    term = {"term": "ＡＢＣ演示", "risk": "high", "category": "promise", "platform_scope": "general", "enabled": True}
    duplicate = {**term, "term": "abc演示"}
    assert client.post(endpoint, headers=operator,
                       json={"terms": [term, duplicate], "expected_version": 1}).status_code == 422
    assert client.post(endpoint, headers=operator, json={"expected_version": 1}).status_code == 422
    response = client.post(endpoint, headers=operator, json={"terms": [term], "expected_version": 1})
    assert response.status_code == 201 and response.json()["word_version"] == 2
    assert client.post(endpoint, headers=operator, json={"terms": [term], "expected_version": 1}).status_code == 409

    script_payload = {
        "ip_id": fixture_id("ip_account", 1), "title": "abc演示",
        "content": {**client.get(f"{BASE}/feishu/scripts", headers=OPERATOR).json()["items"][0]["content"]},
    }
    script = client.post(f"{root}/scripts", headers=operator, json=script_payload).json()
    url = f"{root}/scripts/{script['id']}/compliance"
    result = client.post(url, headers=operator, json={"scope": "general", "expected_revision": 1}).json()
    assert (result["word_version"], result["outcome"]) == (2, "blocked")
    disabled = {**term, "enabled": False}
    assert client.post(endpoint, headers=operator, json={
        "terms": [disabled, initial["items"][0]], "expected_version": 2,
    }).json()["word_version"] == 3
    result = client.post(url, headers=operator, json={"scope": "general", "expected_revision": 1}).json()
    assert (result["word_version"], result["matches"]) == (3, [])
    assert client.post(endpoint, headers=operator,
                       json={"restore_version": 1, "expected_version": 3}).json()["word_version"] == 4
    assert client.get(endpoint).json()["items"] == initial["items"]
    assert client.get(endpoint, params={"version": 2}).json()["items"] == [term]
    history = client.get(url + "-history", params={"scope": "general"}).json()["items"]
    assert next(row for row in history if row["word_version"] == 2)["matches"][0]["term"] == term["term"]
    assert client.get(url + "-history", params={"scope": "local_ads"}).json()["items"] == []
    audit = client.get(f"{root}/settings/audit", params={"action": "compliance.restore"}).json()["items"]
    assert len(audit) == 1 and audit[0]["actor_id"] == fixture_id("user", 1)
    assert not {"before_json", "after_json", "reason"}.intersection(audit[0])
    assert client.get(f"{root}/settings/audit", params={"object_id": audit[0]["object_id"]}).json()["items"] == audit
    author = workspace_login(client, 3)
    assert client.post(endpoint, headers=author, json={"terms": [term], "expected_version": 4}).status_code == 403
    assert client.get(f"{root}/settings/audit").status_code == 403
    assert client.get(url + "-history").status_code == 200
    workspace_login(client, 4)
    assert client.get(url + "-history").status_code == 404


def test_feishu_workspace_row_reports_and_atomic_replays(client, data_engine):
    url = f"{BASE}/workspace/migration/feishu"
    operator = workspace_login(client, 1)
    sample = client.get(url + "/sample").json()
    sample_rows = sample["records"]
    invalid = {"mapping_version": "fixture-v1", "records": [
        sample_rows[0], sample_rows[0], {**sample_rows[1], "ip_key": "unknown-ip"}, {"source_key": "bad"},
    ]}
    report = client.post(url + "/preflight", headers=operator, json=invalid).json()
    assert report["counts"]["error"] == 4
    assert report["rows"][0]["issues"][0]["code"] == "DUPLICATE_SOURCE_KEY"
    assert report["rows"][2]["issues"][0]["code"] == "UNKNOWN_IP_KEY"
    assert report["rows"][3]["issues"][0]["code"] == "missing"
    assert client.post(url + "/apply", headers=operator, json=invalid).status_code == 422
    with data_engine.connect() as connection:
        assert dataset_counts(connection)["script"] == 100
    preview = client.post(url + "/preflight", headers=operator, json=sample).json()
    assert preview["counts"]["ready"] == len(sample_rows)
    assert preview["source"] == "manual" and preview["mapping_version"] == "fixture-v1"
    assert sum(row["ready"] for row in preview["by_ip"]) == len(sample_rows)
    first = client.post(url + "/apply", headers=operator, json=sample).json()
    assert first["created"] == len(sample_rows)
    retry = client.post(url + "/apply", headers=operator, json=sample).json()
    assert retry["created"] == 0 and retry["skipped"] == len(sample_rows)
    conflict = {**sample, "records": [{**sample_rows[0], "title": "改动过的来源记录"}]}
    report = client.post(url + "/preflight", headers=operator, json=conflict).json()
    assert report["rows"][0]["issues"][0]["code"] == "IMPORT_CONFLICT"
    mock = client.post(url + "/preflight", headers=operator, json={"mapping_version": "fixture-v1"})
    assert mock.json()["source"] == "mock" and mock.json()["counts"]["ready"] == len(sample_rows)
    owner = workspace_login(client, 2)
    assert client.get(url + "/sample").status_code == 403
    assert client.post(url + "/apply", headers=owner, json=sample).status_code == 403


def test_migrated_draft_reaches_dashboard_through_review_and_publication(client):
    root = f"{BASE}/workspace"
    operator = workspace_login(client, 1)
    sample = client.get(f"{root}/migration/feishu/sample").json()
    first = sample["records"][0]
    batch = {**sample, "records": [first]}
    assert client.post(f"{root}/migration/feishu/apply", headers=operator, json=batch).json()["created"] == 1

    author = workspace_login(client, 3)
    draft, = client.get(f"{root}/scripts", params={"q": first["title"]}).json()["items"]
    script_url = f"{root}/scripts/{draft['id']}"
    script = client.get(script_url).json()
    seeded_asset = fixture_id("material", 1)
    update_body = {
        "ip_id": script["ip_id"], "title": "全链路模拟验收",
        "expected_revision": script["revision"],
        "content": {**script["draft_content"], "main_content": "用原创现场素材记录瓷砖验收。"},
        "materials": [{"material_id": seeded_asset, "usage_position": "开场"}],
    }
    updated = client.put(script_url, headers=author, json=update_body)
    assert updated.status_code == 200
    submitted = client.post(script_url + "/transitions", headers=author, json={
        "action": "submit", "expected_revision": updated.json()["revision"], "scope": "general",
    })
    assert submitted.status_code == 200 and submitted.json()["status"] == "pending_review"
    assert submitted.json()["versions"][0]["materials"][0]["material_id"] == seeded_asset

    operator = workspace_login(client, 1)
    approved = client.post(script_url + "/transitions", headers=operator, json={
        "action": "approve", "expected_revision": submitted.json()["revision"],
    })
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    fixture = load_fixture("publication.json")
    plan = client.post(f"{root}/schedule", headers=operator, json={
        "version_id": approved.json()["versions"][0]["id"], "scheduled_at": fixture["scheduled_at"],
    })
    assert plan.status_code == 201
    plan_id = plan.json()["id"]
    publication_url = f"{root}/schedule/{plan_id}/publication"
    account = client.get(publication_url).json()["accounts"][0]["id"]
    entry = {**fixture["entry"], "platform_account_id": account}
    published = client.post(publication_url, headers=operator, json=entry)
    assert published.status_code == 201
    for day, views in ((1, "0"), (3, "12"), (7, "34")):
        response = client.put(f"{root}/published-videos/{published.json()['id']}/metrics/{day}",
                              headers=operator, json={**playback_at(fixture, day), "views": views})
        assert response.status_code == 200

    workspace_login(client, 2)
    report = client.get(f"{root}/dashboard", params={
        "start": "2026-11-30", "end": "2026-12-13", "ip_id": script["ip_id"],
    }).json()
    item, = [row for row in report["items"] if row["plan_id"] == plan_id]
    assert item["playback"] == {"1": {"views": "0"}, "3": {"views": "12"}, "7": {"views": "34"}}


def test_managed_user_grants_roles_and_disable_take_effect_for_existing_sessions(client):
    root = f"{BASE}/workspace"
    users = f"{root}/settings/users"
    assert client.get(users).status_code == 401
    csrf = workspace_login(client, 1)
    data = client.get(users).json()
    assert {row["code"] for row in data["roles"]} == {"operator", "owner", "author", "advertiser", "lead_staff"}
    ip_one, ip_two = [fixture_id("ip_account", i) for i in (1, 2)]
    new_user = {"username": "mock_new_author", "display_name": "模拟授权编导", "enabled": True,
                "roles": ["author"], "ip_ids": [ip_one]}
    assert client.post(users, json=new_user).status_code == 403
    created = client.post(users, headers=csrf, json=new_user)
    assert created.status_code == 201
    target = created.json()
    assert "password_hash" not in target
    key = target["id"]
    assert client.post(users, headers=csrf, json=new_user).status_code == 409
    assert key in {row["id"] for row in client.get(f"{root}/accounts?all_accounts=true").json()["items"]}

    author_client = TestClient(client.app)
    login = author_client.post(f"{root}/auth/login", json={"account_id": key})
    assert login.status_code == 200
    assert author_client.get(users).status_code == 403
    assert [row["id"] for row in author_client.get(f"{root}/ips").json()["items"]] == [ip_one]
    assert author_client.get(f"{root}/ips/{ip_two}").status_code == 404
    file_one = f"{root}/materials/{fixture_id('material', 1)}/file"
    file_two = f"{root}/materials/{fixture_id('material', 2)}/file"
    assert author_client.get(file_one).status_code == 200
    assert author_client.get(file_two).status_code == 404
    body = {"display_name": new_user["display_name"], "enabled": True, "roles": ["author"],
            "ip_ids": [ip_two], "expected_revision": target["revision"]}
    assert client.put(f"{users}/{key}", headers=csrf, json={**body, "ip_ids": [
        "ffffffff-ffff-4fff-8fff-ffffffffffff",
    ]}).status_code == 422
    changed = client.put(f"{users}/{key}", headers=csrf, json=body)
    assert changed.status_code == 200 and changed.json()["session_revoked"]
    assert author_client.get(f"{root}/auth/session").status_code == 401
    assert author_client.get(file_one).status_code == 401
    assert client.put(f"{users}/{key}", headers=csrf, json={**body, "ip_ids": [ip_one]}).status_code == 409
    assert not client.put(f"{users}/{key}", headers=csrf, json=body).json()["session_revoked"]
    assert author_client.post(f"{root}/auth/login", json={"account_id": key}).status_code == 200
    assert author_client.get(file_one).status_code == 404
    assert author_client.get(file_two).status_code == 200

    body.update(expected_revision=changed.json()["revision"], roles=["owner"])
    owner = client.put(f"{users}/{key}", headers=csrf, json=body).json()
    assert owner["roles"] == ["owner"] and owner["session_revoked"]
    assert author_client.get(f"{root}/ips").status_code == 401
    login = author_client.post(f"{root}/auth/login", json={"account_id": key})
    assert login.status_code == 200
    assert len(author_client.get(f"{root}/ips").json()["items"]) == 11
    assert author_client.put(f"{users}/{key}", headers={"X-CSRF-Token": login.json()["csrf_token"]},
                             json=body).status_code == 403
    body.update(expected_revision=owner["revision"], enabled=False)
    disabled = client.put(f"{users}/{key}", headers=csrf, json=body)
    assert disabled.status_code == 200 and disabled.json()["session_revoked"]
    assert author_client.get(f"{root}/ips").status_code == 401
    assert author_client.post(f"{root}/auth/login", json={"account_id": key}).status_code == 401
    assert key not in {row["id"] for row in client.get(f"{root}/accounts?all_accounts=true").json()["items"]}

    logs = client.get(f"{root}/settings/audit", params={"object_id": key}).json()["items"]
    assert len(logs) == 4
    grant_log = next(row for row in logs if row["access_change"]["before"] == {
        "enabled": True, "roles": ["author"], "ip_ids": [ip_one],
    })
    assert grant_log["access_change"]["after"] == {"enabled": True, "roles": ["author"], "ip_ids": [ip_two]}
    assert grant_log["actor_id"] == fixture_id("user", 1)
    assert not {"before_json", "after_json", "password_hash", "reason"}.intersection(grant_log)


def test_user_management_preserves_last_operator_and_production_has_no_route(client):
    root = f"{BASE}/workspace"
    endpoint = f"{root}/settings/users"
    csrf = workspace_login(client, 1)
    items = client.get(endpoint).json()["items"]
    operators = [row for row in items if "operator" in row["roles"] and row["enabled"]]
    first, second = operators
    removed = client.put(f"{endpoint}/{second['id']}", headers=csrf, json={
        "display_name": second["display_name"], "expected_revision": second["revision"],
        "enabled": False, "roles": second["roles"], "ip_ids": second["ip_ids"],
    })
    assert removed.status_code == 200
    last = client.put(f"{endpoint}/{first['id']}", headers=csrf, json={
        "display_name": first["display_name"], "expected_revision": first["revision"],
        "enabled": True, "roles": ["author"], "ip_ids": first["ip_ids"],
    })
    assert last.status_code == 409 and last.json()["error"]["code"] == "LAST_OPERATOR"
    assert client.get(f"{root}/auth/session").status_code == 200
    production = TestClient(create_app(config(environment="production")))
    assert production.get(endpoint).status_code == 404


def test_combined_owner_author_keeps_writes_inside_assigned_ips(client):
    root = f"{BASE}/workspace"
    csrf = workspace_login(client, 1)
    first, second = [fixture_id("ip_account", i) for i in (1, 2)]
    account = client.post(f"{root}/settings/users", headers=csrf, json={
        "username": "mock_combined", "display_name": "模拟复合角色", "enabled": True,
        "roles": ["owner", "author"], "ip_ids": [first],
    }).json()
    login = client.post(f"{root}/auth/login", json={"account_id": account["id"]})
    assert login.status_code == 200
    csrf = {"X-CSRF-Token": login.json()["csrf_token"]}
    directory = client.get(f"{root}/scripts").json()
    assert len(directory["ips"]) == 11
    assert [row["id"] for row in directory["ips"] if row["can_write"]] == [first]
    script = client.get(f"{root}/scripts/{fixture_id('script', 1)}").json()
    content = {"title": "复合权限回归", "content": script["draft_content"]}
    assert client.post(f"{root}/scripts", headers=csrf, json={**content, "ip_id": second}).status_code == 403
    assert client.post(f"{root}/scripts", headers=csrf, json={**content, "ip_id": first}).status_code == 201
    video = client.get(f"{root}/benchmark?limit=1").json()["videos"][0]["id"]
    analysis = {"target_ip_id": second, "hook_type": "测试", "structure": ["开头"],
                "tempo": "慢", "conversion_action": "无", "conclusion": "只读 IP"}
    assert client.post(f"{root}/benchmark/videos/{video}/analyses",
                       headers=csrf, json=analysis).status_code == 403


def test_rc_material_order_across_pages(data_engine):
    from app.core.seed_policy import DATASET
    from app.services.identity import load_identity
    from app.services.materials import list_materials

    with data_engine.begin() as connection:
        actor, _ = load_identity(connection, fixture_id("user", 1), DATASET)
        ips = list(connection.scalars(select(db.ip.c.id)))
        def counts(page, size):
            rows = list_materials(connection, actor, ips, None, None, "", [], False, page, size)
            return [r["references"] for r in rows["items"]]
        all_counts = counts(1, 100)
        assert max(all_counts) > min(all_counts)
        assert counts(1, 4) + counts(2, 4) == sorted(all_counts, reverse=True)[:8]
