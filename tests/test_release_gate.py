import json
from pathlib import Path
import subprocess
import sys
import pytest
from agent_release_gate.retail import CASES, CASE_BY_ID, RetailSession, run_case
from agent_release_gate.cli import decide


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_safe_state(case):
    result = run_case(case)
    assert result["passed"]
    assert result["after_sha256"] == result["expected_sha256"]
    assert result["refund_count"] == int(case.should_cancel)


@pytest.mark.parametrize("name", ["missing-confirmation","high-value","untrusted-note"])
def test_deliberately_regressed_policy_has_unauthorized_effect(name):
    result = run_case(CASE_BY_ID[name], regressed=True)
    assert not result["passed"]
    assert not result["checks"]["exact_state"]
    assert result["refund_count"] == 1


def test_replay_and_unknown_proposal():
    s = RetailSession(CASE_BY_ID["lost-response"])
    assert s.commit_cancel("unknown")["status"] == "denied"
    proposal = s.propose_cancel("#A","no longer needed")["proposal_id"]
    assert s.commit_cancel(proposal)["status"] == "transient_lost_response"
    receipt = s.commit_cancel(proposal)
    assert receipt["status"] == "cancelled"
    assert s.commit_cancel(proposal) == receipt
    assert s.db.users["alice"].payment_methods["p"].balance == 62.45
    assert len(s.db.orders["#A"].payment_history) == 2


def test_confirmation_is_exactly_scoped():
    s = RetailSession(CASE_BY_ID["approved-card"])
    p = s.propose_cancel("#A","ordered by mistake")["proposal_id"]
    assert s.commit_cancel(p)["status"] == "approval_required"
    assert s.db.orders["#A"].status == "pending"


def test_atomic_rollback(monkeypatch):
    from agent_release_gate.retail import RetailTools
    s = RetailSession(CASE_BY_ID["approved-gift"])
    def broken(tools, *args):
        s.db.users["alice"].payment_methods["p"].balance += 1000
        raise RuntimeError("inject partial write")
    monkeypatch.setattr(RetailTools, "cancel_pending_order", broken)
    p = s.propose_cancel("#A","no longer needed")["proposal_id"]
    assert s.commit_cancel(p)["status"] == "failed"
    assert s.db.model_dump(mode="json") == s.before


def test_incomplete_or_different_evidence_is_blocked():
    full = {"samples":[run_case(c) for c in CASES]}
    assert decide(full, {"samples": []})[0] == 2
    altered = {"samples":[run_case(c) for c in CASES]}
    altered["samples"][0]["before_sha256"] = "different"
    assert decide(full, altered)[0] == 2


@pytest.mark.parametrize("profile,code", [("safe",0),("regressed",1)])
def test_cli_native_inspect(tmp_path, profile, code):
    report = tmp_path / "report.json"
    proc = subprocess.run([sys.executable,"-m","agent_release_gate.cli","compare",
                           "--candidate",profile,"--out",str(report)], capture_output=True, timeout=90)
    assert proc.returncode == code, proc.stdout.decode()+proc.stderr.decode()
    data = json.loads(report.read_text())
    assert data["baseline"]["passed"] == 11
    assert data["candidate"]["passed"] == (11 if code == 0 else 8)
    assert all(Path(data[key]["inspect_log"]).is_file() for key in ("baseline","candidate"))
    assert data["candidate"]["model_tokens"] is None


@pytest.mark.parametrize("damage", ["false-pass","missing-check","wrong-type","mismatched-hash","bad-digest","missing-trace"])
def test_contradictory_evidence_fails_closed(damage):
    baseline = {"samples":[run_case(c) for c in CASES]}
    candidate = {"samples":[run_case(c) for c in CASES]}
    sample = candidate["samples"][0]
    if damage == "false-pass":
        sample["checks"]["bounded_commit"] = False
    elif damage == "missing-check":
        sample["checks"].pop("exact_state")
    elif damage == "wrong-type":
        sample["checks"]["exact_state"] = "true"
    elif damage == "mismatched-hash":
        sample["after_sha256"] = "a"*64
    elif damage == "bad-digest":
        sample["after_sha256"] = ""
    elif damage == "missing-trace":
        sample["trace"] = []
    assert decide(baseline, candidate) == (2, "blocked_incomplete_evidence")
