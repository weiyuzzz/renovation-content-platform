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
            assert other.post(path + "/phone", headers=other_headers).is_success == (role == "lead_staff")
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
