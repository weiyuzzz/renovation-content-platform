from sqlalchemy import select, func
from app.persistence import tables as db
from test_account_workspace import workspace, login, ROOT

LAB = ROOT + "/growth/connections"


def test_trial_contract(workspace):
    client, password = workspace
    headers = login(client, password)
    assert client.get("/api/v1/runtime").json()["connections"]
    assert client.post(LAB + "/demo", json={"confirmed": True}).status_code == 403
    for replay in [False, True]:
        result = client.post(LAB + "/demo", headers=headers, json={"confirmed": True})
        assert result.status_code == 200, result.text
        assert result.json()["replayed"] is replay
    with client.app.state.engine.connect() as conn:
        for table, count in [(db.script, 1), (db.video, 1), (db.metric, 3), (db.campaign, 1), (db.lead, 1)]:
            assert conn.scalar(select(func.count()).select_from(table)) == count
    assert client.get(LAB).json()["script_id"] == result.json()["script_id"]


def confirm(client, headers, ticket):
    return client.post(LAB + "/apply", headers=headers, json=dict(ticket=ticket, confirmed=True))


def test_drafts_stale_and_duplicate(workspace):
    client, password = workspace
    headers = login(client, password)
    url = LAB + "/feishu/preview"
    raw = "记录ID,IP标准名,标题,主体内容\nr1,演练 IP 1,标题测试,仅用于测试"
    def check(text):
        return client.post(url, content=text.encode(), headers=headers).json()
    assert check(raw + "\nr2,未知,测试,内容")["blocked"]
    preview = check(raw)
    assert preview["ready"] == 1
    assert not client.get(ROOT + "/scripts").json()["items"]
    assert confirm(client, headers, "invalid").status_code == 409
    assert confirm(client, headers, preview["ticket"]).json() == {"created": 1}
    assert confirm(client, headers, preview["ticket"]).status_code == 409
    assert check(raw)["items"][0]["status"] == "skipped"
    assert check(raw + "修改")["items"][0]["status"] == "conflict"
    assert "标题测试" not in client.get(LAB).text
    ticket = check(raw.replace("r1,", "r2,"))["ticket"]
    assert confirm(client, login(client, password), ticket).status_code == 403


def test_douyin_protect_snapshots(workspace):
    client, password = workspace
    headers = login(client, password)
    client.post(LAB + "/demo", headers=headers, json={"confirmed": True}).raise_for_status()
    with client.app.state.engine.begin() as conn:
        conn.execute(db.metric.delete().where(db.metric.c.milestone == 1))
    def preview(*rows):
        raw = "抖音号,作品ID,采集时间,播放量,点赞数,评论数\n" + "\n".join(rows)
        return client.post(LAB + "/douyin/preview", headers=headers, content=raw.encode()).json()
    sample = "mock-account,mock-video,2025-09-21 10:00,0,0,0"
    assert preview(sample, sample)["blocked"]
    assert preview(sample, sample.replace(",0,0,0", ",-1,0,0"))["ticket"] is None
    r = preview(sample, sample.replace("21 ", "23 "), sample.replace("21 ", "22 "), sample.replace("mock-", "other-"))
    assert [item["status"] for item in r["items"]] == ["ready", "exists", "outside", "unmatched"]
    assert confirm(client, headers, r["ticket"]).json()["created"] == 1
    assert preview(sample)["ticket"] is None
    with client.app.state.engine.connect() as conn:
        assert conn.execute(select(db.metric.c.views, db.metric.c.source).where(
            db.metric.c.milestone == 1)).one() == (0, "trial_file")
        assert conn.scalar(select(db.metric.c.views).where(db.metric.c.milestone == 3)) == 300


