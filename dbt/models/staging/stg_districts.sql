-- '?' means not known. It appears for one district.
select
    a1::int as district_id,
    a2 as district_name,
    a3 as region,
    a4::int as inhabitants,
    a11::int as average_salary,
    nullif(a12, '?')::numeric as unemployment_1995,
    a13::numeric as unemployment_1996
from {{ source('raw', 'district') }}
