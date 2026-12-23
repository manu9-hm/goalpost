import argparse
import json
import os
import subprocess
import sys
from datetime import date

from . import agent, campaign, db, evals, load, measure, rank, report
from .config import OUT, ROOT, load_goal
from .guard import Refused
from .tools import Toolbox


def build(goal) -> None:
    """Load the files, build and test the tables, score customers, and set up the agent's role."""
    load.fetch()
    counts = load.load()
    print(f"loaded {sum(counts.values()):,} rows")
    wanted = ("min_age", "max_age", "min_months_open", "clean_days")
    variables = {"as_of": goal.as_of.isoformat()} | {k: getattr(goal, k) for k in wanted}
    # dbt replaces each table, which also removes the agent's access until setup() grants it again.
    subprocess.run(  # noqa: S603
        [
            os.path.join(os.path.dirname(sys.executable), "dbt"), "build", "--quiet",
            "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(ROOT / "dbt"),
            "--vars", json.dumps(variables),
        ],
        check=True,
        env={"DO_NOT_TRACK": "1", **os.environ},
    )  # fmt: skip
    print("tables built, data tests passed")
    print(f"scored {rank.write_scores(goal):,} customers")
    db.setup(goal)


def main() -> None:
    parser = argparse.ArgumentParser(prog="goalpost")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="load the data, build and test the tables")
    commands.add_parser("backtest", help="test the ranking against what really happened")
    run = commands.add_parser("run", help="let the agent propose a campaign")
    run.add_argument("--plan", action="store_true", help="use the fixed plan, not a model")
    for name in ("approve", "reject"):
        decision = commands.add_parser(name, help=f"{name} a waiting campaign")
        decision.add_argument("id", type=int)
        decision.add_argument("--by", required=True, help="who is deciding")
    commands.add_parser("measure", help="compare contacts with the holdout").add_argument(
        "id", type=int
    )
    commands.add_parser("eval", help="score the language model on business questions")
    commands.add_parser("report", help="write out/report.html")
    commands.add_parser("mcp", help="offer the tools to an MCP client")
    args = parser.parse_args()
    goal = load_goal()
    try:
        dispatch(args, goal)
    except (Refused, agent.ModelError) as error:
        sys.exit(f"Refused: {error}" if isinstance(error, Refused) else f"Model error: {error}")


def backtest_all(goal) -> dict:
    """The period used to choose the method, then the one kept back until the method was fixed."""
    result = {
        "chosen_on": rank.backtest(goal, date(1998, 1, 1), goal.max_contacts),
        "kept_back": rank.backtest(goal, date(1998, 7, 1), goal.max_contacts),
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "backtest.json").write_text(json.dumps(result, indent=1))
    return result


def dispatch(args, goal) -> None:
    if args.command == "build":
        build(goal)
    elif args.command == "backtest":
        for name, result in backtest_all(goal).items():
            print(name, json.dumps({k: v for k, v in result.items() if k != "curve"}, indent=1))
    elif args.command == "run":
        toolbox = Toolbox(goal)
        model = None if args.plan else agent.Model.from_env()
        if not model and not args.plan:
            sys.exit("No model is set up. Set LLM_BASE_URL and LLM_MODEL, or use --plan.")
        print(agent.run_model(toolbox, model) if model else agent.run_plan(toolbox))
        print(f"run {toolbox.run_id}")
    elif args.command in ("approve", "reject"):
        done = campaign.decide(goal, args.id, args.by, args.command == "approve")
        print(f"campaign {args.id} {done['status']} by {args.by}")
        if done["contacts"]:
            path = campaign.export(args.id, done["contacts"])
            print(f"{len(done['contacts'])} to contact, {done['holdout']} left alone: {path}")
    elif args.command == "measure":
        print(json.dumps(measure.measure(goal, args.id), indent=1))
    elif args.command == "eval":
        model = agent.Model.from_env()
        if not model:
            sys.exit("Set LLM_BASE_URL and LLM_MODEL first.")
        scores = evals.evaluate(Toolbox(goal), model)
        for score in scores:
            print("right" if score["right"] else "WRONG", "|", score["ask"])
        print(f"{sum(s['right'] for s in scores)} of {len(scores)} right, {model.tokens:,} tokens")
        OUT.mkdir(exist_ok=True)
        saved = {"model": model.name, "scores": scores}
        (OUT / "eval.json").write_text(json.dumps(saved, indent=1))
    elif args.command == "report":
        print(report.write(goal))
    elif args.command == "mcp":
        from .mcp_server import main as serve

        serve()
