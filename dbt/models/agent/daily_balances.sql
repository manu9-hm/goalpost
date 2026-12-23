{{ config(indexes=[{'columns': ['account_id', 'day'], 'unique': true}]) }}
select account_id, day, closing_balance
from {{ ref('fct_daily_balance') }}
where day < date '{{ var("as_of") }}'
