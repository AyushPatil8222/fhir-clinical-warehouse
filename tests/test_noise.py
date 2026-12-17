"""Tests for noise injection, Bronze immutability, and quarantine accuracy."""

from __future__ import annotations

import shutil
from pathlib import Path

from fhir_warehouse.bronze import build_manifest
from fhir_warehouse.config import get_repo_root
from fhir_warehouse.noise import run_noise_pipeline
from fhir_warehouse.silver import run_silver


def test_noise_injection_preserves_bronze_and_catches_all_defects(tmp_path: Path) -> None:
    repo_root = get_repo_root()
    fixture_src = repo_root / "tests" / "fixtures" / "synthea_5pt"
    bronze_dir = tmp_path / "bronze" / "raw"
    shutil.copytree(fixture_src, bronze_dir)

    manifest_before = build_manifest(
        bronze_dir, tmp_path / "bronze" / "_manifest.json", seed=42, population=5
    )

    # Clean Silver run must have zero quarantines
    clean_summary = run_silver(bronze_dir, tmp_path / "clean_silver")
    assert clean_summary["totals"]["quarantined"] == 0

    noise_cfg = {
        "seed": 99,
        "duplicate_patients": 2,
        "duplicate_encounters": 3,
        "null_id_observations": 2,
        "bad_date_encounters": 3,
        "orphan_patient_observations": 2,
        "orphan_encounter_conditions": 2,
        "missing_code_conditions": 2,
        "invalid_numeric_observations": 2,
    }
    noisy_bronze = tmp_path / "noisy_bronze"
    noisy_silver = tmp_path / "noisy_silver"

    injected, noisy_summary, report_rows = run_noise_pipeline(
        bronze_raw_dir=bronze_dir,
        noisy_bronze_dir=noisy_bronze,
        noisy_silver_dir=noisy_silver,
        noise_cfg=noise_cfg,
    )

    # 1. Bronze sha256 values must be completely unchanged
    manifest_after = build_manifest(
        bronze_dir, tmp_path / "bronze" / "_manifest_after.json", seed=42, population=5
    )
    assert manifest_after["files"] == manifest_before["files"]

    # 2. Quarantine counts per resource and reason_code must exactly equal injected counts
    for resource_type, expected_reasons in injected.items():
        actual_reasons = noisy_summary["by_resource"][resource_type]["by_reason"]
        assert actual_reasons == expected_reasons

    # 3. Markdown and Parquet reports exist
    assert (noisy_silver / "_data_quality_report.md").exists()
    assert (noisy_silver / "_data_quality_report.parquet").exists()
    assert len(report_rows) == 8
