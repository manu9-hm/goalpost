"""Score a language model on business questions by comparing results, not SQL text.

`practice` questions were used while writing the prompts and descriptions. `exam` questions were
kept back, so only their score says how well the setup works on something new.
"""

import re
import time
from collections import Counter

import yaml

from .agent import Model, ModelError, ask
from .config import ROOT
from .tools import Toolbox, plain


class NamesOnly(Toolbox):
    """The same tools, but table and column descriptions are left out. Shows what they are worth."""

    def describe_data(self) -> dict:
        tables = super().describe_data()["tables"]
        for table in tables.values():
            table["about"] = None
            table["columns"] = {k: re.split(r"\. ", v)[0] for k, v in table["columns"].items()}
        return {"tables": tables}


def questions(part: str = "practice") -> list[dict]:
    return yaml.safe_load((ROOT / "evals" / f"{part}.yml").read_text())


def result_of(toolbox: Toolbox, sql: str) -> Counter:
    """Rows as a bag: row order does not matter, column order does."""
    _, rows = toolbox.query(sql, 10_000)

    def tidy(value):
        value = plain(value)
        return round(float(value), 4) if isinstance(value, (int, float)) else value

    return Counter(tuple(tidy(v) for v in row) for row in rows)


def correct(toolbox: Toolbox, sql: str, gold: str) -> bool:
    return result_of(toolbox, sql) == result_of(toolbox, gold)


def evaluate(
    goal, model: Model, part: str, descriptions: bool = True, shard=(1, 1), show=print
) -> list[dict]:
    """`shard` (2, 4) means the second of four equal parts, so machines can share the work."""
    scores = []
    for question in questions(part)[shard[0] - 1 :: shard[1]]:
        calls: list[dict] = []
        kind = Toolbox if descriptions else NamesOnly
        toolbox = kind(goal, listen=calls.append)
        started, problem, answer = time.monotonic(), None, None
        try:
            answer = ask(toolbox, model, question["ask"])
        except ModelError as error:
            problem = str(error)  # the service failed, which is not the same as a wrong answer
        right = bool(answer) and correct(toolbox, answer["sql"], question["gold"])
        verdict = "no service" if problem else "right" if right else "wrong"
        scores.append(
            {
                "ask": question["ask"],
                "verdict": verdict,
                "sql": answer["sql"] if answer else None,
                "problem": problem,
                "calls": [
                    {"tool": c["tool"], "outcome": c["outcome"]}
                    | ({"sql": c["arguments"].get("sql")} if "sql" in c["arguments"] else {})
                    | ({"error": c["result"]["error"]} if "error" in c["result"] else {})
                    for c in calls
                ],
                "seconds": round(time.monotonic() - started),
            }
        )
        show(f"{verdict:>10} | {scores[-1]['seconds']:>4}s | {question['ask']}")
    return scores
