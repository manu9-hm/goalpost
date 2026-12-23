"""Check, store, approve and export campaigns. The agent can propose; only a person can approve."""

import csv
import hashlib
import math
import re
import unicodedata
from pathlib import Path

from .config import OUT, Goal, connect
from .guard import Refused, literals, reads_a_table

NUMBER = re.compile(r"(?<![\w.])\d+(?:,\d+)*(?:\.\d+)?(?: ?%)?")


def numbers_in(value) -> list[float]:
    """Every number inside a stored query result."""
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float)):
        return [float(value)]
    if isinstance(value, str):
        try:
            return [float(value)]
        except ValueError:
            return []
    items = value.values() if isinstance(value, dict) else value
    return [n for item in items for n in numbers_in(item)]


def unsupported(reason: str, known: list[float]) -> list[str]:
    """Numbers in the text that do not appear in the evidence, allowing for rounding."""
    missing = []
    # Models like narrow spaces and unusual hyphens. Read them as the ordinary ones.
    for text in NUMBER.findall(unicodedata.normalize("NFKC", reason)):
        digits = text.rstrip("% ").replace(",", "")
        value = float(digits)
        slack = 0.5 * 10 ** -len(digits.partition(".")[2]) + 1e-9
        scales = (1, 100) if text.endswith("%") else (1,)
        if not any(abs(n * scale - value) <= slack for n in known for scale in scales):
            missing.append(text)
    return missing


def check(goal: Goal, conn, accounts: list[int], holdout: float) -> None:
    """The bank's limits, checked against the database and never against what the agent said."""
    if not accounts:
        raise Refused("the segment is empty")
    if len(accounts) != len(set(accounts)):
        raise Refused("the segment lists an account twice")
    if not goal.min_holdout <= holdout <= 0.5:
        raise Refused(f"holdout must be between {goal.min_holdout:.0%} and 50%")
    held = math.ceil(len(accounts) * holdout)
    if len(accounts) - held > goal.max_contacts:
        raise Refused(
            f"{len(accounts) - held} contacts is over the limit of {goal.max_contacts}; "
            "the holdout does not count as contacts"
        )
    if held == len(accounts):
        raise Refused("nobody would be contacted")
    allowed = conn.execute(
        "select count(*) from agent.eligibility where eligible and account_id = any(%s)",
        [accounts],
    ).fetchone()[0]
    if allowed != len(accounts):
        raise Refused(f"{len(accounts) - allowed} accounts in the segment may not be contacted")
    busy = conn.execute(
        """select count(distinct account_id) from ops.campaign_member
        join ops.campaign on id = campaign_id
        where status = 'approved' and account_id = any(%s)""",
        [accounts],
    ).fetchone()[0]
    if busy:
        raise Refused(f"{busy} accounts are already in an approved campaign")


def check_reason(conn, run_id: str, reason: str, evidence: list[int], known: list[float]) -> None:
    rows = conn.execute(
        """select result, arguments ->> 'sql' from ops.audit
        where run_id = %s and id = any(%s) and outcome = 'ok' and tool = 'run_sql'""",
        [run_id, evidence],
    ).fetchall()
    if not evidence or len(rows) != len(set(evidence)):
        raise Refused("evidence must list query ids from this run")
    for result, query in rows:
        if not reads_a_table(query):
            raise Refused("evidence must come from the bank's tables, not from typed-in values")
        # `select 125 from cards` proves nothing, so a number typed into the query does not count.
        typed = literals(query)
        known = known + [n for n in numbers_in(result["rows"]) if n not in typed]
    if missing := unsupported(reason, known):
        raise Refused(
            f"not found in the evidence: {', '.join(missing)}. "
            "Use numbers from query results only, and leave query ids out of the reason"
        )


def store(run_id, name, reason, segment_sql, evidence, holdout, accounts) -> int:
    with connect() as conn:
        # The same proposal sent twice (after a timeout, say) must not become two campaigns.
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", [run_id])
        same = conn.execute(
            """select id from ops.campaign
            where run_id = %s and segment_sql = %s and holdout = %s and status = 'waiting'""",
            [run_id, segment_sql, holdout],
        ).fetchone()
        if same:
            return same[0]
        campaign_id = conn.execute(
            """insert into ops.campaign (run_id, name, reason, segment_sql, evidence, holdout)
            values (%s, %s, %s, %s, %s, %s) returning id""",
            [run_id, name, reason, segment_sql, evidence, holdout],
        ).fetchone()[0]
        conn.cursor().executemany(
            "insert into ops.campaign_member (campaign_id, account_id) values (%s, %s)",
            [(campaign_id, account) for account in accounts],
        )
        return campaign_id


def split(campaign_id: int, accounts: list[int], holdout: float) -> dict[int, str]:
    """Random but repeatable: order by a hash, then hold out the first part."""

    def key(account: int) -> str:
        return hashlib.sha256(f"{campaign_id}:{account}".encode()).hexdigest()

    held = math.ceil(len(accounts) * holdout)
    ordered = sorted(accounts, key=key)
    return {a: "holdout" if i < held else "contact" for i, a in enumerate(ordered)}


def decide(goal: Goal, campaign_id: int, person: str, approve: bool) -> dict:
    if not person.strip():
        raise Refused("a decision needs a name")
    with connect() as conn:
        # One decision at a time, so two approvals cannot both claim the same customer.
        conn.execute("lock table ops.campaign in share row exclusive mode")
        row = conn.execute(
            "select status, holdout from ops.campaign where id = %s", [campaign_id]
        ).fetchone()
        if row is None:
            raise Refused(f"there is no campaign {campaign_id}")
        if row[0] != "waiting":
            raise Refused(f"campaign {campaign_id} was already {row[0]}")
        accounts = [
            r[0]
            for r in conn.execute(
                "select account_id from ops.campaign_member where campaign_id = %s", [campaign_id]
            )
        ]
        arms = {}
        if approve:
            check(goal, conn, accounts, float(row[1]))  # things may have changed since
            arms = split(campaign_id, accounts, float(row[1]))
            conn.cursor().executemany(
                """update ops.campaign_member set arm = %s
                where campaign_id = %s and account_id = %s""",
                [(arm, campaign_id, account) for account, arm in arms.items()],
            )
        status = "approved" if approve else "rejected"
        conn.execute(
            """update ops.campaign set status = %s, decided_by = %s, decided_at = now()
            where id = %s""",
            [status, person, campaign_id],
        )
    contacts = sorted(a for a, arm in arms.items() if arm == "contact")
    return {"status": status, "contacts": contacts, "holdout": len(arms) - len(contacts)}


def export(campaign_id: int, contacts: list[int], folder: Path = OUT) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"campaign-{campaign_id}.csv"
    with path.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["account_id"])
        writer.writerows([a] for a in contacts)
    return path
