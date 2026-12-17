with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/medication_request.parquet')
)

select
    medication_request_id,
    patient_id,
    encounter_id,
    practitioner_id,
    status,
    intent,
    code_system,
    code,
    display,
    authored_on_ts,
    silver_loaded_at
from source
