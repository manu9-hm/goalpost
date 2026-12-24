"""The only things an agent can do, whether it runs from the command line or over MCP."""

import json
import math
import uuid
from datetime import date, datetime
from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from . import campaign
from .config import AGENT_ROLE, Goal, connect
from .guard import Refused, check_sql


def plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


class Toolbox:
    def __init__(self, goal: Goal, run_id: str | None = None, listen=None):
        self.goal = goal
        self.listen = listen or (lambda event: None)  # told about every call, as it happens
        self.run_id = run_id or uuid.uuid4().hex[:12]

    # Every call goes through here, so nothing can happen without a line in the audit log.
    def call(self, name: str, arguments: dict) -> dict:
        known = {f["name"]: f["parameters"] for f in [*SPECS, ANSWER]}
        outcome = "ok"
        try:
            if name not in known:
                raise Refused(f"there is no tool called {name}")
            check_arguments(known[name], arguments)
            result = getattr(self, name)(**arguments)
        except Refused as error:
            outcome, result = "refused", {"error": str(error)}
        except psycopg.OperationalError as error:
            if not isinstance(error, psycopg.errors.QueryCanceled):
                raise
            outcome, result = "error", {"error": "the query took too long"}
        except psycopg.Error as error:
            outcome, result = "error", {"error": str(error).splitlines()[0]}
        with connect() as conn:
            query_id = conn.execute(
                """insert into ops.audit (run_id, tool, arguments, outcome, result)
                values (%s, %s, %s, %s, %s) returning id""",
                [self.run_id, name, Jsonb(arguments), outcome, Jsonb(result)],
            ).fetchone()[0]
        self.listen({"tool": name, "arguments": arguments, "outcome": outcome, "result": result})
        return {"id": query_id, **result}

    def get_goal(self) -> dict:
        g = self.goal
        return {
            "goal": g.outcome,
            "today": g.as_of.isoformat(),
            "window_months": g.window_months,
            "limits": {
                "max_contacts": g.max_contacts,
                "min_holdout": g.min_holdout,
                "note": "the holdout is part of the list but does not count as contacts",
                "who": "only accounts where agent.eligibility.eligible is true",
            },
        }

    def describe_data(self) -> dict:
        with connect() as conn:
            rows = conn.execute(
                """select c.relname, obj_description(c.oid), a.attname,
                    format_type(a.atttypid, a.atttypmod), col_description(c.oid, a.attnum)
                from pg_class c
                join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
                where c.relnamespace = 'agent'::regnamespace and c.relkind = 'r'
                order by c.relname, a.attnum"""
            ).fetchall()
        tables: dict = {}
        for table, about, column, kind, note in rows:
            entry = tables.setdefault(table, {"about": about, "columns": {}})
            entry["columns"][column] = f"{kind}. {note}" if note else kind
        return {"tables": tables}

    def query(self, sql: str, limit: int) -> tuple[list[str], list[tuple]]:
        with connect(AGENT_ROLE) as conn:
            cursor = conn.execute(check_sql(sql))
            return [c.name for c in cursor.description], cursor.fetchmany(limit)

    def run_sql(self, sql: str) -> dict:
        columns, rows = self.query(sql, self.goal.max_rows + 1)
        kept = rows[: self.goal.max_rows]
        return {
            "columns": columns,
            "rows": [[plain(v) for v in row] for row in kept],
            "cut_off": len(rows) > len(kept),
        }

    def answer(self, sql: str) -> dict:
        return self.run_sql(sql)

    def propose_campaign(
        self, name: str, reason: str, segment_sql: str, holdout: float, evidence: list
    ) -> dict:
        columns, rows = self.query(segment_sql, 10_000)
        if columns != ["account_id"]:
            raise Refused("segment_sql must return one column called account_id")
        accounts = [row[0] for row in rows]
        with connect() as conn:
            campaign.check(self.goal, conn, accounts, holdout)
            held = math.ceil(len(accounts) * holdout)
            known = [len(accounts), held, len(accounts) - held, holdout]
            known += [self.goal.window_months, self.goal.max_contacts, self.goal.min_holdout]
            campaign.check_reason(conn, self.run_id, reason, evidence, known)
        campaign_id = campaign.store(
            self.run_id, name, reason, segment_sql, evidence, holdout, accounts
        )
        return {
            "campaign": campaign_id,
            "customers": len(accounts),
            "contacts": len(accounts) - held,
            "left_alone": held,
            "status": "waiting",
        }


def tool(name: str, description: str, /, **properties) -> dict:
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TEXT = {"type": "string"}
SPECS = [
    tool("get_goal", "The business goal, today's date and the bank's limits."),
    tool("describe_data", "Tables and columns you can query, with what they mean."),
    tool(
        "run_sql",
        "Run one read-only PostgreSQL SELECT. The answer has an id you can cite as evidence.",
        sql=TEXT,
    ),
    tool(
        "propose_campaign",
        "Propose a list of customers to contact. A person decides whether it goes ahead. Every "
        "number in the reason must appear in the results of the queries listed as evidence.",
        name=TEXT,
        reason={**TEXT, "description": "Plain language for a business reader, without query ids."},
        segment_sql={**TEXT, "description": "A SELECT that returns one column, account_id."},
        holdout={"type": "number", "description": "Share left alone, for example 0.2."},
        evidence={"type": "array", "items": {"type": "integer"}, "description": "Query ids."},
    ),
]
# Only used when a person asks a question. MCP clients do not need it: they can just reply.
ANSWER = tool("answer", "Give the final query. Its result is shown to the person.", sql=TEXT)
KINDS = {"string": str, "number": (int, float), "array": list}


def check_arguments(schema: dict, arguments: dict) -> None:
    wanted = schema["properties"]
    if not isinstance(arguments, dict) or set(arguments) != set(wanted):
        raise Refused(f"expected these arguments: {', '.join(wanted) or 'none'}")
    for key, rule in wanted.items():
        value = arguments[key]
        if isinstance(value, bool) or not isinstance(value, KINDS[rule["type"]]):
            raise Refused(f"{key} must be a {rule['type']}")
        if rule["type"] == "string" and "\x00" in value:
            raise Refused(f"{key} contains a character that is not allowed")
        if rule["type"] == "array" and not all(type(item) is int for item in value):
            raise Refused(f"{key} must hold whole numbers")


def as_text(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)
