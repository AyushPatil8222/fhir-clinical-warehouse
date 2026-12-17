# FHIR Clinical Data Warehouse

End-to-end synthetic clinical data warehouse built on **1,175 Synthea FHIR R4 patients** (`1,050` alive, `125` dead; `seed=42`, 10 years of history) using a medallion architecture (**Bronze → Silver → Gold**), **DuckDB 2.0.1**, **dbt**, **FastAPI**, and **React + TypeScript + Recharts**.

## Architecture

```mermaid
flowchart LR
    S["Synthea FHIR R4<br/>(Bulk NDJSON, seed=42)"] --> B["Bronze Layer<br/>(data/bronze/raw + _manifest.json)"]
    B -->|"DuckDB read_json<br/>+ 7 DQ Rules"| SV["Silver Layer<br/>(8 Parquet tables + _quarantine/)"]
    B -->|"Seeded corruption<br/>(noise.py)"| NB["Noisy Bronze Copy"]
    NB --> NS["Noisy Silver + DQ Report"]
    SV -->|"dbt build<br/>(staging -> marts)"| G["Gold Layer<br/>(DuckDB 2.0.1 + Parquet)"]
    G -->|"read_only=True"| API["FastAPI<br/>(/api/*)"]
    G -->|"export_gold.py"| JSON["Static JSON<br/>(web/public/data/)"]
    API --> WEB["React + Vite + Recharts"]
    JSON -->|"Demo fallback"| WEB
```

## Quick Start (Under 5 Commands)

Prerequisites: **Python 3.12+**, **`uv`**, **JDK 17**, and **Node.js 20+**.

```bash
git clone <your-repo-url> && cd fhir-clinical-warehouse
uv run python tasks.py all       # setup, generate, bronze, silver, noise, gold, test, web-build
uv run python tasks.py api       # http://127.0.0.1:8000 (Swagger UI at /docs)
uv run python tasks.py web       # http://127.0.0.1:5173 (React dashboard)
```

All pipeline targets are cross-platform via [tasks.py](tasks.py):
`setup | generate | bronze | silver | noise | gold | test | api | web | web-build | all`.

## 30-Day Readmission Definition (`fct_encounters`)

- Computed with `lead()` partitioned by `patient_id` over **inpatient (`IMP`) encounters only**.
- `readmit_30d = true` when the gap from index discharge (`end_ts`) to next inpatient admission (`start_ts`) is `0` to `30` days.
- `is_readmit_eligible` excludes:
  1. Non-inpatient encounters or encounters missing `end_ts`.
  2. **In-hospital deaths** (`deceased_date <= end_ts::date`).
  3. **Same-day inter-facility transfers** (`<= 24 hours` to a different `organization_id`).
  4. **Right-censored discharges** within `30` days of the dataset end window.
- On the 1,050-patient dataset: **934** inpatient encounters, **906** eligible discharges, **13** transfers excluded, **26** 30-day readmissions (**2.87%**).

## Data Quality Results

Silver enforces 7 validation rules (`NULL_ID`, `DUPLICATE_ID`, `INVALID_DATE_RANGE`, `MISSING_CODE`, `INVALID_NUMERIC`, `ORPHAN_PATIENT`, `ORPHAN_ENCOUNTER`) and quarantines failing rows with reason codes.

Running `uv run python tasks.py noise` against a corrupted copy (`data/noisy_bronze/`, leaving `data/bronze/` untouched) caught **33 / 33** injected defects:

| Resource | Rule | Rows Checked | Injected | Caught | % Failed |
| :--- | :--- | ---: | ---: | ---: | ---: |
| Patient | `DUPLICATE_ID` | 1,178 | 3 | 3 | 0.2547% |
| Encounter | `DUPLICATE_ID` | 66,731 | 5 | 5 | 0.0075% |
| Encounter | `INVALID_DATE_RANGE` | 66,731 | 5 | 5 | 0.0075% |
| Observation | `INVALID_NUMERIC` | 803,134 | 4 | 4 | 0.0005% |
| Observation | `NULL_ID` | 803,134 | 4 | 4 | 0.0005% |
| Observation | `ORPHAN_PATIENT` | 803,134 | 5 | 5 | 0.0006% |
| Condition | `MISSING_CODE` | 41,451 | 3 | 3 | 0.0072% |
| Condition | `ORPHAN_ENCOUNTER` | 41,451 | 4 | 4 | 0.0096% |

## Dashboard Pages

- **Overview:** Cohort KPIs (patients, encounters, 30-day readmission rate, observations) and chronic condition prevalence.
- **Readmissions:** 30-day readmission rate by chronic condition, age band, or encounter year with denominator (`n >= 30`) filtering and low-`n` indicators.
- **Chronic Care:** Diabetics with latest 12-month HbA1c > 8% (`0.00%`, `n = 104`), paired BP control `< 140/90` (`73.68%`, `n = 266`), and distributions.
- **Data Quality:** Clean Silver resource counts (`1,143,263` valid, `0` quarantined) vs. noisy-run quarantine breakdown.

*(Add browser screenshots to `docs/img/` when capturing locally.)*

## Deploy for Free (Static Demo Mode)

When `VITE_API_URL` is unset, the React app automatically reads pre-aggregated JSON from `web/public/data/` (`14,976` bytes total) and shows a **Demo Data (Static JSON)** badge—requiring **zero backend server**:

- **GitHub Pages:** Run `uv run python tasks.py web-build` and publish `web/dist/` (`vite.config.ts` uses `base: "./"` and `App.tsx` uses `HashRouter`).
- **Vercel:** Connect the repo, set Root Directory to `web`, Build Command to `npm run build`, Output Directory to `dist`, and leave `VITE_API_URL` unset.

See [docs/deployment.md](docs/deployment.md) and [docs/data_dictionary.md](docs/data_dictionary.md) for details.

## What I'd Do Next

- Add incremental/partitioned Silver & dbt processing keyed by Bronze manifest `sha256` instead of full-refresh overwrites.
- Add ICD-10 / RxNorm medication adherence metrics (e.g., statin/ACEi coverage in diabetics) to `mart_chronic_care`.
- Add Playwright E2E tests in CI against the static `web/dist/` bundle.
