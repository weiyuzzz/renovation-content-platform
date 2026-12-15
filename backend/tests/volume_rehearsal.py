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


def test_large_directory_and_touch_history(growth):
    from uuid import uuid4

    client, auth, _ = growth
    route = BASE + "/campaigns?start=2025-09-01&end=2025-09-30"
    video_id = client.get(route).json()["videos"][0]["id"]
    lead = client.post(BASE + "/leads", headers=auth, json=dict(
        name="多触点演练", phone="13900000077", source="视频", day="2025-09-20", video_id=video_id)).json()
    with client.app.state.engine.begin() as conn:
        plan = dict(conn.execute(select(db.plan)).mappings().one())
        video = dict(conn.execute(select(db.video)).mappings().one())
        campaign = dict(conn.execute(select(db.campaign)).mappings().first())
        plans = [dict(plan, id=str(uuid4())) for _ in range(2000)]
        videos = [dict(video, id=str(uuid4()), plan_id=p["id"]) for p in plans]
        ads = [dict(campaign, id=str(uuid4()), video_id=videos[i % 2000]["id"],
                    name=f"演练计划{i:05}") for i in range(5000)]
        events = [dict(id=str(uuid4()), video_id=v["id"], lead_id=lead["id"], day=date(2025, 9, 21),
                       source="视频", sequence=i+2) for i, v in enumerate(videos)]
        for table, rows in [(db.plan, plans), (db.video, videos), (db.campaign, ads), (db.touch, events)]:
            conn.execute(table.insert(), rows)
        conn.execute(db.lead.update().where(db.lead.c.id == lead["id"]).values(revision=len(events)+1))

    def measure(path):
        times = []
        for _ in range(5):
            start = perf_counter()
            response = client.get(path)
            response.raise_for_status()
            times.append((perf_counter() - start) * 1000)
        print(path.split("?")[0], f"median={median(times):.1f}ms bytes={len(response.content)}")
        return response.json()

    first = measure(route)
    last = measure(route + "&plan_page=251&video_page=101")
    assert len(first["plans"]) == len(first["videos"]) == 20
    assert len(last["plans"]) == 2 and len(last["videos"]) == 1
    assert not last["video_more"] and not last["plan_more"]
    assert first["total"] == last["total"]
    row, = measure(BASE + "/leads?compact=true")["items"]
    assert row["touch_count"] == 2001 and "touches" not in row
    tail = measure(BASE + "/leads/" + lead["id"] + "/touches?page=101")
    assert len(tail["items"]) == 1 and not tail["more"]
    assert tail["items"][0]["video_id"] == videos[-1]["id"]
