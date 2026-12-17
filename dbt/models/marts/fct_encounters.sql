with encounters as (
    select * from {{ ref('stg_encounters') }}
),

patients as (
    select
        patient_id,
        is_deceased,
        deceased_date
    from {{ ref('dim_patient') }}
),

data_window as (
    select max(coalesce(end_ts, start_ts)) as max_dataset_ts
    from encounters
),

inpatient_lead as (
    select
        encounter_id,
        lead(start_ts) over (
            partition by patient_id
            order by start_ts, encounter_id
        ) as next_inpatient_start_ts,
        lead(organization_id) over (
            partition by patient_id
            order by start_ts, encounter_id
        ) as next_inpatient_org_id
    from encounters
    where class_code = 'IMP'
),

enriched as (
    select
        e.encounter_id,
        e.patient_id,
        e.organization_id,
        e.practitioner_id,
        e.class_code,
        e.type_code,
        e.type_display,
        e.reason_code,
        e.reason_display,
        e.start_ts,
        e.end_ts,
        extract(year from e.start_ts)::integer as encounter_year,
        case
            when e.start_ts is not null and e.end_ts is not null
                then greatest(0.0, date_diff('minute', e.start_ts, e.end_ts) / 1440.0)
            else null
        end as length_of_stay_days,
        (e.class_code = 'IMP') as is_inpatient,
        il.next_inpatient_start_ts,
        il.next_inpatient_org_id,
        p.is_deceased,
        p.deceased_date,
        w.max_dataset_ts,
        (
            e.class_code = 'IMP'
            and e.end_ts is not null
            and il.next_inpatient_start_ts is not null
            and il.next_inpatient_start_ts >= e.end_ts
            and e.organization_id is not null
            and il.next_inpatient_org_id is not null
            and il.next_inpatient_org_id != e.organization_id
            and date_diff('hour', e.end_ts, il.next_inpatient_start_ts) <= 24
        ) as is_transfer
    from encounters as e
    left join inpatient_lead as il
        on e.encounter_id = il.encounter_id
    left join patients as p
        on e.patient_id = p.patient_id
    cross join data_window as w
),

eligibility as (
    select
        *,
        (
            is_inpatient
            and end_ts is not null
            and not coalesce(is_deceased and deceased_date <= end_ts::date, false)
            and end_ts <= (max_dataset_ts - interval '30 days')
            and not is_transfer
        ) as is_readmit_eligible
    from enriched
)

select
    encounter_id,
    patient_id,
    organization_id,
    practitioner_id,
    class_code,
    type_code,
    type_display,
    reason_code,
    reason_display,
    start_ts,
    end_ts,
    encounter_year,
    round(length_of_stay_days, 2) as length_of_stay_days,
    is_inpatient,
    is_transfer,
    is_readmit_eligible,
    case
        when is_inpatient
            and end_ts is not null
            and next_inpatient_start_ts is not null
            and next_inpatient_start_ts >= end_ts
            then date_diff('day', end_ts, next_inpatient_start_ts)
        else null
    end as days_to_next_inpatient,
    (
        is_readmit_eligible
        and next_inpatient_start_ts is not null
        and next_inpatient_start_ts >= end_ts
        and date_diff('day', end_ts, next_inpatient_start_ts) between 0 and 30
    ) as readmit_30d,
    next_inpatient_start_ts
from eligibility
