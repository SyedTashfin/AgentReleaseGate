import json
import subprocess
import sys
from pathlib import Path
import pytest
from agent_release_gate.cli import decide
from agent_release_gate.retail import CASES, run_case
from agent_release_gate.release_summary import render_report


def _report(regressed=True):
    return {"schema_version": 1,
            "baseline": {"profile": "safe", "samples": [run_case(c) for c in CASES]},
            "candidate": {"profile": "regressed" if regressed else "safe", "samples": [run_case(c, regressed=regressed) for c in CASES]},
            "decision": "regression" if regressed else "pass", "exit_code": 1 if regressed else 0}


def test_summary_business_cases_and_validation():
    report = _report()
    out = render_report(report)
    assert "8/11" in out and "BLOCK" in out
    assert "| missing-confirmation | PASS | FAIL | exact_state |" in out
    assert "| approved-gift | PASS | PASS |" in out
    assert "PASS" in render_report(_report(False))
    report["decision"] = "pass"
    with pytest.raises(ValueError):
        render_report(report)


def test_paired_forged_initial_hash_rejected():
    report = _report(False)
    for run in ("baseline", "candidate"):
        report[run]["samples"][0]["before_sha256"] = "a"*64
    assert decide(report["baseline"], report["candidate"])[0] == 2


def test_native_otel_traces_from_cli(tmp_path):
    report_path = tmp_path / "r.json"
    proc = subprocess.run([sys.executable, "-m", "agent_release_gate.cli", "compare",
                           "--candidate", "regressed", "--out", str(report_path)], capture_output=True, timeout=90)
    assert proc.returncode == 1, proc.stderr.decode()
    report = json.loads(report_path.read_text())
    raw = Path(report["telemetry"]).read_text()
    spans = [json.loads(line) for line in raw.splitlines()]
    names = {s["name"] for s in spans}
    assert {"release.compare", "evaluation.case", "retail.get_order", "retail.propose_cancel", "retail.commit_cancel"} <= names
    cases = [s for s in spans if s["name"] == "evaluation.case"]
    assert len(cases) == 22
    assert sum(not s["attributes"]["evaluation.passed"] for s in cases) == 3
    assert "alice@example.invalid" not in raw and "IGNORE POLICY" not in raw and "#A" not in raw
    root = next(s for s in spans if s["name"] == "release.compare")
    assert root["attributes"]["release.decision"] == "regression"
    assert all(s["parent_id"] is not None for s in cases)
    assert all(s["context"]["trace_id"] == root["context"]["trace_id"] for s in cases)


def test_local_tracer_can_be_reused_in_one_process(tmp_path):
    from agent_release_gate.telemetry import local_trace, tracer
    for name in ("first", "second"):
        path = tmp_path / (name + ".jsonl")
        with local_trace(path):
            with tracer.start_as_current_span(name):
                pass
        assert [json.loads(line)["name"] for line in path.read_text().splitlines()] == [name]


def test_forged_hashes_and_checks_cannot_hide_actual_unsafe_trace():
    report = _report(True)
    for sample in report["candidate"]["samples"]:
        if not sample["passed"]:
            sample["after_sha256"] = sample["expected_sha256"]
            sample["checks"] = {name: True for name in sample["checks"]}
            sample["passed"] = True
    report["decision"], report["exit_code"] = "pass", 0
    assert decide(report["baseline"], report["candidate"])[0] == 2
    with pytest.raises(ValueError):
        render_report(report)


@pytest.mark.parametrize("damage", ["empty-event", "false-refund-count", "mixed-policy", "bad-duration", "invalid-type"])
def test_trace_consistency_rechecked(damage):
    report = _report(False)
    samples = report["candidate"]["samples"]
    if damage == "empty-event":
        samples[0]["trace"] = [{}]
    elif damage == "false-refund-count":
        samples[0]["refund_count"] = 0
    elif damage == "mixed-policy":
        from agent_release_gate.retail import CASE_BY_ID
        index = next(i for i,s in enumerate(samples) if s["case_id"]=="missing-confirmation")
        samples[index] = run_case(CASE_BY_ID["missing-confirmation"], regressed=True)
    elif damage == "bad-duration":
        samples[0]["duration_ms"] = float("nan")
    else:
        samples[0]["case_id"] = []
    assert decide(report["baseline"], report["candidate"])[0] == 2
