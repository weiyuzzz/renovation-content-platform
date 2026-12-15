"""Map offline fixtures to existing inputs. No network, persistence, or inferred permissions."""
from datetime import timedelta, timezone
from uuid import UUID

from pydantic import ValidationError

from app.external.qianchuan import DailySpend
from app.external.wecom import WeComContact
from app.services import leads, spend
from app.services.common import DomainError, payload_hash


def spend_entries(rows: list[DailySpend], bindings: dict[tuple[str, str], str]):
    entries, seen = [], set()
    for row in rows:
        name = bindings.get((row.advertiser_external_id, row.campaign_external_id))
        if not name or not name.strip():
            raise DomainError(422, "PLAN_MAPPING", "缺少广告主与计划的联合映射。")
        entry = spend.Entry(name=name, day=row.day, cost=row.cost_yuan, impressions=row.impressions,
                            clicks=row.clicks, forms=row.forms)
        key = entry.name, entry.day
        if key in seen or entry.clicks > entry.impressions:
            raise DomainError(422, "REPORT_CONFLICT", "重复计划日或点击数超过曝光，请核对报表。")
        entries.append(entry)
        seen.add(key)
    return entries


def contact_entry(row: WeComContact, bindings: dict[tuple[str, str], UUID]):
    plan = bindings.get((row.corp_id, row.event_id))
    if not (plan and row.phone and row.name and row.source):
        raise DomainError(422, "CONTACT_MAPPING", "缺少计划映射或获授权的客资字段，需人工核对。")
    try:
        entry = leads.Contact(name=row.name.get_secret_value(), phone=row.phone.get_secret_value(),
                              source=row.source, campaign_id=plan,
                              day=row.occurred_at.astimezone(timezone(timedelta(hours=8))).date())
    except ValidationError:
        raise DomainError(422, "CONTACT_FIELDS", "客资字段格式不符合录入规则。") from None
    # Identity is not an event. Repeat contacts from the same person must remain distinct.
    event = payload_hash(dict(provider="wecom", corp=row.corp_id, event=row.event_id))
    return event, entry
