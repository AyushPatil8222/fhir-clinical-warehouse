with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/practitioner.parquet')
)

select
    practitioner_id,
    name as practitioner_name,
    gender,
    npi,
    silver_loaded_at
from source
