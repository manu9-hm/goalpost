"""Settings: database access comes from the environment, business limits from goal.yml."""

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
import yaml

ROOT = Path(os.environ.get("GOALPOST_HOME", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"
OUT = ROOT / "out"
AGENT_ROLE = "goalpost_agent"


@dataclass(frozen=True)
class Goal:
    name: str
    outcome: str
    as_of: date
    window_months: int
    max_contacts: int
    min_holdout: float
    min_age: int
    max_age: int
    min_months_open: int
    clean_days: int
    max_steps: int
    max_rows: int
    query_seconds: int


def load_goal(path: Path | None = None) -> Goal:
    raw = yaml.safe_load((path or ROOT / "goal.yml").read_text())
    goal = Goal(**raw["goal"], **raw["limits"], **raw["agent"])
    if not 0 < goal.min_holdout < 1:
        raise ValueError("min_holdout must be between 0 and 1")
    if goal.max_contacts < 1:
        raise ValueError("max_contacts must be at least 1")
    return goal


def connect(role: str | None = None, **kwargs) -> psycopg.Connection:
    """Connect as the pipeline owner, or as the agent's restricted role."""
    env = os.environ
    return psycopg.connect(
        host=env.get("DB_HOST", "localhost"),
        port=env.get("DB_PORT", "5432"),
        dbname=env.get("DB_NAME", "goalpost"),
        user=role or env.get("DB_USER", "goalpost"),
        password=env.get("AGENT_DB_PASSWORD" if role else "DB_PASSWORD", "goalpost"),
        **kwargs,
    )
