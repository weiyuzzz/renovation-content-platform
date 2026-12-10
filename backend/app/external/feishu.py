from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.contracts.script import ScriptContent


class FeishuScript(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=1, max_length=191)
    ip_key: str = Field(min_length=1, max_length=191)
    title: str = Field(min_length=1, max_length=255)
    content: ScriptContent


class FeishuScriptReader(Protocol):
    def read_scripts(self) -> list[FeishuScript]: ...
