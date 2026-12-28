select
    o.order_id,
    o.customer_id,
    c.customer_name,
    o.status,
    o.amount,
    o.updated_at
from {{ ref('stg_orders') }} as o
left join {{ ref('stg_customers') }} as c
    on o.customer_id = c.customer_id
