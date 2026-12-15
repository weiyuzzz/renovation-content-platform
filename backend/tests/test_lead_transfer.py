from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from app.main import create_app
from app.persistence import tables as db
from test_growth import BASE, PERIOD, growth, login, member, sheet

URL = BASE + "/leads"
IMPORT = URL + "/import"
EXPORT = URL + "/export"
ROW = [13900000041, "演练甲", None, None, "表单", "2025-09-20", "本地一", "模拟事件-1"]


def workbook(client, *rows):
    book = load_workbook(BytesIO(client.get(URL + "/template").content))
    for row in rows:
        book.active.append(row)
    raw = BytesIO()
    book.save(raw)
    return raw.getvalue()


def preview(client, auth, data):
    response = client.post(IMPORT + "/preflight", content=data, headers=auth)
    response.raise_for_status()
    assert str(ROW[0]) not in response.text and ROW[1] not in response.text
    return response.json()


def commit(client, auth, data, check):
    return client.post(IMPORT, content=data, headers=auth | {"X-Preview-Hash": check["preview_hash"]})


def test_import_replay_change_and_merge(growth):
    client, auth, plans = growth
    second = [*ROW[:6], "本地二", "模拟事件-2"]
    data = workbook(client, ROW, ROW, second)
    check = preview(client, auth, data)
    assert not check["errors"] and not client.get(URL).json()["items"]
    assert client.post(IMPORT, headers=auth, content=data).status_code == 409
    assert commit(client, auth, data, check).json() == {"created": 1, "merged": 1, "skipped": 1}
    assert commit(client, auth, data, check).status_code == 409
    replay = workbook(client, second, ROW)
    assert commit(client, auth, replay, preview(client, auth, replay)).json()["skipped"] == 2
    row, = client.get(URL).json()["items"]
    assert [t["campaign_id"] for t in row["touches"]] == plans
    changed = workbook(client, [*ROW[:6], "本地二", ROW[-1]])
    assert preview(client, auth, changed)["errors"][0]["row"] == 2
    with client.app.state.engine.connect() as conn:
        refs = conn.execute(select(db.external_ref).where(db.external_ref.c.provider == "lead_xlsx")).all()
        assert {r.internal_id for r in refs} == {t["id"] for t in row["touches"]}
        assert ROW[-1] not in str(refs) and str(ROW[0]) not in str(refs)


def test_invalid_rows_stale_file_and_atomic_import(growth):
    client, auth, plans = growth
    data = workbook(client, ROW, ["=1+1", *ROW[1:]], [100, *ROW[1:]],
                    [*ROW[:6], "未知", "a"], [*ROW[:5], "2024-09-01", "本地一", "b"])
    check = preview(client, auth, data)
    assert [e["row"] for e in check["errors"]] == [3, 4, 5, 6]
    assert commit(client, auth, data, check).status_code == 422
    good = workbook(client, ROW)
    check = preview(client, auth, good)
    assert commit(client, auth, workbook(client, [*ROW[:-1], "c"]), check).status_code == 409
    assert not client.get(URL).json()["items"]
    contact = dict(phone=str(ROW[0]), name="原客户", day=ROW[5], source="视频", campaign_id=plans[0])
    client.post(URL, json=contact, headers=auth).raise_for_status()
    assert commit(client, auth, good, check).status_code == 409
    assert commit(client, auth, good, preview(client, auth, good)).json()["merged"] == 1
    assert client.get(URL).json()["items"][0]["name"] == "原客户"


def test_masked_export_and_recheck(growth):
    client, auth, plans = growth
    data = workbook(client, ROW)
    commit(client, auth, data, preview(client, auth, data)).raise_for_status()
    row, = client.get(URL).json()["items"]
    selection = {"ids": [row["id"]]}
    def ticket():
        return client.post(EXPORT + "/preview", json=selection, headers=auth).json()["ticket"]
    body = dict(**selection, ticket=ticket(), confirmed=True)
    assert client.post(EXPORT, json=body).status_code == 403
    assert client.post(EXPORT, json=body | dict(confirmed=False), headers=auth).status_code == 409
    assert client.post(EXPORT, json=body | dict(ids=plans), headers=auth).status_code == 409
    change = dict(revision=1, valid=True, stage="已联系", staff="模拟顾问")
    client.put(URL + "/" + row["id"], headers=auth, json=change).raise_for_status()
    assert client.post(EXPORT, json=body, headers=auth).status_code == 409
    report = client.post(EXPORT, json=body | dict(ticket=ticket()), headers=auth)
    report.raise_for_status()
    assert "no-store" in report.headers["cache-control"]
    assert list(load_workbook(BytesIO(report.content)).active.values) == [
        ("脱敏手机号", "跟进阶段", "有效线索"), ("139****0041", "已联系", "是")]
    with client.app.state.engine.connect() as conn:
        logs = conn.execute(select(db.audit).where(db.audit.c.action.in_(["lead.export_masked", "lead.import"]))).all()
        assert len(logs) == 2 and ROW[1] not in str(logs) and str(ROW[0]) not in str(logs)


