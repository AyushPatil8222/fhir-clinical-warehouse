# Data Dictionary

## 1. Silver Layer (`data/silver/*.parquet`)

All Silver tables strip `urn:uuid:` and `<ResourceType>/` prefixes from references and include `silver_loaded_at`.

| Table | Primary Key | Key Columns |
| :--- | :--- | :--- |
| `patient` | `patient_id` | `gender`, `birth_date`, `deceased_date`, `is_deceased`, `race`, `ethnicity`, `marital_status`, `city`, `state`, `postal_code` |
| `organization` | `organization_id` | `name`, `type_code`, `type_display`, `city`, `state`, `postal_code` |
| `practitioner` | `practitioner_id` | `name`, `gender`, `npi` |
| `encounter` | `encounter_id` | `patient_id`, `organization_id`, `practitioner_id`, `status`, `class_code`, `type_code`, `type_display`, `reason_code`, `reason_display`, `start_ts`, `end_ts` |
| `observation` | `(observation_id, component_index)` | `patient_id`, `encounter_id`, `status`, `category_code`, `loinc_code`, `code_system`, `display`, `value_num`, `value_str`, `unit`, `effective_ts` |
| `condition` | `condition_id` | `patient_id`, `encounter_id`, `clinical_status`, `verification_status`, `code_system`, `code`, `display`, `onset_ts`, `abatement_ts` |
| `medication_request` | `medication_request_id` | `patient_id`, `encounter_id`, `practitioner_id`, `status`, `intent`, `code_system`, `code`, `display`, `authored_on_ts` |
| `procedure` | `procedure_id` | `patient_id`, `encounter_id`, `status`, `code_system`, `code`, `display`, `start_ts`, `end_ts` |

### Silver Quarantine Reason Codes (`data/silver/_quarantine/*.parquet`)

| Reason Code | Rule |
| :--- | :--- |
| `NULL_ID` | Primary key (`id`) is null or empty |
| `DUPLICATE_ID` | Duplicate primary key (first occurrence kept; duplicates quarantined) |
| `INVALID_DATE_RANGE` | `end_ts < start_ts`, `abatement_ts < onset_ts`, or `deceased_date < birth_date` |
| `MISSING_CODE` | `code_system` or `code` is null or empty |
| `INVALID_NUMERIC` | `valueQuantity.value` is present but fails finite float parsing |
| `ORPHAN_PATIENT` | `patient_id` missing or not in valid `Patient` IDs |
| `ORPHAN_ENCOUNTER` | Non-null `encounter_id` not in valid `Encounter` IDs |

---

## 2. Gold Layer (`data/gold/warehouse.duckdb` & `data/gold/parquet/`)

### `dim_patient`
- `patient_id` (PK), `birth_date`, `age`, `age_band` (`<18`, `18-34`, `35-49`, `50-64`, `65-79`, `80+`), `gender`, `race`, `is_deceased`, `deceased_date`
- Chronic flags derived from `stg_conditions` SNOMED-CT codes:
  - `has_diabetes` *(excludes `714628002` Prediabetes)*: `44054006`, `127013003`, `90781000119102`, `157141000119108`, `368581000119106`, `1551000119108`, `97331000119101`
  - `has_hypertension`: `59621000`
  - `has_ckd`: `431855005`, `431856006`, `433144002`, `431857002`, `46177005`
  - `has_copd`: `87433001`, `185086009`

### `fct_encounters`
- `encounter_id` (PK), `patient_id` (FK), `organization_id`, `practitioner_id`, `class_code`, `type_code`, `type_display`, `reason_code`, `reason_display`, `start_ts`, `end_ts`, `encounter_year`, `length_of_stay_days`, `is_inpatient`, `is_transfer`, `is_readmit_eligible`, `readmit_30d`, `days_to_next_inpatient`, `next_inpatient_start_ts`

### `fct_observations`
- `observation_key` (PK), `observation_id`, `component_index`, `patient_id` (FK), `encounter_id`, `loinc_code`, `display`, `value_num`, `value_str`, `unit`, `effective_ts`, `obs_date`
- Target LOINC codes verified in Bronze: `4548-4` (HbA1c), `8480-6` (Systolic BP, component), `8462-4` (Diastolic BP, component), `39156-5` (BMI), `33914-3` (eGFR MDRD)

### `mart_chronic_care`
- `patient_id` (PK/FK), `age`, `age_band`, `gender`, `has_diabetes`, `has_hypertension`, `has_ckd`, `has_copd`
- `latest_hba1c_12m` (latest `4548-4` within 12 months of max observation date), `hba1c_date`, `hba1c_poor_control` (`> 8.0`)
- `latest_sbp`, `latest_dbp`, `bp_date` (paired on the same `observation_id`), `bp_controlled` (`sbp < 140 and dbp < 90`)
- `latest_bmi`, `latest_egfr`
