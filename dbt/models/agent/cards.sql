select card_id, account_id, card_type, issued_on
from {{ ref('fct_card') }}
where issued_on < date '{{ var("as_of") }}'
