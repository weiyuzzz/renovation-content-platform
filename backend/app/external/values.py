from typing import Annotated

from pydantic import Field, HttpUrl, UrlConstraints

Counter = Annotated[int, Field(ge=0, le=(1 << 63) - 1)]
PlatformUrl = Annotated[HttpUrl, UrlConstraints(max_length=2048)]

ExternalKey = Annotated[str, Field(min_length=1, max_length=191, pattern=r"^\S+$")]
