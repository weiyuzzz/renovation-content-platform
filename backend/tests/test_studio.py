from datetime import timedelta
import json
from secrets import token_urlsafe
from time import sleep, monotonic

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest
from sqlalchemy import select, update

from app.api.access import now
from app.external.draft_suggestions import Brief, RateLimited
from app.external.model import ChatAdapter
from app.external import openai_chat
from app.main import create_app
from app.persistence import tables as db
from app.services import schedules, trial_sessions
from seeds.rehearsal import prepare
from test_account_workspace import login
from test_assistant import lab
from test_model_usage import model, grant, SIM
from test_trial_worker import channel, configure, connect, result


def test_studio_revision_and_generation(model):
    c, h, path, panel, url = model
    base = panel + "/studio"
    old = c.post(path, headers=h).json()
    assert c.get(base).json()["active"]["revision"] == 0
    template = dict(focus="预算核对", model="gpt-4.1-mini", ending="收藏清单")
    assert c.post(base + "/evaluate", json=template).status_code == 403
    assert c.post(base + "/evaluate", headers=h, json=dict(prompt="text")).status_code == 422
    assert c.post(base + "/evaluate", headers=h, json=dict(timeout=9)).status_code == 422
    report = c.post(base + "/evaluate", headers=h, json=template).json()
    assert len(report["results"]) == 4
    assert all("报价单" in r["sample"] and len(r["quality"]["items"]) >= 4 for r in report["results"])
    assert not c.get(base).json()["history"]
    body = dict(template, revision=0)
    assert c.put(base + "/publish", headers=h, json=body).json() == {"revision": 1}
    assert c.put(base + "/publish", headers=h, json=body).status_code == 409
    assert c.post(path + "/accept", headers=h, json=dict(ticket=old["ticket"], confirmed=True)).status_code == 409
    assert grant(c, h, url).is_success
    preview = c.post(path + SIM, headers=h).json()
    assert preview["template"] == 1 and preview["model"] == template["model"]
    assert "报价单" in preview["fields"]["middle"] and "收藏" in preview["fields"]["ending"]
    assert c.put(base + "/publish", headers=h, json=dict(revision=1)).is_success
    assert [r["revision"] for r in c.get(base).json()["history"]] == [2, 1]


def test_persona_and_quality(model):
    c, h, path, panel, url = model
    key = panel.split("/")[-1]
    def profile(audience):
        with c.app.state.engine.begin() as conn:
            conn.execute(update(db.ip).where(db.ip.c.id == key).values(
                audience=audience, positioning="小户型", must_topics=["待核事项"], avoid_topics=["图纸"]))
        return c.post(panel + "/studio/evaluate", headers=h, json={}).json()["results"][-1]
    child = profile("亲子家庭")
    owner = profile("首次装修")
    assert "孩子" in child["sample"] and "第一次装修" in owner["sample"]
    assert "绕行" in owner["sample"]
    failures = [r["label"] for r in owner["quality"]["items"] if not r["passed"]]
    assert "禁谈词" in failures and "必谈词" in failures


def test_provider_http_contract(monkeypatch):
    key = token_urlsafe(24)
    sent = {}
    class Response:
        status = 200
        def read(self, size):
            assert size == 100001
            return openai_chat.ContractFixture().send(sent["body"], 2)
    class Connection:
        def __init__(self, host, timeout):
            assert host == "api.openai.com" and timeout == 2
        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/v1/chat/completions"
            assert headers["Authorization"] == "Bearer " + key
            assert key.encode() not in body
            sent["body"] = body
        def getresponse(self):
            return Response()
        def close(self):
            sent["closed"] = True
    monkeypatch.setattr(openai_chat, "HTTPSConnection", Connection)
    adapter = ChatAdapter(openai_chat.OpenAIChat(SecretStr(key)), 2)
    def generate():
        return adapter.generate(Brief(scene="防水", tone="口语"), model="gpt-4.1-mini")
    raw, usage = generate()
    assert "防水" in raw and usage.prompt_tokens == 120
    assert sent["closed"] and json.loads(sent["body"])["store"] is False
    Response.status = 429
    with pytest.raises(RateLimited):
        generate()
    Response.status = 200
    for bad in (b"x" * 100001, b'{"choices":[{"message":{"refusal":"no"}}]}'):
        monkeypatch.setattr(Response, "read", lambda self, size: bad)
        with pytest.raises(ValueError):
            generate()


def test_restart_and_lease(tmp_path):
    password = token_urlsafe(24)
    config = prepare(tmp_path, password)
    with TestClient(create_app(config)) as c:
        h = login(c, password)
        connect(c, h)
        assert configure(c, h, minutes=15).is_success
        assert result(c)["result"]["count"] == 1
        cookies = dict(c.cookies)
        engine = c.app.state.engine
    with engine.begin() as conn:
        conn.execute(update(db.preflight).values(due_at=now() - timedelta(seconds=10)))
        key = conn.scalar(select(db.preflight.c.id))
    job = trial_sessions.Schedule("mock", 15, key=key)
    assert schedules.claim(engine, job)
    assert not schedules.claim(engine, trial_sessions.Schedule("mock", 15, key=key))
    with engine.begin() as conn:
        conn.execute(update(db.preflight).values(lease_until=now() - timedelta(seconds=1)))
    with TestClient(create_app(config), cookies=cookies) as c:
        assert channel(c)["schedule"]["result"]["count"] == 1
        deadline = monotonic() + 6
        while channel(c)["schedule"]["next_seconds"] < 850 and monotonic() < deadline:
            sleep(0.1)
        assert channel(c)["schedule"]["next_seconds"] > 850
    with engine.begin() as conn:
        conn.execute(update(db.preflight).values(mode="oauth"))
    with TestClient(create_app(config), cookies=cookies) as c:
        assert not channel(c)["schedule"] and channel(c)["saved"]["minutes"] == 15
    with engine.begin() as conn:
        conn.execute(update(db.preflight).values(mode="mock", expires_at=now() - timedelta(minutes=1)))
    with TestClient(create_app(config), cookies=cookies) as c:
        assert not channel(c)["schedule"]
    engine.dispose()