def test_import_scope_and_export_roles(growth):
    client, auth, plans = growth
    video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
    data = workbook(client, ROW)
    commit(client, auth, data, preview(client, auth, data)).raise_for_status()
    row, = client.get(URL).json()["items"]
    mixed = workbook(client, [13900000042, *ROW[1:-1], "new"], ROW)
    for role in ["lead_staff", "owner"]:
        account, password = member(client, auth, role, [video["ip_id"]])
        with TestClient(create_app(client.app.state.settings)) as other:
            headers = login(other, password, account["username"])
            assert other.post(EXPORT + "/preview", headers=headers, json={"ids": [row["id"]]}).status_code == 403
            if role == "lead_staff":
                check = preview(other, headers, mixed)
                assert [e["row"] for e in check["errors"]] == [3]
                assert commit(other, headers, mixed, check).status_code == 422
                assert not other.get(URL).json()["items"]
                assert other.get(BASE + "/scripts/" + video["script_id"] + "/deals?model=last").status_code == 403
            else:
                assert other.get(BASE + "/scripts/" + video["script_id"] + "/deals?model=last").status_code == 403
                assert other.post(IMPORT + "/preflight", headers=headers, content=data).status_code == 403


def test_trend_exact_threshold_and_missing(growth):
    client, auth, _ = growth
    data = sheet(client, ["2025-09-20", "本地一", 10, 10, 5, 2],
                 ["2025-09-20", "本地二", 20.01, 10, 5, 1],
                 ["2025-09-21", "本地一", 0, 0, 0, 0])
    client.post(BASE + "/spend", content=data, headers=auth).raise_for_status()
    url = BASE + "/campaigns" + PERIOD
    assert client.get(url + "&form_limit=0").status_code == 422
    assert client.get(url).json()["trend"][19]["alert"] is None
    trend = client.get(url + "&form_limit=10.00").json()["trend"]
    assert len(trend) == 30 and trend[0]["cost"] is None
    assert trend[19]["form_cost"] == "10.00" and trend[19]["alert"] is True
    assert trend[20]["cost"] == "0.00" and trend[20]["alert"] is None and trend[20]["form_cost"] is None


def test_cohort_and_script_deals(growth):
    client, auth, plans = growth
    video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
    data = workbook(client, ROW, [*ROW[:6], "本地二", "new"])
    commit(client, auth, data, preview(client, auth, data)).raise_for_status()
    row, = client.get(URL).json()["items"]
    sale = dict(stage="签约", staff="顾问", valid=True, revision=2, designer="设计", amount="200", signed_on="2025-09-23")
    client.put(URL + "/" + row["id"], headers=auth, json=sale).raise_for_status()
    extra = workbook(client, [*ROW[:5], "2025-09-22", "本地一", "late"])
    commit(client, auth, extra, preview(client, auth, extra)).raise_for_status()
    for model, plan in [("first", "本地一"), ("last", "本地二")]:
        url = BASE + "/scripts/" + video["script_id"] + "/deals?model=" + model
        deal, = client.get(url).json()["items"]
        assert deal["plan"] == plan and deal["lead_id"] == row["id"]
        assert deal["video_id"] == video["id"] and deal["version_no"] == video["version_no"]
        summary = BASE + "/attribution" + PERIOD + "&model=" + model
        assert client.get(summary).json()["funnel"]["signed_percent"] == "100.00"
        later = client.get(summary.replace("09-01", "09-21")).json()
        assert later["total"]["deals"] == 1 and later["funnel"]["signed"] == 0
        assert later["funnel"]["valid_percent"] is None and later["funnel"]["signed_percent"] is None


def test_concurrent_import_and_single_use_export(growth):
    from concurrent.futures import ThreadPoolExecutor

    client, auth, _ = growth
    raw = workbook(client, ROW)
    check = preview(client, auth, raw)
    with ThreadPoolExecutor(max_workers=2) as pool:
        imports = pool.map(lambda _: commit(client, auth, raw, check).status_code, range(2))
        assert sorted(imports) == [200, 409]
        row, = client.get(URL).json()["items"]
        assert len(row["touches"]) == 1
        selection = {"ids": [row["id"]]}
        ticket = client.post(EXPORT + "/preview", json=selection, headers=auth).json()["ticket"]
        body = dict(**selection, ticket=ticket, confirmed=True)
        downloads = pool.map(lambda _: client.post(EXPORT, json=body, headers=auth).status_code, range(2))
        assert sorted(downloads) == [200, 409]


def test_batch_limit_and_same_phone(growth):
    client, auth, _ = growth
    rows = [[*ROW[:-1], "event-" + str(i)] for i in range(501)]
    over = workbook(client, *rows)
    assert client.post(IMPORT + "/preflight", headers=auth, content=over).status_code == 422
    raw = workbook(client, *rows[:500])
    check = preview(client, auth, raw)
    assert commit(client, auth, raw, check).json() == dict(created=1, merged=499, skipped=0)
    assert preview(client, auth, raw)["skipped"] == 500
    row, = client.get(URL).json()["items"]
    assert len(row["touches"]) == 500
