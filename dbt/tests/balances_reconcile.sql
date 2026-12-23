-- The closing balance we build must match a balance the bank recorded that day. Amounts in the
-- files are rounded, so small differences add up over five years; the largest is 2.80 crowns.
select b.account_id, b.day, b.closing_balance
from {{ ref('fct_daily_balance') }} as b
where not exists (
    select 1 from {{ ref('fct_transaction') }} as t
    where t.account_id = b.account_id
        and t.booked_on = b.day
        and abs(t.recorded_balance - b.closing_balance) <= 3
)
