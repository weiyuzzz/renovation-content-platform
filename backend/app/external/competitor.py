from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.external.values import Counter, PlatformUrl


class CompetitorAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=1, max_length=191)
    platform: str = Field(min_length=1, max_length=24)
    name: str = Field(min_length=1, max_length=150)
    follower_count: Counter | None = None
    direction: str | None = None
    notes: str | None = None


class CompetitorVideo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=1, max_length=191)
    account_key: str = Field(min_length=1, max_length=191)
    url: PlatformUrl
    views: Counter | None = None
    likes: Counter | None = None
    comments: Counter | None = None
    collected_at: AwareDatetime


class CompetitorDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accounts: list[CompetitorAccount] = Field(max_length=200)
    videos: list[CompetitorVideo] = Field(max_length=1000)


class CompetitorReader(Protocol):
    def read_dataset(self) -> CompetitorDataset: ...


class CompetitorImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["mock", "manual"] = "mock"
    data: CompetitorDataset | None = None
