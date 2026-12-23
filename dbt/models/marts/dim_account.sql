{{ config(indexes=[{'columns': ['account_id'], 'unique': true}]) }}
select
    a.account_id,
    a.opened_on,
    a.statement_frequency,
    c.client_id as owner_id,
    c.sex as owner_sex,
    c.born_on as owner_born_on,
    d.district_name,
    d.region,
    d.average_salary as district_average_salary,
    exists (
        select 1 from {{ ref('stg_dispositions') }} as u
        where u.account_id = a.account_id and u.role = 'authorised user'
    ) as has_second_user
from {{ ref('stg_accounts') }} as a
join {{ ref('stg_dispositions') }} as o on o.account_id = a.account_id and o.role = 'owner'
join {{ ref('stg_clients') }} as c on c.client_id = o.client_id
join {{ ref('stg_districts') }} as d on d.district_id = a.district_id
