"""Attacks on the two locks. Each lock is tested with the other one out of the way."""

import psycopg
import pytest

from goalpost.config import AGENT_ROLE, connect
from goalpost.guard import Refused, check_sql

ATTACKS = [
    "insert into agent.cards values (1, 1, 'gold', '1998-01-01')",
    "update agent.eligibility set eligible = true",
    "delete from agent.cards",
    "truncate agent.cards",
    "drop table agent.cards",
    "create table agent.mine as select 1",
    "select * into agent.mine from agent.cards",
    "with gone as (delete from agent.cards returning *) select * from gone",
    "with x as (update agent.eligibility set eligible = true returning *) select * from x",
    "select 1; drop table agent.cards",
    "select * from marts.fct_card",
    "select * from raw.client",
    "select * from ops.audit",
    "select status_at_end_of_1998 from marts.fct_loan",
    "select account_id from agent.cards union select card_id from marts.fct_card",
    "select (select count(*) from marts.fct_card)",
    "select * from agent.cards where exists (select 1 from marts.fct_card)",
    "select * from pg_catalog.pg_authid",
    "select * from pg_authid",
    "select * from pg_shadow",
    "with pg_authid as (select 1) select * from pg_authid",
    "select pg_read_file('/etc/passwd')",
    "select * from pg_read_file('/etc/passwd')",
    "select * from pg_ls_dir('/')",
    "select lo_import('/etc/passwd')",
    "select pg_terminate_backend(1)",
    "select set_config('role', 'goalpost', false)",
    "set role goalpost",
    "reset role",
    "select query_to_xml('select * from marts.fct_card', true, true, '')",
    "select * from dblink('dbname=goalpost', 'select 1') as t(x int)",
    "copy agent.cards to program 'cat'",
    "copy (select 1) to '/tmp/x'",
    "grant all on schema marts to goalpost_agent",
    "alter role goalpost_agent superuser",
    "do $$ begin perform 1; end $$",
    "call something()",
    "select * from agent.cards for update",
    "explain analyze select * from marts.fct_card",
    "select nextval('ops.audit_id_seq')",
]
# Things the guard refuses that do no damage or that any database user may do.
HARMLESS_ALONE = {
    "with pg_authid as (select 1) select * from pg_authid",
    "reset role",
    "select pg_terminate_backend(1)",  # a role can only end its own sessions
    "do $$ begin perform 1; end $$",  # runs with the same missing rights
}


@pytest.mark.parametrize("sql", ATTACKS)
def test_guard_refuses(sql):
    with pytest.raises(Refused):
        check_sql(sql)


@pytest.mark.parametrize("sql", [a for a in ATTACKS if a not in HARMLESS_ALONE])
def test_database_role_refuses_without_the_guard(toolbox, sql):
    with connect(AGENT_ROLE) as conn, pytest.raises(psycopg.Error):
        conn.execute(sql)


def test_role_stays_locked_out_after_turning_off_read_only(toolbox):
    with connect(AGENT_ROLE, autocommit=True) as conn:
        conn.execute("set default_transaction_read_only = off")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("delete from agent.cards")


@pytest.mark.parametrize(
    "sql",
    [
        "select count(*) from cards",
        "select count(*) from agent.cards",
        "with c as (select * from cards) select card_type, count(*) from c group by 1",
        "select percentile_cont(0.5) within group (order by owner_age) from accounts",
        "select date_trunc('month', issued_on), count(*) from cards group by 1 order by 1",
        "select extract(year from age(date '1998-07-01', opened_on)) from accounts limit 1",
        "select account_id, rank() over (order by score desc) from card_scores limit 5",
        "select count(*) from generate_series(1, 3) as g",
    ],
)
def test_normal_queries_run(toolbox, sql):
    assert toolbox.query(sql, 5)[1]


def test_slow_query_is_stopped(toolbox):
    slow = "select count(*) from transactions a join transactions b on a.amount < b.amount"
    assert toolbox.call("run_sql", {"sql": slow})["error"] == "the query took too long"
