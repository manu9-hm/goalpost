"""One page for the bank's business team: what was found, what is proposed, what to expect."""

import json
from html import escape
from pathlib import Path

import numpy as np

from .config import OUT, Goal, connect
from .measure import false_alarms, measure
from .rank import add_months

FINDINGS = """
with last_row as (
    select distinct on (account_id) account_id, recorded_balance
    from marts.fct_transaction where booked_on < %(as_of)s
    order by account_id, booked_on desc, transaction_id desc
),
rebuilt as (
    select distinct on (account_id) account_id, closing_balance
    from marts.fct_daily_balance where day < %(as_of)s order by account_id, day desc
)
select
    (select count(*) from last_row join rebuilt using (account_id)
        where abs(recorded_balance - closing_balance) > 1),
    (select count(*) from rebuilt),
    (select count(*) from raw.trans where type = 'VYBER'),
    (select round(sum(amount::numeric) / 1e6) from raw.trans where type = 'VYBER'),
    (select round(100.0 * sum(amount::numeric) filter (where type = 'VYBER')
        / sum(amount::numeric), 1) from raw.trans where type <> 'PRIJEM')
"""

STYLE = """
:root{--page:#f9f9f9;--card:#fff;--ink:#191919;--soft:#666;--grid:#e7e7e7;--axis:#c2c2c2;
--one:#257de0;--two:#f47230}
@media(prefers-color-scheme:dark){:root{--page:#0b0b0b;--card:#191919;--ink:#efefef;--soft:#9c9c9c;
--grid:#303030;--axis:#474747;--one:#338ced;--two:#e76624}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);
font:16px/1.5 system-ui,sans-serif}main{max-width:860px;margin:auto;padding:32px 20px}
h1{font-size:28px;line-height:1.2;margin:0 0 8px}h2{font-size:19px;margin:0 0 6px}
p{margin:0 0 12px}.soft{color:var(--soft)}section{background:var(--card);border-radius:10px;
padding:20px;margin-top:16px}table{border-collapse:collapse;width:100%;font-size:15px}
td,th{text-align:left;padding:7px 12px 7px 0;border-top:1px solid var(--grid);vertical-align:top}
th{color:var(--soft);font-weight:500}.n{text-align:right;font-variant-numeric:tabular-nums}
svg{width:100%;height:auto;display:block}svg text{fill:var(--soft);font-size:13px}
svg .name{fill:var(--ink);font-weight:600}.scroll{overflow-x:auto}
"""


