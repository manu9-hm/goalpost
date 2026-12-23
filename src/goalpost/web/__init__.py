"""The web app: ask questions, watch the agent work, and decide on its campaigns.

It is meant for one team on a trusted machine. It has no accounts, so it listens on this computer
only unless told otherwise, and refuses requests that come from other websites.
"""

import json
import os
import queue
import threading
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import Route

from .. import agent, campaign, report
from ..config import OUT, Goal, connect
from ..guard import Refused
from ..measure import measure
from ..tools import Toolbox, plain

HERE = Path(__file__).parent
SHOWN_ROWS = 100


def list_campaigns(goal: Goal) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """select p.id, p.name, p.reason, p.status, p.decided_by, p.segment_sql,
                p.holdout, count(*)
            from ops.campaign p join ops.campaign_member on campaign_id = p.id
            group by p.id order by p.id desc limit 20"""
        ).fetchall()
    names = ("id", "name", "reason", "status", "decided_by", "segment_sql", "holdout", "customers")
    found = [dict(zip(names, map(plain, row), strict=True)) for row in rows]
    for item in found:
        if item["status"] == "approved":
            item["result"] = measure(goal, item["id"])
    return found


def create(goal: Goal, get_model=agent.Model.from_env) -> Starlette:
    busy = threading.Lock()  # one run at a time: a local model cannot do two

    async def body_of(request: Request) -> dict:
        # Browsers cannot send JSON to another site without asking it first, and we never agree.
        # So this header check keeps other websites from pressing our buttons.
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise Refused("send JSON")
        try:
            body = await request.json()
        except ValueError:
            raise Refused("that was not valid JSON") from None
        if not isinstance(body, dict):
            raise Refused("send a JSON object")
        return body

    def home(request: Request) -> Response:
        return FileResponse(HERE / "index.html")

    def state(request: Request) -> Response:
        model = get_model()
        toolbox = Toolbox(goal)
        return JSONResponse(
            {
                "goal": toolbox.get_goal(),
                "limits": {
                    "min_age": goal.min_age,
                    "max_age": goal.max_age,
                    "min_months_open": goal.min_months_open,
                    "clean_days": goal.clean_days,
                },
                "model": model.name if model else None,
                "campaigns": list_campaigns(goal),
                "report": (OUT / "backtest.json").exists(),
            }
        )

    def work(kind: str, question: str, events: queue.Queue) -> None:
        try:
            toolbox = Toolbox(goal, listen=lambda e: events.put({"type": "call", **trim(e)}))
            model = get_model()
            if kind == "plan":
                events.put({"type": "text", "text": agent.run_plan(toolbox)})
            elif kind == "propose":
                events.put({"type": "text", "text": agent.run_model(toolbox, model)})
            else:
                answer = agent.ask(toolbox, model, question)
                if answer:
                    events.put({"type": "answer", **{k: answer[k] for k in ("columns", "rows")}})
                else:
                    text = "The model did not reach an answer. Try asking in other words."
                    events.put({"type": "failed", "text": text})
        except agent.ModelError as error:
            events.put({"type": "failed", "text": f"The language model did not answer: {error}"})
        except Exception as error:  # noqa: BLE001 - the page must hear about it, then we log it
            events.put({"type": "failed", "text": "Something broke. The server log has details."})
            raise error
        finally:
            busy.release()
            events.put(None)

    async def run(request: Request) -> Response:
        body = await body_of(request)
        kind, question = body.get("kind"), body.get("question", "")
        if kind not in ("ask", "propose", "plan") or not isinstance(question, str):
            raise Refused("unknown request")
        if kind == "ask" and not 3 <= len(question.strip()) <= 500:
            raise Refused("write a question of up to 500 characters")
        if kind != "plan" and get_model() is None:
            raise Refused("no language model is set up")
        if not busy.acquire(blocking=False):
            return JSONResponse({"error": "The agent is already working."}, 409)
        events: queue.Queue = queue.Queue()
        threading.Thread(target=work, args=(kind, question, events), daemon=True).start()

        def lines():
            while (event := events.get()) is not None:
                yield json.dumps(event) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    async def decide(request: Request) -> Response:
        body = await body_of(request)
        person, approve = body.get("by"), body.get("approve")
        if not isinstance(person, str) or not isinstance(approve, bool):
            raise Refused("a decision needs a name")
        number = request.path_params["number"]
        done = campaign.decide(goal, number, person.strip()[:80], approve)
        if done["contacts"]:
            campaign.export(number, done["contacts"])
        return JSONResponse({"status": done["status"]})

    def contacts(request: Request) -> Response:
        number = request.path_params["number"]
        with connect() as conn:
            rows = conn.execute(
                """select account_id from ops.campaign_member
                where campaign_id = %s and arm = 'contact' order by 1""",
                [number],
            ).fetchall()
        if not rows:
            return JSONResponse({"error": "This campaign has no contact list."}, 404)
        text = "account_id\n" + "".join(f"{r[0]}\n" for r in rows)
        name = f'attachment; filename="campaign-{number}.csv"'
        return Response(text, media_type="text/csv", headers={"content-disposition": name})

    def show_report(request: Request) -> Response:
        if not (OUT / "backtest.json").exists():
            return HTMLResponse("Run <code>goalpost backtest</code> first.", 404)
        return FileResponse(report.write(goal))

    def refused(request: Request, error: Exception) -> Response:
        return JSONResponse({"error": str(error)}, 400)

    hosts = os.environ.get("WEB_HOSTS", "localhost,127.0.0.1").split(",")
    return Starlette(
        routes=[
            Route("/", home),
            Route("/api/state", state),
            Route("/api/run", run, methods=["POST"]),
            Route("/api/campaign/{number:int}", decide, methods=["POST"]),
            Route("/campaign-{number:int}.csv", contacts),
            Route("/report", show_report),
        ],
        middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=hosts)],
        exception_handlers={Refused: refused},
    )


def trim(event: dict) -> dict:
    """Keep what the page shows. Table descriptions and long results stay on the server."""
    result = event["result"]
    small = {k: result[k] for k in ("error", "columns", "campaign", "customers") if k in result}
    if "rows" in result:
        small |= {"rows": result["rows"][:5], "row_count": len(result["rows"])}
        small["cut_off"] = result["cut_off"]
    if "tables" in result:
        small["tables"] = list(result["tables"])
    return {**event, "result": small}


def serve(goal: Goal, host: str, port: int) -> None:
    print(f"Goalpost is at http://localhost:{port}")
    uvicorn.run(create(goal), host=host, port=port, log_level="warning")
