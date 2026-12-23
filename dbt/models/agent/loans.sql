-- The loan's status column is left out on purpose: it was recorded at the end of 1998, so on
-- the as_of date nobody could have known it.
select loan_id, account_id, granted_on, amount, duration_months, monthly_payment
from {{ ref('fct_loan') }}
where granted_on < date '{{ var("as_of") }}'