def chart(test: dict) -> str:
    """Cards found as the contact list grows. Hovering shows the three counts at that size."""
    left, top, width, height = 44, 12, 560, 280
    people, top_value = test["customers"], 50 * -(-test["opened"] // 50)
    x = lambda n: left + width * n / people  # noqa: E731
    y = lambda k: top + height * (1 - k / top_value)  # noqa: E731
    parts = []
    for k in range(0, top_value + 1, 50):
        color = "--axis" if k == 0 else "--grid"
        parts.append(
            f'<path d="M{left} {y(k):.1f}h{width}" stroke="var({color})"/>'
            f'<text x="{left - 8}" y="{y(k) + 4:.1f}" text-anchor="end">{k}</text>'
        )
    for n in range(0, people, 500):
        parts.append(
            f'<text x="{x(n):.1f}" y="{top + height + 20}" text-anchor="middle">{n:,}</text>'
        )
    parts.append(
        f'<text x="{left + width / 2}" y="{top + height + 42}" text-anchor="middle">'
        "Customers contacted</text>"
        f'<path d="M{x(0)} {y(0)}L{x(people):.1f} {y(test["opened"]):.1f}" stroke="var(--soft)" '
        'stroke-width="1.5" stroke-dasharray="6 4"/>'
        f'<path d="M{x(test["size"]):.1f} {top}v{height}" stroke="var(--axis)"/>'
    )
    for name, color in (("balance", "--two"), ("model", "--one")):
        points = " ".join(f"{x(50 * i):.1f},{y(k):.1f}" for i, k in enumerate(test["curve"][name]))
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="var({color})" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
        parts.append(
            f'<circle cx="{x(test["size"]):.1f}" cy="{y(test[f"by_{name}"]):.1f}" r="5" '
            f'fill="var({color})" stroke="var(--card)" stroke-width="2"/>'
        )
    step = width * 50 / people
    for i, (m, b) in enumerate(zip(test["curve"]["model"], test["curve"]["balance"], strict=True)):
        chance = test["opened"] * 50 * i / people
        parts.append(
            f'<rect x="{x(50 * i) - step / 2:.1f}" y="{top}" width="{step:.1f}" height="{height}" '
            f'fill="transparent"><title>{50 * i:,} contacted\nGoalpost: {m}\n'
            f"Highest balance: {b}\nAt random: {chance:.0f}</title></rect>"
        )
    key = "".join(
        f'<path d="M{left + 330} {top + 170 + 24 * i}h22" stroke="var({color})" stroke-width="2"'
        f'{dash}/><text class="name" x="{left + 360}" y="{top + 174 + 24 * i}">{label}</text>'
        for i, (label, color, dash) in enumerate(
            (
                ("Goalpost ranking", "--one", ""),
                ("Highest balance first", "--two", ""),
                ("At random", "--soft", ' stroke-dasharray="6 4"'),
            )
        )
    )
    return (
        f'<svg viewBox="0 0 {left + width + 16} {top + height + 50}" role="img" '
        f'aria-label="Cards found against customers contacted">{"".join(parts)}{key}</svg>'
    )


def campaigns(goal: Goal) -> str:
    with connect() as conn:
        rows = conn.execute(
            """select p.id, p.name, p.reason, p.status, p.decided_by, count(*)
            from ops.campaign p join ops.campaign_member on campaign_id = p.id
            group by p.id order by p.id desc limit 5"""
        ).fetchall()
    out = []
    for number, name, reason, status, person, size in rows:
        text = f"<h2>{number}. {escape(name)}</h2><p>{escape(reason)}</p>"
        text += f'<p class="soft">{size:,} customers. {status.capitalize()}'
        text += f" by {escape(person)}.</p>" if person else " for a decision.</p>"
        if status == "approved":
            m = measure(goal, number)
            verdict = (
                "No clear difference"
                if m["low"] <= 0 <= m["high"]
                else ("Contacts did better" if m["gap"] > 0 else "Contacts did worse")
            )
            text += (
                f"<p>{verdict}: {m['contact_cards']} of {m['contacts']} contacts and "
                f"{m['holdout_cards']} of {m['holdout']} left alone opened a card. The gap is "
                f"{m['gap'] * 100:+.1f} points (95% interval {m['low'] * 100:+.1f} to "
                f"{m['high'] * 100:+.1f}). A campaign of this shape would only notice a rise of "
                f"about {m['smallest_effect'] * 100:.0f} points or more.</p>"
                '<p class="soft">These are 1998 records and no offer was ever sent, so no '
                "difference is the right answer here.</p>"
            )
        out.append(f"<section>{text}</section>")
    return "".join(out) or "<section><p>No campaign has been proposed yet.</p></section>"


def write(goal: Goal) -> Path:
    saved = OUT / "backtest.json"
    if not saved.exists():
        raise SystemExit("Run `goalpost backtest` first.")
    test = json.loads(saved.read_text())["kept_back"]
    with connect() as conn:
        wrong, accounts, rows, millions, share = conn.execute(
            FINDINGS, {"as_of": goal.as_of}
        ).fetchone()
        outcome = conn.execute(
            """select (c.card_id is not null)::int from (
                select account_id from agent.card_scores order by score desc, account_id limit 625
            ) s left join marts.fct_card c on c.account_id = s.account_id
                and c.issued_on >= %s and c.issued_on < %s""",
            [goal.as_of, add_months(goal.as_of, goal.window_months)],
        ).fetchall()
    alarms = false_alarms(np.array([r[0] for r in outcome]), goal.min_holdout)
    size = test["size"]
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Card cross-sell</title>
<style>{STYLE}</style><main>
<h1>Who should we offer a credit card?</h1>
<p>Contacting {size} customers from this list would have reached {test["by_model"]} of the
{test["opened"]} who opened a card in the next {goal.window_months} months. Starting with the
highest balances reaches {test["by_balance"]}, and picking at random about
{test["by_chance"]:.0f}.</p>
<section><h2>Cards found as the list grows</h2>
<p class="soft">{test["customers"]:,} customers who could be contacted on {test["as_of"]}, checked
against what they really did afterwards</p>{chart(test)}</section>
{campaigns(goal)}
<section><h2>What the raw data gets wrong</h2><div class="scroll"><table>
<tr><th>If you…</th><th>Then…</th></tr>
<tr><td>read an account's balance from its last row</td><td>{wrong:,} of {accounts:,} balances are
off by more than one crown, because row numbers do not follow time. We rebuild
balances from the amounts.</td></tr>
<tr><td>follow the bank's guide to transaction types</td><td>{rows:,} withdrawals worth
{millions:,.0f} million crowns go missing ({share}% of money out). They carry a type the guide does
not list.</td></tr>
<tr><td>use the loan status column</td><td>you use the future. It was filled in at the end of 1998,
so the agent never sees it.</td></tr></table></div></section>
<section><h2>Can the measurement be trusted?</h2><p>We split the same customers at random 5,000
times with no campaign at all. The method wrongly claimed an effect in {alarms:.1%} of the splits;
about 5% is what it should do.</p></section></main></html>"""
    path = OUT / "report.html"
    path.write_text(html)
    return path
