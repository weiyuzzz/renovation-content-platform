from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import or_, select

from app.persistence import tables as db
from app.services import dashboard_metrics, scripting
from app.services.observation import valid_observation
from app.services.common import DomainError, utc_naive

BEIJING = timezone(timedelta(hours=8))
MILESTONES = (1, 3, 7)
DAY = timedelta(days=1)


def beijing_day(value):
    return (value + BEIJING.utcoffset(None)).date()


def monday(day):
    return day - day.weekday() * DAY


def playback_totals(total, recorded):
    return [
        {"milestone": day, "views": str(total[day]) if recorded[day] else None, "recorded": recorded[day]}
        for day in MILESTONES
    ]


def capacity_week(start, end, today, week_start, profiles, counts):
    week_end = week_start + 6 * DAY
    eligible = start <= week_start and week_end <= end and week_end < today
    rows = []
    for profile in profiles:
        weekly = counts.get((week_start, profile["id"]), {})
        planned, published = weekly.get("planned", 0), weekly.get("published", 0)
        minimum = profile["weekly_minimum"]
        status = "paused" if profile["status"] == "paused" else "evaluated" if eligible else "incomplete"
        rows.append({
            "ip_id": profile["id"], "ip_name": profile["canonical_name"],
            "planned": planned, "published": published, "weekly_minimum": minimum, "status": status,
            "below_minimum": planned < minimum if status == "evaluated" and minimum is not None else None,
            "below_attainment": published * 5 < planned * 4 if status == "evaluated" and planned else None,
        })
    return {
        "start": week_start, "end": week_end, "complete": eligible,
        "rows": sorted(rows, key=lambda row: not (row["below_minimum"] or row["below_attainment"])),
    }


def dashboard(connection, actor, start: date, end: date, ip_id: str | None, *, trial_rules: dashboard_metrics.TrialRules):
    if not 0 <= (end - start).days < 92 or start == date.min or end > date.max - 6 * DAY:
        raise DomainError(422, "INVALID_RANGE", "请选择起止顺序正确且不超过 92 天的日期范围。")
    now = datetime.now(BEIJING)
    as_of = utc_naive(now)
    start_at = utc_naive(datetime.combine(start, time.min, BEIJING))
    stop_at = utc_naive(datetime.combine(end + DAY, time.min, BEIJING))
    namespace = actor.seed_namespace
    ips = [dict(row) for row in connection.execute(select(
        db.ip.c.id, db.ip.c.canonical_name, db.ip.c.status, db.ip.c.weekly_minimum,
    ).where(
        db.ip.c.seed_namespace == namespace, scripting.visibility(actor, db.ip.c.id),
    ).order_by(db.ip.c.canonical_name, db.ip.c.id)).mappings()]
    selected = [profile for profile in ips if not ip_id or profile["id"] == ip_id]
    if ip_id and not selected:
        raise DomainError(404, "NOT_FOUND", "该 IP 不存在或超出当前权限。")

    pending = scripting.script_list(connection, actor, "", "pending_review", ip_id)
    plan, version, ip, video, metric = db.plan, db.version, db.ip, db.video, db.metric
    query = select(
        plan.c.id.label("plan_id"), plan.c.ip_id, ip.c.canonical_name.label("ip_name"),
        plan.c.scheduled_at, plan.c.status, version.c.title, version.c.version_no, video.c.published_at,
        metric.c.milestone, metric.c.views, metric.c.observed_at,
    ).select_from(
        plan.join(version, version.c.id == plan.c.version_id)
        .join(ip, ip.c.id == plan.c.ip_id)
        .outerjoin(video, (video.c.plan_id == plan.c.id) & (video.c.seed_namespace == namespace))
        .outerjoin(metric, (metric.c.video_id == video.c.id) & (metric.c.seed_namespace == namespace)),
    ).where(
        plan.c.seed_namespace == namespace, version.c.seed_namespace == namespace, ip.c.seed_namespace == namespace,
        plan.c.status.in_(("scheduled", "published")), scripting.visibility(actor, plan.c.ip_id),
        or_(
            (plan.c.scheduled_at >= start_at) & (plan.c.scheduled_at < stop_at),
            (video.c.published_at >= start_at) & (video.c.published_at < stop_at),
        ),
    ).order_by(plan.c.scheduled_at.desc(), plan.c.id, metric.c.milestone)
    if ip_id:
        query = query.where(plan.c.ip_id == ip_id)

    days = {start + offset * DAY: {"planned": 0, "published": 0} for offset in range((end - start).days + 1)}
    plans = {}
    weekly_counts = {}
    comparison = {
        profile["id"]: {
            "ip_id": profile["id"], "ip_name": profile["canonical_name"], "planned": 0, "published": 0,
            "views": dict.fromkeys(MILESTONES, 0), "recorded": dict.fromkeys(MILESTONES, 0),
        }
        for profile in selected
    }
    for row in connection.execute(query).mappings():
        published = row["published_at"]
        in_publication_range = published is not None and start_at <= published < stop_at
        ip_stats = comparison[row["ip_id"]]
        if row["plan_id"] not in plans:
            events = []
            if start_at <= row["scheduled_at"] < stop_at:
                events.append((beijing_day(row["scheduled_at"]), "planned"))
            if in_publication_range:
                events.append((beijing_day(published), "published"))
            for day, event in events:
                days[day][event] += 1
                ip_stats[event] += 1
                counts = weekly_counts.setdefault((monday(day), row["ip_id"]), {"planned": 0, "published": 0})
                counts[event] += 1
            plans[row["plan_id"]] = {
                "plan_id": row["plan_id"], "ip_id": row["ip_id"], "ip_name": row["ip_name"],
                "title": row["title"], "version_no": row["version_no"], "status": row["status"],
                "scheduled_at": row["scheduled_at"].isoformat() + "Z",
                "published_at": published.isoformat() + "Z" if published else None,
                "playback": {},
            }
        if row["milestone"] is not None:
            day, views = row["milestone"], row["views"]
            if not valid_observation(published, row["observed_at"], day, as_of):
                views = None
            plans[row["plan_id"]]["playback"][day] = {"views": str(views) if views is not None else None}
            if in_publication_range and views is not None:
                ip_stats["views"][day] += views
                ip_stats["recorded"][day] += 1

    totals = {day: sum(row["views"][day] for row in comparison.values()) for day in MILESTONES}
    recorded = {day: sum(row["recorded"][day] for row in comparison.values()) for day in MILESTONES}
    today = now.date()
    first_week = monday(start)
    capacity = [
        capacity_week(start, end, today, first_week + offset * 7 * DAY, selected, weekly_counts)
        for offset in range((monday(end) - first_week).days // 7 + 1)
    ]
    return {
        "ips": [{"id": profile["id"], "canonical_name": profile["canonical_name"]} for profile in ips],
        "start": start, "end": end,
        "planned": sum(day["planned"] for day in days.values()),
        "published": sum(day["published"] for day in days.values()),
        "playback": playback_totals(totals, recorded),
        "days": [{"date": label, **counts} for label, counts in days.items()],
        "items": list(plans.values()),
        "pending_reviews": pending,
        "comparison": [
            {"ip_id": row["ip_id"], "ip_name": row["ip_name"], "planned": row["planned"], "published": row["published"],
             "playback": playback_totals(row["views"], row["recorded"])}
            for row in comparison.values()
        ],
        "capacity": capacity,
        "trial_metrics": dashboard_metrics.trial_metrics(
            connection, actor, start, end, start_at, stop_at, selected, utc_naive(now), trial_rules,
        ),
    }
