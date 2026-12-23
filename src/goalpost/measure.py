"""Did the campaign work? Compare people we contacted with similar people we left alone."""

import math

import numpy as np

from .config import Goal, connect
from .guard import Refused
from .rank import add_months

Z = 1.959964


def wilson(k: int, n: int) -> tuple[float, float]:
    p, z2 = k / n, Z * Z
    middle = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return middle - half, middle + half


def difference(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float, float]:
    """Difference between two rates with Newcombe's 95% interval, which holds up for small rates."""
    p1, p2 = k1 / n1, k2 / n2
    (l1, u1), (l2, u2) = wilson(k1, n1), wilson(k2, n2)
    gap = p1 - p2
    low = gap - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    high = gap + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return gap, low, high


def smallest_effect(rate: float, contacts: int, holdout: int, power_z: float = 0.841621) -> float:
    """The smallest increase in the rate this campaign would notice four times out of five."""
    low, high = 0.0, 1 - rate
    for _ in range(60):
        gap = (low + high) / 2
        p = rate + gap
        noise = math.sqrt(p * (1 - p) / contacts + rate * (1 - rate) / holdout)
        low, high = (low, gap) if gap >= (Z + power_z) * noise else (gap, high)
    return high


def measure(goal: Goal, campaign_id: int) -> dict:
    until = add_months(goal.as_of, goal.window_months)
    with connect() as conn:
        rows = conn.execute(
            """select m.arm, count(*), count(c.card_id)
            from ops.campaign_member m
            join ops.campaign p on p.id = m.campaign_id and p.status = 'approved'
            left join marts.fct_card c on c.account_id = m.account_id
                and c.issued_on >= %s and c.issued_on < %s
            where m.campaign_id = %s group by 1""",
            [goal.as_of, until, campaign_id],
        ).fetchall()
    arms = {arm: (n, k) for arm, n, k in rows}
    if set(arms) != {"contact", "holdout"}:
        raise Refused(f"campaign {campaign_id} has not been approved")
    (n1, k1), (n2, k2) = arms["contact"], arms["holdout"]
    gap, low, high = difference(k1, n1, k2, n2)
    return {
        "contacts": n1, "contact_cards": k1, "holdout": n2, "holdout_cards": k2,
        "gap": gap, "low": low, "high": high,
        "smallest_effect": smallest_effect(k2 / n2, n1, n2),
    }  # fmt: skip


def false_alarms(outcome: np.ndarray, holdout: float, draws: int = 5000) -> float:
    """Split the same people at random, again and again, with no campaign at all.

    A sound method should claim an effect in about 5% of the splits.
    """
    rng = np.random.default_rng(11)
    n, held = len(outcome), math.ceil(len(outcome) * holdout)
    alarms = 0
    for _ in range(draws):
        k2 = int(outcome[rng.permutation(n)[:held]].sum())
        _, low, high = difference(int(outcome.sum()) - k2, n - held, k2, held)
        alarms += low > 0 or high < 0
    return alarms / draws
