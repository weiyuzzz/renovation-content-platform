from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.persistence import tables as db
from test_growth import BASE, PERIOD, ROOT, growth, login, member, sheet
from test_lead_transfer import ROW, URL, commit, preview, workbook


def test_directory_pages_keep_totals_and_attribution(growth):
    client, auth, _ = growth
    url = BASE + "/campaigns" + PERIOD
    video, = client.get(url).json()["videos"]
    for index in range(22):
        body = dict(name=f"组_{index:02}", video_id=video["id"], platform="千川", budget="10",
                    starts="2025-09-20", ends="2025-09-30", area="杭州")
        client.post(BASE + "/campaigns", json=body, headers=auth).raise_for_status()
    raw = sheet(client, *[["2025-09-20", f"组_{i:02}", i+1, 5, 2, 1] for i in range(22)])
    client.post(BASE + "/spend", headers=auth, content=raw).raise_for_status()
    first = client.get(url).json()
    assert first["plan_more"] and len(first["plans"]) == 20
    other = client.get(url + "&plan_page=2&pending=true").json()
    assert not other["videos"] and not other["plan_more"] and len(other["plans"]) == 4
    assert other["linked_videos"][0]["id"] == video["id"]
    assert first["total"] == other["total"] and first["total"]["cost"] == "253.00"
    assert not {p["id"] for p in first["plans"]} & {p["id"] for p in other["plans"]}
    selected = client.get(url + "&plan_q=_21&video_q=%25").json()
    assert not selected["videos"] and selected["plans"][0]["cost"] == "22.00"
    assert selected["total"] == first["total"]
    assert client.get(url + "&plan_page=0").status_code == 422
    stats = BASE + "/attribution" + PERIOD + "&model=last&dimension=campaign"
    a, b = client.get(stats).json(), client.get(stats + "&page=2").json()
    assert a["more"] and not b["more"] and a["total"] == b["total"]
    names = {f"组_{i:02}" for i in range(22)}
    assert {x["label"] for x in a["items"] + b["items"]} == names

    # Keep a campaign with leads but no spend when sorting and paging across both sources.
    contacts = workbook(client, ROW)
    commit(client, auth, contacts, preview(client, auth, contacts)).raise_for_status()
    a, b = client.get(stats).json(), client.get(stats + "&page=2").json()
    assert {x["label"] for x in a["items"] + b["items"]} == names | {"本地一"}
    assert a["items"][0]["label"] == "本地一" and a["items"][0]["count"] == 1
    assert a["total"] == b["total"] and a["total"]["cost"] == "253.00"
    assert a["total"]["count"] == 1


def test_touch_pages_and_reassignment(growth):
    client, auth, _ = growth
    video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
    staff, password = member(client, auth, "lead_staff", [video["ip_id"]])
    with TestClient(create_app(client.app.state.settings)) as other:
        login_headers = login(other, password, staff["username"])
        data = workbook(client, *[[*ROW[:-1], str(i)] for i in range(23)])
        commit(other, login_headers, data, preview(other, login_headers, data)).raise_for_status()
        row, = other.get(URL + "?compact=true").json()["items"]
        assert row["touch_count"] == 23 and "touches" not in row
        path = URL + "/" + row["id"]
        first = other.get(path + "/touches").json()
        assert first["more"] and len(first["items"]) == 20
        last = other.get(path + "/touches?page=2").json()
        assert len(last["items"]) == 3 and not last["more"]
        assert last["items"][0]["campaign"] == "本地一" and "script_id" not in last["items"][0]
        assert client.get(path + "/touches").json()["items"][0]["script_id"] == video["script_id"]
        client.put(path + "/assignment", json=dict(assignee_id=None, revision=row["revision"]), headers=auth).raise_for_status()
        assert other.get(path + "/touches?page=2").status_code == 404
        assert not other.get(URL + "?compact=true").json()["items"]


def test_transfer_races_follow_up(growth):
    client, auth, _ = growth
    video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
    staff, password = member(client, auth, "lead_staff", [video["ip_id"]])
    with TestClient(create_app(client.app.state.settings)) as other:
        login_headers = login(other, password, staff["username"])
        data = workbook(client, ROW)
        commit(other, login_headers, data, preview(other, login_headers, data)).raise_for_status()
        row, = other.get(URL).json()["items"]
        path = URL + "/" + row["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            transfer = pool.submit(client.put, path + "/assignment", headers=auth,
                                   json=dict(assignee_id=None, revision=1))
            follow = pool.submit(other.put, path, headers=login_headers,
                                 json=dict(stage="报价", staff="演练", revision=1, valid=True))
            result = transfer.result().status_code, follow.result().status_code
        assert result in [(200, 404), (409, 200)]
        actual, = client.get(URL).json()["items"]
        assert actual["revision"] == 2
        assert (actual["assignee_id"] is None) == (result[0] == 200)
        with client.app.state.engine.connect() as conn:
            logs = conn.execute(select(db.audit.c.action).where(db.audit.c.action.in_(["lead.follow", "lead.assign"]))).all()
            assert len(logs) == 1
        if result[0] == 409:
            client.put(path + "/assignment", headers=auth, json=dict(assignee_id=None, revision=2)).raise_for_status()
        assert other.get(path + "/history").status_code == 404


def test_import_grant_revoked_between_preview_and_commit(growth):
    client, auth, _ = growth
    video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
    staff, password = member(client, auth, "lead_staff", [video["ip_id"]])
    with TestClient(create_app(client.app.state.settings)) as other:
        headers = login(other, password, staff["username"])
        raw = workbook(client, ROW)
        check = preview(other, headers, raw)
        body = dict(roles=["lead_staff"], ip_ids=[], expected_revision=staff["revision"],
                    display_name=staff["username"], enabled=True)
        reply = client.put(ROOT + "/settings/users/" + staff["id"], headers=auth, json=body)
        assert reply.json()["session_revoked"]
        assert commit(other, headers, raw, check).status_code == 401
        headers = login(other, password, staff["username"])
        assert commit(other, headers, raw, check).status_code == 422
        assert not client.get(URL).json()["items"]
