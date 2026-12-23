"""Create the operations tables and the agent's restricted database role."""

import os
from pathlib import Path

from psycopg import sql

from .config import AGENT_ROLE, Goal, connect

OPS = Path(__file__).parent / "sql" / "ops.sql"


def setup(goal: Goal) -> None:
    role = sql.Identifier(AGENT_ROLE)
    password = os.environ.get("AGENT_DB_PASSWORD", "goalpost")
    with connect() as conn:
        conn.execute(OPS.read_text())
        if not conn.execute("select 1 from pg_roles where rolname = %s", [AGENT_ROLE]).fetchone():
            conn.execute(sql.SQL("create role {} login").format(role))
        for statement in (
            sql.SQL("alter role {} password {}").format(role, sql.Literal(password)),
            sql.SQL("alter role {} set default_transaction_read_only = on").format(role),
            sql.SQL("alter role {} set statement_timeout = {}").format(
                role, sql.Literal(f"{goal.query_seconds}s")
            ),
            sql.SQL("alter role {} set search_path = agent").format(role),
            sql.SQL("revoke all on database {} from public").format(
                sql.Identifier(conn.info.dbname)
            ),
            sql.SQL("grant connect on database {} to {}").format(
                sql.Identifier(conn.info.dbname), role
            ),
            sql.SQL("revoke all on schema public from public"),
            sql.SQL("grant usage on schema agent to {}").format(role),
            sql.SQL("grant select on all tables in schema agent to {}").format(role),
        ):
            conn.execute(statement)
