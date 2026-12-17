"""Silver layer: DuckDB read_json parsing, validation, Parquet output, and quarantine."""

from __future__ import annotations

import argparse
import json
import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from fhir_warehouse.config import load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Column definitions passed to DuckDB read_json so schema inference never fails
# on mixed/corrupted types (e.g., non-numeric strings in valueQuantity.value).
RESOURCE_COLUMNS: dict[str, str] = {
    "Patient": (
        "{id: 'VARCHAR', gender: 'VARCHAR', birthDate: 'VARCHAR', "
        "deceasedDateTime: 'VARCHAR', maritalStatus: 'JSON', "
        "address: 'JSON', extension: 'JSON'}"
    ),
    "Organization": (
        "{id: 'VARCHAR', name: 'VARCHAR', type: 'JSON', address: 'JSON', identifier: 'JSON'}"
    ),
    "Practitioner": "{id: 'VARCHAR', name: 'JSON', gender: 'VARCHAR', identifier: 'JSON'}",
    "Encounter": (
        "{id: 'VARCHAR', status: 'VARCHAR', class: 'JSON', type: 'JSON', "
        "reasonCode: 'JSON', subject: 'JSON', participant: 'JSON', "
        "serviceProvider: 'JSON', period: 'JSON'}"
    ),
    "Observation": (
        "{id: 'VARCHAR', status: 'VARCHAR', category: 'JSON', code: 'JSON', "
        "subject: 'JSON', encounter: 'JSON', effectiveDateTime: 'VARCHAR', "
        "valueQuantity: 'JSON', valueCodeableConcept: 'JSON', "
        "valueString: 'VARCHAR', component: 'JSON'}"
    ),
    "Condition": (
        "{id: 'VARCHAR', clinicalStatus: 'JSON', verificationStatus: 'JSON', "
        "code: 'JSON', subject: 'JSON', encounter: 'JSON', "
        "onsetDateTime: 'VARCHAR', abatementDateTime: 'VARCHAR'}"
    ),
    "MedicationRequest": (
        "{id: 'VARCHAR', status: 'VARCHAR', intent: 'VARCHAR', "
        "medicationCodeableConcept: 'JSON', medicationReference: 'JSON', "
        "subject: 'JSON', encounter: 'JSON', "
        "requester: 'JSON', authoredOn: 'VARCHAR'}"
    ),
    "Procedure": (
        "{id: 'VARCHAR', status: 'VARCHAR', code: 'JSON', subject: 'JSON', "
        "encounter: 'JSON', performedPeriod: 'JSON', performedDateTime: 'VARCHAR'}"
    ),
}

RESOURCE_FILE_PATTERNS: dict[str, str] = {
    "Patient": "Patient*.ndjson",
    "Organization": "Organization*.ndjson",
    "Practitioner": "Practitioner*.ndjson",
    "Encounter": "Encounter*.ndjson",
    "Observation": "Observation*.ndjson",
    "Condition": "Condition*.ndjson",
    "MedicationRequest": "MedicationRequest*.ndjson",
    "Procedure": "Procedure*.ndjson",
}

SILVER_TABLE_NAMES: dict[str, str] = {
    "Patient": "patient",
    "Organization": "organization",
    "Practitioner": "practitioner",
    "Encounter": "encounter",
    "Observation": "observation",
    "Condition": "condition",
    "MedicationRequest": "medication_request",
    "Procedure": "procedure",
}


def _ensure_utf8_files(paths: list[Path], tmp_dir: Path) -> list[str]:
    """Return POSIX paths to UTF-8 NDJSON files, transcoding cp1252 files to tmp_dir if needed."""
    resolved: list[str] = []
    for src in paths:
        try:
            with src.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    chunk.decode("utf-8")
            resolved.append(src.resolve().as_posix())
        except UnicodeDecodeError:
            dst = tmp_dir / src.name
            with src.open("rb") as fin, dst.open("wb") as fout:
                for raw_line in fin:
                    try:
                        raw_line.decode("utf-8")
                        fout.write(raw_line)
                    except UnicodeDecodeError:
                        fout.write(raw_line.decode("cp1252", errors="replace").encode("utf-8"))
            resolved.append(dst.resolve().as_posix())
    return resolved


