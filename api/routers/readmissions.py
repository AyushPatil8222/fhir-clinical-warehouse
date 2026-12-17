"""30-day readmissions router."""

from __future__ import annotations

from typing import Annotated

import duckdb
from fastapi import APIRouter, Depends, Query

from api.db import get_db
from api.queries import GroupByDim, query_readmissions

router = APIRouter(prefix="/api", tags=["readmissions"])


@router.get("/readmissions")
def get_readmissions(
    con: Annotated[duckdb.DuckDBPyConnection, Depends(get_db)],
    group_by: Annotated[GroupByDim, Query()] = "condition",
) -> dict[str, object]:
    """Return 30-day inpatient readmission metrics grouped by condition, age_band, or year."""
    return query_readmissions(con, group_by)
