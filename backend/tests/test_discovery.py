from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from secrets import token_urlsafe

import pytest
from sqlalchemy import delete, select, update

from app.persistence import tables as db
from test_account_workspace import FIXTURE, ROOT, login, workspace
from test_assistant import lab


@pytest.fixture
def planning(lab):
    client, auth, _ = lab
    ip = client.get(ROOT + "/topics").json()["items"][0]["target_ip_id"]
    return client, auth, ROOT + "/topics/discovery/" + ip, ip


END = "?end=2025-09-30"


def test_disabled_discovery(workspace):
    client, password = workspace
    headers = login(client, password)
    ip = client.get(ROOT + "/topics").json()["ips"][0]["id"]
    assert client.post(ROOT + "/topics/discovery/" + ip + END, headers=headers).status_code == 404


def test_discovery_to_draft(planning):
    client, auth, url, ip = planning
    assert client.post(url + END).status_code == 403
    assert client.post(url + "?end=9999-12-31", headers=auth).status_code == 422
    result = client.post(url + END, headers=auth).json()
    assert not result["report"]["videos"]
    idea = result["ideas"][0]
    assert "防水" in idea["title"]
    assert len(client.get(ROOT + "/topics").json()["items"]) == 1
    accept = url + "/accept" + END
    body = dict(confirmed=True, key=idea["key"])
    for bad in (dict(confirmed=False), dict(title="自选标题")):
        assert client.post(accept, headers=auth, json={**body, **bad}).status_code == 422

    def save(_):
        return client.post(accept, headers=auth, json=body)

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(save, range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    key = next(r.json()["id"] for r in responses if r.is_success)
    saved = next(r for r in client.get(ROOT + "/topics").json()["items"] if r["id"] == key)
    assert saved["target_ip_id"] == ip and saved["analysis_id"] == idea["analysis_id"]
    assert saved["status"] == "pending" and not saved["scripts"]
    assert client.post(ROOT + "/topics/" + key + "/suggestion", headers=auth).json()["ticket"]
    with client.app.state.engine.begin() as conn:
        logs = conn.execute(select(db.audit.c.after_json).where(db.audit.c.action.in_(
            ["assistant.discovery", "assistant.recommend"]))).all()
        assert len(logs) == 2 and "防水" not in str(logs)
        conn.execute(update(db.topic).where(db.topic.c.id == key).values(
            title=idea["title"].replace("｜", "  ").strip("？"), status="discarded"))
    assert idea["title"] not in [i["title"] for i in client.post(url + END, headers=auth).json()["ideas"]]


def test_profile_and_revocation(planning):
    client, auth, url, ip = planning
    old = client.post(url + END, headers=auth).json()["ideas"][0]
    with client.app.state.engine.begin() as conn:
        conn.execute(update(db.ip).where(db.ip.c.id == ip).values(
            voice="口语", must_topics=["瓷砖"], avoid_topics=["防水"]))
    ideas = client.post(url + END, headers=auth).json()["ideas"]
    assert ideas and all("瓷砖" in i["title"] and "口语" in i["description"] for i in ideas)
    assert client.post(url + "/accept" + END, headers=auth, json=dict(confirmed=True, key=old["key"])).status_code == 409
    other = next(i["id"] for i in client.get(ROOT + "/topics").json()["ips"] if i["id"] != ip)
    assert client.post(url.replace(ip, other) + END, headers=auth).json()["has_sources"] is False
    password = token_urlsafe(20)
    assert client.post(ROOT + "/settings/users", headers=auth, json=dict(username="planner",
        display_name="编导", password=password, enabled=True, roles=["author"], ip_ids=[ip])).is_success
    auth = login(client, password, "planner")
    assert client.post(url.replace(ip, other) + END, headers=auth).status_code == 404
    body = dict(confirmed=True, key=ideas[0]["key"])
    assert client.post(url + "/accept" + END, headers=auth, json=body).status_code == 409
    body["key"] = client.post(url + END, headers=auth).json()["ideas"][0]["key"]
    with client.app.state.engine.begin() as conn:
        conn.execute(delete(db.ip_grant))
    assert client.post(url + "/accept" + END, headers=auth, json=body).status_code == 404


def test_breakout_evidence(planning):
    client, auth, url, ip = planning
    draft = json.loads(FIXTURE.read_text())["records"][0]["content"]
    draft.update(opening="怎么核对？", middle="现场实测", ending="请检查地漏。")
    for n, (offset, views) in enumerate([(-30, 10), (-20, 20), (-10, 30), (-1, 900), (0, 60), (1, None)]):
        published = datetime.fromisoformat("2025-09-29T00:00:00+08:00") + timedelta(days=offset)
        script = client.post(ROOT + "/scripts", headers=auth, json=dict(ip_id=ip, title=f"样例{n}", content=draft)).json()
        for rev, action in enumerate(["submit", "approve"], 1):
            result = client.post(ROOT + "/scripts/" + script["id"] + "/transitions", headers=auth,
                                 json=dict(action=action, expected_revision=rev)).json()
        plan = client.post(ROOT + "/schedule", headers=auth, json=dict(
            version_id=result["versions"][0]["id"], scheduled_at=published.isoformat())).json()
        path = ROOT + "/schedule/" + plan["id"] + "/publication"
        account = client.get(path).json()["accounts"][0]
        video = client.post(path, headers=auth, json=dict(advertise=False, platform_account_id=account["id"],
            external_video_id=f"sample-{n}", published_at=published.isoformat(), url=f"https://example.invalid/{n}")).json()
        if views is not None:
            assert client.put(ROOT + "/published-videos/" + video["id"] + "/metrics/7", headers=auth, json=dict(
                observed_at=(published + timedelta(days=7)).isoformat(), views=views)).is_success
    result = client.post(url + END, headers=auth).json()
    rows = result["report"]["videos"]
    hit = rows[1]
    assert rows[0]["gaps"] == ["缺有效七日播放", "基线还差 1 条"] and rows[-1]["is_breakout"] is None
    assert hit["baseline_samples"] == 3 and hit["baseline_median"] == "20" and hit["is_breakout"]
    assert hit["pattern"] == "提问开场 → 现场核验 → 建议现场核对"
    assert hit["pattern"] in result["ideas"][0]["description"] and "请检查地漏" not in str(result)
    with client.app.state.engine.begin() as conn:
        conn.execute(update(db.metric).values(views=0))
    assert "基线中位数为零" in client.post(url + END, headers=auth).json()["report"]["videos"][1]["gaps"]


def test_transcript_scene_and_no_fabricated_evidence(planning):
    client, auth, url, ip = planning
    from app.services.transcript import analyze
    fields = analyze("怎么防止渗水？请核对记录。")["fields"]
    with client.app.state.engine.begin() as conn:
        conn.execute(update(db.analysis).values(**fields))
        conn.execute(update(db.topic).values(status="discarded", title="历史记录"))
    result = client.post(url + END, headers=auth).json()
    assert result["ideas"] and all("防水" in i["title"] for i in result["ideas"])
    assert all("命中" not in i["description"] for i in result["ideas"])
    with client.app.state.engine.begin() as conn:
        conn.execute(update(db.ip).where(db.ip.c.id == ip).values(avoid_topics=["防水"]))
    result = client.post(url + END, headers=auth).json()
    assert result["has_sources"] and not result["ideas"]
