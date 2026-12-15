from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.external.values import ExternalKey


@dataclass(frozen=True)
class CampaignVideoReference:
    advertiser_external_id: str
    campaign_external_id: str
    published_video_id: UUID


class QianchuanAssociationReader(Protocol):
    def find_video_reference(
        self, advertiser_external_id: str, campaign_external_id: str,
    ) -> CampaignVideoReference | None: ...


class DailySpend(BaseModel):
    """Normalized read-only report. The adapter must convert source units explicitly."""
    model_config = ConfigDict(extra="forbid")
    advertiser_external_id: ExternalKey
    campaign_external_id: ExternalKey
    day: date
    currency: Literal["CNY"]
    cost_yuan: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    impressions: StrictInt = Field(ge=0)
    clicks: StrictInt = Field(ge=0)
    forms: StrictInt = Field(ge=0)


class DailySpendReader(Protocol):
    def read_daily(self, advertiser_external_id: str, day: date) -> list[DailySpend]: ...
