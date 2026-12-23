"""The model loop, tested against a scripted server. These tests say nothing about how good a
language model is; `goalpost eval` measures that."""

import asyncio
import json

import httpx
import pytest

from goalpost import agent, evals
from goalpost.agent import Model, ModelError
from goalpost.mcp_server import build


def scripted(replies, seen=None):
    replies = iter(replies)

    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        reply = next(replies)
        if isinstance(reply, int):
            return httpx.Response(reply, text="no")
        return httpx.Response(
            200, json={"choices": [{"message": reply}], "usage": {"total_tokens": 10}}
        )

    client = httpx.Client(transport=httpx.MockTransport(handle))
    return Model("http://model.test/v1", "scripted", client=client)


def use(name, /, **arguments):
    call = {"id": "c1", "type": "function"}
    call["function"] = {"name": name, "arguments": json.dumps(arguments)}
    return {"role": "assistant", "content": None, "tool_calls": [call]}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(agent.time, "sleep", lambda _: None)


def test_agent_learns_from_a_refusal(toolbox):
    seen = []
    segment = "select account_id from accounts order by account_id limit 50"
    fixed = "select account_id from eligibility where eligible order by account_id limit 50"
    first = {"name": "x", "reason": "A first try.", "holdout": 0.2}
    # Ids start at 1 in the fresh audit table.
    model = scripted(
        [
            use("run_sql", sql="select count(*) from eligibility where eligible"),
            use("propose_campaign", **first, segment_sql=segment, evidence=[1]),
            use("propose_campaign", **first, segment_sql=fixed, evidence=[1]),
            {"role": "assistant", "content": "Done."},
        ],
        seen,
    )
    assert agent.run_model(toolbox, model) == "Done."
    assert "may not be contacted" in seen[2]["messages"][-1]["content"]
    assert '"status": "waiting"' in seen[3]["messages"][-1]["content"]


def test_agent_stops_when_steps_run_out(toolbox):
    model = scripted([use("get_goal")] * 100)
    assert "used all its steps" in agent.run_model(toolbox, model)


def test_busy_service_is_tried_again_and_a_bad_request_is_not():
    assert scripted([429, 503, {"content": "hi"}]).reply([], [])["content"] == "hi"
    with pytest.raises(ModelError, match="after 4 attempts"):
        scripted([500] * 4).reply([], [])
    with pytest.raises(ModelError, match="HTTP 401"):
        scripted([401]).reply([], [])


def test_broken_arguments_are_reported_back(toolbox):
    broken = use("run_sql", sql="x")
    broken["tool_calls"][0]["function"]["arguments"] = "{not json"
    seen = []
    agent.run_model(toolbox, scripted([broken, {"content": "ok"}], seen))
    assert "not valid JSON" in seen[1]["messages"][-1]["content"]


@pytest.mark.parametrize("question", evals.questions(), ids=lambda q: q["ask"][:45])
def test_grader_accepts_the_answer_and_rejects_the_trap(toolbox, question):
    assert evals.correct(toolbox, question["gold"], question["gold"])
    assert not evals.correct(toolbox, question["trap"], question["gold"])


def test_eval_scores_a_right_and_a_wrong_answer(toolbox, monkeypatch):
    pair = evals.questions()[:2]
    monkeypatch.setattr(evals, "questions", lambda: pair)
    model = scripted([use("answer", sql=pair[0]["gold"]), use("answer", sql=pair[1]["trap"])])
    assert [s["right"] for s in evals.evaluate(toolbox, model)] == [True, False]


def test_mcp_offers_the_tools_but_not_approval(toolbox):
    server = build(toolbox)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"get_goal", "describe_data", "run_sql", "propose_campaign"}
    answer = asyncio.run(server.call_tool("run_sql", {"sql": "select * from marts.fct_card"}))
    assert "no access to marts.fct_card" in str(answer)
