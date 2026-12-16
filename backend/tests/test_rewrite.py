from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe

import pytest
from sqlalchemy import delete

from app.persistence import tables as db
from app.services.rewrite import spans
from test_account_workspace import ROOT, login, workspace
from test_assistant import lab


@pytest.fixture
def draft(lab):
    client, headers, path = lab
    ticket = client.post(path, headers=headers).json()["ticket"]
    script = client.post(path + "/accept", headers=headers, json=dict(ticket=ticket, confirmed=True)).json()
    url = ROOT + "/scripts/" + script["id"]
    doc = client.get(url).json()
    content = doc["draft_content"]
    content["main_content"] = "核对演练禁词，保留第二个演练禁词。"
    data = dict(expected_revision=1, title=doc["title"], content=content, ip_id=doc["ip_id"])
    assert client.put(url, headers=headers, json=data).is_success
    return client, headers, url, data


def selection(client, headers, url, revision=2, scope="general"):
    scan = client.post(url + "/compliance", headers=headers, json=dict(expected_revision=revision, scope=scope)).json()
    return dict(check_id=scan["id"], expected_revision=revision, index=0)


def test_advice_and_atomic_recheck(draft):
    client, headers, url, data = draft
    body = selection(client, headers, url)
    body["occurrence"] = 1
    preview = client.post(url + "/rewrite/preview", headers=headers, json=body).json()
    assert preview["category"] == "promise" and preview["count"] == 2 and preview["after"] == "。"
    assert client.get(url).json()["revision"] == 2
    change = dict(body, confirmed=True, replacement="核验记录")
    apply = url + "/rewrite/apply"
    for invalid in (dict(confirmed=False), dict(field="status"), dict(replacement=" "), dict(occurrence=2),
                    dict(replacement="演练禁词"), dict(index=-1)):
        assert client.post(apply, headers=headers, json={**change, **invalid}).status_code == 422
    assert client.post(apply, json=change).status_code == 403
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: client.post(apply, headers=headers, json=change), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    updated = client.get(url).json()
    assert updated["revision"] == 3 and updated["check"]["outcome"] == "blocked"
    assert updated["draft_content"]["main_content"] == "核对演练禁词，保留第二个核验记录。"
    assert client.post(url + "/transitions", headers=headers, json=dict(action="submit", expected_revision=3)).status_code == 409
    change.update(expected_revision=3, check_id=updated["check"]["id"], occurrence=0)
    saved = client.post(apply, headers=headers, json=change).json()
    assert saved["status"] == "draft" and saved["check"]["outcome"] == "clear"
    history = client.get(url + "/rewrite/history")
    assert len(history.json()["items"]) == 3 and "核验记录" not in history.text
    assert client.post(url + "/transitions", headers=headers, json=dict(action="submit", expected_revision=4)).is_success
    change["expected_revision"] = 5
    assert client.post(apply, headers=headers, json=change).status_code == 409


def publish(client, headers):
    version = client.get(ROOT + "/settings/word-versions").json()["active_version"]
    terms = [dict(term="最佳", risk="high", category="absolute", platform_scope="general"),
             dict(term="abc", risk="medium", category="competitor", platform_scope="local_ads")]
    assert client.post(ROOT + "/settings/word-versions", headers=headers,
                       json=dict(expected_version=version, terms=terms)).is_success


def test_nested_title_scope_and_stale_rules(draft):
    client, headers, url, data = draft
    old = selection(client, headers, url)
    publish(client, headers)
    assert client.post(url + "/rewrite/preview", headers=headers, json=old).status_code == 409
    data["expected_revision"] = 2
    data["content"]["alternative_titles"]["douyin"] = ["首条", "看ＡＢＣ做法"]
    assert client.put(url, headers=headers, json=data).is_success
    body = selection(client, headers, url, 3, "local_ads")
    info = client.post(url + "/rewrite/preview", headers=headers, json=body).json()
    assert info["original"] == "ＡＢＣ" and info["category"] == "competitor"
    assert info["field"] == "alternative_titles.douyin.2" and info["risk"] == "medium"
    changed = client.post(url + "/rewrite/apply", headers=headers,
                          json=dict(body, replacement="现场", confirmed=True)).json()
    assert changed["draft_content"]["alternative_titles"]["douyin"] == ["首条", "看现场做法"]
    assert changed["check"]["scope"] == "local_ads" and changed["check"]["outcome"] == "clear"


def test_rewrite_grant_revocation(draft):
    client, headers, url, data = draft
    body = selection(client, headers, url)
    password = token_urlsafe(24)
    assert client.post(ROOT + "/settings/users", headers=headers, json=dict(
        username="editor", display_name="编导", roles=["author"], ip_ids=[data["ip_id"]],
        password=password, enabled=True)).is_success
    editor = login(client, password, "editor")
    assert client.post(url + "/rewrite/preview", headers=editor, json=body).is_success
    with client.app.state.engine.begin() as conn:
        conn.execute(delete(db.ip_grant))
    assert client.get(url + "/rewrite/history").status_code == 404
    assert client.post(url + "/rewrite/apply", headers=editor,
                       json=dict(body, confirmed=True, replacement="记录")).status_code == 404


def test_disabled_and_normalization(workspace):
    client, password = workspace
    assert not any("/rewrite/" in path for path in client.get("/openapi.json").json()["paths"])
    assert spans("ß", "s") == [] and spans("Straße", "SS") == [(4, 5)]
    assert spans("Ａbc abc", "abc") == [(0, 3), (4, 7)]


def test_rescan_failure_rolls_back_edit(draft, monkeypatch):
    from app.services import scripting
    from app.services.common import DomainError

    client, headers, url, data = draft
    body = selection(client, headers, url)
    before = client.get(url).json()

    def rejected(*args):
        raise DomainError(409, "RECHECK_FAILED", "复检失败")

    monkeypatch.setattr(scripting, "scan", rejected)
    response = client.post(url + "/rewrite/apply", headers=headers, json=dict(body, replacement="检查", confirmed=True))
    assert response.status_code == 409
    assert client.get(url).json() == before
    assert len(client.get(url + "/rewrite/history").json()["items"]) == 1


def test_same_term_different_scopes_and_title_length(draft):
    client, headers, url, data = draft
    version = client.get(ROOT + "/settings/word-versions").json()["active_version"]
    terms = [dict(term="最佳", risk="high", category="absolute", platform_scope="general"),
             dict(term="最佳", risk="high", category="promise", platform_scope="local_ads")]
    assert client.post(ROOT + "/settings/word-versions", headers=headers,
                       json=dict(expected_version=version, terms=terms)).is_success
    data.update(expected_revision=2, title="最佳" + "样" * 253)
    assert client.put(url, headers=headers, json=data).is_success
    body = selection(client, headers, url, 3, "local_ads")
    hits = [client.post(url + "/rewrite/preview", headers=headers, json=dict(body, index=i)).json() for i in (0, 1)]
    assert {hit["category"] for hit in hits} == {"absolute", "promise"}
    assert all(hit["field"] == "title" for hit in hits)
    assert client.post(url + "/rewrite/apply", headers=headers,
                       json=dict(body, replacement="更长的文字", confirmed=True)).status_code == 422
    assert client.get(url).json()["revision"] == 3
