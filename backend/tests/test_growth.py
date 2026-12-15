from io import BytesIO
from secrets import token_urlsafe
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import create_app
from seeds.rehearsal import prepare
from test_account_workspace import login, ROOT, test_account_draft_to_dashboard_and_rebind as exercise


BASE = ROOT + "/growth"
PERIOD = "?start=2025-09-01&end=2025-09-30"


@pytest.fixture
def growth(tmp_path):
    secret = token_urlsafe(20)
    with TestClient(create_app(prepare(tmp_path, secret))) as client:
        exercise((client, secret))
        headers = login(client, secret)
        video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
        assert video["request_id"]
        body = dict(name="本地一", area="杭州", budget="1000", platform="抖音本地推",
                    starts="2025-09-20", ends="2025-10-01", video_id=video["id"])
        plans = []
        for name in ("本地一", "本地二"):
            reply = client.post(BASE + "/campaigns", headers=headers, json=body | {"name": name})
            assert reply.status_code == 201
            plans.append(reply.json()["id"])
        yield client, headers, plans


def sheet(client, *rows):
    book = load_workbook(BytesIO(client.get(BASE + "/template").content))
    for row in rows:
        book.active.append(row)
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def test_campaigns(growth):
    client, headers, plans = growth
    first = ["2025-09-20", "本地一", 10.12, 100, 10, 1]
    second = ["2025-09-20", "本地二", 20, 100, 10, 3]
    def send(*rows):
        return client.post(BASE + "/spend", headers=headers, content=sheet(client, *rows))
    assert send(first, first).status_code == 409
    assert send(first, ["2025-09-19", *second[1:]]).status_code == 422
    assert send([*first[:2], -1, *first[3:]]).status_code == 422
    assert send(first).json()["created"] == 1
    assert send(second, first).status_code == 409
    assert send(second).json()["created"] == 1
    report = client.get(BASE + "/campaigns" + PERIOD).json()
    assert report["daily"][0]["form_cost"] == "7.53"
    assert report["total"]["cost"] == "30.12"
    assert sorted(p["form_cost"] for p in report["plans"]) == ["10.12", "6.67"]


def test_leads(growth):
    from sqlalchemy import select
    from app.persistence import tables as db
    from app.services.common import add
    from app.services.identity import load_identity

    client, headers, plans = growth
    url = BASE + "/leads"
    with client.app.state.engine.begin() as conn:
        actor, _ = load_identity(conn, conn.scalar(select(db.user.c.id)), None)
        plan = dict(conn.execute(select(db.plan)).mappings().one())
        video = dict(conn.execute(select(db.video)).mappings().one())
        for row in (plan, video):
            for k in ("id", "seed_namespace", "created_at"):
                row.pop(k)
        video["plan_id"] = add(conn, db.plan, actor, **plan)
        other_video = add(conn, db.video, actor, **video)
    first = dict(name="模拟客户甲", phone="13900000001", source="表单", campaign_id=plans[0], day="2025-09-20")
    lead = client.post(url, headers=headers, json=first).json()
    second = dict(name="再次接触", phone=first["phone"], source="视频", video_id=other_video, day="2025-09-21")
    merged = client.post(url, headers=headers, json=second).json()
    assert merged == {"id": lead["id"], "revision": 2, "merged": True}
    row, = client.get(url).json()["items"]
    assert len(row["touches"]) == 2 and row["phone"] == "139****0001"
    path = url + "/" + row["id"]
    assert client.post(path + "/phone", headers=headers).json()["phone"] == first["phone"]
    assert client.post(path + "/phone").status_code == 403
    sale = dict(stage="签约", staff="顾问", valid=True, revision=2, designer="设计", amount="50000", signed_on="2025-09-23")
    assert client.put(path, headers=headers, json=sale | {"designer": None}).status_code == 422
    assert client.put(path, headers=headers, json=sale).status_code == 200
    assert client.put(path, headers=headers, json=sale).status_code == 409
    assert not client.get(url + "?stage=量房").json()["items"]
    with client.app.state.engine.begin() as conn:
        details = conn.scalar(select(db.lead.c.details))
        assert first["phone"] not in details and first["name"] not in details
    assert first["phone"] not in client.get(ROOT + "/settings/audit").text
    data = sheet(client, ["2025-09-20", "本地一", 120, 100, 10, 4])
    assert client.post(BASE + "/spend", headers=headers, content=data).status_code == 200
    report = BASE + "/attribution" + PERIOD + "&model="
    summary = client.get(report + "first").json()
    assert summary["total"]["lead_cost"] == "120.00" and "acquisition_cost" not in summary["total"]
    assert summary["items"][0]["video_id"] != other_video
    assert client.get(report + "last").json()["items"][0]["video_id"] == other_video
    for role in ["lead_staff", "advertiser", "owner", "author"]:
        password = token_urlsafe(20)
        account = dict(username=role, roles=[role], enabled=True, display_name=role, ip_ids=[], password=password)
        assert client.post(ROOT + "/settings/users", headers=headers, json=account).is_success
        with TestClient(create_app(client.app.state.settings)) as other:
            other_headers = login(other, password, role)
            assert other.get(url).is_success == (role == "lead_staff")
            assert other.get(BASE + "/template").is_success == (role == "advertiser")
            assert other.post(path + "/phone", headers=other_headers).status_code == (404 if role == "lead_staff" else 403)
            if role != "lead_staff":
                assert other.post(url, headers=other_headers, json=first).status_code == 403
            if role == "owner":
                assert other.get(report + "first").json()["total"]["acquisition_cost"] == "120.00"
            else:
                assert other.get(report + "first").status_code == 403


