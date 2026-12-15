"""Encrypted customer profiles and append-only touch history for offline rehearsal."""
from base64 import urlsafe_b64decode
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import hmac
import json
from typing import Literal
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from pydantic import AwareDatetime, Field, model_validator
from sqlalchemy import case, func, select, true

from app.persistence import tables as db
from app.services import effective_spend
from app.services.campaigns import video_label, video_map, Input, check_range, require, ratio, video_ids, writable_video
from app.services.common import add, audit, DomainError
from app.services.publication import lock_record

Stage = Literal["待联系", "已联系", "量房", "报价", "签约", "流失"]


class PhoneSearch(Input):
    phone: str = Field(pattern=r"^1[3-9][0-9]{9}$")


class Assignment(Input):
    assignee_id: UUID | None
    revision: int = Field(ge=1)


class ContactFields(PhoneSearch):
    name: str = Field(min_length=1, max_length=60)
    estate: str = Field(max_length=120, default="")
    craft: str = Field(max_length=120, default="")
    source: Literal["视频", "直播", "私信", "表单"]
    day: date


class Contact(ContactFields):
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
            state = conn.execute(select(db.lead_rotation).order_by(
                db.lead_rotation.c.generation.desc()).limit(1)).first()
            self.generation = state.generation if state else 0
            if state:
                if not state.wrapped_index:
                    raise ValueError()
                self.lookup = self.box.decrypt(state.wrapped_index)
                if len(self.lookup) != 32:
                    raise ValueError()
            else:
                self.lookup = hmac.digest(urlsafe_b64decode(key), b"phone-index-v1", "sha256")
            # Losing the wrapped index must never create a second identity for the same number.
            first = conn.execute(select(db.lead.c.details, db.lead.c.phone_digest).limit(1)).first()
            if first and self.digest(self.open(first.details)["phone"]) != first.phone_digest:
                raise ValueError()
        except (ValueError, KeyError, InvalidToken):
            raise DomainError(503, "LEAD_KEY", "请检查并恢复本库的客资密钥。") from None

    def digest(self, phone):
        return hmac.digest(self.lookup, phone.encode(), "sha256").hex()

    def seal(self, data):
        return self.box.encrypt(json.dumps(data, ensure_ascii=False).encode()).decode()

    def open(self, token):
        try:
            return json.loads(self.box.decrypt(token))
        except (ValueError, InvalidToken):
            raise DomainError(503, "LEAD_KEY", "客资无法解密，请核对密钥与备份。") from None


def visible(actor):
    if "operator" in actor.roles:
        return true()
    # A merged profile must never expose a second IP through the touch history.
    outside = select(db.touch.c.id).where(
        db.touch.c.lead_id == db.lead.c.id,
        db.touch.c.video_id.not_in(video_ids(actor, write=True)),
    ).exists()
    return (db.lead.c.assignee_id == actor.id) & ~outside


def record(conn, actor, key, *, lock=True):
    require(actor, "lead_staff")
    query = select(db.lead).where(db.lead.c.id == key, db.lead.c.seed_namespace == actor.seed_namespace,
                                  visible(actor))
    row = conn.execute(query.with_for_update() if lock else query).mappings().one_or_none()
    if not row:
        raise DomainError(404, "NOT_FOUND", "未找到可访问的客资。")
    return row


def staff_options(actor):
    actor.require_operator()
    return select(db.user.c.id, db.user.c.display_name).select_from(
        db.user.join(db.user_role).join(db.role)
    ).where(db.user.c.enabled, db.user.c.seed_namespace == actor.seed_namespace,
            db.user_role.c.seed_namespace == actor.seed_namespace, db.role.c.seed_namespace == actor.seed_namespace,
            db.role.c.code == "lead_staff").order_by(db.user.c.display_name, db.user.c.id)


