select
    customer_id
from {{ ref('stg_customers') }}
left join {{ ref('stg_regions') }} as r
    on r.customer_id = customer_id
