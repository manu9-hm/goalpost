select c.card_id, d.account_id, c.card_type, c.issued_on
from {{ ref('stg_cards') }} as c
join {{ ref('stg_dispositions') }} as d using (disp_id)