def assign(conn, actor, key, body):
    actor.require_operator()
    row = record(conn, actor, key)
    target = str(body.assignee_id) if body.assignee_id else None
    if target:
        grants = select(db.ip_grant.c.ip_id).where(db.ip_grant.c.user_id == target,
                                                   db.ip_grant.c.seed_namespace == actor.seed_namespace)
        outside = select(db.touch.c.id).select_from(db.touch.join(db.video).join(db.plan)).where(
            db.touch.c.lead_id == key, db.plan.c.ip_id.not_in(grants),
        ).limit(1)
        if not conn.scalar(staff_options(actor).where(db.user.c.id == target)) or conn.scalar(outside):
            raise DomainError(422, "ASSIGNEE", "请选择已启用且获全部来源 IP 授权的客资账号。")
    result = conn.execute(db.lead.update().where(
        db.lead.c.id == key, db.lead.c.revision == body.revision,
    ).values(assignee_id=target, revision=body.revision + 1))
    if result.rowcount != 1:
        raise DomainError(409, "STALE", "客资已更新，请重新加载。")
    audit(conn, actor, "lead.assign", "sales_lead", key, before={"assignee_id": row["assignee_id"]},
          after={"assignee_id": target})
    return {"revision": body.revision + 1}


def capture(conn, actor, body, vault):
    result, _ = capture_touch(conn, actor, body, vault)
    return result


def capture_touch(conn, actor, body, vault):
    require(actor, "lead_staff")
    if (body.video_id is None) == (body.campaign_id is None) or body.day.year < 1000:
        raise DomainError(422, "SOURCE", "请选择一个有效的成片或投放计划，并填写日期。")
    campaign_id = str(body.campaign_id) if body.campaign_id else None
    video_id = lock_record(conn, actor, db.campaign, campaign_id)["video_id"] if campaign_id else str(body.video_id)
    video = writable_video(conn, actor, video_id)
    if body.day < (video["published_at"] + timedelta(hours=8)).date():
        raise DomainError(422, "SOURCE_DATE", "接触日期不能早于关联成片发布日。")
    digest = vault.digest(body.phone)
    lead = db.lead
    row = conn.execute(select(lead).where(lead.c.phone_digest == digest,
                       lead.c.seed_namespace == actor.seed_namespace).with_for_update()).mappings().first()
    if row:
        key, revision = row["id"], row["revision"] + 1
        if "operator" not in actor.roles and not conn.scalar(
            select(lead.c.id).where(lead.c.id == key, visible(actor)).with_for_update()
        ):
            raise DomainError(409, "LEAD_CONFLICT", "请联系操盘手核对来源及分配。")
        conn.execute(lead.update().where(lead.c.id == key).values(revision=revision))
    else:
        details = body.model_dump(include={"name", "phone", "estate", "craft"})
        key = add(conn, lead, actor, phone_digest=digest, details=vault.seal(details),
                  stage="待联系", valid=False, revision=1,
                  assignee_id=None if "operator" in actor.roles else actor.id)
        revision = 1
    touch = add(conn, db.touch, actor, lead_id=key, video_id=video_id, campaign_id=campaign_id,
                day=body.day, source=body.source, sequence=revision)
    audit(conn, actor, "lead.touch", "sales_lead", key, after={"touch_id": touch, "merged": bool(row)})
    return {"id": key, "merged": bool(row), "revision": revision}, touch


def follow(conn, actor, key, body, vault):
    require(actor, "lead_staff")
    row = record(conn, actor, key)
    if body.revision != row["revision"]:
        raise DomainError(409, "STALE", "客资已更新，请重新加载。")
    first = conn.scalar(select(func.min(db.touch.c.day)).where(db.touch.c.lead_id == key))
    if body.signed_on and (first is None or body.signed_on < first):
        raise DomainError(422, "DATE", "签约日期不能早于首次接触。")
    info = vault.open(row["details"])
    info.update(body.model_dump(mode="json", include={"staff", "next_at", "designer", "amount"}))
    if body.signed_on and not row["signed_on"]:
        info["signing_owner"] = row["assignee_id"]
    elif not body.signed_on:
        info.pop("signing_owner", None)
    due = reminder_time(body.stage, body.next_at)
    cutoff = (row["signed_revision"] or body.revision) if body.signed_on else None
    changed = conn.execute(db.lead.update().where(db.lead.c.id == key, db.lead.c.revision == body.revision).values(
        signed_revision=cutoff, due_at=due, reminder_pending=False,
        details=vault.seal(info), stage=body.stage, valid=body.valid, signed_on=body.signed_on,
        revision=body.revision + 1))
    if changed.rowcount != 1:
        raise DomainError(409, "STALE", "客资已更新，请重新加载。")
    add(conn, db.follow, actor, actor_id=actor.id, lead_id=key, revision=body.revision + 1,
        details=vault.seal(body.model_dump(mode="json", exclude={"revision"})))
    audit(conn, actor, "lead.follow", "sales_lead", key, before={"stage": row["stage"]}, after={"stage": body.stage})
    return {"revision": body.revision + 1}


