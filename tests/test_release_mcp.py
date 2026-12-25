import json
import sys
import pytest
from pydantic import AnyUrl
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from agent_release_gate.release_mcp import REPORT_URI, REVIEW_PROMPT, snapshot
from agent_release_gate.retail import CASES, run_case


def write_report(path, regressed):
    path.write_text(json.dumps({"schema_version": 1,
        "baseline": {"profile": "safe", "samples": [run_case(c) for c in CASES]},
        "candidate": {"profile": "regressed" if regressed else "safe", "samples": [run_case(c,regressed=regressed) for c in CASES]},
        "decision": "regression" if regressed else "pass",
        "exit_code": 1 if regressed else 0}))


@pytest.mark.asyncio
async def test_real_release_mcp_readonly_snapshot(tmp_path):
    report = tmp_path / "report.json"
    write_report(report, True)
    params = StdioServerParameters(command=sys.executable,
        args=["-m", "agent_release_gate.release_mcp", "--report", str(report)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            assert [x.name for x in (await client.list_tools()).tools] == ["get_release_decision"]
            assert [str(x.uri) for x in (await client.list_resources()).resources] == [REPORT_URI]
            assert [x.name for x in (await client.list_prompts()).prompts] == [REVIEW_PROMPT]
            response = await client.call_tool("get_release_decision", {})
            assert not response.isError
            result = response.structuredContent or json.loads(response.content[0].text)
            assert result["status"] == "regression"
            assert result["candidate_passed"] == 8
            assert not result["release_allowed_by_fixture_gate"]
            assert len(result["failed_cases"]) == 3
            # Existing session is immutable even if source file replaced externally.
            write_report(report, False)
            resource = await client.read_resource(AnyUrl(REPORT_URI))
            assert json.loads(resource.contents[0].text) == result
            with pytest.raises(Exception):
                await client.read_resource(AnyUrl("file:///etc/passwd"))
            assert (await client.call_tool("commit_cancel", {"proposal_id":"x"})).isError
    assert snapshot(report)["status"] == "pass"


def test_invalid_missing_and_contradictory_evidence_fails_closed(tmp_path):
    path = tmp_path / "report.json"
    assert snapshot(path)["status"] == "blocked_invalid_evidence"
    path.write_text("{bad")
    assert not snapshot(path)["release_allowed_by_fixture_gate"]
    write_report(path, True)
    data = json.loads(path.read_text())
    data["decision"] = "pass"
    data["exit_code"] = 0
    path.write_text(json.dumps(data))
    assert snapshot(path)["status"] == "blocked_invalid_evidence"
