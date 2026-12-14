from decimal import Decimal
from typing import Protocol
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.external.values import Counter, PlatformUrl


class PublicationEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform_account_id: UUID
    external_video_id: str = Field(min_length=1, max_length=191)
    url: PlatformUrl
    published_at: AwareDatetime
    advertise: bool = Field(default=False, strict=True)


class PlaybackEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observed_at: AwareDatetime
    views: Counter | None = None
    likes: Counter | None = None
    comments: Counter | None = None
    completion_rate: Decimal | None = Field(default=None, ge=0, le=1, max_digits=6, decimal_places=5)


class DouyinPlaybackReader(Protocol):
    def read_video_metrics(self, account_ref: str, external_video_id: str) -> PlaybackEntry: ...
