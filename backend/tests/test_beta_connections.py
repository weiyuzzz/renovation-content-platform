from concurrent.futures import ThreadPoolExecutor
from threading import Event
from urllib.parse import parse_qsl, urlsplit

import pytest
from sqlalchemy import func, select

from app.external import trial_readers as readers
from app.persistence import tables as db
from app.services import trial_sessions
from test_account_workspace import workspace, login, ROOT
from test_connection_trial import LAB, confirm


def begin(client, headers, provider="feishu", simulate=True):
    response = client.post(f"{LAB}/{provider}/authorize", headers=headers, json=dict(simulate=simulate))
    assert response.status_code == 200, response.text
    url = urlsplit(response.json()["url"])
    if simulate:
        assert not url.netloc and url.path == f"/connections/callback/{provider}"
    return dict(parse_qsl(url.query))


def test_session_scope_expiry_and_replay(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    monkeypatch.setattr(readers, "fetch", lambda *_: pytest.fail("unexpected network"))
    url = LAB + "/feishu/complete"
    assert client.post(LAB + "/feishu/authorize", headers=headers, json=dict(simulate=False)).status_code == 409
    body = begin(client, headers)
    assert client.post(url, json=body).status_code == 403
    assert client.post(LAB + "/douyin/complete", headers=headers, json=body).status_code == 409
    headers = login(client, password)
    assert client.post(url, headers=headers, json=body).status_code == 409
    clock = trial_sessions.monotonic()
    monkeypatch.setattr(trial_sessions, "monotonic", lambda: clock)
    body = begin(client, headers)
    clock += 301
    assert client.post(url, headers=headers, json=body).status_code == 409
    body = begin(client, headers)
    assert client.post(url, headers=headers, json=body).json() == dict(mode="mock")
    assert client.post(url, headers=headers, json=body).status_code == 409
    assert client.post(LAB + "/feishu/preview?mode=online", headers=headers).status_code == 409
    assert client.post(LAB + "/feishu/preview?mode=mock&failure=always", headers=headers).status_code == 503
    status = client.get(LAB).json()
    assert status["logs"][0]["after_json"] == dict(code="TRANSIENT", attempts=3)
    assert status["health"]["failures"] >= 1
    result = client.post(LAB + "/feishu/preview?mode=mock&failure=once", headers=headers).json()
    assert result["attempts"] == 2 and result["ready"] == 1
    clock += 1801
    assert client.get(LAB).json()["channels"]["feishu"]["mode"] == "expired"
    assert confirm(client, headers, result["ticket"]).status_code == 409


@pytest.mark.parametrize("provider", ["feishu", "douyin"])
def test_oauth_contract(workspace, monkeypatch, provider):
    client, password = workspace
    headers = login(client, password)
    state = client.app.state
    state.trial_origin = "http://127.0.0.1:15152"
    state.trial_credentials = readers.Credentials(
        feishu_app_id="id", feishu_app_secret="private", feishu_app_token="app", feishu_table_id="tbl",
        douyin_client_key="key", douyin_client_secret="private", douyin_handle="demo")
    url = LAB + "/" + provider
    query = begin(client, headers, provider, False)
    assert query["redirect_uri"] == state.trial_origin + "/connections/callback/" + provider
    assert "private" not in str(query)
    calls = []

    def fake(req):
        calls.append(req.get_method())
        if req.data:
            assert b"private" in req.data and b"one-use" in req.data
            if provider == "douyin":
                return dict(data=dict(error_code=0, access_token="hidden", open_id="secret", expires_in=800))
            return dict(code=0, access_token="hidden", expires_in=7200)
        assert "hidden" in str(req.headers)
        if provider == "douyin":
            return {"data": {"error_code": 0, "list": [{"item_id": "v1", "statistics": {"play_count": 17}}]}}
        return dict(code=0, data=dict(items=[dict(record_id="r1", fields={
            "标题": "稿件", "IP标准名": "演练 IP 1", "主体内容": "正文"})]))

    monkeypatch.setattr(readers, "fetch", fake)
    body = dict(state=query["state"], code="one-use")
    assert client.post(url + "/complete", headers=headers, json=body).json() == dict(mode="oauth")
    result = client.post(url + "/preview?mode=online", headers=headers)
    assert result.status_code == 200
    assert client.post(url + "/disconnect", headers=headers, json=dict(confirmed=True)).status_code == 200
    assert client.post(url + "/preview?mode=online", headers=headers).status_code == 409
    if provider == "feishu":
        assert confirm(client, headers, result.json()["ticket"]).status_code == 409
    assert calls == ["POST", "GET"]
    for secret in ("one-use", "private", "hidden", query["state"]):
        assert secret not in result.text + client.get(LAB).text


def test_disconnect_during_sync(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    url = LAB + "/douyin"
    entered, release = Event(), Event()
    original = trial_sessions.sample

    def delayed(*args):
        entered.set()
        assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(trial_sessions, "sample", delayed)
    body = begin(client, headers, "douyin")
    assert client.post(url + "/complete", json=body, headers=headers).status_code == 200
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(client.post, url + "/preview?mode=mock", headers=headers)
        assert entered.wait(10)
        try:
            assert client.get(LAB).json()["channels"]["douyin"]["busy"]
            assert client.post(url + "/preview?mode=mock", headers=headers).json()["error"]["code"] == "BUSY"
            assert client.post(url + "/disconnect", headers=headers, json=dict(confirmed=True)).status_code == 200
        finally:
            release.set()
        assert task.result().json()["error"]["code"] == "AUTH_CHANGED"


def test_synthetic_events(workspace):
    client, password = workspace
    headers = login(client, password)

    def send(scenario):
        return client.post(LAB + "/wecom/events", headers=headers, json=dict(scenario=scenario, confirmed=True))

    assert send("first").status_code == 409
    assert client.post(LAB + "/demo", headers=headers, json=dict(confirmed=True)).status_code == 200
    assert send("return").status_code == 409
    assert send("missing").status_code == 422
    assert send("first").json() == dict(result="created")
    assert send("first").json() == dict(result="replayed")
    assert send("conflict").json()["error"]["code"] == "EVENT_CONFLICT"
    assert send("return").json() == dict(result="merged")
    assert send("return").json() == dict(result="replayed")
    with client.app.state.engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(db.lead)) == 2
        assert conn.scalar(select(func.count()).select_from(db.touch)) == 3
    assert "1390000" not in client.get(LAB).text


def test_declined_and_failed_exchange_never_retry_or_log_secret(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    state = client.app.state
    state.trial_origin = "http://127.0.0.1:15152"
    state.trial_credentials = readers.Credentials(
        feishu_app_id="id", feishu_app_secret="private", feishu_app_token="app", feishu_table_id="tbl",
        feishu_oauth_only=True)
    calls = []

    def denied(req):
        calls.append(req.host)
        raise TimeoutError("sensitive")

    monkeypatch.setattr(readers, "fetch", denied)
    url = LAB + "/feishu"
    assert client.post(url + "/preview?mode=online", headers=headers).status_code == 409
    for code, expected in [("", 422), ("sensitive", 502)]:
        query = begin(client, headers, simulate=False)
        body = dict(state=query["state"], code=code)
        response = client.post(url + "/complete", headers=headers, json=body)
        assert response.status_code == expected
        assert "sensitive" not in response.text + client.get(LAB).text
        assert client.post(url + "/complete", headers=headers, json=body).status_code == 409
    assert calls == ["open.feishu.cn"]
    assert client.post(url + "/preview?mode=online", headers=headers).status_code == 409


def test_network_retry_and_logout(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    state = client.app.state
    state.trial_credentials = readers.Credentials(
        douyin_open_id="test", douyin_access_token="private", douyin_handle="demo")
    calls = []

    def temporary(req):
        calls.append(req.get_method())
        if len(calls) < 3:
            raise TimeoutError()
        return {"data": {"error_code": 0, "list": [{"item_id": "v1", "statistics": {"play_count": 17}}]}}

    monkeypatch.setattr(readers, "fetch", temporary)
    assert client.post(LAB + "/douyin/preview?mode=online", headers=headers).json()["attempts"] == 3
    assert calls == ["GET"] * 3
    body = begin(client, headers)
    assert client.post(LAB + "/feishu/complete", headers=headers, json=body).status_code == 200
    result = client.post(LAB + "/feishu/preview?mode=mock", headers=headers).json()
    assert confirm(client, headers, result["ticket"]).status_code == 200
    assert confirm(client, headers, result["ticket"]).status_code == 409
    assert client.post(ROOT + "/auth/logout", headers=headers).status_code == 204
    assert not state.trial_sessions.channels
