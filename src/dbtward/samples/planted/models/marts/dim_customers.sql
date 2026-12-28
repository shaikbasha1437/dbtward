select
    customer_id,
    customer_name
from {{ source('shop', 'customers') }}
order by customer_id
