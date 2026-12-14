"""Run explicitly with python -m pytest -s tests/volume_rehearsal.py."""
from datetime import date
from statistics import median
from time import perf_counter

from sqlalchemy import select

from app.persistence import tables as db
from app.services.leads import Vault
from test_growth import BASE, growth, sheet


def test_month_and_lead_pages(growth):
    client, auth, _ = growth
    period = "?start=2025-10-01&end=2025-10-31"
    report = BASE + "/campaigns" + period
    video = client.get(report).json()["videos"][0]["id"]
    rows = []
    for index in range(1, 11):
        plan = dict(name=f"测试{index}", area="本地", platform="千川", budget=20000,
                    starts="2025-10-01", ends="2025-10-31", video_id=video)
        assert client.post(BASE + "/campaigns", headers=auth, json=plan).status_code == 201
        for day in range(1, 32):
            rows.append([f"2025-10-{day:02}", plan["name"], index * 10 + 0.01, 1000, 100, index])
    data = sheet(client, *rows)
    for expected in (200, 409):
        result = client.post(BASE + "/spend", headers=auth, content=data)
        assert result.status_code == expected
    stats = client.get(report).json()
    assert len(stats["daily"]) == 31
    assert stats["total"]["cost"] == "17053.10" and stats["total"]["forms"] == 1705
    with client.app.state.engine.begin() as conn:
        assert not conn.scalar(select(db.lead.c.id).limit(1))
        vault = Vault(client.app.state.settings, conn)
        for step in range(0, 100000, 1000):
            people, touches = [], []
            for index in range(step, step + 1000):
                key = f"00000000-0000-4000-9000-{index:012}"
                phone = f"13900{index:06}"
                people.append(dict(id=key, phone_digest=vault.digest(phone),
                                   details=vault.seal(dict(phone=phone, name=f"演练{index}")),
                                   stage="已联系" if index % 2 else "待联系", valid=bool(index % 2), revision=1))
                touches.append(dict(id=key, lead_id=key, video_id=video, sequence=1,
                                    day=date(2025, 10, 1), source="直播"))
            conn.execute(db.lead.insert(), people)
            conn.execute(db.touch.insert(), touches)
    for route in ["/leads?page=1", "/leads?page=1&stage=已联系", "/leads?page=2400&stage=待联系",
                  "/attribution" + period + "&model=last"]:
        samples = []
        for _ in range(5):
            start = perf_counter()
            result = client.get(BASE + route)
            samples.append((perf_counter() - start) * 1000)
            assert result.is_success
            if "attribution" in route:
                assert result.json()["total"]["valid"] == 50000
            else:
                assert len(result.json()["items"]) == 20
        print(route, f"median={median(samples):.1f}ms max={max(samples):.1f}ms")
