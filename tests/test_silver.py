"""Unit and integration tests for the Silver layer."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb

from fhir_warehouse.silver import run_silver


def _write_ndjson(path: Path, records: list[dict[str, object]]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def _seed_minimal_bronze(bronze_dir: Path) -> None:
    bronze_dir.mkdir(parents=True, exist_ok=True)
    _write_ndjson(
        bronze_dir / "Patient.ndjson",
        [
            {
                "resourceType": "Patient",
                "id": "p-1",
                "gender": "female",
                "birthDate": "1980-01-15",
                "address": [{"city": "Boston", "state": "MA", "postalCode": "02115"}],
            },
            # Duplicate patient ID -> DUPLICATE_ID
            {
                "resourceType": "Patient",
                "id": "p-1",
                "gender": "female",
                "birthDate": "1980-01-15",
            },
            # Null ID -> NULL_ID
            {"resourceType": "Patient", "id": "", "gender": "male", "birthDate": "1990-01-01"},
            # Bad date range -> INVALID_DATE_RANGE
            {
                "resourceType": "Patient",
                "id": "p-bad-date",
                "gender": "male",
                "birthDate": "1990-05-10",
                "deceasedDateTime": "1985-01-01T00:00:00Z",
            },
        ],
    )
    _write_ndjson(
        bronze_dir / "Organization.1.ndjson",
        [
            {
                "resourceType": "Organization",
                "id": "org-1",
                "name": "General Hospital",
                "identifier": [{"value": "org-1"}],
            }
        ],
    )
    _write_ndjson(
        bronze_dir / "Practitioner.1.ndjson",
        [
            {
                "resourceType": "Practitioner",
                "id": "prac-1",
                "gender": "female",
                "name": [{"given": ["Jane"], "family": "Doe"}],
                "identifier": [{"system": "http://hl7.org/fhir/sid/us-npi", "value": "1234567890"}],
            }
        ],
    )
    _write_ndjson(
        bronze_dir / "Encounter.ndjson",
        [
            # Valid encounter using urn:uuid: prefix and identifier references
            {
                "resourceType": "Encounter",
                "id": "enc-1",
                "status": "finished",
                "class": {"code": "IMP"},
                "subject": {"reference": "urn:uuid:p-1"},
                "serviceProvider": {"reference": "Organization?identifier=sys|org-1"},
                "participant": [
                    {
                        "individual": {
                            "reference": "Practitioner?identifier=http://hl7.org/fhir/sid/us-npi|1234567890"
                        }
                    }
                ],
                "period": {"start": "2024-01-01T10:00:00Z", "end": "2024-01-03T12:00:00Z"},
            },
            # Orphan patient -> ORPHAN_PATIENT
            {
                "resourceType": "Encounter",
                "id": "enc-orphan",
                "status": "finished",
                "class": {"code": "AMB"},
                "subject": {"reference": "Patient/does-not-exist"},
                "period": {"start": "2024-01-01T10:00:00Z", "end": "2024-01-01T11:00:00Z"},
            },
            # End < Start -> INVALID_DATE_RANGE
            {
                "resourceType": "Encounter",
                "id": "enc-bad-date",
                "status": "finished",
                "class": {"code": "AMB"},
                "subject": {"reference": "Patient/p-1"},
                "period": {"start": "2024-01-05T10:00:00Z", "end": "2024-01-04T10:00:00Z"},
            },
        ],
    )
    _write_ndjson(
        bronze_dir / "Observation.ndjson",
        [
            # Panel observation with component[] (BP)
            {
                "resourceType": "Observation",
                "id": "obs-bp",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "85354-9"}]},
                "subject": {"reference": "Patient/p-1"},
                "encounter": {"reference": "Encounter/enc-1"},
                "effectiveDateTime": "2024-01-02T09:00:00Z",
                "component": [
                    {
                        "code": {
                            "coding": [
                                {
                                    "system": "http://loinc.org",
                                    "code": "8480-6",
                                    "display": "Systolic BP",
                                }
                            ]
                        },
                        "valueQuantity": {"value": 132, "unit": "mm[Hg]"},
                    },
                    {
                        "code": {
                            "coding": [
                                {
                                    "system": "http://loinc.org",
                                    "code": "8462-4",
                                    "display": "Diastolic BP",
                                }
                            ]
                        },
                        "valueQuantity": {"value": 84, "unit": "mm[Hg]"},
                    },
                ],
            },
            # Invalid numeric -> INVALID_NUMERIC
            {
                "resourceType": "Observation",
                "id": "obs-bad-num",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4"}]},
                "subject": {"reference": "Patient/p-1"},
                "encounter": {"reference": "Encounter/enc-1"},
                "effectiveDateTime": "2024-01-02T09:00:00Z",
                "valueQuantity": {"value": "not_a_number", "unit": "%"},
            },
            # Orphan encounter -> ORPHAN_ENCOUNTER
            {
                "resourceType": "Observation",
                "id": "obs-orphan-enc",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "39156-5"}]},
                "subject": {"reference": "Patient/p-1"},
                "encounter": {"reference": "Encounter/enc-missing"},
                "effectiveDateTime": "2024-01-02T09:00:00Z",
                "valueQuantity": {"value": 25.4, "unit": "kg/m2"},
            },
        ],
    )
    _write_ndjson(
        bronze_dir / "Condition.ndjson",
        [
            {
                "resourceType": "Condition",
                "id": "cond-1",
                "code": {
                    "coding": [
                        {"system": "http://snomed.info/sct", "code": "44054006", "display": "T2D"}
                    ]
                },
                "subject": {"reference": "Patient/p-1"},
                "encounter": {"reference": "Encounter/enc-1"},
                "onsetDateTime": "2024-01-01T10:00:00Z",
            },
            # Missing code -> MISSING_CODE
            {
                "resourceType": "Condition",
                "id": "cond-no-code",
                "code": {"coding": []},
                "subject": {"reference": "Patient/p-1"},
                "encounter": {"reference": "Encounter/enc-1"},
            },
        ],
    )
    _write_ndjson(
        bronze_dir / "Medication.ndjson",
        [
            {
                "resourceType": "Medication",
                "id": "med-1",
                "code": {
                    "coding": [
                        {
                            "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                            "code": "860975",
                            "display": "Metformin",
                        }
                    ]
                },
            }
        ],
    )
    _write_ndjson(
        bronze_dir / "MedicationRequest.ndjson",
        [
            {
                "resourceType": "MedicationRequest",
                "id": "mr-1",
                "status": "active",
                "intent": "order",
                "medicationReference": {"reference": "Medication/med-1"},
                "subject": {"reference": "Patient/p-1"},
                "encounter": {"reference": "Encounter/enc-1"},
                "requester": {
                    "reference": "Practitioner?identifier=http://hl7.org/fhir/sid/us-npi|1234567890"
                },
                "authoredOn": "2024-01-02T10:00:00Z",
            }
        ],
    )
    _write_ndjson(
        bronze_dir / "Procedure.ndjson",
        [
            {
                "resourceType": "Procedure",
                "id": "proc-1",
                "status": "completed",
                "code": {
                    "coding": [
                        {"system": "http://snomed.info/sct", "code": "12345", "display": "Checkup"}
                    ]
                },
                "subject": {"reference": "Patient/p-1"},
                "encounter": {"reference": "Encounter/enc-1"},
                "performedPeriod": {
                    "start": "2024-01-02T10:00:00Z",
                    "end": "2024-01-02T10:30:00Z",
                },
            }
        ],
    )


def test_silver_validation_and_quarantine(tmp_path: Path) -> None:
    bronze_dir = tmp_path / "bronze"
    silver_dir = tmp_path / "silver"
    _seed_minimal_bronze(bronze_dir)

    summary = run_silver(bronze_dir, silver_dir)
    by_res = summary["by_resource"]

    assert by_res["Patient"]["valid"] == 1
    assert by_res["Patient"]["by_reason"] == {
        "DUPLICATE_ID": 1,
        "INVALID_DATE_RANGE": 1,
        "NULL_ID": 1,
    }
    assert by_res["Encounter"]["valid"] == 1
    assert by_res["Encounter"]["by_reason"] == {
        "INVALID_DATE_RANGE": 1,
        "ORPHAN_PATIENT": 1,
    }
    # BP panel flattened into 2 valid rows; bad numeric + orphan encounter quarantined
    assert by_res["Observation"]["valid"] == 2
    assert by_res["Observation"]["by_reason"] == {
        "INVALID_NUMERIC": 1,
        "ORPHAN_ENCOUNTER": 1,
    }
    assert by_res["Condition"]["valid"] == 1
    assert by_res["Condition"]["by_reason"] == {"MISSING_CODE": 1}
    assert by_res["MedicationRequest"]["valid"] == 1
    assert by_res["Procedure"]["valid"] == 1

    # Verify reference normalization, practitioner NPI resolution, and component[] flattening
    con = duckdb.connect(":memory:")
    enc_row = con.execute(
        f"SELECT patient_id, organization_id, practitioner_id "
        f"FROM '{(silver_dir / 'encounter.parquet').as_posix()}'"
    ).fetchone()
    assert enc_row == ("p-1", "org-1", "prac-1")

    obs_rows = con.execute(
        f"SELECT component_index, loinc_code, value_num "
        f"FROM '{(silver_dir / 'observation.parquet').as_posix()}' "
        f"ORDER BY component_index"
    ).fetchall()
    assert obs_rows == [(1, "8480-6", 132.0), (2, "8462-4", 84.0)]

    # Verify idempotency: second run yields identical counts
    summary_2 = run_silver(bronze_dir, silver_dir)
    assert summary_2["totals"] == summary["totals"]
    con.close()
