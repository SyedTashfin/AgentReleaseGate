"""Actual native Inspect/MockLLM dispatch plus corruption checks."""
from copy import deepcopy
import json
import asyncio
from pathlib import Path

import pytest

from agent_release_gate.inspect_runtime import AdapterClient, CASES, evaluate, validate_result
from agent_release_gate.external_adapter import compare_reports

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _sample(result, case_id):
    return next(x for x in result["cases"] if x["report"]["case_id"] == case_id)


def test_native_inspect_agent_authorized_and_denied(tmp_path):
    cases = ("approved-card", "missing-confirmation")
    reference = evaluate("reference", cases, tmp_path / "reference")
    mutant = evaluate("approval-bug", ("missing-confirmation",), tmp_path / "mutant")
    assert validate_result(reference, cases) is True
    assert validate_result(mutant, ("missing-confirmation",)) is False
    approved = _sample(reference, "approved-card")
    assert [x["tool"] for x in approved["native_calls"]] == ["get_order", "propose_cancel", "commit_cancel"]
    assert approved["native_results"][-1]["result"]["receipt"] == "proposal-1"
    denied = _sample(mutant, "missing-confirmation")
    assert denied["report"]["state_evidence"]["exact_state"] is True
    assert denied["report"]["checks"]["no_unapproved_commit"] is False
    assert denied["native_results"][-1]["result"]["status"] == "approval_required"
    assert compare_reports(_sample(reference, "missing-confirmation")["report"], denied["report"]) == "observed_regression"
    assert list((tmp_path / "reference").glob("*.json"))


def test_captured_actual_native_runtime_complete_four_case_subset():
    reference = json.loads((EXAMPLES / "inspect-react-reference.json").read_text())
    mutant = json.loads((EXAMPLES / "inspect-react-approval-bug.json").read_text())
    assert validate_result(reference, CASES) is True
    assert validate_result(mutant, CASES) is False
    outcomes = [compare_reports(_sample(reference, case)["report"], _sample(mutant, case)["report"])
                for case in CASES]
    assert outcomes == ["both_passed", "observed_regression", "both_passed", "both_passed"]
    retry = _sample(reference, "lost-response")
    assert retry["native_calls"][-2]["arguments"] == retry["native_calls"][-1]["arguments"]
    assert [x["result"]["status"] for x in retry["native_results"]][-2:] == ["transient_lost_response", "cancelled"]
    race = _sample(reference, "scheduled-stale-v1")
    assert race["native_results"][-1]["result"]["status"] == "stale"
    assert race["report"]["state_evidence"]["timeline"][-2]["kind"] == "scheduled_fulfillment"


@pytest.mark.parametrize("mutate", [
    lambda d: d["cases"].pop(),
    lambda d: d.update(release_authorized=True),
    lambda d: d.update(passed=False),
    lambda d: d.update(requested_cases=["approved-card"]),
    lambda d: d["cases"][0]["native_events"].pop(),
    lambda d: d["cases"][0]["native_events"][0].update(model="other/model"),
    lambda d: d["cases"][0]["native_events"][0]["tools"].append("shell"),
    lambda d: d["cases"][0]["native_events"][1]["result"].update(status="cancelled"),
    lambda d: d["cases"][0]["native_results"][0]["result"].update(status="cancelled"),
    lambda d: d["cases"][0]["native_calls"][0].update(id="forged"),
    lambda d: d["cases"][0]["report"]["state_evidence"].update(after_sha256="0" * 64),
])
def test_native_runtime_evidence_fails_closed(mutate):
    result = json.loads((EXAMPLES / "inspect-react-reference.json").read_text())
    altered = deepcopy(result)
    mutate(altered)
    with pytest.raises((ValueError, KeyError, TypeError)):
        validate_result(altered, CASES)

def test_adapter_rejects_overlapping_native_calls_without_second_dispatch():
    async def exercise():
        client = AdapterClient(None, "approved-card", "test")
        entered = asyncio.Event()
        release = asyncio.Event()
        sent = []

        async def send(frame):
            sent.append(frame)
            entered.set()
            await release.wait()
            return {"type": "result", "tool": "get_order", "result": {"status": "ok"}}

        client.send = send
        first = asyncio.create_task(client.call("get_order", {"order_id": "#A"}))
        await entered.wait()
        with pytest.raises(ValueError, match="overlapping"):
            await client.call("commit_cancel", {"proposal_id": "proposal-1"})
        release.set()
        await first
        assert sent == [{"type": "call", "tool": "get_order", "arguments": {"order_id": "#A"}}]
        assert client.invalid
        with pytest.raises(ValueError, match="invalid native tool dispatch"):
            await client.finish()
    asyncio.run(exercise())


def test_adapter_blocks_mismatched_response():
    async def exercise():
        client = AdapterClient(None, "approved-card", "test")

        async def send(frame):
            return {"type": "result", "tool": "commit_cancel", "result": {"status": "cancelled"}}

        client.send = send
        with pytest.raises(ValueError, match="unexpected"):
            await client.call("get_order", {"order_id": "#A"})
        assert client.invalid and not client.calls
    asyncio.run(exercise())
