from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.contracts.material import Reference

Line = Annotated[str, StringConstraints(max_length=600)]
Body = Annotated[str, StringConstraints(max_length=15000)]
Scope = Literal["general", "local_ads"]


class PlatformCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    douyin: Body | None
    xiaohongshu: Body | None
    wechat_moments: Body | None


class PlatformTitles(BaseModel):
    model_config = ConfigDict(extra="forbid")
    douyin: list[Line] = Field(max_length=20)
    xiaohongshu: list[Line] = Field(max_length=20)
    wechat_moments: list[Line] = Field(max_length=20)


class ScriptContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_provider: Line | None
    construction_phase: Line | None
    main_content: Body | None
    opening: Body | None
    middle: Body | None
    ending: Body | None
    compliance_checklist: list[Line] = Field(max_length=50)
    platform_copy: PlatformCopy
    cover_title_reference: Line | None
    alternative_titles: PlatformTitles
    video_tag_references: list[Line] = Field(max_length=40)


class ScriptDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ip_id: UUID
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    content: ScriptContent
    materials: list[Reference] | None = Field(default=None, max_length=50)


class DraftUpdate(ScriptDraft):
    expected_revision: int = Field(ge=1)


class ScriptCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["submit", "approve", "return", "revise"]
    expected_revision: int = Field(ge=1)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    scope: Scope = "general"
    medium_reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""


class ScanRequest(BaseModel):
    expected_revision: int = Field(ge=1)
    scope: Scope = "general"
