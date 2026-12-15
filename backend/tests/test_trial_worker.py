from threading import Event
from time import monotonic, sleep

from sqlalchemy import delete, func, select

from app.external import trial_readers
from app.persistence import tables as db
from app.services import trial_sessions
from app.services.common import DomainError
from test_account_workspace import login, workspace
from test_beta_connections import begin
from test_connection_trial import LAB


def channel(client):
    return client.get(LAB).json()["channels"]["feishu"]


def configure(client, headers, mode="mock", **extra):
    data = dict(mode=mode, confirmed=True, grant=channel(client)["grant"])
    data.update(extra)
    return client.post(LAB + "/feishu/schedule", headers=headers, json=data)


def connect(client, headers):
    body = begin(client, headers)
    assert client.post(LAB + "/feishu/complete", headers=headers, json=body).status_code == 200


def result(client):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        job = channel(client)["schedule"]
        if job and job["result"]:
            return job
        sleep(0.1)
    raise AssertionError("no scheduled result")


def test_background_read_only_and_controls(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    monkeypatch.setattr(trial_readers, "fetch", lambda *_: (_ for _ in ()).throw(AssertionError()))
    assert configure(client, headers).status_code == 409
    connect(client, headers)
    assert configure(client, {}).status_code == 403
    assert configure(client, headers, confirmed=False).status_code == 422
    assert configure(client, headers, "oauth").status_code == 409
    assert configure(client, headers, minutes=1).status_code == 422
    assert configure(client, headers, grant="old").status_code == 409
    assert configure(client, headers).status_code == 200
    assert configure(client, headers).status_code == 409
    job = result(client)
    assert job["result"]["count"] == 1 and 280 < job["next_seconds"] <= 300
    with client.app.state.engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(db.script)) == 0
    assert configure(client, headers, "off").status_code == 200
    assert channel(client)["schedule"] is None
    assert configure(client, headers, minutes=15).status_code == 200
    connect(client, headers)
    assert channel(client)["schedule"] is None


def test_pause_on_failure_then_resume(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    connect(client, headers)
    calls = []

    def timeout(provider, failure, attempt):
        calls.append(attempt)
        raise DomainError(503, "TRANSIENT", "hidden")

    with monkeypatch.context() as m:
        m.setattr(trial_sessions, "sample", timeout)
        assert configure(client, headers).status_code == 200
        job = result(client)
        assert job["paused"] and job["result"]["code"] == "TRANSIENT"
        assert calls == [1, 2, 3] and "hidden" not in client.get(LAB).text
    assert configure(client, headers).status_code == 200
    assert result(client)["result"]["count"] == 1


def test_cancel_in_flight(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    connect(client, headers)
    started, release = Event(), Event()
    original = trial_sessions.sample

    def slow(*args):
        started.set()
        release.wait(8)
        return original(*args)

    monkeypatch.setattr(trial_sessions, "sample", slow)
    assert configure(client, headers).status_code == 200
    try:
        assert started.wait(6)
        assert configure(client, headers, "off").status_code == 200
    finally:
        release.set()
    for _ in range(50):
        if not channel(client)["busy"]:
            break
        sleep(0.05)
    assert not channel(client)["busy"]
    assert all(item["action"] != "trial.feishu.scheduled" for item in client.get(LAB).json()["logs"])


def test_session_revocation_prevents_retries(workspace, monkeypatch):
    client, password = workspace
    headers = login(client, password)
    connect(client, headers)
    calls = []

    def expire(provider, failure, attempt):
        calls.append(attempt)
        with client.app.state.engine.begin() as conn:
            conn.execute(delete(db.user_session))
        raise DomainError(503, "TRANSIENT", "timeout")

    monkeypatch.setattr(trial_sessions, "sample", expire)
    assert configure(client, headers).status_code == 200
    job = next(iter(client.app.state.trial_sessions.due()), None)
    if not job:
        job = next((key, row.schedule) for key, row in client.app.state.trial_sessions.channels.items() if row.schedule)
    for _ in range(80):
        if job[1].paused:
            break
        sleep(0.1)
    assert job[1].paused and calls == [1]
