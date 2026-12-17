"""Cross-platform task runner replacing Makefile (uv run python tasks.py <target>)."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent


def run_cmd(cmd: list[str], cwd: Path | None = None) -> None:
    """Execute a command and exit immediately on failure."""
    print(f"+ {' '.join(cmd)}")
    subprocess.run(cmd, cwd=cwd or REPO_ROOT, check=True)


def cmd_setup() -> None:
    run_cmd(["uv", "sync"])
    run_cmd(["uv", "run", "python", "-m", "fhir_warehouse.bronze", "download"])
    run_cmd(["uv", "run", "dbt", "deps", "--project-dir", "dbt", "--profiles-dir", "dbt"])


def cmd_generate() -> None:
    run_cmd(["uv", "run", "python", "-m", "fhir_warehouse.bronze", "generate"])


def cmd_bronze() -> None:
    run_cmd(["uv", "run", "python", "-m", "fhir_warehouse.bronze", "manifest"])


def cmd_silver() -> None:
    run_cmd(["uv", "run", "python", "-m", "fhir_warehouse.silver"])


def cmd_noise() -> None:
    run_cmd(["uv", "run", "python", "-m", "fhir_warehouse.noise"])


def cmd_gold() -> None:
    (REPO_ROOT / "data" / "gold").mkdir(parents=True, exist_ok=True)
    run_cmd(["uv", "run", "dbt", "build", "--project-dir", "dbt", "--profiles-dir", "dbt"])
    run_cmd(["uv", "run", "python", "-m", "fhir_warehouse.export_gold"])


def cmd_test() -> None:
    run_cmd(["uv", "run", "ruff", "check", "."])
    run_cmd(["uv", "run", "ruff", "format", "--check", "."])
    run_cmd(["uv", "run", "pytest"])
    run_cmd(["uv", "run", "dbt", "test", "--project-dir", "dbt", "--profiles-dir", "dbt"])


def cmd_api() -> None:
    run_cmd(["uv", "run", "uvicorn", "api.main:app", "--reload"])


def cmd_web() -> None:
    npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
    run_cmd([npm_cmd, "run", "dev"], cwd=REPO_ROOT / "web")


def cmd_web_build() -> None:
    npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
    run_cmd([npm_cmd, "run", "build"], cwd=REPO_ROOT / "web")


def cmd_all() -> None:
    cmd_setup()
    cmd_generate()
    cmd_bronze()
    cmd_silver()
    cmd_noise()
    cmd_gold()
    cmd_test()
    cmd_web_build()


TARGETS = {
    "setup": cmd_setup,
    "generate": cmd_generate,
    "bronze": cmd_bronze,
    "silver": cmd_silver,
    "noise": cmd_noise,
    "gold": cmd_gold,
    "test": cmd_test,
    "api": cmd_api,
    "web": cmd_web,
    "web-build": cmd_web_build,
    "all": cmd_all,
}


def main() -> None:
    parser = argparse.ArgumentParser(description="FHIR Clinical Data Warehouse task runner")
    parser.add_argument("target", choices=sorted(TARGETS.keys()), help="Task target to execute")
    args = parser.parse_args()
    TARGETS[args.target]()


if __name__ == "__main__":
    main()
