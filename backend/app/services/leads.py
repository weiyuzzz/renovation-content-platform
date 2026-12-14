"""Encrypted customer profiles and append-only touch history for offline rehearsal."""
from base64 import urlsafe_b64decode
from datetime import date, timedelta
from decimal import Decimal
import hmac
import json
from typing import Literal
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from pydantic import AwareDatetime, Field, model_validator
from sqlalchemy import func, select

from app.persistence import tables as db
from app.services.campaigns import Input, require, ratio
from app.services.common import add, audit, DomainError
from app.services.publication import lock_record

Stage = Literal["待联系", "已联系", "量房", "报价", "签约", "流失"]


class Contact(Input):
    name: str = Field(min_length=1, max_length=60)
    phone: str = Field(pattern=r"^1[3-9][0-9]{9}$")
    estate: str = Field(max_length=120, default="")
    craft: str = Field(max_length=120, default="")
    source: Literal["视频", "直播", "私信", "表单"]
    day: date
    video_id: UUID | None = None
    campaign_id: UUID | None = None


class Follow(Input):
    revision: int = Field(ge=1)
    stage: Stage
    valid: bool = Field(strict=True)
    staff: str = Field(min_length=1, max_length=60)
    next_at: AwareDatetime | None = None
    designer: str | None = Field(None, min_length=1, max_length=60)
    signed_on: date | None = None
    amount: Decimal | None = Field(None, gt=0, max_digits=14, decimal_places=2)

    @model_validator(mode="after")
    def check_deal(self):
        sale = [self.signed_on, self.designer, self.amount]
        if self.stage == "签约":
            if not self.valid or not all(sale):
                raise ValueError("签约需有效线索和完整成交信息。")
        elif any(sale) or (self.stage == "待联系" and self.valid):
            raise ValueError("阶段不匹配。")
        return self


class Vault:
    def __init__(self, settings, conn):
        try:
            if not settings.lead_key:
                raise ValueError()
            key = settings.lead_key.get_secret_value()
            self.box = Fernet(key)
            self.lookup = hmac.digest(urlsafe_b64decode(key), b"phone-index-v1", "sha256")
            # A missing or changed key must not silently split an existing phone index.
            first = conn.scalar(select(db.lead.c.details).limit(1))
            if first:
                self.open(first)
        except (ValueError, InvalidToken):
            raise DomainError(503, "LEAD_KEY", "请检查并恢复本库的客资密钥。") from None

    def digest(self, phone):
        return hmac.digest(self.lookup, phone.encode(), "sha256").hex()

    def seal(self, data):
        return self.box.encrypt(json.dumps(data, ensure_ascii=False).encode()).decode()

    def open(self, token):
        return json.loads(self.box.decrypt(token))


def capture(conn, actor, body, vault):
    require(actor, "lead_staff")
    if (body.video_id is None) == (body.campaign_id is None) or body.day.year < 1000:
        raise DomainError(422, "SOURCE", "请选择一个有效的成片或投放计划，并填写日期。")
    campaign_id = str(body.campaign_id) if body.campaign_id else None
    video_id = lock_record(conn, actor, db.campaign, campaign_id)["video_id"] if campaign_id else str(body.video_id)
    video = lock_record(conn, actor, db.video, video_id)
    if body.day < (video["published_at"] + timedelta(hours=8)).date():
        raise DomainError(422, "SOURCE_DATE", "接触日期不能早于关联成片发布日。")
    digest = vault.digest(body.phone)
    lead = db.lead
    row = conn.execute(select(lead).where(lead.c.phone_digest == digest,
                       lead.c.seed_namespace == actor.seed_namespace).with_for_update()).mappings().first()
    if row:
        key, revision = row["id"], row["revision"] + 1
        conn.execute(lead.update().where(lead.c.id == key).values(revision=revision))
    else:
        details = body.model_dump(include={"name", "phone", "estate", "craft"})
        key = add(conn, lead, actor, phone_digest=digest, details=vault.seal(details),
                  stage="待联系", valid=False, revision=1)
        revision = 1
    touch = add(conn, db.touch, actor, lead_id=key, video_id=video_id, campaign_id=campaign_id,
                day=body.day, source=body.source, sequence=revision)
    audit(conn, actor, "lead.touch", "sales_lead", key, after={"touch_id": touch, "merged": bool(row)})
    return {"id": key, "merged": bool(row), "revision": revision}


