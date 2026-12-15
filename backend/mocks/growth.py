"""Synthetic readers for contract tests. Never mounted in an account workspace."""
from datetime import UTC, date, datetime
from decimal import Decimal

from app.external.douyin import PlaybackEntry
from app.external.feishu import FeishuIdentity, FeishuNotice
from app.external.qianchuan import DailySpend
from app.external.wecom import WeComContact


class MockGrowthReader:
    def read_identity(self) -> FeishuIdentity:
        return FeishuIdentity(tenant_key="mock-tenant", open_id="mock-open")

    def preview(self, notice: FeishuNotice) -> str:
        if notice.recipient != self.read_identity():
            raise ValueError("仅支持当前模拟租户和接收人。")
        label = {"script.submitted": "已提交", "script.approved": "已定稿", "script.returned": "已退回"}
        return f"【模拟预览】脚本 {notice.script_ref} V{notice.version} {label[notice.event]}"

    def read_video_metrics(self, account_ref: str, external_video_id: str) -> PlaybackEntry:
        if (account_ref, external_video_id) != ("mock-account", "mock-video"):
            raise LookupError("没有匹配的模拟成片。")
        return PlaybackEntry(observed_at=datetime(2025, 9, 20, tzinfo=UTC), views=100, likes=0)

    def read_daily(self, advertiser_external_id: str, day: date) -> list[DailySpend]:
        if advertiser_external_id != "mock-advertiser" or day != date(2025, 9, 20):
            return []
        return [DailySpend(advertiser_external_id=advertiser_external_id, campaign_external_id="mock-campaign",
                           day=day, currency="CNY", cost_yuan=Decimal("30.12"), impressions=100, clicks=5, forms=4)]

    def read_contacts(self, corp_id: str, day: date) -> list[WeComContact]:
        if corp_id != "mock-corp" or day != date(2025, 9, 20):
            return []
        return [WeComContact(corp_id=corp_id, event_id="mock-event", external_userid="mock-customer",
                             occurred_at=datetime(2025, 9, 19, 17, tzinfo=UTC), name="演练客户",
                             phone="13900000088", source="表单")]
