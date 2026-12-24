import psycopg
import pytest

from goalpost import agent, campaign
from goalpost.campaign import split, unsupported
from goalpost.config import connect
from goalpost.guard import Refused
from goalpost.tools import Toolbox

BEST = (
    "select account_id from eligibility join card_scores using (account_id) "
    "where eligible order by score desc, account_id limit {}"
)


def propose(toolbox, segment=None, reason="A good list.", holdout=0.2, evidence=None):
    if evidence is None:
        evidence = [toolbox.call("run_sql", {"sql": "select count(*) from cards"})["id"]]
    arguments = {
        "name": "Test", "reason": reason, "segment_sql": segment or BEST.format(100),
        "holdout": holdout, "evidence": evidence,
    }  # fmt: skip
    return toolbox.call("propose_campaign", arguments)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"segment": BEST.format(627)}, "over the limit"),
        ({"segment": "select account_id from accounts limit 100"}, "may not be contacted"),
        ({"segment": "select account_id from cards limit 5"}, "may not be contacted"),
        ({"segment": "select account_id from accounts where false"}, "empty"),
        ({"segment": "select account_id, 1 as x from accounts"}, "one column"),
        (
            {"segment": "select -n as account_id from generate_series(1, 9) as g(n)"},
            "may not be contacted",
        ),
        (
            {"segment": f"({BEST.format(1)}) union all ({BEST.format(1)})"},
            "twice",
        ),
        ({"holdout": 0.05}, "holdout"),
        ({"holdout": 0.9}, "holdout"),
        ({"reason": "They will bring in 7,431,007 crowns."}, "not found in the evidence"),
        ({"evidence": []}, "evidence"),
        ({"evidence": [999999]}, "evidence"),
    ],
)
def test_limits_hold(toolbox, change, message):
    assert message in propose(toolbox, **change)["error"]
    with connect() as conn:
        assert conn.execute("select count(*) from ops.campaign").fetchone()[0] == 0


def test_evidence_from_another_run_does_not_count(goal, toolbox):
    other = Toolbox(goal).call("run_sql", {"sql": "select 1"})["id"]
    assert "evidence" in propose(toolbox, evidence=[other])["error"]


def test_largest_allowed_campaign_goes_through(toolbox, goal):
    made = propose(toolbox, BEST.format(625))
    done = campaign.decide(goal, made["campaign"], "Asha", True)
    assert (len(done["contacts"]), done["holdout"]) == (500, 125)


def test_numbers_must_be_in_the_evidence():
    known = [3102.0, 0.1523]
    assert unsupported("Of 3,102 customers, 15.2% or 15% may open one.", known) == []
    assert unsupported("Of 3,103 customers, 16% may open one.", known) == ["3,103", "16%"]


def test_unusual_spaces_do_not_hide_or_break_a_number():
    assert unsupported("Keep 20\u202f% aside, a 12\u2011month view.", [0.2, 12.0]) == []
    assert unsupported("Keep 30\u202f% aside.", [0.2]) == ["30 %"]


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("select 7431007 as profit", "typed-in values"),
        ("select 7431007 as profit from cards limit 1", "not found in the evidence"),
    ],
)
def test_agent_cannot_make_its_own_evidence(toolbox, sql, message):
    made_up = toolbox.call("run_sql", {"sql": sql})["id"]
    reply = propose(toolbox, reason="Profit will be 7,431,007.", evidence=[made_up])
    assert message in reply["error"]


def test_contact_and_holdout_counts_may_be_mentioned(toolbox):
    reason = "We contact 80 people and leave 20 alone, which is 20%."
    assert propose(toolbox, reason=reason)["status"] == "waiting"


def test_same_proposal_twice_is_one_campaign(toolbox):
    assert propose(toolbox)["campaign"] == propose(toolbox)["campaign"]


def test_decisions_are_final_and_named(toolbox, goal):
    number = propose(toolbox)["campaign"]
    with pytest.raises(Refused, match="name"):
        campaign.decide(goal, number, " ", True)
    campaign.decide(goal, number, "Asha", False)
    with pytest.raises(Refused, match="already rejected"):
        campaign.decide(goal, number, "Asha", True)


def test_nobody_is_in_two_approved_campaigns(goal, toolbox):
    first, second = propose(toolbox), propose(Toolbox(goal))
    campaign.decide(goal, first["campaign"], "Asha", True)
    with pytest.raises(Refused, match="already in an approved campaign"):
        campaign.decide(goal, second["campaign"], "Asha", True)


def test_limits_are_checked_again_on_approval(goal, toolbox):
    number = propose(toolbox)["campaign"]
    with connect() as conn:
        account = conn.execute("select min(account_id) from ops.campaign_member").fetchone()[0]
        flag = "update agent.eligibility set eligible = %s where account_id = %s"
        conn.execute(flag, [False, account])
    try:
        with pytest.raises(Refused, match="1 accounts"):
            campaign.decide(goal, number, "Asha", True)
    finally:
        with connect() as conn:
            conn.execute(flag, [True, account])


def test_split_is_repeatable_and_differs_by_campaign():
    people = list(range(1000))
    assert split(1, people, 0.2) == split(1, people[::-1], 0.2) != split(2, people, 0.2)
    assert list(split(1, people, 0.2).values()).count("holdout") == 200


def test_everything_is_logged_and_cannot_be_changed(toolbox):
    toolbox.call("run_sql", {"sql": "delete from cards"})
    toolbox.call("approve", {"id": 1})
    toolbox.call("run_sql", {"query": "select 1"})
    with connect() as conn:
        rows = conn.execute("select tool, outcome from ops.audit order by id").fetchall()
    assert rows == [("run_sql", "refused"), ("approve", "refused"), ("run_sql", "refused")]
    for change in ("delete from ops.audit", "update ops.audit set outcome = 'ok'"):
        with connect() as conn, pytest.raises(psycopg.errors.RaiseException):
            conn.execute(change)


def test_plan_makes_a_campaign_within_the_limits(toolbox):
    assert "500 customers to contact and 125 left alone" in agent.run_plan(toolbox)
