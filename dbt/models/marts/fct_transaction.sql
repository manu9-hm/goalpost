{{ config(indexes=[{'columns': ['account_id', 'booked_on']}]) }}
select
    transaction_id,
    account_id,
    booked_on,
    direction,
    method,
    purpose,
    amount,
    case direction when 'in' then amount else -amount end as signed_amount,
    recorded_balance
from {{ ref('stg_transactions') }}