def _strip_ref_sql(json_expr: str) -> str:
    """Return SQL expression stripping urn:uuid: and <ResourceType>/ prefixes."""
    return (
        f"nullif(regexp_replace(regexp_replace({json_expr}, "
        "'^urn:uuid:', ''), '^[A-Za-z]+/', ''), '')"
    )


def _read_json_expr(files: list[str], resource_type: str) -> str:
    """Build a DuckDB read_json(...) table expression for a resource type."""
    quoted = ", ".join(f"'{f}'" for f in files)
    cols = RESOURCE_COLUMNS[resource_type]
    return (
        f"read_json([{quoted}], format='newline_delimited', "
        f"columns={cols}, maximum_object_size=10485760)"
    )


def _write_table_and_quarantine(
    con: duckdb.DuckDBPyConnection,
    resource_type: str,
    table_name: str,
    silver_dir: Path,
    quarantine_dir: Path,
    loaded_at: str,
) -> dict[str, object]:
    """Split staged_<table_name> into valid Silver Parquet and _quarantine Parquet."""
    valid_path = (silver_dir / f"{table_name}.parquet").resolve().as_posix()
    quar_path = (quarantine_dir / f"{table_name}.parquet").resolve().as_posix()

    con.execute(
        f"""
        COPY (
            SELECT * EXCLUDE (_reason_code, _reason_detail, _raw_json)
            FROM staged_{table_name}
            WHERE _reason_code IS NULL
        ) TO '{valid_path}' (FORMAT PARQUET, OVERWRITE_OR_IGNORE true)
        """
    )

    con.execute(
        f"""
        COPY (
            SELECT
                coalesce(CAST({table_name}_id AS VARCHAR), '') AS record_id,
                '{resource_type}' AS resource_type,
                _reason_code AS reason_code,
                _reason_detail AS reason_detail,
                _raw_json AS raw_json,
                TIMESTAMP '{loaded_at}' AS quarantined_at
            FROM staged_{table_name}
            WHERE _reason_code IS NOT NULL
        ) TO '{quar_path}' (FORMAT PARQUET, OVERWRITE_OR_IGNORE true)
        """
    )

    total_rows, valid_rows = con.execute(
        f"SELECT count(*), count(*) FILTER (WHERE _reason_code IS NULL) FROM staged_{table_name}"
    ).fetchone()
    reason_rows = con.execute(
        f"""
        SELECT _reason_code, count(*)
        FROM staged_{table_name}
        WHERE _reason_code IS NOT NULL
        GROUP BY _reason_code
        ORDER BY _reason_code
        """
    ).fetchall()
    by_reason = {code: int(cnt) for code, cnt in reason_rows}
    quarantined_rows = int(total_rows) - int(valid_rows)

    logger.info(
        "  %-20s read=%d valid=%d quarantined=%d %s",
        resource_type,
        total_rows,
        valid_rows,
        quarantined_rows,
        by_reason if by_reason else "",
    )
    return {
        "read": int(total_rows),
        "valid": int(valid_rows),
        "quarantined": quarantined_rows,
        "by_reason": by_reason,
    }