def history(conn, actor, vault, key, page):
    record(conn, actor, key, lock=False)
    f = db.follow
    rows = conn.execute(select(f).where(
        f.c.seed_namespace == actor.seed_namespace, f.c.lead_id == key,
    ).order_by(f.c.revision.desc()).offset((page - 1) * 20).limit(21)).mappings().all()
    return dict(items=[dict(vault.open(row["details"]), revision=row["revision"],
                            created_at=row["created_at"].replace(tzinfo=UTC)) for row in rows[:20]],
                more=len(rows) > 20)


def masked_phone(phone):
    return phone[:3] + "****" + phone[-4:]


def touches(conn, actor, key, page):
    record(conn, actor, key, lock=False)
    t, c = db.touch, db.campaign
    query = select(t.c.video_id, t.c.source, t.c.day, c.c.name.label("campaign")).select_from(
        t.outerjoin(c, (c.c.id == t.c.campaign_id) & (c.c.seed_namespace == actor.seed_namespace))
    ).where(t.c.lead_id == key, t.c.seed_namespace == actor.seed_namespace)
    rows = conn.execute(query.order_by(t.c.day, t.c.sequence).offset((page - 1) * 20).limit(21)).mappings().all()
    videos = video_map(conn, actor, {row["video_id"] for row in rows[:20]})
    items = []
    for row in rows[:20]:
        video = videos[row["video_id"]]
        item = dict(row, label=video_label(video))
        if "operator" in actor.roles or "owner" in actor.roles:
            item["script_id"] = video["script_id"]
        items.append(item)
    return dict(items=items, more=len(rows) > 20)


Reminder = Literal["overdue", "today", "later", "unset"]


def reminder_time(stage, value):
    if not value or stage in ("签约", "流失"):
        return None
    try:
        due = value.astimezone(UTC).replace(tzinfo=None, microsecond=0)
    except OverflowError:
        raise DomainError(422, "DATE", "跟进时间超出范围。") from None
    if due.year < 1000:
        raise DomainError(422, "DATE", "跟进时间超出范围。")
    return due


def reminder_window(now):
    tomorrow = (now + timedelta(hours=8)).date() + timedelta(days=1)
    return datetime.combine(tomorrow, datetime.min.time()) - timedelta(hours=8)


