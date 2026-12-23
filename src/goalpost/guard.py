"""Decide whether a query written by a model may run.

This is the first of two locks. The second is the database role in ops.sql, which can only read the
`agent` schema. Each has to hold without the other, and the tests check them separately.
"""

import sqlglot
from sqlglot import exp

SCHEMA = "agent"
TABLES = {
    "accounts", "transactions", "daily_balances", "cards", "loans", "eligibility", "card_scores",
}  # fmt: skip
# sqlglot parses functions it knows into their own classes. Anything else has to be on this list.
EXTRA_FUNCTIONS = {"date_part", "make_date", "age", "to_char", "bool_and", "bool_or", "isfinite"}
WRITES = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Copy,
    exp.Command, exp.Set, exp.Into, exp.Lock, exp.TruncateTable, exp.Grant,
)  # fmt: skip


class Refused(Exception):
    """The request breaks a rule. The message is shown to the agent so it can correct itself."""


def check_sql(sql: str) -> str:
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        raise Refused(f"could not parse the query: {str(error).splitlines()[0]}") from None
    if len(statements) != 1:
        raise Refused("send exactly one statement")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise Refused("only SELECT queries are allowed")
    if bad := next(tree.find_all(*WRITES), None):
        raise Refused(f"{bad.key.upper()} is not allowed, only reading")

    names = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    if clash := names & TABLES or {n for n in names if n.startswith("pg_")}:
        raise Refused(f"rename the CTE {sorted(clash)[0]}")
    for table in tree.find_all(exp.Table):
        if isinstance(table.this, exp.Func):
            check_function(table.this)
            continue
        name, schema = table.name.lower(), table.db.lower()
        known = name in TABLES and schema in ("", SCHEMA)
        if table.catalog or not (known or (name in names and not schema)):
            raise Refused(f"no access to {table.sql(dialect='postgres')}")
    for function in tree.find_all(exp.Func):
        check_function(function)
    # Run what was checked, not what was sent.
    return tree.sql(dialect="postgres", comments=False)


def reads_a_table(sql: str) -> bool:
    tree = sqlglot.parse_one(sql, read="postgres")
    return any(table.name.lower() in TABLES for table in tree.find_all(exp.Table))


def literals(sql: str) -> set[float]:
    """Numbers typed into the query."""
    found = set()
    for literal in sqlglot.parse_one(sql, read="postgres").find_all(exp.Literal):
        try:
            found.add(float(literal.this))
        except ValueError:
            continue
    return found


def check_function(function: exp.Expression) -> None:
    if isinstance(function, exp.Anonymous) and function.name.lower() not in EXTRA_FUNCTIONS:
        raise Refused(f"function {function.name} is not allowed")
