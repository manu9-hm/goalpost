select
    loan_id::int as loan_id,
    account_id::int as account_id,
    {{ yymmdd('date') }} as granted_on,
    amount::numeric(14, 2) as amount,
    duration::int as duration_months,
    payments::numeric(14, 2) as monthly_payment,
    status as status_at_end_of_1998
from {{ source('raw', 'loan') }}
