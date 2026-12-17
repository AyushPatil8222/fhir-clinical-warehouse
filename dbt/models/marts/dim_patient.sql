with patients as (
    select * from {{ ref('stg_patients') }}
),

dataset_ref_date as (
    select coalesce(max(end_ts)::date, current_date) as as_of_date
    from {{ ref('stg_encounters') }}
),

chronic_flags as (
    select
        patient_id,
        bool_or(code in (
            '44054006',
            '127013003',
            '90781000119102',
            '157141000119108',
            '368581000119106',
            '1551000119108',
            '97331000119101'
        )) as has_diabetes,
        bool_or(code in ('59621000')) as has_hypertension,
        bool_or(code in (
            '431855005',
            '431856006',
            '433144002',
            '431857002',
            '46177005'
        )) as has_ckd,
        bool_or(code in ('87433001', '185086009')) as has_copd
    from {{ ref('stg_conditions') }}
    group by patient_id
),

aged as (
    select
        p.patient_id,
        p.birth_date,
        greatest(
            0,
            date_diff('year', p.birth_date, coalesce(p.deceased_date, r.as_of_date))
        )::integer as age,
        p.gender,
        p.race,
        p.is_deceased,
        p.deceased_date,
        coalesce(cf.has_diabetes, false) as has_diabetes,
        coalesce(cf.has_hypertension, false) as has_hypertension,
        coalesce(cf.has_ckd, false) as has_ckd,
        coalesce(cf.has_copd, false) as has_copd
    from patients as p
    cross join dataset_ref_date as r
    left join chronic_flags as cf
        on p.patient_id = cf.patient_id
)

select
    patient_id,
    birth_date,
    age,
    case
        when age < 18 then '<18'
        when age between 18 and 34 then '18-34'
        when age between 35 and 49 then '35-49'
        when age between 50 and 64 then '50-64'
        when age between 65 and 79 then '65-79'
        else '80+'
    end as age_band,
    gender,
    race,
    is_deceased,
    deceased_date,
    has_diabetes,
    has_hypertension,
    has_ckd,
    has_copd
from aged
