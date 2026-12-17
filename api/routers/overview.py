"""Overview KPI router."""

from __future__ import annotations

from typing import Annotated

import duckdb
from fastapi import APIRouter, Depends

from api.db import get_db
from api.queries import query_overview

router = APIRouter(prefix="/api", tags=["overview"])


@router.get("/overview")
def get_overview(con: Annotated[duckdb.DuckDBPyConnection, Depends(get_db)]) -> dict[str, object]:
    """Return high-level clinical warehouse KPIs."""
    return query_overview(con)
