"""Data quality summary router."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api.db import get_noisy_summary_path, get_silver_summary_path
from api.queries import query_data_quality

router = APIRouter(prefix="/api", tags=["data-quality"])


@router.get("/data-quality")
def get_data_quality() -> dict[str, object]:
    """Return clean and noisy Silver data-quality summaries."""
    try:
        return query_data_quality(get_silver_summary_path(), get_noisy_summary_path())
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
