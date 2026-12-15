from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import BigInteger, cast, func, or_, select, true

from app.persistence import tables as db
from app.services import effective_spend
from app.services.common import add, audit, DomainError
from app.services.publication import lock_record


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Terms(Input):
    area: str = Field(min_length=1, max_length=100)
    budget: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    starts: date
    ends: date


class Campaign(Terms):
    name: str = Field(min_length=1, max_length=120, pattern=r"^[^=+@\-\s]")
    video_id: UUID
    platform: Literal["抖音本地推", "千川"]


class Edit(Terms):
    status: Literal["active", "paused", "ended"]
    expected_revision: int = Field(ge=1)


def require(actor, *roles):
    if not actor.roles.intersection({"operator", *roles}):
        raise DomainError(403, "GROWTH_FORBIDDEN", "没有此操作权限。")


def ip_scope(actor, *, write=False):
    if "operator" in actor.roles or (not write and "owner" in actor.roles):
        return true()
    return db.plan.c.ip_id.in_(actor.ip_ids)


def video_ids(actor, *, write=False):
    v, p = db.video, db.plan
    return select(v.c.id).join(p).where(
        v.c.seed_namespace == actor.seed_namespace, p.c.seed_namespace == actor.seed_namespace,
        ip_scope(actor, write=write),
    )


def writable_video(conn, actor, key):
    if not conn.scalar(video_ids(actor, write=True).where(db.video.c.id == key)):
        raise DomainError(404, "NOT_FOUND", "找不到可用的成片。")
    return lock_record(conn, actor, db.video, key)


def validate_period(body, video):
    published = (video["published_at"] + timedelta(hours=8)).date()
    if body.starts > body.ends or body.starts.year < 1000 or body.starts < published:
        raise DomainError(422, "PERIOD", "请检查计划起止日期，开始日期不能早于成片发布日。")


def create(conn, actor, body):
    require(actor, "advertiser")
    video = writable_video(conn, actor, str(body.video_id))
    validate_period(body, video)
    key = add(conn, db.campaign, actor, video_id=video["id"], **body.model_dump(exclude={"video_id"}))
    audit(conn, actor, "campaign.create", "ad_campaign", key, after={"video_id": video["id"]})
    return {"id": key}


def edit(conn, actor, key, body):
    require(actor, "advertiser")
    plan = lock_record(conn, actor, db.campaign, key)
    validate_period(body, writable_video(conn, actor, plan["video_id"]))
    spend = db.spend
    if conn.scalar(select(spend.c.id).where(
        spend.c.campaign_id == key, ~spend.c.day.between(body.starts, body.ends),
    ).limit(1).with_for_update()):
        raise DomainError(409, "SPEND_PERIOD", "计划起止日期必须覆盖已有消耗。")
    values = body.model_dump(exclude={"expected_revision"})
    revision = body.expected_revision + 1
    changed = conn.execute(db.campaign.update().where(
        db.campaign.c.id == key, db.campaign.c.revision == body.expected_revision,
    ).values(**values, revision=revision))
    if changed.rowcount != 1:
        raise DomainError(409, "STALE", "计划已更新，请重新查询后编辑。")

    def snapshot(row):
        return {k: str(row[k]) for k in ("starts", "ends", "budget", "status", "revision")}

    audit(conn, actor, "campaign.edit", "ad_campaign", key, before=snapshot(plan),
          after=snapshot(dict(values, revision=revision)))
    return {"revision": revision}


def check_range(start, end):
    if start > end or (end - start).days > 365:
        raise DomainError(422, "PERIOD", "统计周期应为 1 至 366 天。")


def ratio(total, count):
    return str((Decimal(total) / count).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)) if count else None


def video_query(actor):
    v, p, account, version, intent = db.video, db.plan, db.platform_account, db.version, db.ad_request
    return select(
        v.c.id, v.c.platform_account_id, account.c.handle, version.c.title, p.c.ip_id,
        db.ip.c.canonical_name.label("ip_name"), version.c.script_id, version.c.version_no, p.c.version_id,
        intent.c.id.label("request_id"), v.c.published_at,
        select(db.campaign.c.id).where(db.campaign.c.video_id == v.c.id,
                                       db.campaign.c.seed_namespace == actor.seed_namespace).exists().label("planned"),
    ).select_from(v.join(p).join(version, version.c.id == p.c.version_id)
                  .join(account, account.c.id == v.c.platform_account_id).join(db.ip, db.ip.c.id == p.c.ip_id).outerjoin(intent)).where(
        v.c.seed_namespace == actor.seed_namespace, p.c.seed_namespace == actor.seed_namespace,
        account.c.seed_namespace == actor.seed_namespace, version.c.seed_namespace == actor.seed_namespace,
        intent.c.seed_namespace == actor.seed_namespace, db.ip.c.seed_namespace == actor.seed_namespace, ip_scope(actor),
    )


def video_map(conn, actor, ids):
    if not ids:
        return {}
    return {r.id: dict(r._mapping) for r in conn.execute(video_query(actor).where(db.video.c.id.in_(ids)))}


def video_label(row):
    return f"{row['ip_name']} · {row['handle']} · {row['title']} V{row['version_no']} · {row['id'][:8]}"


