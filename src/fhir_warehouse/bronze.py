"""Bronze layer: Synthea download, deterministic generation, manifest, and discovery."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import shutil
import subprocess
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from fhir_warehouse.config import PipelineConfig, load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest for a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def count_lines(path: Path) -> int:
    """Count non-empty NDJSON lines in a file."""
    with path.open("rb") as fh:
        return sum(1 for line in fh if line.strip())


def download_synthea(cfg: PipelineConfig, force: bool = False) -> Path:
    """Download the pinned Synthea jar into tools/ if missing."""
    jar_path = cfg.path("synthea_jar")
    if jar_path.exists() and not force:
        logger.info("Synthea jar already present at %s", jar_path)
        return jar_path

    jar_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = jar_path.with_suffix(".jar.tmp")
    logger.info("Downloading Synthea jar from %s", cfg.synthea_jar_url)
    urllib.request.urlretrieve(cfg.synthea_jar_url, tmp_path)
    tmp_path.replace(jar_path)
    logger.info("Saved Synthea jar to %s (%d bytes)", jar_path, jar_path.stat().st_size)
    return jar_path


def find_fhir_ndjson_dir(synthea_output_dir: Path) -> Path:
    """Locate the directory containing Synthea's exported .ndjson files."""
    fhir_dir = synthea_output_dir / "fhir"
    if fhir_dir.is_dir() and any(fhir_dir.glob("*.ndjson")):
        return fhir_dir
    for candidate in synthea_output_dir.rglob("*.ndjson"):
        return candidate.parent
    raise FileNotFoundError(f"No .ndjson files found under {synthea_output_dir}")


def generate_synthea(
    cfg: PipelineConfig,
    population: int | None = None,
    seed: int | None = None,
    output_dir: Path | None = None,
    force: bool = False,
) -> Path:
    """Run Synthea deterministically and copy untouched NDJSON files into target dir."""
    pop = population if population is not None else cfg.synthea_population
    run_seed = seed if seed is not None else cfg.synthea_seed
    target_dir = output_dir or cfg.path("bronze_raw")

    marker_path = target_dir / ".synthea_run.json"
    if not force and marker_path.exists() and any(target_dir.glob("*.ndjson")):
        existing = json.loads(marker_path.read_text(encoding="utf-8"))
        if existing.get("population") == pop and existing.get("seed") == run_seed:
            logger.info(
                "Bronze raw output already matches population=%d seed=%d; skipping regeneration.",
                pop,
                run_seed,
            )
            return target_dir

    jar_path = download_synthea(cfg)
    props_path = cfg.path("synthea_properties")
    staging_dir = target_dir.parent / f".synthea_tmp_{pop}_{run_seed}"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        "java",
        "-Dfile.encoding=UTF-8",
        "-jar",
        str(jar_path),
        "-p",
        str(pop),
        "-s",
        str(run_seed),
        "-c",
        str(props_path),
        f"--exporter.baseDirectory={staging_dir}",
    ]
    logger.info("Running Synthea: population=%d, seed=%d", pop, run_seed)
    subprocess.run(cmd, check=True, cwd=cfg.repo_root)

    ndjson_dir = find_fhir_ndjson_dir(staging_dir)
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    for src_file in sorted(ndjson_dir.glob("*.ndjson")):
        shutil.copy2(src_file, target_dir / src_file.name)

    marker_path.write_text(
        json.dumps({"population": pop, "seed": run_seed}, indent=2) + "\n",
        encoding="utf-8",
    )
    shutil.rmtree(staging_dir, ignore_errors=True)
    logger.info("Copied untouched Synthea NDJSON files to %s", target_dir)
    return target_dir


