from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.external.feishu import FeishuIdentity, FeishuNotice
from app.services.common import DomainError
from app.services.external_preview import contact_entry, spend_entries
from mocks.feishu import MockFeishuScriptReader
from mocks.growth import MockGrowthReader

DAY = date(2025, 9, 20)


def test_feishu_draft_identity_and_notice_only():
    script = MockFeishuScriptReader().read_scripts()[0]
    reader = MockGrowthReader()
    notice = FeishuNotice(recipient=reader.read_identity(), event="script.submitted",
                          script_ref=script.source_key, version=1)
    assert "模拟预览" in reader.preview(notice)
    with pytest.raises(ValidationError):
        FeishuIdentity(tenant_key="mock-tenant", open_id="mock-open", roles=["operator"])
    with pytest.raises(ValueError):
        reader.preview(notice.model_copy(update={"recipient": FeishuIdentity(tenant_key="other", open_id="mock-open")}))


def test_playback_and_spend_scopes():
    reader = MockGrowthReader()
    video = reader.read_video_metrics("mock-account", "mock-video")
    assert video.comments is None and video.likes == 0
    with pytest.raises(LookupError):
        reader.read_video_metrics("other", "mock-video")
    rows = reader.read_daily("mock-advertiser", DAY)
    bindings = {("mock-advertiser", "mock-campaign"): "演练计划"}
    entry, = spend_entries(rows, bindings)
    assert entry.cost == Decimal("30.12") and entry.forms == 4
    assert reader.read_daily("other", DAY) == []
    with pytest.raises(DomainError):
        spend_entries(rows * 2, bindings)
    with pytest.raises(DomainError):
        spend_entries(rows, {("other", "mock-campaign"): "演练计划"})


def test_wecom_event_and_missing_consent_fields():
    reader = MockGrowthReader()
    row, = reader.read_contacts("mock-corp", DAY)
    assert row.phone.get_secret_value() not in row.model_dump_json() and "演练客户" not in repr(row)
    plan = uuid4()
    bindings = {("mock-corp", "mock-event"): plan, ("mock-corp", "other"): plan}
    key, item = contact_entry(row, bindings)
    assert item.day == DAY and item.campaign_id == plan
    assert contact_entry(row.model_copy(update={"event_id": "other"}), bindings)[0] != key
    with pytest.raises(DomainError):
        contact_entry(row.model_copy(update={"phone": None}), bindings)
    with pytest.raises(DomainError):
        contact_entry(row, {})
