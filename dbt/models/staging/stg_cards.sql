select
    card_id::int as card_id,
    disp_id::int as disp_id,
    type as card_type,
    {{ yymmdd('issued') }} as issued_on
from {{ source('raw', 'card') }}
