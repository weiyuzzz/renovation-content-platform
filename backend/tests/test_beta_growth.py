from datetime import datetime
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from app.index_reminders import backfill
from app.main import create_app
from app.persistence import tables as db
from app.services import leads
from test_growth import BASE, PERIOD, growth, login, member, sheet

LEADS = BASE + "/leads"
PERF = BASE + "/performance"
SPEND = BASE + "/spend"
REPORT = BASE + "/campaigns"
RANGE = dict(start="2025-09-01", end="2025-09-30", model="last")
CHANGE = dict(cost="1000.01", forms=0, impressions=300, clicks=10,
              confirmed=True, reason="报表修订", expected_revision=0)
SALE = dict(stage="签约", staff="销售", valid=True, amount="8100.15", designer="设计", signed_on="2025-09-25")


def lead(client, auth, plan, number=1):
    data = dict(name="不可导出客户", phone=f"1390000{number:04}", source="表单", campaign_id=plan, day="2025-09-20")
    return LEADS + "/" + client.post(LEADS, headers=auth, json=data).json()["id"]


def expense(client, auth):
    data = sheet(client, ["2025-09-20", "本地一", 799.99, 100, 10, 4])
    assert client.post(SPEND, content=data, headers=auth).is_success
    row, = client.get(SPEND + PERIOD).json()["items"]
    return SPEND + "/" + row["id"] + "/corrections"


def test_budget_and_correction_consistency(growth):
    client, auth, _ = growth
    path = expense(client, auth)
    query = REPORT + "?start=2025-09-21&end=2025-09-21&budget_pct=80&alerts_only=true"
    assert client.get(query).json()["budget_alerts"] == 0
    assert client.post(path, json=CHANGE).status_code == 403
    for invalid in ({"confirmed": False}, {"clicks": 301}, {"cost": -1}, {"cost": "3.001"}):
        assert client.post(path, json=CHANGE | invalid, headers=auth).status_code == 422
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: client.post(path, json=CHANGE, headers=auth).status_code, range(2))) == [200, 409]
    data = client.get(query).json()
    item, = data["plans"]
    assert data["budget_alerts"] == 1 and item["remaining"] == "-0.01"
    assert item["cost"] == "0.00" and item["lifetime_cost"] == "1000.01"
    for url in [REPORT + PERIOD, BASE + "/attribution" + PERIOD + "&model=last"]:
        assert client.get(url).json()["total"]["cost"] == "1000.01"
    for url in [SPEND + PERIOD, SPEND + PERIOD + "&batches=true"]:
        item, = client.get(url).json()["items"]
        assert item["cost"] == "1000.01" and item["form_cost"] is None
    assert client.post(path, json=CHANGE | dict(expected_revision=1, cost="800"), headers=auth).is_success
    history = client.get(path).json()
    assert history["original"]["cost"] == "799.99"
    assert [r["cost"] for r in history["items"]] == ["800.00", "1000.01"]
    assert client.get(query).json()["budget_alerts"] == 1
    assert client.get(REPORT + PERIOD).json()["budget_alerts"] == 0
    with client.app.state.engine.connect() as conn:
        assert str(conn.scalar(select(db.spend.c.cost))) == "799.99"
        assert len(conn.execute(select(db.audit).where(db.audit.c.action == "spend.correct")).all()) == 2


def test_due_times_and_visibility(growth, monkeypatch):
    client, auth, plans = growth

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls(2025, 9, 23, 15, 30, tzinfo=tz)

    monkeypatch.setattr(leads, "datetime", Clock)
    paths = []
    for index, when in enumerate(["2025-09-23T15:29:59Z", "2025-09-23T23:45:00+08:00",
                                  "2025-09-24T00:00:00+08:00", None, "2025-09-01T10:00:00Z"]):
        path = lead(client, auth, plans[0], index)
        paths.append(path)
        data = dict(valid=False, stage="流失" if index == 4 else "已联系", staff="顾问", revision=1, next_at=when)
        assert client.put(path, headers=auth, json=data).is_success
    stats = client.get(LEADS).json()["reminders"]
    assert stats == dict(overdue=1, today=1, later=1, unset=1, pending=0)
    for index, status in enumerate(["overdue", "today", "later", "unset"]):
        row, = client.get(LEADS + "?reminder=" + status).json()["items"]
        assert paths[index].endswith(row["id"]) and row["reminder"] == status
    assert not client.post(LEADS + "/search?reminder=later", headers=auth, json={"phone":"13900000000"}).json()["items"]
    ip = client.get(REPORT + PERIOD).json()["videos"][0]["ip_id"]
    staff, password = member(client, auth, "lead_staff", [ip])
    with TestClient(create_app(client.app.state.settings)) as other:
        login(other, password, staff["username"])
        assert sum(other.get(LEADS).json()["reminders"].values()) == 0
        assert client.put(paths[0]+"/assignment", headers=auth, json=dict(assignee_id=staff["id"], revision=2)).is_success
        assert other.get(LEADS).json()["reminders"]["overdue"] == 1
        assert client.put(paths[0]+"/assignment", headers=auth, json=dict(assignee_id=None, revision=3)).is_success
        assert sum(other.get(LEADS).json()["reminders"].values()) == 0


