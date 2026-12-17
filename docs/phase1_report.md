# Phase 1 Report: Data Generation & Bronze Layer

## 1. Environment & Verified Tooling
- **JDK:** `openjdk version "17.0.21.1" 2026-11-17` (Eclipse Temurin)
- **Python / uv:** Python `3.12.13` (`.venv`), `uv 0.12.23`
- **Task Runner:** `tasks.py` (`uv run python tasks.py <target>`)
- **Pinned Analytics Stack:** `duckdb==2.0.1`, `dbt==2.0.20`, `dbt-duckdb==1.12.0`, `dbt-core==1.12.8`, `fastapi==0.168.2` (see [decisions.md](decisions.md))

## 2. 10-Patient Bulk NDJSON Test Findings (`seed=42`)
- **Export Format:** Bulk FHIR R4 NDJSON (`exporter.fhir.bulk_data = true`, `exporter.years_of_history = 10`)
- **Exact Filenames:** 24 `.ndjson` files:
  - Core clinical: `Patient.ndjson`, `Encounter.ndjson`, `Observation.ndjson`, `Condition.ndjson`, `MedicationRequest.ndjson`, `Procedure.ndjson`
  - Facility/provider (with provider-seed suffix): `Organization.<seed>.ndjson`, `Practitioner.<seed>.ndjson`, `Location.<seed>.ndjson`, `PractitionerRole.<seed>.ndjson`
  - Additional Synthea resources: `AllergyIntolerance.ndjson`, `CarePlan.ndjson`, `CareTeam.ndjson`, `Claim.ndjson`, `Device.ndjson`, `DiagnosticReport.ndjson`, `DocumentReference.ndjson`, `ExplanationOfBenefit.ndjson`, `ImagingStudy.ndjson`, `Immunization.ndjson`, `Medication.ndjson`, `MedicationAdministration.ndjson`, `Provenance.ndjson`, `SupplyDelivery.ndjson`
- **Reference Formats Observed:**
  - `Encounter.subject.reference`: `Patient/<uuid>` (no `urn:uuid:` in Bulk NDJSON, though Silver strips both `urn:uuid:` and `<ResourceType>/`)
  - `Encounter.participant[].individual.reference`: `Practitioner?identifier=http://hl7.org/fhir/sid/us-npi|<npi>`
  - `Encounter.serviceProvider.reference`: `Organization?identifier=https://github.com/synthetichealth/synthea|<org_uuid>`

## 3. 1,050-Patient Bronze Layer (`data/bronze/`)
- **Synthea Output:** `1,175` total patients (`1,050` alive, `125` dead)
- **Idempotency:** Re-running `uv run python tasks.py generate` skipped regeneration (`Bronze raw output already matches population=1050 seed=42`) and `uv run python tasks.py bronze` produced identical counts and manifest (`data/bronze/_manifest.json`).
- **Key Resource Counts:**
  - `Patient`: `1,175`
  - `Organization`: `833`
  - `Practitioner`: `833`
  - `Encounter`: `66,721`
  - `Observation`: `569,049`
  - `Condition`: `41,451`
  - `MedicationRequest`: `48,865`
  - `Procedure`: `180,251`

## 4. Target LOINC Codes Verified (`Observation.ndjson`)
| LOINC Code | Display | Location | Count (1,050-pt Bronze) |
| :--- | :--- | :--- | ---: |
| `8480-6` | Systolic Blood Pressure | `component[]` (panel `85354-9`) | 16,714 |
| `8462-4` | Diastolic Blood Pressure | `component[]` (panel `85354-9`) | 16,714 |
| `33914-3` | eGFR (MDRD) | top-level | 14,743 |
| `39156-5` | Body mass index (BMI) | top-level | 13,961 |
| `4548-4` | Hemoglobin A1c | top-level | 8,822 |

## 5. 5-Patient CI Fixture (`tests/fixtures/synthea_5pt/`)
- Trimmed to the 8 Silver resource `.ndjson` files: **1,766,603 bytes (1.68 MB)** (under the 5 MB limit).

## 6. Proposed SNOMED Condition Code Lists (Pending Approval for Phase 3)
- **Diabetes (`has_diabetes`)** *(excludes `714628002` Prediabetes, 416 rows)*:
  - `44054006` Diabetes mellitus type 2 (`81`)
  - `127013003` Disorder of kidney due to diabetes mellitus (`99`)
  - `90781000119102` Microalbuminuria due to type 2 diabetes mellitus (`84`)
  - `157141000119108` Proteinuria due to type 2 diabetes mellitus (`66`)
  - `368581000119106` Neuropathy due to type 2 diabetes mellitus (`32`)
  - `1551000119108` Nonproliferative diabetic retinopathy due to type II diabetes mellitus (`23`)
  - `97331000119101` Macular edema and retinopathy due to type 2 diabetes mellitus (`1`)
- **Hypertension (`has_hypertension`):**
  - `59621000` Essential hypertension (`222`)
- **CKD (`has_ckd`):**
  - `431855005` CKD stage 1 (`87`), `431856006` CKD stage 2 (`78`), `433144002` CKD stage 3 (`60`), `431857002` CKD stage 4 (`34`), `46177005` End-stage renal disease (`15`)
- **COPD (`has_copd`):**
  - `87433001` Pulmonary emphysema (`18`), `185086009` Chronic obstructive bronchitis (`15`) *(excludes `10509002` Acute bronchitis and `78275009` Obstructive sleep apnea)*
