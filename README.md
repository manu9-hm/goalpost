# Goalpost

Give an AI agent a business goal, not a task. Goalpost works towards one goal for a bank (**more customers with a credit card**) using the bank's real tables, inside limits the bank sets, with a person approving every campaign.

**Stack:** Python, PostgreSQL, SQL, dbt, scikit-learn, LLM tool calling, MCP, Docker, GitHub Actions.

![The report for the bank's business team](docs/report.png)

The data is real: 1,056,320 transactions on 4,500 accounts from a Czech bank, 1993 to 1998, anonymised and published for the [PKDD'99 challenge](https://sorry.vse.cz/~berka/challenge/pkdd1999/berka.htm).

## Does it find the right customers?

I set "today" to 1 July 1998, ranked everyone the bank may contact, then checked who really opened a card in the next six months. I fixed the method on the six months before that, and scored this period only afterwards.

| 500 contacts chosen by | Reached, of 254 who opened a card |
| --- | ---: |
| Picking at random | 41 |
| Highest balance first | 92 |
| **Goalpost** | **114** |

That is 2.8 times better than random (95% interval 2.5 to 3.2), and 22 more than the simple rule (interval 11 to 35). Past about 1,000 contacts the simple rule is just as good, so the model only earns its place on short lists.

## What the raw data gets wrong

- **Balances.** Row numbers do not follow time. Reading an account's balance from its last row is off by more than one crown for 4,358 of 4,500 accounts. Goalpost rebuilds balances from the amounts, and a dbt test checks each of 814,768 daily balances against the bank's own figures. The largest gap is 2.80 crowns, from rounding.
- **A missing type.** 16,666 withdrawals, 6.9% of money out, use a type that the bank's guide does not list. Leave them out and the balances stop adding up.
- **A column from the future.** Loan status was filled in at the end of 1998. Using it in July would be cheating, so the agent cannot see it.

## How it works

```mermaid
flowchart LR
  F[Bank files] --> D[dbt models and tests] --> A[(Tables the agent may read)]
  G[goal.yml: goal and limits] --> T
  M[Language model or MCP client] <--> T[Four tools]
  T <--> A
  T --> C{Limits checked} -->|ok| W[Waiting] --> P[Person approves] --> S[Contacts and holdout] --> R[Measure]
  C -->|refused, with the reason| M
```

- **Tools.** Read the goal, read what the tables mean, run a query, propose a campaign. Approving is not a tool.
- **Two locks on queries.** Every query is parsed and checked, then run by a database role that can only read one schema. The tests attack each lock with the other out of the way.
- **Limits are checked, not trusted.** Who may be contacted, how many, and how many are left alone are checked in the database when a campaign is proposed and again when it is approved.
- **No made-up numbers.** A proposal is refused if its text has a number that is not in the query results it cites.
- **One source of meaning.** The agent reads the same column descriptions that dbt documents.
- **Audit log.** Every call is recorded, including refused ones. The log can only be added to.

## Run it

```bash
docker compose run --build --rm app build     # download, build and test the tables
docker compose run --rm app backtest          # the results above
docker compose run --rm app run --plan        # propose a campaign without a language model
docker compose run --rm app approve 1 --by "Your name"
docker compose run --rm app report            # writes out/report.html
```

To let a language model decide, set `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` for any service with OpenAI-style tool calling, then use `run` without `--plan`.

<details>
<summary>Without Docker (Python 3.11+ and PostgreSQL 16), tests and MCP</summary>

```sql
CREATE USER goalpost PASSWORD 'goalpost' CREATEROLE;
CREATE DATABASE goalpost OWNER goalpost;
CREATE DATABASE goalpost_test OWNER goalpost;
```

```bash
pip install -e ".[dev]"
goalpost build
pytest                                  # wipes and rebuilds goalpost_test
claude mcp add goalpost -- goalpost mcp # use the tools from Claude Code
```

Database settings: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `AGENT_DB_PASSWORD`.
</details>

## What this does not show

- **No language model has been scored yet.** The model loop is tested against a scripted server. `goalpost eval` asks a real one 16 business questions with checked answers; each comes with an easy mistake that the grader must reject. The results above come from the ranking and the fixed plan.
- **Likely to open is not the same as persuaded by an offer.** The bank never ran this campaign. Only the holdout in a live one can show what the offer adds.
- **A 500-contact campaign is a blunt test.** With 125 people left alone it would only notice a rise of about 13 points. A bank that expects less needs a larger list or a larger holdout.
- **The scores run low.** They learn from earlier periods, and card sales were growing: 10.5% expected on the proposed list, 21.9% in fact. Trust the order, not the percentage.

MIT licence for the code. The data is downloaded, not included.
