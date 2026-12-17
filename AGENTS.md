# FHIR Clinical Data Warehouse

Portfolio project: synthetic FHIR patients → Bronze (raw JSON) → Silver (validated Parquet)
→ Gold (dbt models in DuckDB) → FastAPI + React dashboard on readmissions and chronic care.

## Hard constraints
- Total cost is zero. No paid APIs, cloud services, or accounts requiring a card. Docker is optional, never required.
- Synthetic data only (Synthea). Never use or request real patient data.
- Everything runs locally and is reproducible from a clean clone with `uv run python tasks.py all`.
- Re-runs must be idempotent: same inputs give same outputs, no duplicated rows.
- Never commit generated data over 5 MB. Commit code, configs, and small fixtures only.
- Only touch files inside this repo. Ask before installing anything system-wide (e.g. a JDK).

## Stack
- Synthea (prebuilt jar, JDK 17 or 25), FHIR R4, fixed seed for reproducibility
- DuckDB 2.0.x (one pinned version everywhere: producer scripts, dbt, FastAPI)
- Python 3.12+ managed with uv; ruff for lint/format; pytest
- dbt v2 (the `dbt` distribution, free) with dbt_utils
- FastAPI (Python, uvicorn) + React + TypeScript (Vite, React Router, Recharts or Plotly.js)
- `tasks.py` as the cross-platform Python task runner; GitHub Actions for CI

Verify current versions yourself before pinning. DuckDB 2.0 files cannot be opened by older
DuckDB versions, and dbt v2 ships its own pinned DuckDB: confirm both use compatible versions
and record the result in docs/decisions.md.

## Layers
- bronze/: raw Synthea output, untouched, plus bronze/_manifest (file, size, sha256, load timestamp, resource counts)
- silver/: one Parquet per resource type + silver/_quarantine/ for rows failing checks
- gold/: dbt models (staging → marts) and exported Parquet + pre-aggregated JSON for the frontend
- Silver rules: strip `urn:uuid:` from references; never silently drop bad rows (quarantine with a reason code)

## Conventions
- SQL: lowercase keywords, CTEs over subqueries, one model per file, snake_case
- Every dbt model has a description; every key column has tests
- Python: type hints, small pure functions, logging not print, no hard-coded absolute paths
- Commit per phase with conventional commit messages

## Commands (keep this section accurate as the project grows)
uv run python tasks.py <setup | generate | bronze | silver | noise | gold | test | api | web | web-build | all>

## Definition of done for any task
Code runs from a clean clone, tests pass, `ruff` is clean, docs updated, no large files committed.