# Architecture & Technical Decisions

## ADR-001: DuckDB 2.0.x & dbt v2 Version Compatibility

- **Date:** 2026-12-17
- **Context:** DuckDB 2.0.x database files cannot be opened by DuckDB 1.x or older clients, and `dbt` v2 / `dbt-duckdb` must share the exact same DuckDB engine version across Silver (`src/`), Gold (`dbt/`), and the FastAPI backend (`api/`).
- **Verified Versions (`uv sync` & `dbt` smoke test):**
  - `duckdb`: `2.0.1`
  - `dbt-duckdb`: `1.12.0`
  - `dbt-core`: `1.12.8`
  - **Smoke test:** `dbt debug` (`All checks passed!`, `Connection test: [OK connection ok]`) and `dbt run` on a trivial `select 1 as ok` view model (`PASS=1, ERROR=0`) both passed using `duckdb==2.0.1`.
- **Decision:** Pin `duckdb==2.0.1` and `dbt-duckdb==1.12.0` (which pulls `dbt-core==1.12.8`) in `pyproject.toml` and commit `uv.lock`. Do **not** co-install the separate `dbt==2.0.20` PyPI package alongside `dbt-core`, as both write into `site-packages/dbt/` and collide on Linux. All components (`bronze`/`silver`, `dbt`, `api`) run inside the same `uv`-managed environment using `duckdb==2.0.1`.

## ADR-002: Bulk FHIR NDJSON vs. Per-Patient Transaction Bundles for Bronze

- **Decision:** Use Synthea Bulk FHIR NDJSON (`exporter.fhir.bulk_data = true`) in `data/bronze/raw/`.
- **Rationale:** Bulk NDJSON writes one `.ndjson` file per resource type instead of 1,000+ per-patient Bundle JSON files, enabling direct streaming via DuckDB `read_json` in Silver, lower I/O overhead on Windows, and compact 5-patient CI fixtures (`< 5 MB`).
- **Caveat:** Silver still strips `urn:uuid:` and `<ResourceType>/` prefixes uniformly from all references.

## ADR-003: 30-Day Readmission Definition (`fct_encounters`)

- **Decision:** Compute `readmit_30d` over inpatient (`IMP`) encounters only using `lead(start_ts) over (partition by patient_id order by start_ts, encounter_id)`.
- **Exclusions from `is_readmit_eligible`:**
  1. **In-hospital deaths:** Index encounters where `is_deceased = true` and `deceased_date <= end_ts::date`.
  2. **Right-censored discharges:** Index discharges within 30 days of the dataset's maximum encounter timestamp (`end_ts > max_dataset_ts - interval '30 days'`).
- **Transfers:** Next inpatient admission within `<= 24 hours` at a different `organization_id` is flagged `is_transfer = true` and does not count as a 30-day readmission.

## ADR-004: Silver Reference Resolution Design

- **Glob-based Facility/Provider Loading:** Synthea exports facility and provider files with numeric seed suffixes (`Organization.<seed>.ndjson`, `Practitioner.<seed>.ndjson`). Silver reads them via `Organization*.ndjson` and `Practitioner*.ndjson` globs.
- **Organization Reference Resolution:** Verified `Organization.id == Organization.identifier[0].value`. `Encounter.serviceProvider.reference` uses `Organization?identifier=https://github.com/synthetichealth/synthea|<org_uuid>`; Silver extracts `organization_id` after `|` (or strips `urn:uuid:` / `Organization/` if a direct reference is present).
- **Practitioner Reference Resolution:** `Practitioner.identifier` stores `{"system": "http://hl7.org/fhir/sid/us-npi", "value": "<npi>"}`. `Encounter.participant[].individual.reference` and `MedicationRequest.requester.reference` use `Practitioner?identifier=http://hl7.org/fhir/sid/us-npi|<npi>`; Silver resolves `practitioner_id` by matching the NPI after `|` to `Practitioner.identifier` (or strips `urn:uuid:` / `Practitioner/` for direct references).
- **Patient & Encounter Reference Normalization:** Verified `Observation`, `Condition`, `MedicationRequest`, and `Procedure` all emit `Patient/<uuid>` and `Encounter/<uuid>` in Bulk NDJSON. Silver strips both `urn:uuid:` and `<ResourceType>/` prefixes uniformly.

## ADR-005: FastAPI + React/Vite Static JSON Fallback Architecture

- **Decision:** Serve Gold analytics via a read-only FastAPI backend (`api/`) backed by `duckdb.connect(..., read_only=True)`, while sharing `api/queries.py` with `src/fhir_warehouse/export_gold.py` to emit pre-aggregated JSON files into `web/public/data/`.
- **Rationale:** Keeps all SQL aggregation logic in one place, ensures `test_api.py` and the static frontend report identical numbers, and lets the React/Vite app (`base: "./"`, `HashRouter`) deploy for free on GitHub Pages or Vercel when `VITE_API_URL` is unset.
