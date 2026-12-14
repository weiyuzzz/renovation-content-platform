from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.persistence import tables as db
from app.services import scripting

DAY = timedelta(days=1)
BEIJING_OFFSET = timedelta(hours=8)
NODE = 7
BASELINE_DAYS = 30


@dataclass(frozen=True)
class TrialRules:
    alert_threshold_pct: int = 30
    breakout_min_samples: int = 3
    breakout_multiplier: int = 3


def trial_views(row, now):
    observed_at = row["observed_at"]
    if observed_at is None or not row["published_at"] <= observed_at <= now:
        return None
    observed_day = (observed_at + BEIJING_OFFSET).date()
    if observed_day - row["day"] > NODE * DAY:
        return None
    return row["views"]


def summarize(rows):
    recorded = [row for row in rows if row["trial_views"] is not None]
    total = sum(row["trial_views"] for row in recorded)
    published = len(rows)
    covered = len(recorded)
    return {
        "published": published,
        "recorded": covered,
        "average": str(round(Decimal(total) / published, 2)) if published and covered == published else None,
        "sources": sorted({row["source"] for row in recorded}),
        "plan_ids": [row["plan_id"] for row in rows],
    }


def classify(row, history, rules):
    baseline = sorted(
        other["trial_views"] for other in history
        if DAY <= row["day"] - other["day"] <= BASELINE_DAYS * DAY
        and other["trial_views"] is not None and other["observed_at"] <= row["published_at"]
    )
    median = None
    is_breakout = None
    if len(baseline) >= rules.breakout_min_samples:
        count = len(baseline)
        twice_median = baseline[(count - 1) // 2] + baseline[count // 2]
        median = str(Decimal(twice_median) / 2)
        if twice_median > 0 and row["trial_views"] is not None:
            is_breakout = row["trial_views"] * 2 >= rules.breakout_multiplier * twice_median
    return {
        "plan_id": row["plan_id"], "views": str(row["trial_views"]) if row["trial_views"] is not None else None,
        "baseline_samples": len(baseline), "baseline_median": median, "is_breakout": is_breakout,
    }


def daily_view(rows, day, today):
    if today - day <= NODE * DAY or not rows or any(row["trial_views"] is None for row in rows):
        return None
    return sum(row["trial_views"] for row in rows)


def daily_detail(row):
    return {
        "title": row["title"],
        "views": str(row["trial_views"]) if row["trial_views"] is not None else None,
    }


def daily_change(day, today, current, previous, threshold):
    counts = [len(previous), len(current)] if day < today else [len(previous), None]
    views = [daily_view(previous, day - DAY, today), daily_view(current, day, today)]
    changes = []
    for metric, (before, after) in (("published", counts), ("views", views)):
        status = "comparable"
        change = None
        if day >= today:
            status = "incomplete"
        elif not previous:
            status = "no_baseline"
        elif after is None or before is None:
            status = "incomplete"
        elif before == 0:
            status = "zero_baseline"
        else:
            delta = after - before
            change = str(round(Decimal(delta) * 100 / before, 2))
            if abs(delta) * 100 >= threshold * before:
                status = "increase" if delta > 0 else "decrease"
        changes.append({
            "metric": metric, "status": status, "change_pct": change,
            "previous": str(before) if before is not None else None,
            "current": str(after) if after is not None else None,
        })
    return {
        "date": day,
        "previous_plan_ids": [row["plan_id"] for row in previous],
        "current_plan_ids": [row["plan_id"] for row in current],
        "changes": changes,
    }


def trial_metrics(connection, actor, start, end, start_at, stop_at, profiles, now, rules):
    plan, video, metric, version, account = db.plan, db.video, db.metric, db.version, db.platform_account
    namespace = actor.seed_namespace
    # An alert on the first selected day compares against the preceding day.
    lookback = min(timedelta(days=BASELINE_DAYS), start_at - datetime.min)
    since = start_at - lookback
    ip_ids = [profile["id"] for profile in profiles]
    query = select(
        plan.c.id.label("plan_id"), plan.c.ip_id, version.c.title, video.c.published_at,
        account.c.id.label("account_id"), account.c.handle, metric.c.observed_at, metric.c.views, metric.c.source,
    ).select_from(
        video.join(plan, plan.c.id == video.c.plan_id)
        .join(version, version.c.id == plan.c.version_id)
        .join(account, account.c.id == video.c.platform_account_id)
        .outerjoin(metric, (metric.c.video_id == video.c.id) & (metric.c.milestone == NODE)
                   & (metric.c.seed_namespace == namespace)),
    ).where(
        plan.c.seed_namespace == namespace, plan.c.status == "published",
        version.c.seed_namespace == namespace, video.c.seed_namespace == namespace,
        account.c.seed_namespace == namespace, account.c.ip_id == plan.c.ip_id, account.c.platform == "douyin",
        plan.c.ip_id.in_(ip_ids), scripting.visibility(actor, plan.c.ip_id),
        video.c.published_at >= since, video.c.published_at < stop_at, video.c.published_at <= now,
    ).order_by(video.c.published_at, plan.c.id)

    daily = defaultdict(list)
    accounts = defaultdict(list)
    period = defaultdict(list)
    for source in connection.execute(query).mappings():
        row = dict(source)
        row["day"] = (row["published_at"] + BEIJING_OFFSET).date()
        row["trial_views"] = trial_views(row, now)
        accounts[row["account_id"]].append(row)
        if row["day"] >= start - DAY:
            daily[row["ip_id"], row["day"]].append(row)
        if row["day"] >= start:
            period[row["ip_id"]].append(row)

    today = (now + BEIJING_OFFSET).date()
    results = []
    for profile in profiles:
        key = profile["id"]
        rows = period[key]
        account_rows = defaultdict(list)
        for row in rows:
            account_rows[row["account_id"]].append(row)
        decisions = [classify(row, accounts[row["account_id"]], rules) for row in rows]
        results.append({
            "ip_id": key, "ip_name": profile["canonical_name"], **summarize(rows),
            "accounts": [
                {"account_id": account_id, "handle": cohort[0]["handle"], **summarize(cohort)}
                for account_id, cohort in account_rows.items()
            ],
            "evaluated": sum(item["is_breakout"] is not None for item in decisions),
            "breakouts": sum(item["is_breakout"] is True for item in decisions),
            "videos": decisions,
            "daily": [
                daily_change(day, today, daily[key, day], daily[key, day - DAY], rules.alert_threshold_pct)
                for day in (start + offset * DAY for offset in range((end - start).days + 1))
            ],
        })
    return {
        "alert_threshold_pct": rules.alert_threshold_pct,
        "breakout_min_samples": rules.breakout_min_samples,
        "breakout_multiplier": rules.breakout_multiplier,
        "ips": results,
        "details": {
            row["plan_id"]: daily_detail(row) for rows in daily.values() for row in rows
        },
    }
