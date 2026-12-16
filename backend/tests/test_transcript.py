from secrets import token_urlsafe
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from app.persistence import tables as db
from app.services.transcript import analyze
from test_account_workspace import ROOT, login, workspace
from test_assistant import lab

TEXT = "为什么墙角又返潮？\n明明做了防水，却还是渗水。实测水位变化 2.5 毫米。请核对验收单。"


@pytest.fixture
def video(lab):
    client, headers, _ = lab
    topic = client.get(ROOT + "/topics").json()["items"][0]
    base = ROOT + "/benchmark/videos/" + topic["video_id"]
    return client, headers, base, dict(target_ip_id=topic["target_ip_id"], authorized=True, text=TEXT)


def test_quotes_and_manual_handoff(video):
    client, headers, base, data = video
    before = client.get(base + "/analyses").json()
    result = client.post(base + "/transcript", headers=headers, json=data).json()
    assert result["count"] == 4
    for card in result["cards"]:
        assert card["quote"] in TEXT
    assert [c["number"] for c in result["cards"]] == [1, 1, 3, 4]
    assert client.get(base + "/analyses").json() == before
    with client.app.state.engine.connect() as conn:
        assert conn.scalar(select(db.audit.c.after_json).where(db.audit.c.action == "assistant.transcript")) == {
            "version": "transcript-v1", "sentences": 4}
    fields = result["fields"]
    assert "2.5" not in str(fields)
    saved = client.post(base + "/analyses", headers=headers, json=dict(fields, target_ip_id=data["target_ip_id"]))
    assert saved.status_code == 201
    url = ROOT + "/benchmark/analyses/" + saved.json()["id"] + "/topics"
    assert client.post(url, headers=headers, json=dict(title="墙角验收要点")).is_success


def test_no_fabricated_evidence():
    result = analyze("先看厨房。\n\n接着看客厅！")
    assert result["count"] == 2
    assert all(c["quote"] is None and c["number"] is None for c in result["cards"][1:])
    assert analyze("建议检查水管。\n欢迎留言！")["cards"][-1]["number"] == 2


def test_private_and_invalid(video):
    client, headers, base, data = video
    path = base + "/transcript"
    assert client.post(path, json=data).status_code == 403
    for bad in [dict(text=t) for t in ("。！？", "  ", "模拟 １３８-0000-0000", "墙"*801, "墙。"*6001)] + [
            dict(authorized=False), dict(authorized=1), dict(metrics=100)]:
        response = client.post(path, headers=headers, json={**data, **bad})
        assert response.status_code == 422 and "0000" not in response.text
    assert client.post(ROOT + f"/benchmark/videos/{uuid4()}/transcript", headers=headers, json=data).status_code == 404


def test_revoke_before_save(video):
    client, headers, base, data = video
    password = token_urlsafe(24)
    assert client.post(ROOT + "/settings/users", headers=headers, json=dict(
        username="analyst", display_name="编导", roles=["author"], ip_ids=[data["target_ip_id"]],
        password=password, enabled=True)).is_success
    editor = login(client, password, "analyst")
    result = client.post(base + "/transcript", headers=editor, json=data).json()
    with client.app.state.engine.begin() as conn:
        conn.execute(delete(db.ip_grant))
    assert client.post(base + "/transcript", headers=editor, json=data).status_code == 404
    fields = dict(result["fields"], target_ip_id=data["target_ip_id"])
    assert client.post(base + "/analyses", headers=editor, json=fields).status_code == 404


def test_transcript_disabled(workspace):
    client, _ = workspace
    assert not any("/transcript" in p for p in client.get("/openapi.json").json()["paths"])
