select
    account_id,
    opened_on,
    (extract(year from age(date '{{ var("as_of") }}', opened_on)) * 12
        + extract(month from age(date '{{ var("as_of") }}', opened_on)))::int as months_open,
    statement_frequency,
    extract(year from age(date '{{ var("as_of") }}', owner_born_on))::int as owner_age,
    has_second_user,
    district_name,
    region
from {{ ref('dim_account') }}
where opened_on < date '{{ var("as_of") }}'
