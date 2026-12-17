with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/condition.parquet')
)

select
    condition_id,
    patient_id,
    encounter_id,
    clinical_status,
    verification_status,
    code_system,
    code,
    display,
    onset_ts,
    abatement_ts,
    silver_loaded_at
from source
