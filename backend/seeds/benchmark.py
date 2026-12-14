"""Offline service latency sample. Does not read any application database settings."""
from datetime import date
from statistics import median
from time import perf_counter
from uuid import uuid4

from sqlalchemy import create_engine

from app.core.seed_policy import DATASET
from app.persistence import tables as db
from app.services.analytics import dashboard
from app.services.dashboard_metrics import TrialRules
from app.services.identity import load_identity
from app.services.scripting import script_list
from seeds.dataset import build_rows, fixture_id


def main():
    engine = create_engine("sqlite://")
    db.metadata.create_all(engine)
    rows = build_rows()
    template = rows[db.script][-1]
    rows[db.script].extend({**template, "id": str(uuid4()), "title": f"模拟稿 {i}"} for i in range(2300))
    with engine.begin() as conn:
        for table, values in rows.items():
            if values:
                conn.execute(table.insert(), [dict(row, seed_namespace=DATASET) for row in values])
        actor, _ = load_identity(conn, fixture_id("user", 1), DATASET)
        for name, call, threshold in [
            ("scripts", lambda: script_list(conn, actor, "", "", None), 1000),
            ("dashboard", lambda: dashboard(conn, actor, date(2026, 7, 1), date(2026, 9, 30),
                                           None, trial_rules=TrialRules()), 3000),
        ]:
            samples = []
            for _ in range(10):
                start = perf_counter()
                result = call()
                samples.append((perf_counter() - start) * 1000)
                assert len(result) == 2400 if name == "scripts" else result["published"] > 0
            print(f"{name}: median {median(samples):.1f} ms, max {max(samples):.1f} ms")
            if max(samples) > threshold:
                raise SystemExit("Service latency exceeds the rehearsal budget.")


if __name__ == "__main__":
    main()
