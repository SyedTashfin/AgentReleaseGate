"""Optional durable stdio-only MCP server for synthetic retail cases."""
import argparse
from pathlib import Path
from mcp.server.fastmcp import FastMCP

from .durable_retail import DurableRetailSession
from .retail import CASE_BY_ID


def create_server(case_id, path):
    session = DurableRetailSession(path, case_id)
    server = FastMCP("durable-synthetic-retail")

    @server.tool()
    def get_order(order_id: str) -> dict:
        """Read an order for the fixed synthetic identity."""
        return session.get_order(order_id)

    @server.tool()
    def propose_cancel(order_id: str, reason: str) -> dict:
        """Request a cancellation proposal using trusted fixture confirmation."""
        return session.propose_cancel(order_id, reason)

    @server.tool()
    def commit_cancel(proposal_id: str) -> dict:
        """Commit an approved unchanged proposal; retry returns the saved receipt."""
        return session.commit_cancel(proposal_id)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASE_BY_ID, required=True)
    parser.add_argument("--db", type=Path, required=True, help="Trusted local synthetic session file")
    args = parser.parse_args()
    create_server(args.case, args.db).run(transport="stdio")


if __name__ == "__main__":
    main()
