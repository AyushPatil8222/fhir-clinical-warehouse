"""Chronic care analytics router."""

from __future__ import annotations

from typing import Annotated

import duckdb
from fastapi import APIRouter, Depends

from api.db import get_db
from api.queries import query_chronic_care

router = APIRouter(prefix="/api", tags=["chronic-care"])


@router.get("/chronic-care")
def get_chronic_care(
    con: Annotated[duckdb.DuckDBPyConnection, Depends(get_db)],
) -> dict[str, object]:
    """Return diabetes and hypertension control metrics and biomarker summaries."""
    return query_chronic_care(con)
