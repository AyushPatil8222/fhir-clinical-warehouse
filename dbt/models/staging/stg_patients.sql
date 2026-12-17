with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/patient.parquet')
)

select
    patient_id,
    gender,
    birth_date,
    deceased_date,
    is_deceased,
    race,
    ethnicity,
    marital_status,
    city,
    state,
    postal_code,
    silver_loaded_at
from source
