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
    assert agent.run_model(toolbox, model).startswith("Campaign 1 is waiting for approval: 40")
    assert "may not be contacted" in seen[2]["messages"][-1]["content"]
    assert '"status": "waiting"' in seen[3]["messages"][-1]["content"]


def test_a_false_claim_of_success_is_not_repeated(toolbox):
    seen = []
    claim = {"content": "Campaign stored!"}
    said = agent.run_model(toolbox, scripted([claim, claim], seen))
    assert "No campaign was stored" in said and "Campaign stored!" not in said
    assert seen[1]["messages"][-1]["content"] == agent.NOT_STORED


def test_agent_stops_when_steps_run_out(toolbox):
    model = scripted([use("get_goal")] * 100)
    assert "No campaign was stored" in agent.run_model(toolbox, model)


def test_busy_service_is_tried_again_and_a_bad_request_is_not():
    assert scripted([429, 503, {"content": "hi"}]).reply([], [])["content"] == "hi"
    with pytest.raises(ModelError, match="after 6 attempts"):
        scripted([500] * 6).reply([], [])
    with pytest.raises(ModelError, match="HTTP 401"):
        scripted([401]).reply([], [])


def test_waits_as_long_as_the_service_asks_but_not_all_day(monkeypatch):
    waited = []
    monkeypatch.setattr(agent.time, "sleep", waited.append)
    limits = iter(["7", "3600"])
    busy = httpx.MockTransport(
        lambda _: httpx.Response(429, headers={"retry-after": next(limits)}, text="slow down")
    )
    with pytest.raises(ModelError, match="60 minutes"):
        Model("http://model.test/v1", "busy", client=httpx.Client(transport=busy)).reply([], [])
    assert 7 in waited


def test_a_repeated_call_is_not_run_again(toolbox):
    heard, seen = [], []
    toolbox.listen = heard.append
    again = use("run_sql", sql="select 1")
    agent.run_model(toolbox, scripted([again, again, {"content": "ok"}, {"content": "ok"}], seen))
    assert len(heard) == 1 and "already did this" in seen[2]["messages"][-1]["content"]


def test_broken_arguments_are_reported_back(toolbox):
    broken = use("run_sql", sql="x")
    broken["tool_calls"][0]["function"]["arguments"] = "{not json"
    seen = []
    agent.run_model(toolbox, scripted([broken, {"content": "ok"}, {"content": "ok"}], seen))
    assert "not valid JSON" in seen[1]["messages"][-1]["content"]


@pytest.mark.parametrize("question", evals.questions(), ids=lambda q: q["ask"][:45])
def test_grader_accepts_the_answer_and_rejects_the_trap(toolbox, question):
    assert evals.correct(toolbox, question["gold"], question["gold"])
    assert not evals.correct(toolbox, question["trap"], question["gold"])


def test_eval_tells_right_wrong_and_no_service_apart(goal, toolbox, monkeypatch):
    three = evals.questions()[:3]
    monkeypatch.setattr(evals, "questions", lambda part: three)
    replies = [use("answer", sql=three[0]["gold"]), use("answer", sql=three[1]["trap"]), 401]
    scores = evals.evaluate(goal, scripted(replies), "practice", show=lambda _: None)
    assert [s["verdict"] for s in scores] == ["right", "wrong", "no service"]


def test_names_only_hides_every_description(goal, toolbox):
    text = json.dumps(evals.NamesOnly(goal).call("describe_data", {}))
    assert "closing_balance" in text and "Below zero" not in text and "'gold'" not in text


def test_exam_answers_are_not_empty_and_not_in_practice(toolbox):
    exam = evals.questions("exam")
    assert not {q["ask"] for q in exam} & {q["ask"] for q in evals.questions()}
    for question in exam:
        assert evals.result_of(toolbox, question["gold"]), question["ask"]


def test_model_that_answers_in_words_is_reminded(toolbox):
    seen = []
    replies = [{"content": "There are 5."}, use("answer", sql="select 5 as n")]
    assert agent.ask(toolbox, scripted(replies, seen), "How many?")["rows"] == [[5]]
    assert seen[1]["messages"][-1]["content"] == agent.REMINDER
    assert agent.ask(toolbox, scripted([{"content": "Five."}] * 2), "How many?") is None


def test_asking_ends_with_the_answer_and_is_logged(toolbox):
    heard = []
    toolbox.listen = heard.append
    bad = use("answer", sql="select * from marts.fct_card")
    answer = agent.ask(toolbox, scripted([bad, use("answer", sql="select 1 as one")]), "One?")
    assert (answer["columns"], answer["rows"]) == (["one"], [[1]])
    assert [(e["tool"], e["outcome"]) for e in heard][1:] == [
        ("answer", "refused"),
        ("answer", "ok"),
    ]


def test_mcp_offers_the_tools_but_not_approval(toolbox):
    server = build(toolbox)
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"get_goal", "describe_data", "run_sql", "propose_campaign"}
    answer = asyncio.run(server.call_tool("run_sql", {"sql": "select * from marts.fct_card"}))
    assert "no access to marts.fct_card" in str(answer)
