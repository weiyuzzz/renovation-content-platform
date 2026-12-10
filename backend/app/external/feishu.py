from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field


class PlatformCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    douyin: str | None
    xiaohongshu: str | None
    wechat_moments: str | None


class PlatformTitles(BaseModel):
    model_config = ConfigDict(extra="forbid")
    douyin: list[str]
    xiaohongshu: list[str]
    wechat_moments: list[str]


class ScriptContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_provider: str | None
    construction_phase: str | None
    main_content: str | None
    opening: str | None
    middle: str | None
    ending: str | None
    compliance_checklist: list[str]
    platform_copy: PlatformCopy
    cover_title_reference: str | None
    alternative_titles: PlatformTitles
    video_tag_references: list[str]


class FeishuScript(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=1, max_length=191)
    ip_key: str = Field(min_length=1, max_length=191)
    title: str = Field(min_length=1, max_length=255)
    content: ScriptContent


class FeishuScriptReader(Protocol):
    def read_scripts(self) -> list[FeishuScript]: ...
