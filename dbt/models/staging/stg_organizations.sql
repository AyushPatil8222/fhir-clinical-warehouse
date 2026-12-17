with source as (
    select *
    from read_parquet('{{ env_var("SILVER_DIR", "data/silver") }}/organization.parquet')
)

select
    organization_id,
    name as organization_name,
    type_code,
    type_display,
    city,
    state,
    postal_code,
    silver_loaded_at
from source
