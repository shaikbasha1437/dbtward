select
    id as order_id,
    status
from {{ source('shop', 'orders') }}
