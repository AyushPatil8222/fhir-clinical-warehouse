"""Read-only DuckDB connection and path helpers for the API."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import duckdb
from fastapi import HTTPException

from fhir_warehouse.config import load_config


def get_gold_db_path() -> Path:
    """Resolve the Gold DuckDB path from env or config."""
    override = os.environ.get("GOLD_DUCKDB_PATH")
    if override:
        return Path(override)
    return load_config().path("gold_duckdb")


def get_silver_summary_path() -> Path:
    """Resolve the clean Silver quality summary path."""
    override = os.environ.get("SILVER_QUALITY_SUMMARY")
    if override:
        return Path(override)
    return load_config().path("silver_quality_summary")


def get_noisy_summary_path() -> Path:
    """Resolve the noisy Silver quality summary path."""
    override = os.environ.get("NOISY_QUALITY_SUMMARY")
    if override:
        return Path(override)
    return load_config().path("noisy_silver") / "_quality_summary.json"


def get_db() -> Iterator[duckdb.DuckDBPyConnection]:
    """FastAPI dependency yielding a read-only DuckDB connection."""
    db_path = get_gold_db_path()
    if not db_path.exists():
        raise HTTPException(
            status_code=503,
            detail=f"Gold database not found at {db_path}. Run `uv run python tasks.py gold`.",
        )
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        yield con
    finally:
        con.close()
