from io import BytesIO
from secrets import token_urlsafe
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import create_app
from seeds.rehearsal import prepare
from test_account_workspace import login, ROOT, test_account_draft_to_dashboard_and_rebind as exercise


BASE = ROOT + "/growth"
PERIOD = "?start=2025-09-01&end=2025-09-30"


@pytest.fixture
def growth(tmp_path):
    secret = token_urlsafe(20)
    with TestClient(create_app(prepare(tmp_path, secret))) as client:
        exercise((client, secret))
        headers = login(client, secret)
        video, = client.get(BASE + "/campaigns" + PERIOD).json()["videos"]
        assert video["request_id"]
        body = dict(name="本地一", area="杭州", budget="1000", platform="抖音本地推",
                    starts="2025-09-20", ends="2025-10-01", video_id=video["id"])
        plans = []
        for name in ("本地一", "本地二"):
            reply = client.post(BASE + "/campaigns", headers=headers, json=body | {"name": name})
            assert reply.status_code == 201
            plans.append(reply.json()["id"])
        yield client, headers, plans


def sheet(client, *rows):
    book = load_workbook(BytesIO(client.get(BASE + "/template").content))
    for row in rows:
        book.active.append(row)
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def test_campaigns(growth):
    client, headers, plans = growth
    first = ["2025-09-20", "本地一", 10.12, 100, 10, 1]
    second = ["2025-09-20", "本地二", 20, 100, 10, 3]
    def send(*rows):
        return client.post(BASE + "/spend", headers=headers, content=sheet(client, *rows))
    assert send(first, first).status_code == 409
    assert send(first, ["2025-09-19", *second[1:]]).status_code == 422
    assert send([*first[:2], -1, *first[3:]]).status_code == 422
    assert send(first).json()["created"] == 1
    assert send(second, first).status_code == 409
    assert send(second).json()["created"] == 1
    report = client.get(BASE + "/campaigns" + PERIOD).json()
    assert report["daily"][0]["form_cost"] == "7.53"
    assert report["total"]["cost"] == "30.12"
    assert sorted(p["form_cost"] for p in report["plans"]) == ["10.12", "6.67"]
