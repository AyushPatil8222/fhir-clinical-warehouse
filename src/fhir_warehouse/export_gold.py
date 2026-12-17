"""Gold layer exporter: writes Gold Parquet and pre-aggregated static JSON for web/."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import duckdb

from api.queries import (
    query_chronic_care,
    query_data_quality,
    query_overview,
    query_readmissions,
)
from fhir_warehouse.config import load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

GOLD_TABLES = ("dim_patient", "fct_encounters", "fct_observations", "mart_chronic_care")


def export_gold_parquet(duckdb_path: Path, output_dir: Path) -> dict[str, int]:
    """Export Gold mart tables from DuckDB to Parquet files."""
    if not duckdb_path.exists():
        raise FileNotFoundError(f"Gold DuckDB file not found: {duckdb_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(duckdb_path), read_only=True)
    counts: dict[str, int] = {}
    try:
        for table in GOLD_TABLES:
            dest = (output_dir / f"{table}.parquet").resolve().as_posix()
            con.execute(f"COPY {table} TO '{dest}' (FORMAT PARQUET, OVERWRITE_OR_IGNORE true)")
            row_count = int(con.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
            counts[table] = row_count
            logger.info("Exported %-20s -> %s (%d rows)", table, dest, row_count)
    finally:
        con.close()
    return counts


def export_static_json(
    duckdb_path: Path,
    clean_summary_path: Path,
    noisy_summary_path: Path,
    json_dir: Path,
) -> dict[str, int]:
    """Export pre-aggregated endpoint JSON payloads for static frontend hosting."""
    if not duckdb_path.exists():
        raise FileNotFoundError(f"Gold DuckDB file not found: {duckdb_path}")

    json_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(duckdb_path), read_only=True)
    payloads: dict[str, object] = {}
    try:
        payloads["overview.json"] = query_overview(con)
        for dim in ("condition", "age_band", "year"):
            payloads[f"readmissions_{dim}.json"] = query_readmissions(con, dim)
        payloads["chronic_care.json"] = query_chronic_care(con)
    finally:
        con.close()

    if clean_summary_path.exists():
        payloads["data_quality.json"] = query_data_quality(clean_summary_path, noisy_summary_path)

    sizes: dict[str, int] = {}
    for filename, data in payloads.items():
        target = json_dir / filename
        target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        sizes[filename] = target.stat().st_size

    total_bytes = sum(sizes.values())
    logger.info(
        "Exported %d static JSON files to %s (total=%d bytes)",
        len(sizes),
        json_dir,
        total_bytes,
    )
    return sizes


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Gold Parquet and static web JSON")
    parser.add_argument("--duckdb-path", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--json-dir", type=Path, default=None)
    args = parser.parse_args()

    cfg = load_config()
    duckdb_path = args.duckdb_path or cfg.path("gold_duckdb")
    output_dir = args.output_dir or cfg.path("gold_parquet")
    json_dir = args.json_dir or (cfg.repo_root / "web" / "public" / "data")
    clean_summary = cfg.path("silver_quality_summary")
    noisy_summary = cfg.path("noisy_silver") / "_quality_summary.json"

    export_gold_parquet(duckdb_path, output_dir)
    export_static_json(duckdb_path, clean_summary, noisy_summary, json_dir)


if __name__ == "__main__":
    main()
