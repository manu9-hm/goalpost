{{ config(indexes=[{'columns': ['account_id', 'booked_on']}, {'columns': ['booked_on']}]) }}
select transaction_id, account_id, booked_on, direction, method, purpose, amount
from {{ ref('fct_transaction') }}
where booked_on < date '{{ var("as_of") }}'
