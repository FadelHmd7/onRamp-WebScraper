"""Response shapes shared by the routes. They are also the OpenAPI schemas."""

from typing import Annotated

from fastapi import Path
from pydantic import BaseModel

BIGINT_MAX = 2**63 - 1
INT_MAX = 2**31 - 1

# Ids in a path are bounded by their column's type: a number PostgreSQL cannot
# hold would otherwise reach the query and fail there with a 500, not a 404.
RowId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]
SmallRowId = Annotated[int, Path(ge=1, le=INT_MAX)]  # INTEGER columns
VersionNumber = Annotated[int, Path(ge=1, le=INT_MAX)]


class Page[T](BaseModel):
    """One page of a list: limit/offset with the total, so a UI can show "21-40 of 615"."""

    items: list[T]
    total: int
    limit: int
    offset: int
