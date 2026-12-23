{{ config(indexes=[{'columns': ['account_id'], 'unique': true}]) }}
with trouble as (
    select account_id from {{ ref('daily_balances') }}
    where closing_balance < 0
        and day >= date '{{ var("as_of") }}' - {{ var("clean_days") }}
    union
    select account_id from {{ ref('transactions') }}
    where purpose = 'penalty interest'
        and booked_on >= date '{{ var("as_of") }}' - {{ var("clean_days") }}
),

rules as (
    select
        a.account_id,
        a.account_id not in (select account_id from {{ ref('cards') }}) as has_no_card,
        a.owner_age between {{ var("min_age") }} and {{ var("max_age") }} as age_ok,
        a.months_open >= {{ var("min_months_open") }} as open_long_enough,
        a.account_id not in (select account_id from trouble) as clean_record
    from {{ ref('accounts') }} as a
)

select *, has_no_card and age_ok and open_long_enough and clean_record as eligible
from rules
