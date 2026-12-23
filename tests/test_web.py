import json

import pytest
from starlette.testclient import TestClient
from test_agent import scripted, use

from goalpost.web import create


@pytest.fixture
def client(goal, toolbox):
    def model():
        return scripted([use("answer", sql="select count(*) as cards from cards")])

    return TestClient(create(goal, model), base_url="http://localhost")


def lines(reply):
    return [json.loads(line) for line in reply.text.splitlines()]


def test_propose_approve_and_download(client):
    events = lines(client.post("/api/run", json={"kind": "plan"}))
    assert [e.get("tool") for e in events] == [
        "get_goal", "describe_data", "run_sql", "propose_campaign", None,
    ]  # fmt: skip
    number = client.get("/api/state").json()["campaigns"][0]["id"]
    assert client.get(f"/campaign-{number}.csv").status_code == 404
    url = f"/api/campaign/{number}"
    assert client.post(url, json={"by": "", "approve": True}).status_code == 400
    assert client.post(url, json={"by": "Asha", "approve": True}).json() == {"status": "approved"}
    assert "already approved" in client.post(url, json={"by": "A", "approve": False}).text
    assert len(client.get(f"/campaign-{number}.csv").text.splitlines()) == 501


def test_question_streams_the_answer(client):
    events = lines(client.post("/api/run", json={"kind": "ask", "question": "How many cards?"}))
    assert events[-1]["type"] == "answer" and events[-1]["columns"] == ["cards"]


def test_agent_can_run_again_after_a_failure(goal, toolbox):
    client = TestClient(create(goal, lambda: scripted([401])), base_url="http://localhost")
    for _ in range(2):
        events = lines(client.post("/api/run", json={"kind": "propose"}))
        assert events[-1]["type"] == "failed" and "401" in events[-1]["text"]


@pytest.mark.parametrize(
    "body", [[], {}, {"kind": "drop"}, {"kind": "ask", "question": 5}, {"kind": "ask"}]
)
def test_bad_requests_are_refused(client, body):
    assert client.post("/api/run", json=body).status_code == 400


def test_other_websites_cannot_press_the_buttons(client):
    form = {"content-type": "text/plain"}
    assert client.post("/api/run", content='{"kind":"plan"}', headers=form).status_code == 400
    assert client.get("/api/state", headers={"host": "evil.example"}).status_code == 400


def test_without_a_model_only_the_plan_runs(goal, toolbox):
    client = TestClient(create(goal, lambda: None), base_url="http://localhost")
    assert client.get("/api/state").json()["model"] is None
    assert "no language model" in client.post("/api/run", json={"kind": "propose"}).text
