with source as (

    select * from {{ source('shop', 'customers') }}

)

select
    id as customer_id,
    customer_name
from source
