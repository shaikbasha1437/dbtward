with source as (

    select * from {{ source('shop', 'orders') }}

),

renamed as (

    select
        id as order_id,
        customer_id,
        status,
        amount,
        updated_at
    from source

)

select
    order_id,
    customer_id,
    status,
    amount,
    updated_at
from renamed