def listing(conn, actor, vault, stage, page, phone=None, valid=None, *, compact=False, reminder=None):
    require(actor, "lead_staff")
    table, touch = db.lead, db.touch
    query = select(table).where(table.c.seed_namespace == actor.seed_namespace, visible(actor))
    if phone:
        query = query.where(table.c.phone_digest == vault.digest(phone))
    if valid is not None:
        query = query.where(table.c.valid == valid)
    if stage:
        query = query.where(table.c.stage == stage)
    now = datetime.now(UTC).replace(tzinfo=None)
    tomorrow = reminder_window(now)
    due = table.c.due_at
    active = table.c.stage.not_in(("签约", "流失"))
    conditions = {"overdue": due < now, "today": (due >= now) & (due < tomorrow),
                  "later": due >= tomorrow, "unset": due.is_(None) & ~table.c.reminder_pending}
    # Counters share the stage, validity, phone and authorization filters, across all pages.
    counts_query = query.where(active).with_only_columns(
        *(func.count(case((condition, 1))).label(label) for label, condition in conditions.items()),
        func.count(case((table.c.reminder_pending, 1))).label("pending"))
    reminders = dict(conn.execute(counts_query).mappings().one())
    if reminder:
        query = query.where(active, conditions[reminder]).order_by(due)
    rows = conn.execute(query.order_by(table.c.created_at.desc(), table.c.id)
                        .offset((page - 1) * 20).limit(21)).mappings().all()
    grouped = {row["id"]: [] for row in rows[:20]}
    scope = (touch.c.lead_id.in_(grouped.keys())) & (touch.c.seed_namespace == actor.seed_namespace)
    if compact:
        counts = dict(conn.execute(select(touch.c.lead_id, func.count()).where(scope)
                                   .group_by(touch.c.lead_id)).all())
    else:
        for item in conn.execute(select(touch).where(scope).order_by(touch.c.day, touch.c.sequence)).mappings():
            grouped[item["lead_id"]].append(dict(item))
    items = []
    for row in rows[:20]:
        data = vault.open(row["details"])
        data.pop("signing_owner", None)
        data["phone"] = masked_phone(data["phone"])
        history_fields = ({"touch_count": counts.get(row["id"], 0)} if compact
                          else {"touches": grouped[row["id"]]})
        when = row["due_at"]
        state = None
        if row["stage"] not in ("签约", "流失") and not row["reminder_pending"]:
            state = "unset" if not when else "overdue" if when < now else "today" if when < tomorrow else "later"
        items.append(dict(data, reminder=state, id=row["id"], revision=row["revision"], stage=row["stage"], valid=row["valid"],
                          assignee_id=row["assignee_id"], signed_on=row["signed_on"], **history_fields))
    options = [dict(r) for r in conn.execute(staff_options(actor)).mappings()] if "operator" in actor.roles else []
    return dict(items=items, more=len(rows) > 20, staff=options, reminders=reminders, as_of=now.replace(tzinfo=UTC))


Dimension = Literal["video", "ip", "account", "campaign"]


def ranked_sources(actor, end, model):
    lead, touch = db.lead, db.touch
    # Choose the first/last known source as of the period end, before filtering by cohort.
    order = (touch.c.day, touch.c.sequence)
    if model == "last":
        order = tuple(c.desc() for c in order)
    return select(touch.c.lead_id, touch.c.video_id, touch.c.campaign_id, touch.c.day,
                    func.row_number().over(partition_by=touch.c.lead_id, order_by=order).label("pos")).join(
        lead, lead.c.id == touch.c.lead_id,
    ).where(
        touch.c.seed_namespace == actor.seed_namespace, lead.c.seed_namespace == actor.seed_namespace,
        touch.c.day <= end,
        lead.c.signed_on.is_(None) | ((touch.c.day <= lead.c.signed_on) &
                                     (touch.c.sequence <= lead.c.signed_revision)),
    ).subquery()


def script_deals(conn, actor, script_id, model, page):
    actor.require_operator()
    ranked = ranked_sources(actor, date.max, model)
    lead, v, p, version, c = db.lead, db.video, db.plan, db.version, db.campaign
    # Rank across all scripts before narrowing to this one. Never join every plan for a video.
    query = select(
        version.c.version_no, version.c.title, v.c.id.label("video_id"), c.c.name.label("plan"),
        ranked.c.day, lead.c.signed_on, lead.c.id.label("lead_id"),
    ).select_from(ranked.join(lead, lead.c.id == ranked.c.lead_id)
                  .join(v, v.c.id == ranked.c.video_id).join(p, p.c.id == v.c.plan_id)
                  .join(version, version.c.id == p.c.version_id)
                  .outerjoin(c, (c.c.id == ranked.c.campaign_id) & (c.c.seed_namespace == actor.seed_namespace))
                  ).where(
        ranked.c.pos == 1, lead.c.signed_on.is_not(None), version.c.script_id == script_id,
        v.c.seed_namespace == actor.seed_namespace, p.c.seed_namespace == actor.seed_namespace,
        version.c.seed_namespace == actor.seed_namespace,
    ).order_by(lead.c.signed_on.desc(), lead.c.id).offset((page - 1) * 20).limit(21)
    rows = conn.execute(query).mappings().all()
    return dict(items=[dict(row) for row in rows[:20]], more=len(rows) > 20)


