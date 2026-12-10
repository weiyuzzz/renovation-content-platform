from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Kind = Literal["video", "image", "cover"]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


class Tags(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[Tag] = Field(default_factory=list, max_length=12)


class BatchTags(Tags):
    material_ids: list[UUID] = Field(min_length=1, max_length=50)


class Upload(Tags):
    ip_id: UUID
    kind: Kind
    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material_id: UUID
    usage_position: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None


class Archive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    archived: bool
