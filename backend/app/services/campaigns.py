import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Literal
from uuid import UUID
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.persistence import tables as db
from app.services.common import add, audit, DomainError
from app.services.publication import lock_record

COLUMNS = ("日期", "计划名", "消耗", "曝光", "点击", "表单数")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Campaign(Input):
    name: str = Field(min_length=1, max_length=120, pattern=r"^[^=+@\-\s]")
    video_id: UUID
    area: str = Field(min_length=1, max_length=100)
    platform: Literal["抖音本地推", "千川"]
    budget: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    starts: date
    ends: date


class Entry(Input):
    day: date
    name: str = Field(min_length=1, max_length=120)
    cost: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    impressions: int = Field(ge=0, le=2147483647)
    clicks: int = Field(ge=0, le=2147483647)
    forms: int = Field(ge=0, le=2147483647)


def require(actor, *roles):
    if not actor.roles.intersection({"operator", *roles}):
        raise DomainError(403, "GROWTH_FORBIDDEN", "没有此操作权限。")


def create(conn, actor, body):
    require(actor, "advertiser")
    video = lock_record(conn, actor, db.video, str(body.video_id))
    if body.starts > body.ends or body.starts.year < 1000 or body.starts < (video["published_at"] + timedelta(hours=8)).date():
        raise DomainError(422, "PERIOD", "请检查计划起止日期。")
    key = add(conn, db.campaign, actor, video_id=video["id"], **body.model_dump(exclude={"video_id"}))
    audit(conn, actor, "campaign.create", "ad_campaign", key, after={"video_id": video["id"]})
    return {"id": key}


def template():
    book = Workbook()
    book.active.append(COLUMNS)
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def read_sheet(raw):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if len(archive.infolist()) > 100 or sum(i.file_size for i in archive.infolist()) > 8_000_000:
                raise ValueError()
        book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
        try:
            if len(book.sheetnames) != 1 or len(book.worksheets) != 1:
                raise ValueError()
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            rows = sheet.iter_rows(values_only=True)
            if next(rows) != COLUMNS:
                raise ValueError()
            entries = []
            for index, row in enumerate(rows, 2):
                if index > 2001 or len(row) != 6 or not isinstance(row[0], (str, date)):
                    raise ValueError()
                if (not isinstance(row[0], date) and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", row[0])):
                    raise ValueError()
                if any(isinstance(value, bool) for value in row):
                    raise ValueError()
                values = dict(zip(Entry.model_fields, row, strict=True))
                if isinstance(row[0], datetime):
                    values["day"] = row[0].date()
                entries.append(Entry.model_validate(values))
            if not entries:
                raise ValueError()
            return entries
        finally:
            book.close()
    except Exception as error:
        raise DomainError(422, "INVALID_XLSX", "请使用单页模板，日期填 YYYY-MM-DD，最多 2000 行，不含公式。") from error


def import_entries(conn, actor, entries):
    require(actor, "advertiser")
    t = db.campaign
    names = {entry.name for entry in entries}
    plans = {p.name: p for p in conn.execute(select(t).where(
        t.c.name.in_(names), t.c.seed_namespace == actor.seed_namespace,
    ).order_by(t.c.id).with_for_update())}
    seen = set()
    for index, row in enumerate(entries, 2):
        plan = plans.get(row.name)
        if not plan or not plan.starts <= row.day <= plan.ends or row.clicks > row.impressions:
            raise DomainError(422, "INVALID_SPEND", f"第 {index} 行计划、日期或点击数不符。")
        pair = (plan.id, row.day)
        if pair in seen:
            raise DomainError(409, "DUPLICATE_SPEND", f"第 {index} 行计划和日期重复。")
        seen.add(pair)
    # Database unique constraint also rejects re-imports and races. The transaction rolls back as a unit.
    for row in entries:
        add(conn, db.spend, actor, campaign_id=plans[row.name].id, **row.model_dump(exclude={"name"}))
    audit(conn, actor, "spend.import", "ad_campaign", plans[entries[0].name].id,
          after={"rows": len(entries), "plans": len(plans)})
    return {"created": len(entries)}


def ratio(total, count):
    return str((Decimal(total) / count).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)) if count else None


def catalog(conn, actor):
    v, p, account, version, intent = db.video, db.plan, db.platform_account, db.version, db.ad_request
    videos = conn.execute(select(
        v.c.id, v.c.platform_account_id, account.c.handle, version.c.title,
        intent.c.id.label("request_id"), v.c.published_at,
    ).select_from(v.join(p).join(version, version.c.id == p.c.version_id)
                  .join(account, account.c.id == v.c.platform_account_id).outerjoin(intent)).where(
        v.c.seed_namespace == actor.seed_namespace, p.c.seed_namespace == actor.seed_namespace,
        account.c.seed_namespace == actor.seed_namespace, version.c.seed_namespace == actor.seed_namespace,
        intent.c.seed_namespace == actor.seed_namespace,
    ).order_by(v.c.published_at.desc())).mappings().all()
    plans = conn.execute(select(db.campaign).where(
        db.campaign.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.campaign.c.name)).mappings().all()
    return [dict(row) for row in videos], [dict(row) for row in plans]


def totals():
    return dict(cost=Decimal("0.00"), impressions=0, clicks=0, forms=0)


def report(conn, actor, start, end):
    require(actor, "owner", "advertiser", "lead_staff")
    if start > end or (end - start).days > 365:
        raise DomainError(422, "PERIOD", "统计周期应为 1 至 366 天。")
    videos, plans = catalog(conn, actor)
    if not actor.roles.intersection({"operator", "owner", "advertiser"}):
        return {"videos": videos, "plans": [{k: p[k] for k in ("id", "name", "video_id")} for p in plans]}
    parents = {v["id"]: v for v in videos}
    indexed = {p["id"]: p for p in plans}
    accounts = defaultdict(totals)
    total = totals()
    for p in plans:
        p.update(totals())
    for row in conn.execute(select(db.spend).where(
        db.spend.c.seed_namespace == actor.seed_namespace, db.spend.c.day.between(start, end),
    )).mappings():
        plan = indexed[row["campaign_id"]]
        account = parents[plan["video_id"]]["platform_account_id"]
        for group in (plan, accounts[(row["day"], account)], total):
            for field in total:
                group[field] += row[field]
    daily = [dict(day=day, account_id=account, **stats) for (day, account), stats in sorted(accounts.items())]
    for item in [*plans, *daily, total]:
        item["form_cost"] = ratio(item["cost"], item["forms"])
        item["cost"] = str(item["cost"])
        if "budget" in item:
            item["budget"] = str(item["budget"])
    return dict(videos=videos, plans=plans, daily=daily, total=total)
