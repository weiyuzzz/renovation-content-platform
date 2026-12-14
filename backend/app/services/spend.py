"""One validator for spreadsheet preview, confirmation and legacy direct uploads."""
from datetime import UTC, date
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from pydantic import Field
from sqlalchemy import BigInteger, cast, func, select, tuple_

from app.services import workbooks
from app.persistence import tables as db
from app.services.campaigns import Input, check_range, ratio, require, totals, video_ids
from app.services.common import DomainError, add, audit, payload_hash

COLUMNS = ("日期", "计划名", "消耗", "曝光", "点击", "表单数")


class Entry(Input):
    day: date
    name: str = Field(min_length=1, max_length=120)
    cost: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    impressions: int = Field(ge=0, le=2147483647)
    clicks: int = Field(ge=0, le=2147483647)
    forms: int = Field(ge=0, le=2147483647)


def template():
    return workbooks.template(COLUMNS)


def read_sheet(raw):
    return workbooks.read_sheet(raw, COLUMNS, Entry, 2000)


def process(conn, actor, sheet, raw, *, preview, expected):
    require(actor, "advertiser")
    entries, errors = sheet
    t, s = db.campaign, db.spend
    query = select(t).where(
        t.c.name.in_({row.name for row in entries.values()}), t.c.seed_namespace == actor.seed_namespace,
        t.c.video_id.in_(video_ids(actor, write=True)),
    ).order_by(t.c.id)
    plans = {p.name: p for p in conn.execute(query if preview else query.with_for_update())}
    seen, pending = {}, {}
    duplicate = False
    for index, row in entries.items():
        plan = plans.get(row.name)
        if not plan:
            errors[index] = "计划不存在或无权限"
        elif not plan.starts <= row.day <= plan.ends:
            errors[index] = "日期超出计划周期"
        elif row.clicks > row.impressions:
            errors[index] = "点击不能超过曝光"
        else:
            pair = (plan.id, row.day)
            if pair in seen:
                errors[index] = f"与第 {seen[pair]} 行计划和日期重复"
                duplicate = True
            else:
                seen[pair] = index
                pending[index] = dict(campaign_id=plan.id, row_no=index, **row.model_dump(exclude={"name"}))
    pairs = list(seen)
    for offset in range(0, len(pairs), 400):
        existing = select(s.c.campaign_id, s.c.day).where(
            s.c.seed_namespace == actor.seed_namespace,
            tuple_(s.c.campaign_id, s.c.day).in_(pairs[offset:offset + 400]),
        )
        for key, day in conn.execute(existing if preview else existing.with_for_update()):
            index = seen[key, day]
            errors[index] = "该计划当日消耗已导入"
            pending.pop(index)
            duplicate = True
    file_hash = sha256(raw).hexdigest()
    fingerprint = payload_hash(dict(actor=actor.id, file=file_hash,
                                    plans=[(p.id, p.revision) for p in plans.values()]))
    stats = totals()
    for row in pending.values():
        for field in stats:
            stats[field] += row[field]
    stats["form_cost"] = ratio(stats["cost"], stats["forms"])
    stats["cost"] = str(stats["cost"])
    if preview:
        return dict(preview_hash=fingerprint, ready=len(pending), total=stats,
                    errors=[dict(row=i, message=errors[i]) for i in sorted(errors)])
    if expected is not None and expected != fingerprint:
        raise DomainError(409, "STALE_IMPORT", "文件或关联计划已变化，请重新预检。")
    if errors:
        first = min(errors)
        raise DomainError(409 if duplicate else 422, "INVALID_SPEND",
                          f"第 {first} 行{errors[first]}，整批未写入。请重新预检。")
    batch = add(conn, db.spend_batch, actor, actor_id=actor.id, file_hash=file_hash)
    conn.execute(s.insert(), [dict(row, id=str(uuid4()), batch_id=batch, seed_namespace=actor.seed_namespace)
                              for row in pending.values()])
    audit(conn, actor, "spend.import", "spend_batch", batch, after={"rows": len(pending), "plans": len(plans)})
    return {"created": len(pending), "batch_id": batch}


def ledger(conn, actor, start, end, page, campaign_id, batch_id, *, batches):
    require(actor, "owner", "advertiser")
    check_range(start, end)
    s, c, b = db.spend, db.campaign, db.spend_batch
    source = s.join(c).outerjoin(b)
    filters = [
        s.c.seed_namespace == actor.seed_namespace, c.c.seed_namespace == actor.seed_namespace,
        b.c.seed_namespace == actor.seed_namespace, c.c.video_id.in_(video_ids(actor)),
        s.c.day.between(start, end),
    ]
    if campaign_id:
        filters.append(c.c.id == str(campaign_id))
    if batch_id:
        filters.append(s.c.batch_id == str(batch_id))
    if batches:
        # SQLite SUM on NUMERIC uses binary floats. Sum integer cents per line instead.
        cents = cast(func.round(s.c.cost * 100), BigInteger)
        query = select(
            s.c.batch_id, b.c.created_at, func.count().label("rows"), func.sum(cents).label("cents"),
            func.sum(s.c.forms).label("forms"), func.count(func.distinct(c.c.id)).label("plans"),
        ).group_by(s.c.batch_id, b.c.created_at).order_by(b.c.created_at.desc(), s.c.batch_id)
    else:
        query = select(s.c.id, s.c.day, s.c.cost, s.c.impressions, s.c.clicks, s.c.forms, s.c.batch_id,
                       s.c.row_no, c.c.name, c.c.id.label("campaign_id")).order_by(s.c.day.desc(), c.c.name, s.c.id)
    rows = conn.execute(query.select_from(source).where(*filters).limit(21).offset((page - 1) * 20)).mappings().all()
    items = []
    for result in rows[:20]:
        row = dict(result)
        if batches:
            row["cost"] = Decimal(row.pop("cents")).scaleb(-2)
        if row.get("created_at"):
            row["created_at"] = row["created_at"].replace(tzinfo=UTC)
        row["forms"] = int(row["forms"])
        row["form_cost"] = ratio(row["cost"], row["forms"])
        row["cost"] = str(row["cost"])
        items.append(row)
    return {"items": items, "more": len(rows) > 20}
