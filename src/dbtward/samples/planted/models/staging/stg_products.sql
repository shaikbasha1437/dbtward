select
    id as product_id,
    product_name
from {{ source('shop', 'prodcuts') }}
