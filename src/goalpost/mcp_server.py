"""Offer the same tools to any MCP client, such as Claude Code. Approving is not one of them."""

from mcp.server import MCPServer

from .config import load_goal
from .tools import SPECS, Toolbox


def build(toolbox: Toolbox) -> MCPServer:
    server = MCPServer("goalpost")
    about = {spec["name"]: spec["description"] for spec in SPECS}

    @server.tool(description=about["get_goal"])
    def get_goal() -> dict:
        return toolbox.call("get_goal", {})

    @server.tool(description=about["describe_data"])
    def describe_data() -> dict:
        return toolbox.call("describe_data", {})

    @server.tool(description=about["run_sql"])
    def run_sql(sql: str) -> dict:
        return toolbox.call("run_sql", {"sql": sql})

    @server.tool(description=about["propose_campaign"])
    def propose_campaign(
        name: str, reason: str, segment_sql: str, holdout: float, evidence: list[int]
    ) -> dict:
        return toolbox.call(
            "propose_campaign",
            {
                "name": name,
                "reason": reason,
                "segment_sql": segment_sql,
                "holdout": holdout,
                "evidence": evidence,
            },
        )

    return server


def main() -> None:
    build(Toolbox(load_goal())).run()
