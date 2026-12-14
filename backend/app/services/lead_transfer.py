"""Offline lead exchange. Only opaque identifiers and counts leave the encrypted store."""
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4

from cryptography.fernet import InvalidToken
from openpyxl import Workbook
from pydantic import Field, StrictBool, field_validator
from sqlalchemy import select

from app.persistence import tables as db
from app.services import campaigns, leads, workbooks
from app.services.common import DomainError, audit, payload_hash, store_ref

COLUMNS = ("手机号", "姓名", "意向楼盘", "意向工艺", "来源类型", "接触日期", "计划名", "来源记录号")
REF = ("lead_xlsx", "offline-v1", "lead_touch")


class Entry(leads.ContactFields):
    campaign: str = Field(min_length=1, max_length=120)
    event: str = Field(min_length=1, max_length=128)

    @field_validator("phone", mode="before")
    @classmethod
    def number(cls, value):
        return str(value) if isinstance(value, int) else value

    @field_validator("estate", "craft", mode="before")
    @classmethod
    def optional(cls, value):
        return "" if value is None else value


def template():
    return workbooks.template(COLUMNS)


def read_sheet(raw):
    return workbooks.read_sheet(raw, COLUMNS, Entry, 500)


def process(conn, actor, sheet, raw, *, preview, expected, settings):
    campaigns.require(actor, "lead_staff")
    vault = leads.Vault(settings, conn)
    entries, errors = sheet
    c, v, l, ref = db.campaign, db.video, db.lead, db.external_ref

    def rows(query):
        return conn.execute(query if preview else query.with_for_update())

    plans = {p.name: p for p in rows(select(c.c.id, c.c.name, v.c.published_at).join(v).where(
        c.c.seed_namespace == actor.seed_namespace, c.c.video_id.in_(campaigns.video_ids(actor, write=True)),
        c.c.name.in_({r.campaign for r in entries.values()}),
    ).order_by(c.c.id))}
    phones = {vault.digest(r.phone) for r in entries.values()}
    existing = {r.phone_digest: r for r in rows(select(
        l.c.phone_digest, l.c.revision, leads.visible(actor).label("allowed"),
    ).where(l.c.seed_namespace == actor.seed_namespace, l.c.phone_digest.in_(phones)).order_by(l.c.phone_digest))}
    keys = {i: vault.digest("event:" + r.event) for i, r in entries.items()}
    known = dict(rows(select(ref.c.external_id, ref.c.payload_hash).where(
        ref.c.seed_namespace == actor.seed_namespace, ref.c.provider == REF[0], ref.c.namespace == REF[1],
        ref.c.object_type == REF[2], ref.c.external_id.in_(set(keys.values())),
    ).order_by(ref.c.external_id)).all())
    pending, new_phones, skipped = [], set(), 0
    for index, row in entries.items():
        plan = plans.get(row.campaign)
        phone = vault.digest(row.phone)
        previous = existing.get(phone)
        if not plan or (previous and not previous.allowed):
            errors[index] = "请联系操盘手核对计划、来源和分配"
            continue
        if row.day < (plan.published_at + timedelta(hours=8)).date():
            errors[index] = "接触日期早于成片发布日"
            continue
        key = keys[index]
        digest = vault.digest("row:" + payload_hash(row.model_dump(mode="json")))
        if key in known:
            if digest == known[key]:
                skipped += 1
            else:
                errors[index] = "来源记录号已对应其他内容，请核对原记录"
            continue
        known[key] = digest
        if not previous:
            new_phones.add(phone)
        contact = leads.Contact(campaign_id=plan.id, **row.model_dump(exclude={"campaign", "event"}))
        pending.append((contact, key, digest))
    stats = dict(created=len(new_phones), merged=len(pending) - len(new_phones), skipped=skipped)
    signature = vault.digest("import:" + payload_hash(dict(
        actor=actor.id, file=sha256(raw).hexdigest(), plans=sorted(p.id for p in plans.values()),
        revisions=sorted((k, r.revision) for k, r in existing.items()), pending=[key for _, key, _ in pending],
    )))
    if preview:
        return dict(**stats, preview_hash=signature, errors=[dict(row=i, message=errors[i]) for i in sorted(errors)])
    if errors:
        raise DomainError(422, "INVALID_LEADS", f"第 {min(errors)} 行{errors[min(errors)]}，整批未写入。")
    if expected != signature:
        raise DomainError(409, "STALE_IMPORT", "文件或客资已变化，请重新预检。")
    for contact, key, digest in pending:
        _, touch = leads.capture_touch(conn, actor, contact, vault)
        store_ref(conn, actor, *REF, key, touch, digest)
    audit(conn, actor, "lead.import", "lead_batch", str(uuid4()), after=stats)
    return stats


class Selection(campaigns.Input):
    ids: list[UUID] = Field(min_length=1, max_length=20)


class Confirmation(Selection):
    ticket: str = Field(max_length=1024)
    confirmed: StrictBool


def export(conn, actor, body, settings, *, preview):
    actor.require_operator()
    vault = leads.Vault(settings, conn)
    l = db.lead
    rows = conn.execute(select(l).where(
        l.c.seed_namespace == actor.seed_namespace, leads.visible(actor), l.c.id.in_([str(i) for i in body.ids]),
    ).order_by(l.c.id).with_for_update()).mappings().all()
    if len(rows) != len(body.ids):
        raise DomainError(409, "EXPORT_SELECTION", "请重新选择可访问的客资。")
    signature = payload_hash(dict(actor=actor.id, scope="masked-v1", rows=[(r["id"], r["revision"]) for r in rows]))
    if preview:
        ticket = vault.box.encrypt(uuid4().bytes + signature.encode())
        return {"count": len(rows), "ticket": ticket.decode()}
    try:
        payload = vault.box.decrypt(body.ticket.encode(), ttl=300)
        valid = body.confirmed and payload[16:] == signature.encode()
    except InvalidToken:
        valid = False
    if not valid:
        raise DomainError(409, "EXPORT_CONFIRM", "确认已失效或客资有变化，请重新确认。")
    # Reserve the server-issued event ID atomically. A second confirmation hits the audit PK.
    event_id = str(UUID(bytes=payload[:16]))
    audit(conn, actor, "lead.export_masked", "lead_export", event_id, event_id=event_id,
          after={"count": len(rows), "masked": True, "ids": [r["id"] for r in rows]})
    book = Workbook()
    book.active.append(["脱敏手机号", "跟进阶段", "有效线索"])
    for row in rows:
        phone = leads.masked_phone(vault.open(row["details"])["phone"])
        book.active.append([phone, row["stage"], "是" if row["valid"] else "否"])
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()