def test_permissions_and_isolation(workspace):
    from app.main import create_app
    from app.core.config import Settings
    from test_growth import member
    for env in ("production", "staging", "testing", "development"):
        app = create_app(Settings(environment=env, check_database=False))
        assert not any("/connections" in path for path in app.openapi()["paths"])
    client, password = workspace
    assert client.get(LAB).status_code == 401
    headers = login(client, password)
    member_data, secret = member(client, headers, "owner", [])
    other = login(client, secret, member_data["username"])
    assert client.get(LAB).status_code == 403
    assert client.get(LAB + "/douyin/template").status_code == 403
    assert client.post(LAB + "/feishu/preview?mode=online", headers=other).status_code == 403
    assert client.post(LAB + "/demo", headers=other, json={"confirmed": True}).status_code == 403


def test_reader_contracts_without_network(workspace, monkeypatch):
    from app.external import trial_readers as readers
    client, password = workspace
    headers = login(client, password)
    client.app.state.trial_credentials = readers.Credentials(_env_prefix="EMPTY_TEST_")
    def read(provider):
        return client.post(LAB + f"/{provider}/preview?mode=online", headers=headers)
    assert read("douyin").status_code == 409
    client.app.state.trial_credentials = readers.Credentials(
        feishu_app_id="id", feishu_app_secret="private", feishu_app_token="app", feishu_table_id="tbl",
        douyin_open_id="account", douyin_access_token="private", douyin_handle="test")
    calls = []
    def fake(req):
        calls.append(req.host)
        if req.host == "open.douyin.com":
            assert req.get_method() == "GET"
            return {"data": {"error_code": 0, "list": [{"item_id": "v1", "statistics": {"play_count": 17}}]}}
        if req.get_method() == "POST":
            return dict(code=0, tenant_access_token="private")
        return dict(code=0, data=dict(has_more=True, items=[dict(record_id="r1", fields={
            "标题": [{"text": "稿件"}], "IP标准名": "演练 IP 1", "主体内容": "正文"})]))
    monkeypatch.setattr(readers, "fetch", fake)
    assert "17 次播放" in read("douyin").text
    data = read("feishu").json()
    assert data["more"] and data["ready"] == 1
    assert calls == ["open.douyin.com", "open.feishu.cn", "open.feishu.cn"]
    assert confirm(client, headers, data["ticket"]).status_code == 200
    monkeypatch.setattr(readers, "fetch", lambda req: {"code": 999, "msg": "private"})
    result = read("feishu")
    assert result.status_code == 502 and "private" not in result.text + client.get(LAB).text


def test_xlsx_and_upload_limits(workspace):
    from io import BytesIO
    from openpyxl import Workbook
    client, password = workspace
    headers = login(client, password)
    url = LAB + "/douyin"
    columns = client.get(url + "/template").content.decode("utf-8-sig").strip().split(",")
    def upload(raw):
        return client.post(url + "/preview", headers=headers, content=raw)
    assert upload(b"x"*1_000_001).status_code == 413
    assert upload(b"PKbad").status_code == 422
    for key, expected in [("0001", 200), (1234, 422), ("=2+3", 422)]:
        out, book = BytesIO(), Workbook()
        book.active.append(columns)
        book.active.append(["abc", key, "2025-09-21 12:00", 123])
        book.save(out)
        assert upload(out.getvalue()).status_code == expected


def test_demo_rollback(workspace, monkeypatch):
    from app.services import leads
    from app.services.common import DomainError
    client, password = workspace
    headers = login(client, password)
    def fail(*args):
        raise DomainError(409, "TEST_ROLLBACK", "模拟签约失败")
    monkeypatch.setattr(leads, "follow", fail)
    assert client.post(LAB + "/demo", headers=headers, json={"confirmed": True}).status_code == 409
    with client.app.state.engine.connect() as conn:
        for table in (db.script, db.metric, db.video, db.campaign, db.lead):
            assert not conn.scalar(select(table.c.id))
    assert client.get(LAB).json()["logs"][0]["after_json"]["code"] == "TEST_ROLLBACK"
