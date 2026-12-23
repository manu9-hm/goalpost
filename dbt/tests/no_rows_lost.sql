select 'accounts' as what
where (select count(*) from {{ source('raw', 'account') }}) <> (select count(*) from {{ ref('dim_account') }})
union all
select 'transactions'
where (select count(*) from {{ source('raw', 'trans') }}) <> (select count(*) from {{ ref('fct_transaction') }})
union all
select 'cards'
where (select count(*) from {{ source('raw', 'card') }}) <> (select count(*) from {{ ref('fct_card') }})
