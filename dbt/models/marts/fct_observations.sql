with obs as (
    select * from {{ ref('stg_observations') }}
)

select
    observation_id || '_' || component_index::varchar as observation_key,
    observation_id,
    component_index,
    patient_id,
    encounter_id,
    loinc_code,
    display,
    value_num,
    value_str,
    unit,
    effective_ts,
    effective_ts::date as obs_date
from obs
