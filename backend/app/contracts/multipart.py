from typing import Annotated
from pydantic import Field, StringConstraints

from app.contracts.material import Upload
from app.core.media_store import MAX_BYTES

PART_BYTES = 8 * 1024**2
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class MultipartUpload(Upload):
    mime: Annotated[str, StringConstraints(max_length=30)]
    size: int = Field(gt=0, le=MAX_BYTES)
    hashes: list[Digest] = Field(min_length=1, max_length=MAX_BYTES // PART_BYTES)
