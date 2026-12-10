from typing import Annotated

from pydantic import Field, HttpUrl, UrlConstraints

Counter = Annotated[int, Field(ge=0, le=(1 << 63) - 1)]
PlatformUrl = Annotated[HttpUrl, UrlConstraints(max_length=2048)]
