with patients as (
    select
        patient_id,
        age,
        age_band,
        gender,
        has_diabetes,
        has_hypertension,
        has_ckd,
        has_copd
    from {{ ref('dim_patient') }}
),

obs as (
    select * from {{ ref('fct_observations') }}
    where value_num is not null
),

max_obs_window as (
    select max(effective_ts) as max_obs_ts
    from obs
),

latest_hba1c_12m as (
    select
        o.patient_id,
        o.value_num as latest_hba1c_12m,
        o.obs_date as hba1c_date,
        row_number() over (
            partition by o.patient_id
            order by o.effective_ts desc, o.observation_id desc
        ) as rn
    from obs as o
    cross join max_obs_window as w
    where o.loinc_code = '4548-4'
      and o.effective_ts >= (w.max_obs_ts - interval '12 months')
),

paired_bp as (
    select
        sbp.patient_id,
        sbp.observation_id,
        sbp.effective_ts,
        sbp.obs_date as bp_date,
        sbp.value_num as latest_sbp,
        dbp.value_num as latest_dbp,
        row_number() over (
            partition by sbp.patient_id
            order by sbp.effective_ts desc, sbp.observation_id desc
        ) as rn
    from obs as sbp
    inner join obs as dbp
        on sbp.observation_id = dbp.observation_id
       and sbp.patient_id = dbp.patient_id
    where sbp.loinc_code = '8480-6'
      and dbp.loinc_code = '8462-4'
),

latest_bmi as (
    select
        patient_id,
        value_num as latest_bmi,
        row_number() over (
            partition by patient_id
            order by effective_ts desc, observation_id desc
        ) as rn
    from obs
    where loinc_code = '39156-5'
),

latest_egfr as (
    select
        patient_id,
        value_num as latest_egfr,
        row_number() over (
            partition by patient_id
            order by effective_ts desc, observation_id desc
        ) as rn
    from obs
    where loinc_code = '33914-3'
)

select
    p.patient_id,
    p.age,
    p.age_band,
    p.gender,
    p.has_diabetes,
    p.has_hypertension,
    p.has_ckd,
    p.has_copd,
    h.latest_hba1c_12m,
    h.hba1c_date,
    case
        when h.latest_hba1c_12m is not null then h.latest_hba1c_12m > 8.0
        else null
    end as hba1c_poor_control,
    bp.latest_sbp,
    bp.latest_dbp,
    bp.bp_date,
    case
        when bp.latest_sbp is not null and bp.latest_dbp is not null
            then (bp.latest_sbp < 140 and bp.latest_dbp < 90)
        else null
    end as bp_controlled,
    bmi.latest_bmi,
    egfr.latest_egfr
from patients as p
left join latest_hba1c_12m as h
    on p.patient_id = h.patient_id and h.rn = 1
left join paired_bp as bp
    on p.patient_id = bp.patient_id and bp.rn = 1
left join latest_bmi as bmi
    on p.patient_id = bmi.patient_id and bmi.rn = 1
left join latest_egfr as egfr
    on p.patient_id = egfr.patient_id and egfr.rn = 1
