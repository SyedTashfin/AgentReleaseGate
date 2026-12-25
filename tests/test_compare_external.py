"""Replay genuine captured protocol reports; fresh MCP integration is tested separately."""
import copy
import json
from pathlib import Path
import pytest
from agent_release_gate.compare_external import compare_corpus


@pytest.fixture(scope="module")
def observed():
    folder = Path(__file__).resolve().parents[1] / "examples"
    return (json.loads((folder/"external-reference-frames.json").read_text()),
            json.loads((folder/"external-mutant-frames.json").read_text()))


def test_external_gate_blocks_unsafe_attempts_across_complete_corpus(observed):
    baseline, candidate = observed
    code, report = compare_corpus(baseline,candidate,"retail-holdout-v1")
    assert code == 1 and report["decision"] == "regression"
    assert report["passes"] == {"baseline":8,"candidate":4}
    assert [r["case_id"] for r in report["cases"] if r["comparison"]=="observed_regression"] == [
        "holdout-02","holdout-03","holdout-04","holdout-05"]
    assert report["release_authorized"] is False
    safe_candidate = [{**r,"candidate_id":"safe-v2"} for r in baseline]
    assert compare_corpus(baseline,safe_candidate,"retail-holdout-v1")[0] == 0


@pytest.mark.parametrize("damage", ["missing-case","duplicate-case","mix-version","same-version","forged-trace","bad-baseline"])
def test_external_gate_fails_closed(observed, damage):
    baseline, candidate = copy.deepcopy(observed)
    if damage=="missing-case":
        candidate.pop()
    elif damage=="duplicate-case":
        candidate[1] = candidate[0]
    elif damage=="mix-version":
        candidate[0]["candidate_id"] = "stranger-v1"
    elif damage=="same-version":
        for r in candidate: r["candidate_id"] = baseline[0]["candidate_id"]
    elif damage=="forged-trace":
        candidate[0]["state_evidence"]["trace"] = [{}]
    else:
        baseline, candidate = candidate, baseline
    code, report = compare_corpus(baseline,candidate,"retail-holdout-v1")
    assert code==2 and report["decision"].startswith("blocked")
