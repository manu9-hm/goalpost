import os

import pytest

os.environ["DB_NAME"] = os.environ.get("TEST_DB_NAME", "goalpost_test")

from goalpost import cli  # noqa: E402
from goalpost.config import connect, load_goal  # noqa: E402
from goalpost.tools import Toolbox  # noqa: E402


@pytest.fixture(scope="session")
def goal():
    goal = load_goal()
    with connect() as conn:
        conn.execute("drop schema if exists ops cascade")
    cli.build(goal)
    return goal


@pytest.fixture
def toolbox(goal):
    with connect() as conn:
        conn.execute("drop table ops.campaign_member, ops.campaign, ops.audit")
    from goalpost.db import setup

    setup(goal)
    return Toolbox(goal)