def labels(conn, actor, dimension, keys):
    if dimension == "video":
        return {k: video_label(row) for k, row in video_map(conn, actor, keys).items()}
    table, name = {"ip": (db.ip, db.ip.c.canonical_name),
                   "campaign": (db.campaign, db.campaign.c.name),
                   "account": (db.platform_account, db.platform_account.c.handle)}[dimension]
    return dict(conn.execute(select(table.c.id, name).where(
        table.c.seed_namespace == actor.seed_namespace, table.c.id.in_(keys))).all())


def attribution(conn, actor, start, end, model, dimension="video", page=1, *, all_groups=False):
    require(actor, "owner")
    check_range(start, end)
    lead, spend, campaign = db.lead, effective_spend.current(actor), db.campaign
    ranked = ranked_sources(actor, end, model)
    groups = {}
    v, p = db.video, db.plan

    def group_column(plan):
        return {"video": v.c.id, "account": v.c.platform_account_id, "ip": p.c.ip_id,
                "campaign": plan}[dimension]

    def stats(key):
        if key not in groups:
            groups[key] = {dimension + "_id": key, "count": 0, "valid": 0, "deals": 0, "cost": Decimal("0.00")}
        return groups[key]

    in_period = ranked.c.day >= start
    signed = lead.c.signed_on.between(start, end)
    # Aggregate only after ranking. A contact linked to several plans counts once.
    converted = 0
    group_id = group_column(ranked.c.campaign_id)
    scope = (v.c.seed_namespace == actor.seed_namespace) & (p.c.seed_namespace == actor.seed_namespace)
    aggregates = select(
        group_id,
        func.sum(case((in_period, 1), else_=0)),
        func.sum(case((in_period & lead.c.valid, 1), else_=0)),
        func.sum(case((signed, 1), else_=0)),
        func.sum(case((in_period & signed & lead.c.valid, 1), else_=0)),
    ).select_from(ranked.join(lead, lead.c.id == ranked.c.lead_id)
                  .join(v, v.c.id == ranked.c.video_id).join(p)).where(
        ranked.c.pos == 1, scope, in_period | signed,
    ).group_by(group_id)
    for key, count, valid, deals, same_cohort in conn.execute(aggregates):
        converted += int(same_cohort)
        stats(key).update(count=int(count), valid=int(valid), deals=int(deals))
    costs = select(group_column(campaign.c.id), spend.c.cost).select_from(
        spend.join(campaign).join(v).join(p)
    ).where(spend.c.day.between(start, end), spend.c.seed_namespace == actor.seed_namespace,
            campaign.c.seed_namespace == actor.seed_namespace, scope)
    for key, cost in conn.execute(costs):
        stats(key)["cost"] += cost
    items = sorted(groups.values(), key=lambda r: (-r["deals"], -r["count"], -r["cost"], r[dimension + "_id"] or ""))
    total = {k: sum((g[k] for g in items), Decimal("0.00") if k == "cost" else 0)
             for k in ("cost", "count", "valid", "deals")}
    offset = (page - 1) * 20
    more = not all_groups and len(items) > offset + 20
    if not all_groups:
        items = items[offset:offset + 20]
    names = labels(conn, actor, dimension, [row[dimension + "_id"] for row in items])
    for row in items:
        row["label"] = names.get(row[dimension + "_id"]) or "未绑定计划"
    for group in [*items, total]:
        group["lead_cost"] = ratio(group["cost"], group["valid"])
        if "owner" in actor.roles:
            group["acquisition_cost"] = ratio(group["cost"], group["deals"])
        group["cost"] = str(group["cost"])
    funnel = dict(contacts=total["count"], valid=total["valid"], signed=converted,
                  valid_percent=ratio(total["valid"] * 100, total["count"]),
                  signed_percent=ratio(converted * 100, total["valid"]))
    return {"items": items, "total": total, "funnel": funnel, "more": more}


def phone(conn, actor, key, vault):
    require(actor, "lead_staff")
    row = record(conn, actor, key)
    value = vault.open(row["details"])["phone"]
    audit(conn, actor, "lead.phone_view", "sales_lead", key)
    return {"phone": value}