def catalog(conn, actor, video_page, plan_page, video_q, plan_q, pending, budget_pct, alerts_only):
    v, c = db.video, db.campaign
    videos = video_query(actor)
    if video_q:
        videos = videos.where(or_(*(col.contains(video_q, autoescape=True) for col in (
            db.version.c.title, db.ip.c.canonical_name, db.platform_account.c.handle, v.c.id))))
    if pending:
        videos = videos.where(db.ad_request.c.id.is_not(None), ~videos.selected_columns.planned)
    scope = (c.c.seed_namespace == actor.seed_namespace, c.c.video_id.in_(video_ids(actor)))
    plans = select(c).where(*scope)
    summary = {}
    if actor.roles.intersection({"operator", "owner", "advertiser"}):
        # A budget covers the full plan. Period and directory filters never truncate usage.
        s = effective_spend.current(actor)
        cents = cast(func.round(s.c.cost * 100), BigInteger)
        usage = select(s.c.campaign_id, func.sum(cents).label("used")).group_by(s.c.campaign_id).subquery()
        source = c.outerjoin(usage, usage.c.campaign_id == c.c.id)
        used = func.coalesce(usage.c.used, 0)
        budget = cast(func.round(c.c.budget * 100), BigInteger)
        alert = used * 100 >= budget * budget_pct
        summary = dict(budget_pct=budget_pct, budget_alerts=conn.scalar(select(func.count()).select_from(
            source).where(*scope, alert)))
        plans = plans.add_columns(used.label("used")).select_from(source)
        if alerts_only:
            plans = plans.where(alert)
    elif alerts_only:
        raise DomainError(403, "FORBIDDEN", "无权查看预算预警。")
    if plan_q:
        plans = plans.where(c.c.name.contains(plan_q, autoescape=True))

    def page(query, number):
        rows = conn.execute(query.offset((number - 1) * 20).limit(21)).mappings().all()
        return [dict(row) for row in rows[:20]], len(rows) > 20

    video_rows, video_more = page(videos.order_by(v.c.published_at.desc(), v.c.id), video_page)
    plan_rows, plan_more = page(plans.order_by(c.c.name, c.c.id), plan_page)
    return dict(videos=video_rows, plans=plan_rows, video_more=video_more, plan_more=plan_more,
                video_page=video_page, plan_page=plan_page, **summary)


def totals():
    return dict(cost=Decimal("0.00"), impressions=0, clicks=0, forms=0)


def report(conn, actor, start, end, form_limit=None, *, video_page=1, plan_page=1,
           video_q="", plan_q="", pending=False, budget_pct=100, alerts_only=False):
    require(actor, "owner", "advertiser", "lead_staff")
    check_range(start, end)
    result = catalog(conn, actor, video_page, plan_page, video_q, plan_q, pending, budget_pct, alerts_only)
    plans = result["plans"]
    if not actor.roles.intersection({"operator", "owner", "advertiser"}):
        result["plans"] = [{k: p[k] for k in ("id", "name", "video_id")} for p in plans]
        return result
    parents = {v["id"]: v for v in result["videos"]}
    linked = video_map(conn, actor, {row["video_id"] for row in plans} - parents.keys())
    parents.update(linked)
    result["linked_videos"] = list(linked.values())
    indexed = {p["id"]: p for p in plans}
    accounts = defaultdict(totals)
    days = defaultdict(totals)
    total = totals()
    for p in plans:
        p["can_edit"] = "operator" in actor.roles or (
            "advertiser" in actor.roles and parents[p["video_id"]]["ip_id"] in actor.ip_ids
        )
        used = Decimal(p.pop("used")).scaleb(-2)
        p.update(lifetime_cost=str(used), remaining=str(p["budget"] - used),
                 budget_alert=used * 100 >= p["budget"] * budget_pct, **totals())
    # Directory filters affect selectors only. Read exactly the authorized ledger for totals.
    s, c, v, a = effective_spend.current(actor), db.campaign, db.video, db.platform_account
    ledger = select(s.c.campaign_id, s.c.day, s.c.cost, s.c.forms, s.c.clicks, s.c.impressions,
                    v.c.platform_account_id, a.c.handle).select_from(
        s.join(c).join(v).join(a, a.c.id == v.c.platform_account_id)
    ).where(s.c.seed_namespace == actor.seed_namespace, s.c.day.between(start, end),
            c.c.seed_namespace == actor.seed_namespace, a.c.seed_namespace == actor.seed_namespace,
            v.c.id.in_(video_ids(actor)))
    for row in conn.execute(ledger).mappings():
        plan = indexed.get(row["campaign_id"])
        account = accounts[(row["day"], row["platform_account_id"], row["handle"])]
        for field in total:
            value = row[field]
            total[field] += value
            account[field] += value
            days[row["day"]][field] += value
            if plan is not None:
                plan[field] += value
    daily = [dict(day=day, account_id=account, handle=handle, **stats)
             for (day, account, handle), stats in sorted(accounts.items())]
    for item in [*plans, *daily, total]:
        item["form_cost"] = ratio(item["cost"], item["forms"])
        item["cost"] = str(item["cost"])
        if "budget" in item:
            item["budget"] = str(item["budget"])
    trend = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        if day not in days:
            trend.append(dict(day=day, cost=None, forms=None, form_cost=None, alert=None))
            continue
        cost, forms = days[day]["cost"], days[day]["forms"]
        # Compare the exact ratio before rounding for display.
        alert = cost > form_limit * forms if forms and form_limit is not None else None
        trend.append(dict(day=day, cost=str(cost), forms=forms, form_cost=ratio(cost, forms), alert=alert))
    return dict(**result, daily=daily, total=total, trend=trend,
                form_limit=str(form_limit) if form_limit is not None else None)
