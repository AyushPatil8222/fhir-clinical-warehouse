"""Parameterized Gold DuckDB queries shared by FastAPI routers and static JSON export."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import duckdb

GroupByDim = Literal["condition", "age_band", "year"]


def query_overview(con: duckdb.DuckDBPyConnection) -> dict[str, object]:
    """Return top-level clinical warehouse KPIs."""
    pat = con.execute(
        """
        SELECT
            count(*)::integer AS total_patients,
            count(*) FILTER (WHERE is_deceased)::integer AS deceased_patients,
            count(*) FILTER (WHERE has_diabetes)::integer AS diabetes_patients,
            count(*) FILTER (WHERE has_hypertension)::integer AS hypertension_patients,
            count(*) FILTER (WHERE has_ckd)::integer AS ckd_patients,
            count(*) FILTER (WHERE has_copd)::integer AS copd_patients
        FROM dim_patient
        """
    ).fetchone()

    enc = con.execute(
        """
        SELECT
            count(*)::integer AS total_encounters,
            count(*) FILTER (WHERE is_inpatient)::integer AS inpatient_encounters,
            count(*) FILTER (WHERE is_readmit_eligible)::integer AS eligible_discharges,
            count(*) FILTER (WHERE readmit_30d)::integer AS readmissions_30d,
            count(*) FILTER (WHERE is_transfer)::integer AS transfers
        FROM fct_encounters
        """
    ).fetchone()

    obs_count = int(con.execute("SELECT count(*) FROM fct_observations").fetchone()[0])
    eligible = int(enc[2])
    readmits = int(enc[3])
    readmit_rate_pct = round(100.0 * readmits / eligible, 2) if eligible else 0.0

    return {
        "total_patients": int(pat[0]),
        "deceased_patients": int(pat[1]),
        "total_encounters": int(enc[0]),
        "inpatient_encounters": int(enc[1]),
        "eligible_discharges": eligible,
        "readmissions_30d": readmits,
        "transfers": int(enc[4]),
        "readmit_rate_pct": readmit_rate_pct,
        "total_observations": obs_count,
        "chronic_prevalence": {
            "diabetes": int(pat[2]),
            "hypertension": int(pat[3]),
            "ckd": int(pat[4]),
            "copd": int(pat[5]),
        },
    }


def query_readmissions(
    con: duckdb.DuckDBPyConnection,
    group_by: GroupByDim,
) -> dict[str, object]:
    """Return 30-day inpatient readmission metrics grouped by condition, age_band, or year."""
    if group_by == "condition":
        sql = """
            WITH base AS (
                SELECT
                    e.is_readmit_eligible,
                    e.readmit_30d,
                    p.has_diabetes,
                    p.has_hypertension,
                    p.has_ckd,
                    p.has_copd
                FROM fct_encounters AS e
                INNER JOIN dim_patient AS p
                    ON e.patient_id = p.patient_id
                WHERE e.is_readmit_eligible
            ),
            unpivoted AS (
                SELECT 'Diabetes' AS group_key, readmit_30d FROM base WHERE has_diabetes
                UNION ALL
                SELECT 'Hypertension' AS group_key, readmit_30d FROM base WHERE has_hypertension
                UNION ALL
                SELECT 'CKD' AS group_key, readmit_30d FROM base WHERE has_ckd
                UNION ALL
                SELECT 'COPD' AS group_key, readmit_30d FROM base WHERE has_copd
                UNION ALL
                SELECT 'No Tracked Chronic Condition' AS group_key, readmit_30d
                FROM base
                WHERE NOT (has_diabetes OR has_hypertension OR has_ckd OR has_copd)
            )
            SELECT
                group_key,
                count(*)::integer AS eligible_discharges,
                count(*) FILTER (WHERE readmit_30d)::integer AS readmissions_30d,
                round(
                    100.0 * count(*) FILTER (WHERE readmit_30d) / nullif(count(*), 0),
                    2
                ) AS readmit_rate_pct
            FROM unpivoted
            GROUP BY group_key
            ORDER BY readmit_rate_pct DESC, group_key
        """
    elif group_by == "age_band":
        sql = """
            SELECT
                p.age_band AS group_key,
                count(*)::integer AS eligible_discharges,
                count(*) FILTER (WHERE e.readmit_30d)::integer AS readmissions_30d,
                round(
                    100.0 * count(*) FILTER (WHERE e.readmit_30d) / nullif(count(*), 0),
                    2
                ) AS readmit_rate_pct
            FROM fct_encounters AS e
            INNER JOIN dim_patient AS p
                ON e.patient_id = p.patient_id
            WHERE e.is_readmit_eligible
            GROUP BY p.age_band
            ORDER BY
                CASE p.age_band
                    WHEN '<18' THEN 1
                    WHEN '18-34' THEN 2
                    WHEN '35-49' THEN 3
                    WHEN '50-64' THEN 4
                    WHEN '65-79' THEN 5
                    ELSE 6
                END
        """
    elif group_by == "year":
        sql = """
            SELECT
                e.encounter_year::varchar AS group_key,
                count(*)::integer AS eligible_discharges,
                count(*) FILTER (WHERE e.readmit_30d)::integer AS readmissions_30d,
                round(
                    100.0 * count(*) FILTER (WHERE e.readmit_30d) / nullif(count(*), 0),
                    2
                ) AS readmit_rate_pct
            FROM fct_encounters AS e
            WHERE e.is_readmit_eligible
              AND e.encounter_year IS NOT NULL
            GROUP BY e.encounter_year
            ORDER BY e.encounter_year
        """
    else:
        raise ValueError(f"Unsupported group_by: {group_by}")

    rows = con.execute(sql).fetchall()
    return {
        "group_by": group_by,
        "items": [
            {
                "group": str(r[0]),
                "eligible_discharges": int(r[1]),
                "readmissions_30d": int(r[2]),
                "readmit_rate_pct": float(r[3] or 0.0),
            }
            for r in rows
        ],
    }


def query_chronic_care(con: duckdb.DuckDBPyConnection) -> dict[str, object]:
    """Return chronic-care control metrics and biomarker summaries."""
    row = con.execute(
        """
        SELECT
            count(*) FILTER (WHERE has_diabetes)::integer AS diabetes_total,
            count(*) FILTER (WHERE has_diabetes AND latest_hba1c_12m IS NOT NULL)::integer
                AS diabetes_with_hba1c_12m,
            count(*) FILTER (WHERE has_diabetes AND hba1c_poor_control)::integer
                AS diabetes_hba1c_gt_8,
            round(
                100.0 * count(*) FILTER (WHERE has_diabetes AND hba1c_poor_control)
                / nullif(count(*) FILTER (WHERE has_diabetes AND latest_hba1c_12m IS NOT NULL), 0),
                2
            ) AS pct_hba1c_gt_8,
            count(*) FILTER (
                WHERE (has_diabetes OR has_hypertension) AND latest_sbp IS NOT NULL
            )::integer AS bp_cohort_total,
            count(*) FILTER (
                WHERE (has_diabetes OR has_hypertension) AND bp_controlled
            )::integer AS bp_controlled_count,
            round(
                100.0 * count(*) FILTER (
                    WHERE (has_diabetes OR has_hypertension) AND bp_controlled
                )
                / nullif(
                    count(*) FILTER (
                        WHERE (has_diabetes OR has_hypertension) AND latest_sbp IS NOT NULL
                    ),
                    0
                ),
                2
            ) AS pct_bp_controlled,
            round(avg(latest_hba1c_12m) FILTER (WHERE has_diabetes), 2) AS avg_hba1c_diabetes,
            round(avg(latest_bmi) FILTER (WHERE has_diabetes OR has_hypertension), 2) AS avg_bmi,
            round(avg(latest_egfr) FILTER (WHERE has_ckd OR has_diabetes), 2) AS avg_egfr
        FROM mart_chronic_care
        """
    ).fetchone()

    hba1c_bins = con.execute(
        """
        SELECT
            CASE
                WHEN latest_hba1c_12m < 6.5 THEN '< 6.5%'
                WHEN latest_hba1c_12m <= 8.0 THEN '6.5% - 8.0%'
                ELSE '> 8.0%'
            END AS bucket,
            count(*)::integer AS patient_count
        FROM mart_chronic_care
        WHERE has_diabetes AND latest_hba1c_12m IS NOT NULL
        GROUP BY bucket
        ORDER BY min(latest_hba1c_12m)
        """
    ).fetchall()

    bp_by_condition = con.execute(
        """
        SELECT
            'Diabetes' AS cohort,
            count(*) FILTER (WHERE latest_sbp IS NOT NULL)::integer AS with_bp,
            count(*) FILTER (WHERE bp_controlled)::integer AS controlled,
            round(
                100.0 * count(*) FILTER (WHERE bp_controlled)
                / nullif(count(*) FILTER (WHERE latest_sbp IS NOT NULL), 0),
                2
            ) AS pct_controlled
        FROM mart_chronic_care
        WHERE has_diabetes
        UNION ALL
        SELECT
            'Hypertension' AS cohort,
            count(*) FILTER (WHERE latest_sbp IS NOT NULL)::integer AS with_bp,
            count(*) FILTER (WHERE bp_controlled)::integer AS controlled,
            round(
                100.0 * count(*) FILTER (WHERE bp_controlled)
                / nullif(count(*) FILTER (WHERE latest_sbp IS NOT NULL), 0),
                2
            ) AS pct_controlled
        FROM mart_chronic_care
        WHERE has_hypertension
        """
    ).fetchall()

    return {
        "diabetes_total": int(row[0]),
        "diabetes_with_hba1c_12m": int(row[1]),
        "diabetes_hba1c_gt_8": int(row[2]),
        "pct_hba1c_gt_8": float(row[3] or 0.0),
        "bp_cohort_total": int(row[4]),
        "bp_controlled_count": int(row[5]),
        "pct_bp_controlled": float(row[6] or 0.0),
        "avg_hba1c_diabetes": float(row[7]) if row[7] is not None else None,
        "avg_bmi": float(row[8]) if row[8] is not None else None,
        "avg_egfr": float(row[9]) if row[9] is not None else None,
        "hba1c_distribution": [
            {"bucket": str(b[0]), "patient_count": int(b[1])} for b in hba1c_bins
        ],
        "bp_by_cohort": [
            {
                "cohort": str(c[0]),
                "with_bp": int(c[1]),
                "controlled": int(c[2]),
                "pct_controlled": float(c[3] or 0.0),
            }
            for c in bp_by_condition
        ],
    }


def query_data_quality(
    clean_summary_path: Path,
    noisy_summary_path: Path,
) -> dict[str, object]:
    """Return clean and noisy Silver data-quality summaries."""
    if not clean_summary_path.exists():
        raise FileNotFoundError(f"Clean quality summary not found at {clean_summary_path}")

    clean = json.loads(clean_summary_path.read_text(encoding="utf-8"))
    noisy = (
        json.loads(noisy_summary_path.read_text(encoding="utf-8"))
        if noisy_summary_path.exists()
        else None
    )

    clean_by_resource = [
        {
            "resource_type": res,
            "read": int(stats["read"]),
            "valid": int(stats["valid"]),
            "quarantined": int(stats["quarantined"]),
        }
        for res, stats in clean["by_resource"].items()
    ]

    noisy_rules: list[dict[str, object]] = []
    if noisy:
        for res, stats in noisy["by_resource"].items():
            rows_checked = int(stats["read"])
            for rule, failed in sorted(stats.get("by_reason", {}).items()):
                noisy_rules.append(
                    {
                        "resource_type": res,
                        "rule": rule,
                        "rows_checked": rows_checked,
                        "rows_failed": int(failed),
                        "pct_failed": round(100.0 * int(failed) / rows_checked, 4)
                        if rows_checked
                        else 0.0,
                    }
                )

    return {
        "clean_totals": clean["totals"],
        "clean_by_resource": clean_by_resource,
        "noisy_totals": noisy["totals"] if noisy else None,
        "noisy_rules": noisy_rules,
    }
