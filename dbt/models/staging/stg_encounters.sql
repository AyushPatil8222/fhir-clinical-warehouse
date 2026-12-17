with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/encounter.parquet')
)

select
    encounter_id,
    patient_id,
    organization_id,
    practitioner_id,
    status,
    class_code,
    type_code,
    type_display,
    reason_code,
    reason_display,
    start_ts,
    end_ts,
    silver_loaded_at
from source
