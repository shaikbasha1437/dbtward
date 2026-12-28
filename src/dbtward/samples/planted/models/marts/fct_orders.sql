{{ config(materialized='incremental') }}

select
    *
from {{ ref('stg_orders') }}
join analytics.order_payments p on p.order_id = order_id
