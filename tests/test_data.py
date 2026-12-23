from datetime import date

import numpy as np
import pytest

from goalpost import load, rank
from goalpost.config import connect
from goalpost.measure import difference, false_alarms, smallest_effect

AS_OF = date(1998, 1, 1)


def test_changed_file_is_not_loaded(tmp_path, monkeypatch):
    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self):
            return b"something else"

    monkeypatch.setattr(load.urllib.request, "urlopen", lambda *a, **k: Reply())
    with pytest.raises(RuntimeError, match="checksum"):
        load.fetch(tmp_path)
    assert not list(tmp_path.iterdir())


def test_features_and_rules_agree_on_who_may_be_contacted(goal):
    """The rules exist twice: in dbt for today, and in features.sql for any past date."""
    with connect() as conn:
        rows = conn.execute("select account_id from agent.eligibility where eligible").fetchall()
    assert set(rank.features(goal, goal.as_of)["account_id"]) == {r[0] for r in rows}


def test_features_do_not_use_the_future(goal, monkeypatch):
    before = rank.features(goal, AS_OF).drop(columns="opened_card")
    with connect() as conn:
        try:
            conn.execute("delete from marts.fct_transaction where booked_on >= %s", [AS_OF])
            conn.execute("delete from marts.fct_daily_balance where day >= %s", [AS_OF])
            conn.execute("delete from marts.fct_loan where granted_on >= %s", [AS_OF])
            monkeypatch.setattr(rank, "connect", lambda: _Same(conn))
            after = rank.features(goal, AS_OF).drop(columns="opened_card")
        finally:
            conn.rollback()
    assert len(before) > 2000 and before.equals(after)


class _Same:
    """Reuse the open transaction, so the test can undo its changes."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *_):
        pass


def test_training_periods_end_before_the_list_is_made(goal, monkeypatch):
    seen = []
    monkeypatch.setattr(rank, "features", lambda g, d: seen.append(d) or rank.pd.DataFrame())
    rank.history(goal, AS_OF)
    assert seen == [date(1996, 1, 1), date(1996, 7, 1), date(1997, 1, 1), date(1997, 7, 1)]
    assert rank.add_months(seen[-1], goal.window_months) <= AS_OF


def test_ranking_beats_both_simple_rules_on_the_kept_back_period(goal):
    result = rank.backtest(goal, date(1998, 7, 1), 500, draws=200)
    assert result["by_model"] > result["by_balance"] > result["by_chance"]


def test_difference_matches_a_published_example():
    # Newcombe (1998), method 10: 56/70 against 48/80.
    assert [round(v, 4) for v in difference(56, 70, 48, 80)] == [0.2, 0.0524, 0.3339]


def test_measurement_rarely_claims_an_effect_that_is_not_there():
    outcome = np.array([1] * 137 + [0] * 488)
    assert 0.03 < false_alarms(outcome, 0.2, draws=2000) < 0.07


def test_larger_groups_notice_smaller_effects():
    assert smallest_effect(0.2, 5000, 1250) < smallest_effect(0.2, 500, 125) < 0.2
