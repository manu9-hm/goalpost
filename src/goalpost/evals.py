"""Score a language model on business questions by comparing results, not SQL text."""

from collections import Counter

import yaml

from .agent import Model, converse
from .config import ROOT
from .guard import Refused
from .tools import SPECS, TEXT, Toolbox, plain, tool

ANSWER = tool("answer", "Give the final query, whose result is the answer.", sql=TEXT)
PROMPT = """You answer questions about a bank's data with one PostgreSQL query.
Read describe_data first. Try queries with run_sql, then call answer once with the final query.
Return only the columns asked for. Today is {today}."""


def questions() -> list[dict]:
    return yaml.safe_load((ROOT / "evals" / "questions.yml").read_text())


def result_of(toolbox: Toolbox, sql: str) -> Counter:
    """Rows as a bag: row order does not matter, column order does."""
    _, rows = toolbox.query(sql, 10_000)

    def tidy(value):
        value = plain(value)
        return round(float(value), 4) if isinstance(value, (int, float)) else value

    return Counter(tuple(tidy(v) for v in row) for row in rows)


def correct(toolbox: Toolbox, sql: str, gold: str) -> bool:
    return result_of(toolbox, sql) == result_of(toolbox, gold)


def evaluate(toolbox: Toolbox, model: Model) -> list[dict]:
    specs = [s for s in SPECS if s["name"] in ("describe_data", "run_sql")] + [ANSWER]
    scores = []
    for question in questions():
        given: list[str] = []

        def call(name: str, arguments: dict, given=given) -> dict:
            if name == "answer":
                try:
                    toolbox.query(arguments["sql"], 1)
                except Refused as error:
                    return {"error": str(error)}
                except Exception as error:  # noqa: BLE001 - the model gets to fix its own query
                    return {"error": str(error).splitlines()[0]}
                given.append(arguments["sql"])
                return {"received": True}
            if name not in ("describe_data", "run_sql"):
                return {"error": f"there is no tool called {name}"}
            return toolbox.call(name, arguments)

        messages = [
            {"role": "system", "content": PROMPT.format(today=toolbox.goal.as_of)},
            {"role": "user", "content": question["ask"]},
        ]
        converse(
            model, messages, specs, call, max_steps=8,
            stop=lambda name, result: name == "answer" and "received" in result,
        )  # fmt: skip
        right = bool(given) and correct(toolbox, given[-1], question["gold"])
        scores.append({"ask": question["ask"], "sql": given[-1] if given else None, "right": right})
    return scores
