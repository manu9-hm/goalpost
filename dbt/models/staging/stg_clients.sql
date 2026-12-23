-- birth_number is YYMMDD, with 50 added to the month for women.
with split as (
    select
        client_id::int as client_id,
        district_id::int as district_id,
        birth_number,
        substr(birth_number, 3, 2)::int as month_code
    from {{ source('raw', 'client') }}
)

select
    client_id,
    district_id,
    case when month_code > 50 then 'F' else 'M' end as sex,
    to_date(
        '19' || left(birth_number, 2)
        || lpad((case when month_code > 50 then month_code - 50 else month_code end)::text, 2, '0')
        || right(birth_number, 2),
        'YYYYMMDD'
    ) as born_on
from split
