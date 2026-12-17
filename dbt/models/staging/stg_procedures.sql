with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/procedure.parquet')
)

select
    procedure_id,
    patient_id,
    encounter_id,
    status,
    code_system,
    code,
    display,
    start_ts,
    end_ts,
    silver_loaded_at
from source
