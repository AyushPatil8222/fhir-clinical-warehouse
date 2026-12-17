"""FastAPI TestClient tests verifying API responses match direct SQL against Gold."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from api.main import app
from fhir_warehouse.config import get_repo_root
from fhir_warehouse.silver import run_silver


@pytest.fixture()
def gold_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Build a self-contained Silver + Gold DuckDB from the 5-patient fixture."""
    repo_root = get_repo_root()
    local_gold = repo_root / "data" / "gold" / "warehouse.duckdb"
    local_clean_dq = repo_root / "data" / "silver" / "_quality_summary.json"
    local_noisy_dq = repo_root / "data" / "noisy_silver" / "_quality_summary.json"

    if local_gold.exists() and local_clean_dq.exists():
        monkeypatch.setenv("GOLD_DUCKDB_PATH", str(local_gold))
        monkeypatch.setenv("SILVER_QUALITY_SUMMARY", str(local_clean_dq))
        if local_noisy_dq.exists():
            monkeypatch.setenv("NOISY_QUALITY_SUMMARY", str(local_noisy_dq))
        return local_gold, local_clean_dq

    fixture_dir = repo_root / "tests" / "fixtures" / "synthea_5pt"
    silver_dir = tmp_path / "silver"
    gold_db = tmp_path / "gold.duckdb"
    run_silver(fixture_dir, silver_dir)

    env = os.environ.copy()
    env["SILVER_DIR"] = silver_dir.resolve().as_posix()
    env["DBT_DUCKDB_PATH"] = gold_db.resolve().as_posix()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "dbt.cli.main",
            "build",
            "--project-dir",
            "dbt",
            "--profiles-dir",
            "dbt",
        ],
        cwd=repo_root,
        env=env,
        check=True,
    )

    clean_dq = silver_dir / "_quality_summary.json"
    monkeypatch.setenv("GOLD_DUCKDB_PATH", str(gold_db))
    monkeypatch.setenv("SILVER_QUALITY_SUMMARY", str(clean_dq))
    monkeypatch.setenv("NOISY_QUALITY_SUMMARY", str(tmp_path / "missing_noisy.json"))
    return gold_db, clean_dq


def test_docs_and_health() -> None:
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200


def test_overview_matches_gold_sql(gold_env: tuple[Path, Path]) -> None:
    gold_db, _ = gold_env
    client = TestClient(app)
    resp = client.get("/api/overview")
    assert resp.status_code == 200
    data = resp.json()

    con = duckdb.connect(str(gold_db), read_only=True)
    total_patients, diabetes = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE has_diabetes) FROM dim_patient"
    ).fetchone()
    eligible, readmits = con.execute(
        "SELECT count(*) FILTER (WHERE is_readmit_eligible), "
        "count(*) FILTER (WHERE readmit_30d) FROM fct_encounters"
    ).fetchone()
    con.close()

    assert data["total_patients"] == total_patients
    assert data["chronic_prevalence"]["diabetes"] == diabetes
    assert data["eligible_discharges"] == eligible
    assert data["readmissions_30d"] == readmits


def test_readmissions_endpoints_match_gold_sql(gold_env: tuple[Path, Path]) -> None:
    gold_db, _ = gold_env
    client = TestClient(app)

    # Invalid group_by returns 422
    assert client.get("/api/readmissions?group_by=invalid").status_code == 422

    con = duckdb.connect(str(gold_db), read_only=True)
    for dim in ("condition", "age_band", "year"):
        resp = client.get(f"/api/readmissions?group_by={dim}")
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["group_by"] == dim
        if dim == "age_band":
            expected = {
                r[0]: (r[1], r[2])
                for r in con.execute(
                    """
                    SELECT p.age_band,
                           count(*)::integer,
                           count(*) FILTER (WHERE e.readmit_30d)::integer
                    FROM fct_encounters AS e
                    JOIN dim_patient AS p ON e.patient_id = p.patient_id
                    WHERE e.is_readmit_eligible
                    GROUP BY p.age_band
                    """
                ).fetchall()
            }
            actual = {
                item["group"]: (item["eligible_discharges"], item["readmissions_30d"])
                for item in payload["items"]
            }
            assert actual == expected
        elif dim == "year":
            expected_sum = con.execute(
                "SELECT count(*) FROM fct_encounters "
                "WHERE is_readmit_eligible AND encounter_year IS NOT NULL"
            ).fetchone()[0]
            assert sum(i["eligible_discharges"] for i in payload["items"]) == expected_sum
    con.close()


def test_chronic_care_matches_gold_sql(gold_env: tuple[Path, Path]) -> None:
    gold_db, _ = gold_env
    client = TestClient(app)
    resp = client.get("/api/chronic-care")
    assert resp.status_code == 200
    data = resp.json()

    con = duckdb.connect(str(gold_db), read_only=True)
    diab_total, a1c_gt_8, bp_ctrl = con.execute(
        """
        SELECT
            count(*) FILTER (WHERE has_diabetes)::integer,
            count(*) FILTER (WHERE has_diabetes AND hba1c_poor_control)::integer,
            count(*) FILTER (WHERE (has_diabetes OR has_hypertension) AND bp_controlled)::integer
        FROM mart_chronic_care
        """
    ).fetchone()
    con.close()

    assert data["diabetes_total"] == diab_total
    assert data["diabetes_hba1c_gt_8"] == a1c_gt_8
    assert data["bp_controlled_count"] == bp_ctrl


def test_data_quality_endpoint(gold_env: tuple[Path, Path]) -> None:
    client = TestClient(app)
    resp = client.get("/api/data-quality")
    assert resp.status_code == 200
    data = resp.json()
    assert data["clean_totals"]["quarantined"] == 0
    assert len(data["clean_by_resource"]) == 8
