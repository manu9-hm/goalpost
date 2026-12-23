-- The bank's guide lists two types: PRIJEM (money in) and VYDAJ (money out). The data has a third,
-- VYBER. Treating it as money out makes the balances add up; see tests/balances_reconcile.sql.
select
    trans_id::int as transaction_id,
    account_id::int as account_id,
    {{ yymmdd('date') }} as booked_on,
    case type when 'PRIJEM' then 'in' when 'VYDAJ' then 'out' when 'VYBER' then 'out' end as direction,
    case
        when operation = 'VKLAD' then 'cash deposit'
        when operation = 'VYBER' then 'cash withdrawal'
        when operation = 'VYBER KARTOU' then 'card withdrawal'
        when operation = 'PREVOD Z UCTU' then 'transfer in'
        when operation = 'PREVOD NA UCET' then 'transfer out'
        when k_symbol = 'UROK' then 'interest'
    end as method,
    case trim(k_symbol)
        when 'UROK' then 'interest earned'
        when 'SLUZBY' then 'statement fee'
        when 'SIPO' then 'household'
        when 'DUCHOD' then 'pension'
        when 'POJISTNE' then 'insurance'
        when 'UVER' then 'loan payment'
        when 'SANKC. UROK' then 'penalty interest'
        when '' then null
        else 'unknown: ' || k_symbol
    end as purpose,
    amount::numeric(14, 2) as amount,
    balance::numeric(14, 2) as recorded_balance
from {{ source('raw', 'trans') }}