def _stage_patient(con: duckdb.DuckDBPyConnection, src_sql: str, loaded_at: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_patient AS
        WITH parsed AS (
            SELECT
                nullif(trim(id), '') AS patient_id,
                gender,
                TRY_CAST(birthDate AS DATE) AS birth_date,
                TRY_CAST(left(deceasedDateTime, 10) AS DATE) AS deceased_date,
                deceasedDateTime IS NOT NULL AS is_deceased,
                (
                    SELECT json_extract_string(e.value, '$.extension[0].valueCoding.display')
                    FROM json_each(extension) AS e
                    WHERE json_extract_string(e.value, '$.url') LIKE '%us-core-race%'
                    LIMIT 1
                ) AS race,
                (
                    SELECT json_extract_string(e.value, '$.extension[0].valueCoding.display')
                    FROM json_each(extension) AS e
                    WHERE json_extract_string(e.value, '$.url') LIKE '%us-core-ethnicity%'
                    LIMIT 1
                ) AS ethnicity,
                json_extract_string(maritalStatus, '$.coding[0].code') AS marital_status,
                json_extract_string(address, '$[0].city') AS city,
                json_extract_string(address, '$[0].state') AS state,
                json_extract_string(address, '$[0].postalCode') AS postal_code,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        deduped AS (
            SELECT
                *,
                row_number() OVER (PARTITION BY patient_id) AS _rn
            FROM parsed
        )
        SELECT
            patient_id, gender, birth_date, deceased_date, is_deceased,
            race, ethnicity, marital_status, city, state, postal_code,
            silver_loaded_at,
            CASE
                WHEN patient_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                WHEN deceased_date IS NOT NULL AND birth_date IS NOT NULL
                     AND deceased_date < birth_date THEN 'INVALID_DATE_RANGE'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN patient_id IS NULL THEN 'Patient id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate patient_id'
                WHEN deceased_date IS NOT NULL AND birth_date IS NOT NULL
                     AND deceased_date < birth_date THEN 'deceased_date < birth_date'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM deduped
        """
    )


def _stage_organization(con: duckdb.DuckDBPyConnection, src_sql: str, loaded_at: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_organization AS
        WITH parsed AS (
            SELECT
                nullif(trim(id), '') AS organization_id,
                name,
                json_extract_string(type, '$[0].coding[0].code') AS type_code,
                json_extract_string(type, '$[0].coding[0].display') AS type_display,
                json_extract_string(address, '$[0].city') AS city,
                json_extract_string(address, '$[0].state') AS state,
                json_extract_string(address, '$[0].postalCode') AS postal_code,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        deduped AS (
            SELECT *, row_number() OVER (PARTITION BY organization_id) AS _rn
            FROM parsed
        )
        SELECT
            organization_id, name, type_code, type_display, city, state, postal_code,
            silver_loaded_at,
            CASE
                WHEN organization_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN organization_id IS NULL THEN 'Organization id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate organization_id'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM deduped
        """
    )


def _stage_practitioner(con: duckdb.DuckDBPyConnection, src_sql: str, loaded_at: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_practitioner AS
        WITH parsed AS (
            SELECT
                nullif(trim(id), '') AS practitioner_id,
                trim(
                    coalesce(json_extract_string(name, '$[0].given[0]'), '') || ' ' ||
                    coalesce(json_extract_string(name, '$[0].family'), '')
                ) AS name,
                gender,
                (
                    SELECT json_extract_string(i.value, '$.value')
                    FROM json_each(identifier) AS i
                    WHERE json_extract_string(i.value, '$.system') LIKE '%us-npi%'
                    LIMIT 1
                ) AS npi,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        deduped AS (
            SELECT *, row_number() OVER (PARTITION BY practitioner_id) AS _rn
            FROM parsed
        )
        SELECT
            practitioner_id, name, gender, npi, silver_loaded_at,
            CASE
                WHEN practitioner_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN practitioner_id IS NULL THEN 'Practitioner id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate practitioner_id'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM deduped
        """
    )


def _stage_encounter(con: duckdb.DuckDBPyConnection, src_sql: str, loaded_at: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_encounter AS
        WITH valid_patients AS (
            SELECT DISTINCT patient_id FROM staged_patient WHERE _reason_code IS NULL
        ),
        valid_practitioners AS (
            SELECT practitioner_id, npi FROM staged_practitioner WHERE _reason_code IS NULL
        ),
        parsed AS (
            SELECT
                nullif(trim(id), '') AS encounter_id,
                nullif(
                    regexp_replace(
                        regexp_replace(json_extract_string(subject, '$.reference'),
                            '^urn:uuid:', ''),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS patient_id,
                CASE
                    WHEN contains(json_extract_string(serviceProvider, '$.reference'), '|')
                        THEN split_part(json_extract_string(serviceProvider, '$.reference'), '|', 2)
                    ELSE nullif(
                        regexp_replace(
                            regexp_replace(
                                json_extract_string(serviceProvider, '$.reference'),
                                '^urn:uuid:', ''
                            ),
                            '^[A-Za-z]+/', ''
                        ),
                        ''
                    )
                END AS organization_id,
                json_extract_string(participant, '$[0].individual.reference') AS _prac_ref,
                status,
                json_extract_string(class, '$.code') AS class_code,
                json_extract_string(type, '$[0].coding[0].code') AS type_code,
                json_extract_string(type, '$[0].coding[0].display') AS type_display,
                json_extract_string(reasonCode, '$[0].coding[0].code') AS reason_code,
                json_extract_string(reasonCode, '$[0].coding[0].display') AS reason_display,
                TRY_CAST(json_extract_string(period, '$.start') AS TIMESTAMPTZ) AS start_ts,
                TRY_CAST(json_extract_string(period, '$.end') AS TIMESTAMPTZ) AS end_ts,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        resolved AS (
            SELECT
                p.* EXCLUDE (_prac_ref),
                coalesce(
                    vp_npi.practitioner_id,
                    nullif(
                        regexp_replace(
                            regexp_replace(_prac_ref, '^urn:uuid:', ''),
                            '^[A-Za-z]+/', ''
                        ),
                        ''
                    )
                ) AS practitioner_id,
                row_number() OVER (PARTITION BY p.encounter_id) AS _rn
            FROM parsed AS p
            LEFT JOIN valid_practitioners AS vp_npi
                ON contains(p._prac_ref, '|')
               AND split_part(p._prac_ref, '|', 2) = vp_npi.npi
        )
        SELECT
            encounter_id, patient_id, organization_id, practitioner_id,
            status, class_code, type_code, type_display, reason_code, reason_display,
            start_ts, end_ts, silver_loaded_at,
            CASE
                WHEN encounter_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'ORPHAN_PATIENT'
                WHEN start_ts IS NOT NULL AND end_ts IS NOT NULL AND end_ts < start_ts
                    THEN 'INVALID_DATE_RANGE'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN encounter_id IS NULL THEN 'Encounter id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate encounter_id'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'patient_id missing or not in Patient'
                WHEN start_ts IS NOT NULL AND end_ts IS NOT NULL AND end_ts < start_ts
                    THEN 'end_ts < start_ts'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM resolved
        """
    )


def _stage_observation(con: duckdb.DuckDBPyConnection, src_sql: str, loaded_at: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_observation AS
        WITH valid_patients AS (
            SELECT DISTINCT patient_id FROM staged_patient WHERE _reason_code IS NULL
        ),
        valid_encounters AS (
            SELECT DISTINCT encounter_id FROM staged_encounter WHERE _reason_code IS NULL
        ),
        raw_obs AS (
            SELECT
                nullif(trim(id), '') AS observation_id,
                nullif(
                    regexp_replace(
                        regexp_replace(json_extract_string(subject, '$.reference'),
                            '^urn:uuid:', ''),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS patient_id,
                nullif(
                    regexp_replace(
                        regexp_replace(
                            json_extract_string(encounter, '$.reference'),
                            '^urn:uuid:', ''
                        ),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS encounter_id,
                status,
                json_extract_string(category, '$[0].coding[0].code') AS category_code,
                json_extract_string(code, '$.coding[0].code') AS top_code,
                json_extract_string(code, '$.coding[0].system') AS top_system,
                json_extract_string(code, '$.coding[0].display') AS top_display,
                json_extract_string(valueQuantity, '$.value') AS top_raw_val,
                coalesce(
                    valueString,
                    json_extract_string(valueCodeableConcept, '$.coding[0].display'),
                    json_extract_string(valueCodeableConcept, '$.text')
                ) AS top_val_str,
                json_extract_string(valueQuantity, '$.unit') AS top_unit,
                TRY_CAST(effectiveDateTime AS TIMESTAMPTZ) AS effective_ts,
                component,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        flattened AS (
            SELECT
                observation_id,
                0 AS component_index,
                patient_id,
                encounter_id,
                status,
                category_code,
                top_code AS loinc_code,
                top_system AS code_system,
                top_display AS display,
                top_raw_val AS _raw_val,
                top_val_str AS value_str,
                top_unit AS unit,
                effective_ts,
                _raw_json
            FROM raw_obs
            WHERE component IS NULL OR json_array_length(component) = 0

            UNION ALL

            SELECT
                r.observation_id,
                CAST(c.key AS INTEGER) + 1 AS component_index,
                r.patient_id,
                r.encounter_id,
                r.status,
                r.category_code,
                json_extract_string(c.value, '$.code.coding[0].code') AS loinc_code,
                json_extract_string(c.value, '$.code.coding[0].system') AS code_system,
                json_extract_string(c.value, '$.code.coding[0].display') AS display,
                json_extract_string(c.value, '$.valueQuantity.value') AS _raw_val,
                coalesce(
                    json_extract_string(c.value, '$.valueString'),
                    json_extract_string(c.value, '$.valueCodeableConcept.coding[0].display'),
                    json_extract_string(c.value, '$.valueCodeableConcept.text')
                ) AS value_str,
                json_extract_string(c.value, '$.valueQuantity.unit') AS unit,
                r.effective_ts,
                r._raw_json
            FROM raw_obs AS r,
            LATERAL json_each(r.component) AS c
            WHERE r.component IS NOT NULL AND json_array_length(r.component) > 0
        ),
        checked AS (
            SELECT
                observation_id,
                component_index,
                patient_id,
                encounter_id,
                status,
                category_code,
                loinc_code,
                code_system,
                display,
                CASE
                    WHEN _raw_val IS NULL THEN NULL
                    WHEN TRY_CAST(_raw_val AS DOUBLE) IS NOT NULL
                         AND NOT isnan(TRY_CAST(_raw_val AS DOUBLE))
                         AND NOT isinf(TRY_CAST(_raw_val AS DOUBLE))
                        THEN TRY_CAST(_raw_val AS DOUBLE)
                    ELSE NULL
                END AS value_num,
                value_str,
                unit,
                effective_ts,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                _raw_val,
                _raw_json,
                row_number() OVER (PARTITION BY observation_id, component_index) AS _rn
            FROM flattened
        )
        SELECT
            observation_id, component_index, patient_id, encounter_id,
            status, category_code, loinc_code, code_system, display,
            value_num, value_str, unit, effective_ts, silver_loaded_at,
            CASE
                WHEN observation_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'ORPHAN_PATIENT'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'ORPHAN_ENCOUNTER'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(loinc_code), '') IS NULL
                    THEN 'MISSING_CODE'
                WHEN _raw_val IS NOT NULL AND value_num IS NULL
                    THEN 'INVALID_NUMERIC'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN observation_id IS NULL THEN 'Observation id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate (observation_id, component_index)'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'patient_id missing or not in Patient'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'encounter_id not in Encounter'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(loinc_code), '') IS NULL
                    THEN 'code_system or loinc_code missing'
                WHEN _raw_val IS NOT NULL AND value_num IS NULL
                    THEN 'valueQuantity.value is not a valid finite number'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM checked
        """
    )


def _stage_condition(con: duckdb.DuckDBPyConnection, src_sql: str, loaded_at: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_condition AS
        WITH valid_patients AS (
            SELECT DISTINCT patient_id FROM staged_patient WHERE _reason_code IS NULL
        ),
        valid_encounters AS (
            SELECT DISTINCT encounter_id FROM staged_encounter WHERE _reason_code IS NULL
        ),
        parsed AS (
            SELECT
                nullif(trim(id), '') AS condition_id,
                nullif(
                    regexp_replace(
                        regexp_replace(json_extract_string(subject, '$.reference'),
                            '^urn:uuid:', ''),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS patient_id,
                nullif(
                    regexp_replace(
                        regexp_replace(
                            json_extract_string(encounter, '$.reference'),
                            '^urn:uuid:', ''
                        ),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS encounter_id,
                json_extract_string(clinicalStatus, '$.coding[0].code') AS clinical_status,
                json_extract_string(verificationStatus, '$.coding[0].code') AS verification_status,
                json_extract_string(code, '$.coding[0].system') AS code_system,
                json_extract_string(code, '$.coding[0].code') AS code,
                json_extract_string(code, '$.coding[0].display') AS display,
                TRY_CAST(onsetDateTime AS TIMESTAMPTZ) AS onset_ts,
                TRY_CAST(abatementDateTime AS TIMESTAMPTZ) AS abatement_ts,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        deduped AS (
            SELECT *, row_number() OVER (PARTITION BY condition_id) AS _rn
            FROM parsed
        )
        SELECT
            condition_id, patient_id, encounter_id, clinical_status, verification_status,
            code_system, code, display, onset_ts, abatement_ts, silver_loaded_at,
            CASE
                WHEN condition_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'ORPHAN_PATIENT'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'ORPHAN_ENCOUNTER'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(code), '') IS NULL
                    THEN 'MISSING_CODE'
                WHEN onset_ts IS NOT NULL AND abatement_ts IS NOT NULL AND abatement_ts < onset_ts
                    THEN 'INVALID_DATE_RANGE'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN condition_id IS NULL THEN 'Condition id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate condition_id'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'patient_id missing or not in Patient'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'encounter_id not in Encounter'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(code), '') IS NULL
                    THEN 'code_system or code missing'
                WHEN onset_ts IS NOT NULL AND abatement_ts IS NOT NULL AND abatement_ts < onset_ts
                    THEN 'abatement_ts < onset_ts'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM deduped
        """
    )


def _stage_medication_request(
    con: duckdb.DuckDBPyConnection,
    src_sql: str,
    loaded_at: str,
    med_lookup_sql: str | None = None,
) -> None:
    med_cte = (
        f"""
        med_lookup AS (
            SELECT
                nullif(trim(id), '') AS med_id,
                json_extract_string(code, '$.coding[0].system') AS med_system,
                json_extract_string(code, '$.coding[0].code') AS med_code,
                json_extract_string(code, '$.coding[0].display') AS med_display
            FROM {med_lookup_sql}
        ),
        """
        if med_lookup_sql
        else """
        med_lookup AS (
            SELECT NULL::VARCHAR AS med_id, NULL::VARCHAR AS med_system,
                   NULL::VARCHAR AS med_code, NULL::VARCHAR AS med_display
            WHERE FALSE
        ),
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_medication_request AS
        WITH valid_patients AS (
            SELECT DISTINCT patient_id FROM staged_patient WHERE _reason_code IS NULL
        ),
        valid_encounters AS (
            SELECT DISTINCT encounter_id FROM staged_encounter WHERE _reason_code IS NULL
        ),
        valid_practitioners AS (
            SELECT practitioner_id, npi FROM staged_practitioner WHERE _reason_code IS NULL
        ),
        {med_cte}
        parsed AS (
            SELECT
                nullif(trim(id), '') AS medication_request_id,
                nullif(
                    regexp_replace(
                        regexp_replace(json_extract_string(subject, '$.reference'),
                            '^urn:uuid:', ''),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS patient_id,
                nullif(
                    regexp_replace(
                        regexp_replace(
                            json_extract_string(encounter, '$.reference'),
                            '^urn:uuid:', ''
                        ),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS encounter_id,
                json_extract_string(requester, '$.reference') AS _req_ref,
                nullif(
                    regexp_replace(
                        regexp_replace(
                            json_extract_string(medicationReference, '$.reference'),
                            '^urn:uuid:', ''
                        ),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS _med_id,
                status,
                intent,
                json_extract_string(medicationCodeableConcept, '$.coding[0].system')
                    AS _inline_system,
                json_extract_string(medicationCodeableConcept, '$.coding[0].code') AS _inline_code,
                json_extract_string(medicationCodeableConcept, '$.coding[0].display')
                    AS _inline_display,
                TRY_CAST(authoredOn AS TIMESTAMPTZ) AS authored_on_ts,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        resolved AS (
            SELECT
                p.* EXCLUDE (_req_ref, _med_id, _inline_system, _inline_code, _inline_display),
                coalesce(
                    vp.practitioner_id,
                    nullif(
                        regexp_replace(
                            regexp_replace(_req_ref, '^urn:uuid:', ''),
                            '^[A-Za-z]+/', ''
                        ),
                        ''
                    )
                ) AS practitioner_id,
                coalesce(p._inline_system, ml.med_system) AS code_system,
                coalesce(p._inline_code, ml.med_code) AS code,
                coalesce(p._inline_display, ml.med_display) AS display,
                row_number() OVER (PARTITION BY p.medication_request_id) AS _rn
            FROM parsed AS p
            LEFT JOIN valid_practitioners AS vp
                ON contains(p._req_ref, '|')
               AND split_part(p._req_ref, '|', 2) = vp.npi
            LEFT JOIN med_lookup AS ml
                ON p._med_id = ml.med_id
        )
        SELECT
            medication_request_id, patient_id, encounter_id, practitioner_id,
            status, intent, code_system, code, display, authored_on_ts, silver_loaded_at,
            CASE
                WHEN medication_request_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'ORPHAN_PATIENT'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'ORPHAN_ENCOUNTER'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(code), '') IS NULL
                    THEN 'MISSING_CODE'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN medication_request_id IS NULL THEN 'MedicationRequest id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate medication_request_id'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'patient_id missing or not in Patient'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'encounter_id not in Encounter'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(code), '') IS NULL
                    THEN 'code_system or code missing'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM resolved
        """
    )


def _stage_procedure(con: duckdb.DuckDBPyConnection, src_sql: str, loaded_at: str) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE staged_procedure AS
        WITH valid_patients AS (
            SELECT DISTINCT patient_id FROM staged_patient WHERE _reason_code IS NULL
        ),
        valid_encounters AS (
            SELECT DISTINCT encounter_id FROM staged_encounter WHERE _reason_code IS NULL
        ),
        parsed AS (
            SELECT
                nullif(trim(id), '') AS procedure_id,
                nullif(
                    regexp_replace(
                        regexp_replace(json_extract_string(subject, '$.reference'),
                            '^urn:uuid:', ''),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS patient_id,
                nullif(
                    regexp_replace(
                        regexp_replace(
                            json_extract_string(encounter, '$.reference'),
                            '^urn:uuid:', ''
                        ),
                        '^[A-Za-z]+/', ''
                    ),
                    ''
                ) AS encounter_id,
                status,
                json_extract_string(code, '$.coding[0].system') AS code_system,
                json_extract_string(code, '$.coding[0].code') AS code,
                json_extract_string(code, '$.coding[0].display') AS display,
                coalesce(
                    TRY_CAST(json_extract_string(performedPeriod, '$.start') AS TIMESTAMPTZ),
                    TRY_CAST(performedDateTime AS TIMESTAMPTZ)
                ) AS start_ts,
                TRY_CAST(json_extract_string(performedPeriod, '$.end') AS TIMESTAMPTZ) AS end_ts,
                TIMESTAMP '{loaded_at}' AS silver_loaded_at,
                to_json(raw) AS _raw_json
            FROM {src_sql} AS raw
        ),
        deduped AS (
            SELECT *, row_number() OVER (PARTITION BY procedure_id) AS _rn
            FROM parsed
        )
        SELECT
            procedure_id, patient_id, encounter_id, status,
            code_system, code, display, start_ts, end_ts, silver_loaded_at,
            CASE
                WHEN procedure_id IS NULL THEN 'NULL_ID'
                WHEN _rn > 1 THEN 'DUPLICATE_ID'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'ORPHAN_PATIENT'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'ORPHAN_ENCOUNTER'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(code), '') IS NULL
                    THEN 'MISSING_CODE'
                WHEN start_ts IS NOT NULL AND end_ts IS NOT NULL AND end_ts < start_ts
                    THEN 'INVALID_DATE_RANGE'
                ELSE NULL
            END AS _reason_code,
            CASE
                WHEN procedure_id IS NULL THEN 'Procedure id is null or empty'
                WHEN _rn > 1 THEN 'Duplicate procedure_id'
                WHEN patient_id IS NULL OR patient_id NOT IN (SELECT patient_id FROM valid_patients)
                    THEN 'patient_id missing or not in Patient'
                WHEN encounter_id IS NOT NULL
                     AND encounter_id NOT IN (SELECT encounter_id FROM valid_encounters)
                    THEN 'encounter_id not in Encounter'
                WHEN nullif(trim(code_system), '') IS NULL OR nullif(trim(code), '') IS NULL
                    THEN 'code_system or code missing'
                WHEN start_ts IS NOT NULL AND end_ts IS NOT NULL AND end_ts < start_ts
                    THEN 'end_ts < start_ts'
                ELSE NULL
            END AS _reason_detail,
            _raw_json
        FROM deduped
        """
    )


STAGE_BUILDERS = {
    "Patient": _stage_patient,
    "Organization": _stage_organization,
    "Practitioner": _stage_practitioner,
    "Encounter": _stage_encounter,
    "Observation": _stage_observation,
    "Condition": _stage_condition,
    "MedicationRequest": _stage_medication_request,
    "Procedure": _stage_procedure,
}


def run_silver(
    bronze_raw_dir: Path,
    silver_dir: Path,
    quarantine_dir: Path | None = None,
    quality_summary_path: Path | None = None,
) -> dict[str, object]:
    """Process Bronze Bulk NDJSON into validated Silver Parquet tables + quarantine."""
    quar_dir = quarantine_dir or (silver_dir / "_quarantine")
    summary_path = quality_summary_path or (silver_dir / "_quality_summary.json")
    silver_dir.mkdir(parents=True, exist_ok=True)
    quar_dir.mkdir(parents=True, exist_ok=True)

    loaded_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    con = duckdb.connect(":memory:")
    by_resource: dict[str, dict[str, object]] = {}

    logger.info("Running Silver pipeline from %s -> %s", bronze_raw_dir, silver_dir)
    with tempfile.TemporaryDirectory(prefix="fhir_silver_utf8_") as tmp:
        tmp_dir = Path(tmp)
        med_files = [
            p
            for p in sorted(bronze_raw_dir.glob("Medication*.ndjson"))
            if p.stem.split(".")[0] == "Medication"
        ]
        med_lookup_sql: str | None = None
        if med_files:
            utf8_med = _ensure_utf8_files(med_files, tmp_dir)
            quoted_med = ", ".join(f"'{f}'" for f in utf8_med)
            med_lookup_sql = (
                f"read_json([{quoted_med}], format='newline_delimited', "
                "columns={id: 'VARCHAR', code: 'JSON'}, maximum_object_size=10485760)"
            )

        for resource_type, pattern in RESOURCE_FILE_PATTERNS.items():
            matched = [
                p
                for p in sorted(bronze_raw_dir.glob(pattern))
                if p.stem.split(".")[0] == resource_type
            ]
            if not matched:
                raise FileNotFoundError(
                    f"No files matching {pattern} in {bronze_raw_dir} for {resource_type}"
                )
            utf8_files = _ensure_utf8_files(matched, tmp_dir)
            src_sql = _read_json_expr(utf8_files, resource_type)
            if resource_type == "MedicationRequest":
                _stage_medication_request(con, src_sql, loaded_at, med_lookup_sql)
            else:
                STAGE_BUILDERS[resource_type](con, src_sql, loaded_at)
            table_name = SILVER_TABLE_NAMES[resource_type]
            by_resource[resource_type] = _write_table_and_quarantine(
                con, resource_type, table_name, silver_dir, quar_dir, loaded_at
            )

    con.close()

    total_read = sum(int(v["read"]) for v in by_resource.values())
    total_valid = sum(int(v["valid"]) for v in by_resource.values())
    total_quar = sum(int(v["quarantined"]) for v in by_resource.values())

    summary = {
        "generated_at": datetime.now(UTC).isoformat(),
        "bronze_dir": str(bronze_raw_dir),
        "silver_dir": str(silver_dir),
        "totals": {
            "read": total_read,
            "valid": total_valid,
            "quarantined": total_quar,
        },
        "by_resource": by_resource,
    }
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    logger.info(
        "Silver complete: read=%d valid=%d quarantined=%d",
        total_read,
        total_valid,
        total_quar,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Silver layer CLI")
    parser.add_argument("--bronze-dir", type=Path, default=None)
    parser.add_argument("--silver-dir", type=Path, default=None)
    args = parser.parse_args()

    cfg = load_config()
    bronze_dir = args.bronze_dir or cfg.path("bronze_raw")
    silver_dir = args.silver_dir or cfg.path("silver_dir")
    run_silver(bronze_dir, silver_dir)


if __name__ == "__main__":
    main()
