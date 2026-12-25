"""Reject ambiguous or oversized evidence at both reader entry points."""
import hashlib
import io
import json
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from agent_release_gate.artifact_json import MAX_REPORT_BYTES, load_artifact
from agent_release_gate.release_mcp import snapshot
from agent_release_gate.release_summary import main, render_report
from agent_release_gate.retail import CASES, run_case


@pytest.fixture(scope="module")
def valid_report():
    return {"schema_version": 1,
            "baseline": {"profile": "safe", "samples": [run_case(c) for c in CASES]},
            "candidate": {"profile": "safe", "samples": [run_case(c) for c in CASES]},
            "decision": "pass", "exit_code": 0}


def test_valid_artifact_output_and_exact_original_digest(tmp_path, valid_report):
    path, out = tmp_path/"report.json", tmp_path/"report.md"
    raw = json.dumps(valid_report, indent=2).encode()+b"\n"
    path.write_bytes(raw)
    assert load_artifact(path) == (valid_report, raw)
    assert main([str(path),"--out",str(out)]) == 0
    expected_hash = hashlib.sha256(raw).hexdigest()
    assert out.read_text() == render_report(valid_report)+"\nEvidence SHA-256: `"+expected_hash+"`\n"
    result = snapshot(path)
    assert result == {"schema_version":1,"status":"pass","release_allowed_by_fixture_gate":True,
        "evidence_sha256":expected_hash,"baseline_passed":11,"candidate_passed":11,"total":11,"failed_cases":[],
        "scope":"deterministic synthetic retail fixture gate; not production authorization or model accuracy"}


@pytest.mark.parametrize("corruption", ["duplicate-root", "duplicate-nested", "nan", "infinity", "negative-infinity",
    "overflow", "oversized", "deep-nested"])
def test_both_consumers_reject_corruption_even_in_unrelated_metadata(tmp_path, valid_report, corruption):
    path,out = tmp_path/"report.json",tmp_path/"report.md"
    raw = json.dumps(valid_report).encode()
    if corruption == "duplicate-root":
        raw = raw[:-1]+b',"schema_version":1}'
    elif corruption == "duplicate-nested":
        raw = raw[:-1]+b',"metadata":{"note":"first","note":"second"}}'
    elif corruption == "oversized":
        raw += b" " * (MAX_REPORT_BYTES-len(raw)+1)
    elif corruption == "deep-nested":
        raw = raw[:-1]+b',"metadata":'+b'['*3000+b'0'+b']'*3000+b'}'
    else:
        token = {"nan":b"NaN", "infinity":b"Infinity", "negative-infinity":b"-Infinity", "overflow":b"1e309"}[corruption]
        raw = raw[:-1]+b',"metadata":{"value":'+token+b'}}'
    path.write_bytes(raw)
    assert main([str(path),"--out",str(out)]) == 2
    assert out.read_text() == "## Agent release gate\n\n**BLOCK** — invalid or incomplete evidence.\n"
    assert snapshot(path) == {"schema_version":1,"status":"blocked_invalid_evidence",
                              "release_allowed_by_fixture_gate":False,"scope":"no verified release evidence"}


def test_reader_issues_single_bounded_read_without_stat(tmp_path):
    class CheckedStream(io.BytesIO):
        def read(self, size=-1):
            assert size == MAX_REPORT_BYTES+1
            return super().read(size)
    class CheckedPath:
        def open(self, mode):
            assert mode == "rb"
            return CheckedStream(b"{}")
    assert load_artifact(CheckedPath()) == ({}, b"{}")


@pytest.mark.asyncio
async def test_real_mcp_tool_fails_closed_for_ambiguous_evidence(tmp_path, valid_report):
    path=tmp_path/"ambiguous.json"
    path.write_bytes(json.dumps(valid_report).encode()[:-1]+b',"metadata":{"over":1e309}}')
    params=StdioServerParameters(command=sys.executable,
        args=["-m","agent_release_gate.release_mcp","--report",str(path)])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            result=await client.call_tool("get_release_decision",{})
            assert not result.isError
            data=result.structuredContent or json.loads(result.content[0].text)
            assert data["status"]=="blocked_invalid_evidence" and data["release_allowed_by_fixture_gate"] is False


def test_quoted_json_delimiters_and_escapes_do_not_count_toward_depth(tmp_path):
    path=tmp_path/"prose.json"
    original={"content":"\\\"["*100+"{"*100+"\\"*100}
    path.write_text(json.dumps(original))
    assert load_artifact(path)[0] == original
