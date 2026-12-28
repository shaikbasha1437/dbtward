{{ config(materialized='incremental', unique_key='order_id') }}

select
    order_id,
    customer_id,
    customer_name,
    status,
    amount,
    updated_at
from {{ ref('int_orders_enriched') }}
{% if is_incremental() %}
where updated_at > (select max(updated_at) from {{ this }})
{% endif %}
