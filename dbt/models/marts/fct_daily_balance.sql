-- One row per account and day with activity. Transactions within a day have no reliable order
-- (transaction_id does not follow time), so the closing balance is built from the amounts instead
-- of being read from "the last row".
{{ config(indexes=[{'columns': ['account_id', 'day'], 'unique': true}]) }}
with days as (
    select account_id, booked_on as day, sum(signed_amount) as net
    from {{ ref('fct_transaction') }}
    group by 1, 2
)

select
    account_id,
    day,
    sum(net) over (partition by account_id order by day) as closing_balance
from days
