from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.script import ScriptContent
from app.external.values import ExternalKey


class FeishuScript(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=1, max_length=191)
    ip_key: str = Field(min_length=1, max_length=191)
    title: str = Field(min_length=1, max_length=255)
    content: ScriptContent


class FeishuScriptReader(Protocol):
    def read_scripts(self) -> list[FeishuScript]: ...


class FeishuIdentity(BaseModel):
    """An external subject only. Never an internal grant or a signed-in session."""
    model_config = ConfigDict(extra="forbid")
    tenant_key: ExternalKey
    open_id: ExternalKey


class FeishuNotice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient: FeishuIdentity
    event: Literal["script.submitted", "script.approved", "script.returned"]
    script_ref: ExternalKey
    version: int = Field(strict=True, ge=1)


class FeishuIdentityReader(Protocol):
    def read_identity(self) -> FeishuIdentity: ...


class FeishuNoticePreview(Protocol):
    def preview(self, notice: FeishuNotice) -> str: ...