def follow(conn, actor, key, body, vault):
    require(actor, "lead_staff")
    row = lock_record(conn, actor, db.lead, key)
    if body.revision != row["revision"]:
        raise DomainError(409, "STALE", "客资已更新，请重新加载。")
    first = conn.scalar(select(func.min(db.touch.c.day)).where(db.touch.c.lead_id == key))
    if body.signed_on and body.signed_on < first:
        raise DomainError(422, "DATE", "签约日期不能早于首次接触。")
    info = vault.open(row["details"])
    info.update(body.model_dump(mode="json", include={"staff", "next_at", "designer", "amount"}))
    conn.execute(db.lead.update().where(db.lead.c.id == key).values(
        details=vault.seal(info), stage=body.stage, valid=body.valid, signed_on=body.signed_on,
        revision=body.revision + 1))
    audit(conn, actor, "lead.follow", "sales_lead", key, before={"stage": row["stage"]}, after={"stage": body.stage})
    return {"revision": body.revision + 1}


def listing(conn, actor, vault, stage, page):
    require(actor, "lead_staff")
    table, touch = db.lead, db.touch
    query = select(table).where(table.c.seed_namespace == actor.seed_namespace)
    if stage:
        query = query.where(table.c.stage == stage)
    rows = conn.execute(query.order_by(table.c.created_at.desc(), table.c.id)
                        .offset((page - 1) * 20).limit(21)).mappings().all()
    grouped = {row["id"]: [] for row in rows[:20]}
    for item in conn.execute(select(touch).where(
        touch.c.lead_id.in_(grouped.keys()), touch.c.seed_namespace == actor.seed_namespace,
    ).order_by(touch.c.day, touch.c.sequence)).mappings():
        grouped[item["lead_id"]].append(dict(item))
    items = []
    for row in rows[:20]:
        data = vault.open(row["details"])
        data["phone"] = data["phone"][:3] + "****" + data["phone"][-4:]
        items.append(dict(data, id=row["id"], revision=row["revision"], stage=row["stage"], valid=row["valid"],
                          signed_on=row["signed_on"], touches=grouped[row["id"]]))
    return dict(items=items, more=len(rows) > 20)


def attribution(conn, actor, start, end, model):
    require(actor, "owner")
    if start > end or (end - start).days > 365:
        raise DomainError(422, "PERIOD", "请选择 1 至 366 天。")
    lead, touch, spend, campaign = db.lead, db.touch, db.spend, db.campaign
    # Choose the first/last known source as of the period end, before filtering by cohort.
    order = (touch.c.day, touch.c.sequence)
    if model == "last":
        order = tuple(c.desc() for c in order)
    ranked = select(touch.c.lead_id, touch.c.video_id, touch.c.day,
                    func.row_number().over(partition_by=touch.c.lead_id, order_by=order).label("pos")).join(
        lead, lead.c.id == touch.c.lead_id,
    ).where(
        touch.c.seed_namespace == actor.seed_namespace, touch.c.day <= end,
        lead.c.signed_on.is_(None) | (touch.c.day <= lead.c.signed_on),
    ).subquery()
    groups = {}

    def stats(video):
        return groups.setdefault(video, dict(video_id=video, count=0, valid=0, deals=0, cost=Decimal("0.00")))

    for video, day, valid, signed in conn.execute(select(
        ranked.c.video_id, ranked.c.day, lead.c.valid, lead.c.signed_on,
    ).join(lead, lead.c.id == ranked.c.lead_id).where(
        ranked.c.pos == 1, lead.c.seed_namespace == actor.seed_namespace,
        (ranked.c.day >= start) | lead.c.signed_on.between(start, end),
    )):
        group = stats(video)
        if day >= start:
            group["count"] += 1
            group["valid"] += int(valid)
        if signed and start <= signed <= end:
            group["deals"] += 1
    for video, cost in conn.execute(select(campaign.c.video_id, func.sum(spend.c.cost)).join(spend).where(
        spend.c.day.between(start, end), spend.c.seed_namespace == actor.seed_namespace,
        campaign.c.seed_namespace == actor.seed_namespace,
    ).group_by(campaign.c.video_id)):
        stats(video)["cost"] = cost
    items = [g for g in groups.values() if g["count"] or g["deals"] or g["cost"]]
    total = {k: sum((g[k] for g in items), Decimal("0.00") if k == "cost" else 0)
             for k in ("cost", "count", "valid", "deals")}
    for group in [*items, total]:
        group["lead_cost"] = ratio(group["cost"], group["valid"])
        if "owner" in actor.roles:
            group["acquisition_cost"] = ratio(group["cost"], group["deals"])
        group["cost"] = str(group["cost"])
    return {"items": items, "total": total}


def phone(conn, actor, key, vault):
    require(actor, "lead_staff")
    row = lock_record(conn, actor, db.lead, key)
    value = vault.open(row["details"])["phone"]
    audit(conn, actor, "lead.phone_view", "sales_lead", key)
    return {"phone": value}
