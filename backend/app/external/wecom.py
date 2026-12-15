"""Provisional WeCom contact contract. No assumptions about access to a phone number."""
from datetime import date
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, SecretStr

from app.external.values import ExternalKey


class WeComContact(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    corp_id: ExternalKey
    event_id: ExternalKey
    external_userid: ExternalKey
    occurred_at: AwareDatetime
    phone: SecretStr | None = None
    name: SecretStr | None = None
    source: Literal["视频", "直播", "私信", "表单"] | None = None


class WeComReader(Protocol):
    def read_contacts(self, corp_id: str, day: date) -> list[WeComContact]: ...