def test_sales_snapshot_and_owner_export(growth):
    client, auth, plans = growth
    url = expense(client, auth)
    path = lead(client, auth, plans[0])
    ip = client.get(REPORT + PERIOD).json()["videos"][0]["ip_id"]
    staff, _ = member(client, auth, "lead_staff", [ip])
    user, password = member(client, auth, "owner", [])
    assert client.put(path + "/assignment", headers=auth, json=dict(assignee_id=staff["id"], revision=1)).is_success
    assert client.put(path, headers=auth, json=SALE | dict(revision=2)).is_success
    assert client.put(path + "/assignment", headers=auth, json=dict(assignee_id=None, revision=3)).is_success
    result = client.get(PERF + PERIOD).json()
    assert "total" not in result and result["people"][0]["label"].startswith(staff["display_name"])
    assert client.post(PERF + "/preview", headers=auth, json=RANGE).status_code == 403
    with TestClient(create_app(client.app.state.settings)) as owner:
        h = login(owner, password, user["username"])
        assert owner.post(url, headers=h, json=CHANGE).status_code == 403
        report = owner.get(PERF + PERIOD).json()
        assert report["current"] == dict(deals=1, amount="8100.15", average="8100.15")
        assert report["total"]["acquisition_cost"] == "799.99"
        assert report["total"]["form_cost"] == "200.00"
        assert owner.get(PERF+"?start=2025-10-01&end=2025-10-30").json()["previous"] == report["current"]

        def preview():
            ticket = owner.post(PERF + "/preview", headers=h, json=RANGE).json()["ticket"]
            return RANGE | dict(ticket=ticket, confirmed=True)

        def export(body):
            return owner.post(PERF + "/export", headers=h, json=body)

        old = preview()
        assert client.post(url, json=CHANGE, headers=auth).is_success
        assert export(old).status_code == 409
        body = preview()
        assert export(body | dict(confirmed=False)).status_code == 409
        assert export(body | dict(model="first")).status_code == 409
        response = export(body)
        book = load_workbook(BytesIO(response.content))
        assert book.sheetnames == ["经营概览", "签约业绩", "IP归因"]
        assert book.active["K2"].value == "1000.01" and book.active["F2"].value is None
        assert all(cell.data_type != "f" and "不可导出客户" not in str(cell.value) and "1390000" not in str(cell.value)
                   for sheet_ in book for row in sheet_ for cell in row)
        assert export(body).status_code == 409


def test_legacy_reminders_upgrade(growth):
    from alembic import command
    from alembic.config import Config
    from seeds.rehearsal import BACKEND

    client, auth, plans = growth
    key = lead(client, auth, plans[0])
    assert client.put(key, headers=auth, json=dict(valid=True, stage="报价", staff="小王", revision=1,
                                                  next_at="2025-09-21T12:00:00+08:00")).is_success
    with client.app.state.engine.begin() as conn:
        cfg = Config(str(BACKEND / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND / "migrations"))
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "20261216_lead_rotation")
        command.upgrade(cfg, "head")
        assert conn.scalar(select(db.lead.c.reminder_pending))
        assert backfill(conn, client.app.state.settings) == 1
        assert backfill(conn, client.app.state.settings) == 0
        assert conn.scalar(select(db.lead.c.due_at)) == datetime(2025, 9, 21, 4)


def test_scoped_access_and_zero_denominators(growth):
    client, auth, _ = growth
    path = expense(client, auth)
    for role in ["lead_staff", "advertiser", "author", "owner"]:
        user, password = member(client, auth, role, [])
        with TestClient(create_app(client.app.state.settings)) as other:
            h = login(other, password, user["username"])
            assert other.post(path, headers=h, json=CHANGE).status_code == 403
            if role == "advertiser":
                assert other.get(path).status_code == 404
                assert other.get(REPORT + PERIOD + "&budget_pct=1").json()["budget_alerts"] == 0
            if role == "lead_staff":
                assert "budget_alerts" not in other.get(REPORT + PERIOD).json()
                assert other.get(REPORT + PERIOD + "&alerts_only=true").status_code == 403
            report = other.get(PERF + PERIOD)
            if role == "owner":
                assert report.json()["total"]["acquisition_cost"] is None
                assert report.json()["current"]["average"] is None
            else:
                assert report.status_code == 403
