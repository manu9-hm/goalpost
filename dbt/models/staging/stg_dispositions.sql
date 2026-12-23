select
    disp_id::int as disp_id,
    client_id::int as client_id,
    account_id::int as account_id,
    case type when 'OWNER' then 'owner' when 'DISPONENT' then 'authorised user' end as role
from {{ source('raw', 'disp') }}
