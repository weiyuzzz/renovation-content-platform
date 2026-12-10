from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class CampaignVideoReference:
    advertiser_external_id: str
    campaign_external_id: str
    published_video_id: UUID


class QianchuanAssociationReader(Protocol):
    def find_video_reference(
        self, advertiser_external_id: str, campaign_external_id: str,
    ) -> CampaignVideoReference | None: ...
