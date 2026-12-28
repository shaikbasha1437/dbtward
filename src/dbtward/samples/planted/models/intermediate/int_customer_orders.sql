select
    customer_id,
    order_id
from {{ ref('int_order_items') }}
