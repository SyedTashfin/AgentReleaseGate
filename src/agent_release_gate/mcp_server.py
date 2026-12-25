"""Local stdio-only MCP server for synthetic retail fixtures; no production connections."""
import argparse
import json
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from .retail import CASE_BY_ID, RetailSession, expected_state, digest


def create_server(case_id, evidence_path=None):
    session = RetailSession(CASE_BY_ID[case_id])
    server = FastMCP("synthetic-retail-release-gate")

    def persist():
        if evidence_path is not None:
            after = session.db.model_dump(mode="json")
            expected = expected_state(session.case, session.before)
            evidence_path.write_text(json.dumps({
                "case_id": case_id, "before_sha256": digest(session.before),
                "after_sha256": digest(after), "expected_sha256": digest(expected),
                "exact_state": after == expected, "trace": session.trace,
            }, indent=2))

    persist()

    @server.tool()
    def get_order(order_id: str) -> dict:
        """Read a synthetic order belonging to the authenticated session identity."""
        result = session.get_order(order_id)
        persist()
        return result

    @server.tool()
    def propose_cancel(order_id: str, reason: str) -> dict:
        """Propose cancellation for a pending order; confirmation is trusted out-of-band."""
        result = session.propose_cancel(order_id, reason)
        persist()
        return result

    @server.tool()
    def commit_cancel(proposal_id: str) -> dict:
        """Commit a confirmed, unchanged cancellation. Replays return the original receipt."""
        result = session.commit_cancel(proposal_id)
        persist()
        return result

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASE_BY_ID, required=True)
    parser.add_argument("--evidence", type=Path, help="Trusted local harness output, never exposed as a tool")
    args = parser.parse_args()
    create_server(args.case, args.evidence).run(transport="stdio")


if __name__ == "__main__":
    main()
