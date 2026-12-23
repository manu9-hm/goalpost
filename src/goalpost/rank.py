"""Rank customers by how likely they are to open a card, and test the ranking on past periods."""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer

from .config import Goal, connect

SQL = Path(__file__).parent / "sql" / "features.sql"
# Age decides who may be contacted, but does not move anyone up or down the list. Leaving it out
# did not hurt on the validation period (74 cards found against 71).
NOT_FEATURES = ["account_id", "opened_card", "owner_age"]


def add_months(day: date, months: int) -> date:
    years, month = divmod(day.month - 1 + months, 12)
    return day.replace(year=day.year + years, month=month + 1)


def features(goal: Goal, as_of: date) -> pd.DataFrame:
    values = {
        "as_of": as_of,
        "until": add_months(as_of, goal.window_months),
        "clean_days": goal.clean_days,
        "min_age": goal.min_age,
        "max_age": goal.max_age,
        "min_months_open": goal.min_months_open,
    }
    with connect() as conn:
        cursor = conn.execute(SQL.read_text(), values)
        frame = pd.DataFrame(cursor.fetchall(), columns=[c.name for c in cursor.description])
    return frame.astype(float).astype({"account_id": int, "opened_card": int})


def history(goal: Goal, before: date, periods: int = 4) -> pd.DataFrame:
    """Past periods whose outcome was already known on `before`."""
    starts = [add_months(before, -goal.window_months * i) for i in range(periods, 0, -1)]
    return pd.concat([features(goal, start) for start in starts], ignore_index=True)


def fit_and_score(past: pd.DataFrame, now: pd.DataFrame) -> np.ndarray:
    columns = [c for c in now.columns if c not in NOT_FEATURES]
    model = make_pipeline(
        QuantileTransformer(n_quantiles=200, output_distribution="normal"),
        LogisticRegression(alpha=10),
    )
    model.fit(past[columns], past["opened_card"])
    return model.predict_proba(now[columns])[:, 1]


def found(outcome: np.ndarray, score: np.ndarray, size: int) -> int:
    return int(outcome[np.argsort(-score, kind="stable")[:size]].sum())


def backtest(goal: Goal, as_of: date, size: int, draws: int = 2000) -> dict:
    """Pretend it is `as_of`, build the list, then look at who really opened a card."""
    now = features(goal, as_of)
    outcome = now["opened_card"].to_numpy()
    model = fit_and_score(history(goal, as_of), now)
    balance = now["avg_balance"].to_numpy()

    rng = np.random.default_rng(7)
    gaps, lifts = [], []
    for _ in range(draws):
        pick = rng.integers(0, len(now), len(now))
        by_model = found(outcome[pick], model[pick], size)
        gaps.append(by_model - found(outcome[pick], balance[pick], size))
        lifts.append(by_model / (size * outcome[pick].mean()))
    return {
        "as_of": as_of.isoformat(),
        "customers": len(now),
        "opened": int(outcome.sum()),
        "size": size,
        "by_chance": round(size * outcome.mean(), 1),
        "by_balance": found(outcome, balance, size),
        "by_model": found(outcome, model, size),
        "lift": round(found(outcome, model, size) / (size * outcome.mean()), 2),
        "lift_95": [round(x, 2) for x in np.percentile(lifts, [2.5, 97.5])],
        "model_minus_balance_95": [int(x) for x in np.percentile(gaps, [2.5, 97.5])],
        "curve": {
            name: [found(outcome, score, n) for n in range(0, len(now) + 1, 50)]
            for name, score in (("model", model), ("balance", balance))
        },
    }


def write_scores(goal: Goal) -> int:
    """Score everyone who may be contacted on the as_of date, using earlier periods only."""
    now = features(goal, goal.as_of)
    score = fit_and_score(history(goal, goal.as_of), now)
    with connect() as conn:
        conn.execute("drop table if exists agent.card_scores")
        conn.execute(
            "create table agent.card_scores (account_id int primary key, score double precision)"
        )
        conn.execute(
            "comment on table agent.card_scores is 'Estimated chance that an eligible customer "
            "opens a card in the goal window without any offer. Learned from earlier periods.'"
        )
        with conn.cursor().copy("copy agent.card_scores from stdin") as copy:
            for account_id, value in zip(now["account_id"], score, strict=True):
                copy.write_row((int(account_id), float(value)))
    return len(now)
