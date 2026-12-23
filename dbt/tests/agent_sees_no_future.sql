select 'transactions' as what from {{ ref('transactions') }} where booked_on >= date '{{ var("as_of") }}'
union all
select 'daily_balances' from {{ ref('daily_balances') }} where day >= date '{{ var("as_of") }}'
union all
select 'cards' from {{ ref('cards') }} where issued_on >= date '{{ var("as_of") }}'
union all
select 'loans' from {{ ref('loans') }} where granted_on >= date '{{ var("as_of") }}'
union all
select 'accounts' from {{ ref('accounts') }} where opened_on >= date '{{ var("as_of") }}'