def test_refuse_v1_or_missing_key(tmp_path):
    database = tmp_path / "accounts_test.sqlite"
    database.write_bytes(b"unchanged")
    with pytest.raises(ValueError, match="客资密钥"):
        prepare(tmp_path, token_urlsafe(20))
    assert database.read_bytes() == b"unchanged"
    assert not (tmp_path / "lead.key").exists()


def test_spend_preview_revalidation_and_ledger(growth):
    client, auth, plans = growth
    url = BASE + "/spend"
    row = ["2025-09-20", "本地一", 2.01, 3, 2, 0]
    content = sheet(client, row, row, [*row[:2], -1, 1, 1, 1], [*row[:3], 0, 3, 1],
                    [row[0], "无对应计划", *row[2:]], [row[0], "=A1", *row[2:]])
    assert client.post(url + "/preflight", content=content).status_code == 403
    preview = client.post(url + "/preflight", content=content, headers=auth).json()
    assert [e["row"] for e in preview["errors"]] == [3, 4, 5, 6, 7]
    assert preview["ready"] == 1 and preview["total"]["form_cost"] is None
    assert not client.get(url + PERIOD).json()["items"]
    clean = sheet(client, row, [row[0], "本地二", 3, 10, 5, 2])
    def confirmed():
        preview = client.post(url + "/preflight", headers=auth, content=clean).json()
        assert not preview["errors"] and preview["total"]["form_cost"] == "2.51"
        return {**auth, "X-Preview-Hash": preview["preview_hash"]}
    stale = confirmed()
    assert client.post(url, content=sheet(client, row), headers=stale).status_code == 409
    path = BASE + "/campaigns/" + plans[0]
    edit = dict(area="宁波", budget="2020.10", status="paused", starts=row[0], ends="2025-09-30", expected_revision=1)
    assert client.put(path, json=edit, headers=auth).json() == {"revision": 2}
    assert client.put(path, json=edit, headers=auth).status_code == 409
    assert client.post(url, content=clean, headers=stale).status_code == 409
    batch = client.post(url, content=clean, headers=confirmed()).json()["batch_id"]
    assert client.put(path, json=edit | dict(expected_revision=2, starts="2025-09-21"), headers=auth).status_code == 409
    result = client.get(url + PERIOD + "&batches=true").json()
    item, = result["items"]
    assert item["batch_id"] == batch and item["rows"] == 2 and item["cost"] == "5.01"
    detail, = client.get(url + PERIOD + "&batch_id=" + batch + "&campaign_id=" + plans[0]).json()["items"]
    assert detail["row_no"] == 2 and detail["form_cost"] is None
    assert len(client.post(url + "/preflight", headers=auth, content=clean).json()["errors"]) == 2
    log, = client.get(ROOT + "/settings/audit?action=spend.import").json()["items"]
    assert log["object_id"] == batch


def member(client, headers, role, ips):
    password = token_urlsafe(20)
    username = role + str(len(ips))
    body = dict(username=username, roles=[role], enabled=True, display_name=username, ip_ids=ips, password=password)
    result = client.post(ROOT + "/settings/users", headers=headers, json=body)
    assert result.status_code == 201
    return result.json(), password


def test_assignment_search_and_history(growth):
    from sqlalchemy import select
    from app.persistence import tables as db

    client, headers, plans = growth
    url = BASE + "/leads"
    video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
    staff, password = member(client, headers, "lead_staff", [video["ip_id"]])
    unbound, _ = member(client, headers, "lead_staff", [])
    contact = dict(name="演练甲", phone="13900000002", source="表单", campaign_id=plans[0], day="2025-09-20")
    key = client.post(url, headers=headers, json=contact).json()["id"]
    path = url + "/" + key
    def assign(account, revision):
        return client.put(path + "/assignment", json=dict(assignee_id=account, revision=revision), headers=headers)
    with TestClient(create_app(client.app.state.settings)) as other:
        auth = login(other, password, staff["username"])
        assert not other.get(url).json()["items"]
        assert other.post(url, headers=auth, json=contact).status_code == 409
        assert assign(unbound["id"], 1).status_code == 422
        assert assign(staff["id"], 1).status_code == 200
        assert assign(None, 1).status_code == 409
        phone = {"phone": contact["phone"]}
        assert other.post(url + "/search", json=phone).status_code == 403
        row, = other.post(url + "/search", json=phone, headers=auth).json()["items"]
        assert row["phone"] == "139****0002"
        assert other.post(path + "/phone", headers=auth).json() == phone
        assert not other.get(url + "?valid=true").json()["items"]
        body = dict(stage="已联系", staff="演练顾问", revision=2, valid=True)
        assert other.put(path, json=body, headers=auth).is_success
        assert other.put(path, json=body | dict(revision=3, stage="报价"), headers=auth).is_success
        history = other.get(path + "/history").json()["items"]
        assert [item["stage"] for item in history] == ["报价", "已联系"]
        assert assign(None, 4).is_success
        assert not other.post(url + "/search", json=phone, headers=auth).json()["items"]
        assert other.get(path + "/history").status_code == 404
        assert other.put(path, json=body, headers=auth).status_code == 404
        assert other.post(path + "/phone", headers=auth).status_code == 404
    with client.app.state.engine.connect() as conn:
        for token in conn.scalars(select(db.follow.c.details)):
            assert body["staff"] not in token
    assert contact["phone"] not in client.get(ROOT + "/settings/audit").text


