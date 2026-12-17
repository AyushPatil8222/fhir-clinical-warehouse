with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/observation.parquet')
)

select
    observation_id,
    component_index,
    patient_id,
    encounter_id,
    status,
    category_code,
    loinc_code,
    code_system,
    display,
    value_num,
    value_str,
    unit,
    effective_ts,
    silver_loaded_at
from source
