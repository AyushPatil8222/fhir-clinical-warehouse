"""Tests for 30-day readmission edge cases (readmit, transfer, death, censored) and prediabetes."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import duckdb

from fhir_warehouse.config import get_repo_root
from fhir_warehouse.silver import run_silver


def test_readmission_edge_cases(tmp_path: Path) -> None:
    repo_root = get_repo_root()
    fixture_dir = repo_root / "tests" / "fixtures" / "readmit_edge_cases"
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

    con = duckdb.connect(str(gold_db), read_only=True)
    rows = {
        row[0]: {
            "is_inpatient": row[1],
            "is_transfer": row[2],
            "is_readmit_eligible": row[3],
            "readmit_30d": row[4],
            "days_to_next_inpatient": row[5],
        }
        for row in con.execute(
            """
            SELECT encounter_id, is_inpatient, is_transfer, is_readmit_eligible,
                   readmit_30d, days_to_next_inpatient
            FROM fct_encounters
            """
        ).fetchall()
    }

    # 1. True 30-day readmission (ignores intermediate AMB encounter enc-r-amb)
    assert rows["enc-r1"]["is_readmit_eligible"] is True
    assert rows["enc-r1"]["readmit_30d"] is True
    assert rows["enc-r1"]["days_to_next_inpatient"] == 15

    # Ambulatory encounter is not inpatient / not eligible
    assert rows["enc-r-amb"]["is_inpatient"] is False
    assert rows["enc-r-amb"]["is_readmit_eligible"] is False
    assert rows["enc-r-amb"]["readmit_30d"] is False

    # 2. Same-day inter-facility transfer (<=24h to different org)
    assert rows["enc-t1"]["is_transfer"] is True
    assert rows["enc-t1"]["is_readmit_eligible"] is False
    assert rows["enc-t1"]["readmit_30d"] is False

    # 3. In-hospital death
    assert rows["enc-d1"]["is_readmit_eligible"] is False
    assert rows["enc-d1"]["readmit_30d"] is False

    # 4. Right-censored discharge (within 30 days of max dataset date)
    assert rows["enc-c1"]["is_readmit_eligible"] is False
    assert rows["enc-c1"]["readmit_30d"] is False

    # 5. Prediabetes (714628002) is excluded from has_diabetes
    diab = dict(con.execute("SELECT patient_id, has_diabetes FROM dim_patient").fetchall())
    assert diab["p-readmit"] is True
    assert diab["p-censored"] is False
    con.close()