def test_advertiser_scope(growth):
    client, headers, plans = growth
    content = sheet(client, ["2025-09-20", "本地一", 10, 4, 2, 1])
    client.post(BASE + "/spend", content=content, headers=headers).raise_for_status()
    video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
    for ids in ([], [video["ip_id"]]):
        account, password = member(client, headers, "advertiser", ids)
        with TestClient(create_app(client.app.state.settings)) as other:
            auth = login(other, password, account["username"])
            report = other.get(BASE + "/campaigns" + PERIOD).json()
            assert bool(report["plans"]) == bool(ids) == bool(report["videos"])
            assert bool(other.get(BASE + "/spend" + PERIOD + "&batches=true").json()["items"]) == bool(ids)
            if not ids:
                edit = dict(area="杭州", budget=10, status="ended", expected_revision=1,
                            starts="2025-09-20", ends="2025-10-01")
                assert other.put(BASE + "/campaigns/" + plans[0], headers=auth, json=edit).status_code == 404
                assert other.post(BASE + "/spend", headers=auth, content=content).status_code == 422


def test_frozen_sources_and_dimensions(growth):
    client, auth, plans = growth
    url = BASE + "/leads"
    body = dict(name="模拟客户", phone="13900000003", source="视频", campaign_id=plans[0], day="2025-09-21")
    lead = client.post(url, headers=auth, json=body).json()
    sale = dict(stage="签约", staff="演练", revision=1, valid=True, amount="1.00", designer="甲", signed_on="2025-09-22")
    assert client.put(url + "/" + lead["id"], headers=auth, json=sale).is_success
    for day in ["2025-09-20", "2025-09-22"]:
        assert client.post(url, headers=auth, json=body | dict(day=day, campaign_id=plans[1])).is_success
    content = sheet(client, ["2025-09-20", "本地一", 1.23, 100, 10, 1])
    assert client.post(BASE + "/spend", content=content, headers=auth).is_success
    for model in ("first", "last"):
        for dim in ("video", "ip", "account", "campaign"):
            report = client.get(BASE + "/attribution" + PERIOD + "&model=" + model + "&dimension=" + dim).json()
            item, = report["items"]
            assert item["deals"] == 1 and item["lead_cost"] == "1.23" and item[dim + "_id"]
            assert "acquisition_cost" not in item
            if dim == "campaign":
                assert item["campaign_id"] == plans[0]


def test_concurrent_spend_has_one_batch(growth):
    from concurrent.futures import ThreadPoolExecutor
    client, auth, _ = growth
    content = sheet(client, ["2025-09-20", "本地一", 5, 10, 5, 0])
    def send(_):
        return client.post(BASE + "/spend", headers=auth, content=content).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send, range(2))) == [200, 409]
    assert len(client.get(BASE + "/spend" + PERIOD + "&batches=true").json()["items"]) == 1


def test_legacy_ledger_upgrade(growth):
    from alembic import command
    from alembic.config import Config
    from seeds.rehearsal import BACKEND

    client, auth, plans = growth
    data = sheet(client, ["2025-09-20", "本地一", 19.99, 21, 2, 1])
    assert client.post(BASE + "/spend", content=data, headers=auth).is_success
    body = dict(name="历史样本", phone="13900000004", source="表单", campaign_id=plans[0], day="2025-09-21")
    key = client.post(BASE + "/leads", headers=auth, json=body).json()["id"]
    path = BASE + "/leads/" + key
    sale = dict(stage="签约", staff="顾问", revision=1, valid=True, amount="1.00", designer="甲", signed_on="2025-09-22")
    assert client.put(path, headers=auth, json=sale).is_success
    with client.app.state.engine.begin() as conn:
        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "migrations"))
        config.attributes["connection"] = conn
        command.downgrade(config, "20261215_leads")
        command.upgrade(config, "head")
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()
    line, = client.get(BASE + "/spend" + PERIOD).json()["items"]
    assert line["cost"] == "19.99" and line["batch_id"] is None and line["row_no"] is None
    assert not client.get(path + "/history").json()["items"]
    report = client.get(BASE + "/attribution" + PERIOD + "&model=last").json()
    assert report["total"]["deals"] == 1
