from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import or_, select

from app.persistence import tables as db
from app.services import scripting
from app.services.common import DomainError, utc_naive

BEIJING = timezone(timedelta(hours=8))
MILESTONES = (1, 3, 7)
DAY = timedelta(days=1)


def beijing_day(value):
    return (value + BEIJING.utcoffset(None)).date().isoformat()


def dashboard(connection, actor, start: date, end: date, ip_id: str | None):
    if not 0 <= (end - start).days < 92 or start == date.min or end == date.max:
        raise DomainError(422, "INVALID_RANGE", "请选择起止顺序正确且不超过 92 天的日期范围。")
    start_at = utc_naive(datetime.combine(start, time.min, BEIJING))
    stop_at = utc_naive(datetime.combine(end + DAY, time.min, BEIJING))
    namespace = actor.seed_namespace
    ips = [dict(row) for row in connection.execute(select(
        db.ip.c.id, db.ip.c.canonical_name,
    ).where(
        db.ip.c.seed_namespace == namespace, scripting.visibility(actor, db.ip.c.id),
    ).order_by(db.ip.c.canonical_name, db.ip.c.id)).mappings()]
    if ip_id and not any(ip["id"] == ip_id for ip in ips):
        raise DomainError(404, "NOT_FOUND", "该 IP 不存在或超出当前权限。")

    plan, version, ip, video, metric = db.plan, db.version, db.ip, db.video, db.metric
    query = select(
        plan.c.id.label("plan_id"), plan.c.ip_id, ip.c.canonical_name.label("ip_name"),
        plan.c.scheduled_at, plan.c.status, version.c.title, version.c.version_no,
        video.c.id.label("video_id"), video.c.published_at,
        metric.c.milestone, metric.c.views, metric.c.id.label("metric_id"),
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

    days = {(start + offset * DAY).isoformat(): {"planned": 0, "published": 0}
            for offset in range((end - start).days + 1)}
    plans = {}
    totals = {day: 0 for day in MILESTONES}
    recorded = {day: 0 for day in MILESTONES}
    for row in connection.execute(query).mappings():
        published = row["published_at"]
        in_publication_range = published is not None and start_at <= published < stop_at
        if row["plan_id"] not in plans:
            if start_at <= row["scheduled_at"] < stop_at:
                days[beijing_day(row["scheduled_at"])]["planned"] += 1
            if in_publication_range:
                days[beijing_day(published)]["published"] += 1
            plans[row["plan_id"]] = {
                "plan_id": row["plan_id"], "ip_id": row["ip_id"], "ip_name": row["ip_name"],
                "title": row["title"], "version_no": row["version_no"], "status": row["status"],
                "scheduled_at": row["scheduled_at"].isoformat() + "Z",
                "published_at": published.isoformat() + "Z" if published else None,
                "playback": {},
            }
        if row["metric_id"] is not None:
            day, views = row["milestone"], row["views"]
            plans[row["plan_id"]]["playback"][day] = {"views": str(views) if views is not None else None}
            if in_publication_range and views is not None:
                totals[day] += views
                recorded[day] += 1

    return {
        "ips": ips, "start": start, "end": end,
        "planned": sum(day["planned"] for day in days.values()),
        "published": sum(day["published"] for day in days.values()),
        "playback": [{"milestone": day, "views": str(totals[day]) if recorded[day] else None,
                      "recorded": recorded[day]} for day in MILESTONES],
        "days": [{"date": label, **counts} for label, counts in days.items()],
        "items": list(plans.values()),
    }
