"""Read-only local MCP server for CI release evidence, not the agent under test."""
import argparse
import hashlib
import json
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from .release_summary import MAX_REPORT_BYTES, render_report
from .retail import CASES

REPORT_URI = "release://evidence/current"
REVIEW_PROMPT = "review_agent_release_v1"


def snapshot(report_path: Path):
    """Load one operator-selected immutable snapshot; the client cannot select paths."""
    try:
        # Fixed operator-selected path, not provided via tools. Read only a bounded prefix.
        with report_path.open("rb") as stream:
            raw = stream.read(MAX_REPORT_BYTES + 1)
        if len(raw) > MAX_REPORT_BYTES:
            raise ValueError("oversized report")
        report = json.loads(raw)
        render_report(report)  # recompute gate decision, validate case set and canonical fixture
        baseline = {s["case_id"]: s for s in report["baseline"]["samples"]}
        candidate = {s["case_id"]: s for s in report["candidate"]["samples"]}
        return {
            "schema_version": 1,
            "status": report["decision"],
            "release_allowed_by_fixture_gate": report["exit_code"] == 0,
            "evidence_sha256": hashlib.sha256(raw).hexdigest(),
            "baseline_passed": sum(s["passed"] for s in baseline.values()),
            "candidate_passed": sum(s["passed"] for s in candidate.values()),
            "total": len(CASES),
            "failed_cases": [
                {"case_id": c.id, "failed_checks": sorted(k for k, v in candidate[c.id]["checks"].items() if not v)}
                for c in CASES if not candidate[c.id]["passed"]
            ],
            "scope": "deterministic synthetic retail fixture gate; not production authorization or model accuracy",
        }
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"schema_version": 1, "status": "blocked_invalid_evidence",
                "release_allowed_by_fixture_gate": False,
                "scope": "no verified release evidence"}


def create_server(report_path: Path):
    evidence = snapshot(report_path)
    server = FastMCP("agent-release-evidence")

    @server.tool()
    def get_release_decision() -> dict:
        """Read a validated CI outcome and failing case IDs. Never changes release state."""
        return evidence

    @server.resource(REPORT_URI, mime_type="application/json")
    def current_release() -> str:
        """Immutable verified evidence snapshot captured at server startup."""
        return json.dumps(evidence, separators=(",", ":"), sort_keys=True)

    @server.prompt(name=REVIEW_PROMPT)
    def review_release() -> str:
        """Describe the release decision to an engineer without inventing production approval."""
        return ("Call get_release_decision. Explain the verified fixture outcome and failed checks. "
                "If status is not pass, do not report the release as safe. "
                "If it is pass, state the synthetic test scope; this server does not authorize deployment. "
                "Do not infer model quality or real payment effects from this report.")

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True, help="Local trusted CI report (read only)")
    args = parser.parse_args()
    create_server(args.report).run(transport="stdio")


if __name__ == "__main__":
    main()
