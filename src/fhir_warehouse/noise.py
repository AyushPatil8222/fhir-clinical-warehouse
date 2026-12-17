"""Noise injection and data-quality reporting for Silver validation verification."""

from __future__ import annotations

import argparse
import json
import logging
import random
import shutil
import uuid
from pathlib import Path

import duckdb

from fhir_warehouse.config import load_config
from fhir_warehouse.silver import run_silver

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Resources processed by Silver (plus Medication lookup)
RELEVANT_PREFIXES = {
    "Patient",
    "Organization",
    "Practitioner",
    "Encounter",
    "Observation",
    "Condition",
    "Medication",
    "MedicationRequest",
    "Procedure",
}


def _read_lines(path: Path) -> list[str]:
    with path.open("rb") as fh:
        lines: list[str] = []
        for raw_line in fh:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                lines.append(stripped.decode("utf-8"))
            except UnicodeDecodeError:
                lines.append(stripped.decode("cp1252", errors="replace"))
        return lines


def _write_lines(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def inject_noise(
    bronze_raw_dir: Path,
    noisy_bronze_dir: Path,
    noise_cfg: dict[str, int],
) -> dict[str, dict[str, int]]:
    """Copy Bronze NDJSON files to noisy_bronze_dir and inject seeded defects."""
    if noisy_bronze_dir.resolve() == bronze_raw_dir.resolve():
        raise ValueError("noisy_bronze_dir must be distinct from bronze_raw_dir")

    if noisy_bronze_dir.exists():
        shutil.rmtree(noisy_bronze_dir)
    noisy_bronze_dir.mkdir(parents=True, exist_ok=True)

    for src in sorted(bronze_raw_dir.glob("*.ndjson")):
        if src.stem.split(".")[0] in RELEVANT_PREFIXES:
            shutil.copy2(src, noisy_bronze_dir / src.name)

    rng = random.Random(int(noise_cfg.get("seed", 99)))
    injected: dict[str, dict[str, int]] = {}

    # 1. Patient: duplicate IDs
    pat_path = noisy_bronze_dir / "Patient.ndjson"
    pat_lines = _read_lines(pat_path)
    n_dup_pat = min(int(noise_cfg.get("duplicate_patients", 3)), len(pat_lines))
    for idx in rng.sample(range(len(pat_lines)), n_dup_pat):
        pat_lines.append(pat_lines[idx])
    _write_lines(pat_path, pat_lines)
    injected["Patient"] = {"DUPLICATE_ID": n_dup_pat}

    # 2. Encounter: duplicate IDs + bad date ranges (new UUIDs with end < start so no cascade)
    enc_path = noisy_bronze_dir / "Encounter.ndjson"
    enc_lines = _read_lines(enc_path)
    n_dup_enc = min(int(noise_cfg.get("duplicate_encounters", 5)), len(enc_lines))
    eligible_bad_dates = [
        i
        for i, line in enumerate(enc_lines)
        if json.loads(line).get("period", {}).get("start")
        and json.loads(line).get("period", {}).get("end")
    ]
    n_bad_date = min(int(noise_cfg.get("bad_date_encounters", 5)), len(eligible_bad_dates))
    bad_date_idxs = rng.sample(eligible_bad_dates, n_bad_date)
    dup_idxs = rng.sample(range(len(enc_lines)), n_dup_enc)

    for idx in bad_date_idxs:
        obj = json.loads(enc_lines[idx])
        obj["id"] = f"bad-date-{uuid.UUID(int=rng.getrandbits(128))}"
        obj["period"]["end"] = "1900-01-01T00:00:00Z"
        enc_lines.append(json.dumps(obj))

    for idx in dup_idxs:
        enc_lines.append(enc_lines[idx])
    _write_lines(enc_path, enc_lines)
    injected["Encounter"] = {"DUPLICATE_ID": n_dup_enc, "INVALID_DATE_RANGE": n_bad_date}

    # 3. Observation: null IDs, orphan patients, invalid numerics (all on non-panel rows)
    obs_path = noisy_bronze_dir / "Observation.ndjson"
    obs_lines = _read_lines(obs_path)
    non_panel_numeric = [
        i
        for i, line in enumerate(obs_lines)
        if not json.loads(line).get("component")
        and json.loads(line).get("valueQuantity", {}).get("value") is not None
    ]
    rng.shuffle(non_panel_numeric)
    n_null_obs = min(int(noise_cfg.get("null_id_observations", 4)), len(non_panel_numeric))
    null_idxs = non_panel_numeric[:n_null_obs]
    rem = non_panel_numeric[n_null_obs:]

    n_orphan_obs = min(int(noise_cfg.get("orphan_patient_observations", 5)), len(rem))
    orphan_idxs = rem[:n_orphan_obs]
    rem = rem[n_orphan_obs:]

    n_bad_num = min(int(noise_cfg.get("invalid_numeric_observations", 4)), len(rem))
    bad_num_idxs = rem[:n_bad_num]

    for idx in null_idxs:
        obj = json.loads(obs_lines[idx])
        obj["id"] = ""
        obs_lines[idx] = json.dumps(obj)
    for idx in orphan_idxs:
        obj = json.loads(obs_lines[idx])
        obj["subject"] = {"reference": f"Patient/orphan-{uuid.UUID(int=rng.getrandbits(128))}"}
        obs_lines[idx] = json.dumps(obj)
    for idx in bad_num_idxs:
        obj = json.loads(obs_lines[idx])
        obj["valueQuantity"]["value"] = "not_a_number"
        obs_lines[idx] = json.dumps(obj)
    _write_lines(obs_path, obs_lines)
    injected["Observation"] = {
        "NULL_ID": n_null_obs,
        "ORPHAN_PATIENT": n_orphan_obs,
        "INVALID_NUMERIC": n_bad_num,
    }

    # 4. Condition: orphan encounters + missing codes
    cond_path = noisy_bronze_dir / "Condition.ndjson"
    cond_lines = _read_lines(cond_path)
    cond_with_enc = [
        i
        for i, line in enumerate(cond_lines)
        if json.loads(line).get("encounter", {}).get("reference")
    ]
    rng.shuffle(cond_with_enc)
    n_orphan_cond = min(int(noise_cfg.get("orphan_encounter_conditions", 4)), len(cond_with_enc))
    orphan_cond_idxs = set(cond_with_enc[:n_orphan_cond])
    for idx in orphan_cond_idxs:
        obj = json.loads(cond_lines[idx])
        obj["encounter"] = {"reference": f"Encounter/orphan-{uuid.UUID(int=rng.getrandbits(128))}"}
        cond_lines[idx] = json.dumps(obj)

    miss_pool = [i for i in range(len(cond_lines)) if i not in orphan_cond_idxs]
    n_miss_cond = min(int(noise_cfg.get("missing_code_conditions", 3)), len(miss_pool))
    for idx in rng.sample(miss_pool, n_miss_cond):
        obj = json.loads(cond_lines[idx])
        obj["code"] = {"coding": []}
        cond_lines[idx] = json.dumps(obj)
    _write_lines(cond_path, cond_lines)
    injected["Condition"] = {
        "ORPHAN_ENCOUNTER": n_orphan_cond,
        "MISSING_CODE": n_miss_cond,
    }

    manifest_path = noisy_bronze_dir / "_injection_manifest.json"
    manifest_path.write_text(json.dumps(injected, indent=2) + "\n", encoding="utf-8")
    logger.info("Injected seeded noise into %s: %s", noisy_bronze_dir, injected)
    return injected


def build_data_quality_report(
    quality_summary: dict[str, object],
    injected: dict[str, dict[str, int]],
    md_paths: list[Path],
    parquet_path: Path,
) -> list[dict[str, object]]:
    """Build Data Quality report (rule, rows_checked, rows_failed, pct_failed) as MD & Parquet."""
    by_res = quality_summary["by_resource"]
    rows: list[dict[str, object]] = []

    for resource_type, res_stats in by_res.items():
        rows_checked = int(res_stats["read"])
        caught_map: dict[str, int] = res_stats.get("by_reason", {})
        inj_map: dict[str, int] = injected.get(resource_type, {})
        rules = sorted(set(caught_map.keys()) | set(inj_map.keys()))
        for rule in rules:
            caught = int(caught_map.get(rule, 0))
            expected = int(inj_map.get(rule, 0))
            pct = round((100.0 * caught / rows_checked), 4) if rows_checked else 0.0
            rows.append(
                {
                    "resource_type": resource_type,
                    "rule": rule,
                    "rows_checked": rows_checked,
                    "rows_failed": caught,
                    "pct_failed": pct,
                    "injected_expected": expected,
                }
            )

    md_lines = [
        "# Silver Data Quality Report (Noisy Run)",
        "",
        "| Resource | Rule | Rows Checked | Injected | Caught (Failed) | % Failed |",
        "| :--- | :--- | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        md_lines.append(
            f"| {r['resource_type']} | `{r['rule']}` | {r['rows_checked']} | "
            f"{r['injected_expected']} | {r['rows_failed']} | {r['pct_failed']:.4f}% |"
        )
    md_text = "\n".join(md_lines) + "\n"
    for md_path in md_paths:
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md_text, encoding="utf-8")

    parquet_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE dq_report (
            resource_type VARCHAR,
            rule VARCHAR,
            rows_checked BIGINT,
            rows_failed BIGINT,
            pct_failed DOUBLE,
            injected_expected BIGINT
        )
        """
    )
    con.executemany(
        "INSERT INTO dq_report VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                r["resource_type"],
                r["rule"],
                r["rows_checked"],
                r["rows_failed"],
                r["pct_failed"],
                r["injected_expected"],
            )
            for r in rows
        ],
    )
    dest = parquet_path.resolve().as_posix()
    con.execute(f"COPY dq_report TO '{dest}' (FORMAT PARQUET, OVERWRITE_OR_IGNORE true)")
    con.close()
    logger.info("Wrote Data Quality report to %s and %s", md_paths[0], parquet_path)
    return rows


def run_noise_pipeline(
    bronze_raw_dir: Path,
    noisy_bronze_dir: Path,
    noisy_silver_dir: Path,
    noise_cfg: dict[str, int],
    docs_report_path: Path | None = None,
) -> tuple[dict[str, dict[str, int]], dict[str, object], list[dict[str, object]]]:
    """Run noise injection, Silver validation on noisy copy, and DQ report generation."""
    injected = inject_noise(bronze_raw_dir, noisy_bronze_dir, noise_cfg)
    summary = run_silver(noisy_bronze_dir, noisy_silver_dir)
    md_paths = [noisy_silver_dir / "_data_quality_report.md"]
    if docs_report_path is not None:
        md_paths.append(docs_report_path)
    rows = build_data_quality_report(
        summary,
        injected,
        md_paths=md_paths,
        parquet_path=noisy_silver_dir / "_data_quality_report.parquet",
    )
    return injected, summary, rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Noise injection and DQ report CLI")
    parser.add_argument("--bronze-dir", type=Path, default=None)
    parser.add_argument("--noisy-bronze-dir", type=Path, default=None)
    parser.add_argument("--noisy-silver-dir", type=Path, default=None)
    args = parser.parse_args()

    cfg = load_config()
    bronze_dir = args.bronze_dir or cfg.path("bronze_raw")
    noisy_bronze_dir = args.noisy_bronze_dir or cfg.path("noisy_bronze")
    noisy_silver_dir = args.noisy_silver_dir or cfg.path("noisy_silver")
    run_noise_pipeline(
        bronze_raw_dir=bronze_dir,
        noisy_bronze_dir=noisy_bronze_dir,
        noisy_silver_dir=noisy_silver_dir,
        noise_cfg=cfg.raw["noise"],
        docs_report_path=cfg.repo_root / "docs" / "data_quality_report.md",
    )


if __name__ == "__main__":
    main()