def build_manifest(
    raw_dir: Path,
    manifest_path: Path,
    seed: int,
    population: int,
) -> dict[str, object]:
    """Compute file hashes and record counts and write Bronze manifest idempotently."""
    ndjson_files = sorted(raw_dir.glob("*.ndjson"))
    if not ndjson_files:
        raise FileNotFoundError(f"No .ndjson files found in {raw_dir}")

    files_meta: list[dict[str, object]] = []
    resource_counts: dict[str, int] = {}

    for file_path in ndjson_files:
        records = count_lines(file_path)
        resource_name = file_path.stem.split(".")[0]
        resource_counts[resource_name] = resource_counts.get(resource_name, 0) + records
        files_meta.append(
            {
                "file": file_path.name,
                "resource_type": resource_name,
                "size_bytes": file_path.stat().st_size,
                "sha256": sha256_file(file_path),
                "record_count": records,
            }
        )

    existing_ts: str | None = None
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old.get("files") == files_meta and old.get("seed") == seed:
            existing_ts = old.get("load_timestamp")

    manifest: dict[str, object] = {
        "seed": seed,
        "population": population,
        "load_timestamp": existing_ts or datetime.now(UTC).isoformat(),
        "resource_counts": resource_counts,
        "files": files_meta,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    logger.info("Bronze resource counts:")
    for resource, count in sorted(resource_counts.items()):
        logger.info("  %-22s %d", resource, count)
    return manifest


def _iter_ndjson(path: Path):
    """Yield parsed JSON objects from an NDJSON file, handling UTF-8 or cp1252."""
    with path.open("rb") as fh:
        for raw_line in fh:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                text = stripped.decode("utf-8")
            except UnicodeDecodeError:
                text = stripped.decode("cp1252", errors="replace")
            yield json.loads(text)


def discover_bronze(raw_dir: Path) -> dict[str, object]:
    """Inspect NDJSON filenames, reference formats, LOINC codes, and SNOMED Condition codes."""
    ndjson_files = sorted(f.name for f in raw_dir.glob("*.ndjson"))
    ref_samples: list[str] = []
    loinc_counts: Counter[tuple[str, str, str]] = Counter()
    snomed_counts: Counter[tuple[str, str]] = Counter()

    enc_file = next((p for p in raw_dir.glob("Encounter*.ndjson")), None)
    if enc_file:
        for i, obj in enumerate(_iter_ndjson(enc_file)):
            if i >= 5:
                break
            subj = obj.get("subject", {}).get("reference")
            if subj:
                ref_samples.append(f"Encounter.subject={subj}")
            for part in obj.get("participant", []):
                ind = part.get("individual", {}).get("reference")
                if ind:
                    ref_samples.append(f"Encounter.participant={ind}")
            sp = obj.get("serviceProvider", {}).get("reference")
            if sp:
                ref_samples.append(f"Encounter.serviceProvider={sp}")

    obs_file = next((p for p in raw_dir.glob("Observation*.ndjson")), None)
    if obs_file:
        for obj in _iter_ndjson(obs_file):
            for coding in obj.get("code", {}).get("coding", []):
                if "loinc" in coding.get("system", "").lower():
                    loinc_counts[(coding.get("code", ""), coding.get("display", ""), "top")] += 1
            for comp in obj.get("component", []):
                for coding in comp.get("code", {}).get("coding", []):
                    if "loinc" in coding.get("system", "").lower():
                        loinc_counts[
                            (coding.get("code", ""), coding.get("display", ""), "component")
                        ] += 1

    cond_file = next((p for p in raw_dir.glob("Condition*.ndjson")), None)
    if cond_file:
        for obj in _iter_ndjson(cond_file):
            for coding in obj.get("code", {}).get("coding", []):
                snomed_counts[(coding.get("code", ""), coding.get("display", ""))] += 1

    summary = {
        "files": ndjson_files,
        "reference_samples": ref_samples[:10],
        "loinc_codes": [
            {"code": c, "display": d, "location": loc, "count": n}
            for (c, d, loc), n in loinc_counts.most_common()
        ],
        "snomed_conditions": [
            {"code": c, "display": d, "count": n} for (c, d), n in snomed_counts.most_common()
        ],
    }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Bronze layer CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("download", help="Download Synthea jar")

    gen_p = sub.add_parser("generate", help="Generate Synthea Bulk NDJSON")
    gen_p.add_argument("--population", type=int, default=None)
    gen_p.add_argument("--seed", type=int, default=None)
    gen_p.add_argument("--output-dir", type=Path, default=None)
    gen_p.add_argument("--force", action="store_true")

    man_p = sub.add_parser("manifest", help="Write Bronze _manifest.json")
    man_p.add_argument("--raw-dir", type=Path, default=None)
    man_p.add_argument("--manifest-path", type=Path, default=None)

    disc_p = sub.add_parser("discover", help="Inspect filenames, refs, LOINC, SNOMED codes")
    disc_p.add_argument("--raw-dir", type=Path, default=None)

    args = parser.parse_args()
    cfg = load_config()

    if args.command == "download":
        download_synthea(cfg)
    elif args.command == "generate":
        generate_synthea(
            cfg,
            population=args.population,
            seed=args.seed,
            output_dir=args.output_dir,
            force=args.force,
        )
    elif args.command == "manifest":
        raw_dir = args.raw_dir or cfg.path("bronze_raw")
        manifest_path = args.manifest_path or cfg.path("bronze_manifest")
        build_manifest(raw_dir, manifest_path, cfg.synthea_seed, cfg.synthea_population)
    elif args.command == "discover":
        raw_dir = args.raw_dir or cfg.path("bronze_raw")
        print(json.dumps(discover_bronze(raw_dir), indent=2))


if __name__ == "__main__":
    main()
