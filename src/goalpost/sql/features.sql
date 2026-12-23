-- One row per account that could be contacted on %(as_of)s, using only what was known by then.
-- The owner's sex is not used.
with bookings as (
    select
        account_id,
        count(*) / 6.0 as bookings_per_month,
        coalesce(sum(amount) filter (where direction = 'in'), 0) / 6 as money_in,
        coalesce(sum(amount) filter (where direction = 'out'), 0) / 6 as money_out,
        coalesce(sum(amount) filter (where method = 'cash withdrawal'), 0) / 6 as cash_out,
        coalesce(sum(amount) filter (where method = 'transfer in'), 0) / 6 as transfers_in,
        coalesce(sum(amount) filter (where purpose = 'household'), 0) / 6 as household,
        max((purpose = 'pension')::int) as gets_pension
    from marts.fct_transaction
    where booked_on < %(as_of)s and booked_on >= %(as_of)s::date - 182
    group by 1
),

balances as (
    select account_id, avg(closing_balance) as avg_balance, min(closing_balance) as min_balance
    from marts.fct_daily_balance
    where day < %(as_of)s and day >= %(as_of)s::date - 182
    group by 1
),

trouble as (
    select account_id from marts.fct_daily_balance
    where closing_balance < 0 and day < %(as_of)s and day >= %(as_of)s::date - %(clean_days)s
    union
    select account_id from marts.fct_transaction
    where purpose = 'penalty interest'
        and booked_on < %(as_of)s and booked_on >= %(as_of)s::date - %(clean_days)s
),

base as (
    select
        *,
        extract(year from age(%(as_of)s::date, owner_born_on))::int as owner_age,
        (extract(year from age(%(as_of)s::date, opened_on)) * 12
            + extract(month from age(%(as_of)s::date, opened_on)))::int as months_open
    from marts.dim_account
    where opened_on < %(as_of)s
)

select
    a.account_id,
    a.owner_age,
    a.months_open,
    a.has_second_user::int as has_second_user,
    a.district_average_salary,
    (l.account_id is not null)::int as has_loan,
    coalesce(k.bookings_per_month, 0) as bookings_per_month,
    coalesce(k.money_in, 0) as money_in,
    coalesce(k.money_out, 0) as money_out,
    coalesce(k.cash_out, 0) as cash_out,
    coalesce(k.transfers_in, 0) as transfers_in,
    coalesce(k.household, 0) as household,
    coalesce(k.gets_pension, 0) as gets_pension,
    coalesce(b.avg_balance, 0) as avg_balance,
    coalesce(b.min_balance, 0) as min_balance,
    (c.issued_on is not null and c.issued_on < %(until)s)::int as opened_card
from base as a
left join bookings as k using (account_id)
left join balances as b using (account_id)
left join marts.fct_loan as l on l.account_id = a.account_id and l.granted_on < %(as_of)s
left join marts.fct_card as c on c.account_id = a.account_id
where (c.issued_on is null or c.issued_on >= %(as_of)s)
    and a.owner_age between %(min_age)s and %(max_age)s
    and a.months_open >= %(min_months_open)s
    and a.account_id not in (select account_id from trouble)
order by a.account_id
