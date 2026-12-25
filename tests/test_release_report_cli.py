"""Public report command validates actual retail evidence, never its raw pass count."""
import json
from pathlib import Path
import subprocess
import sys

from agent_release_gate.retail import CASES, run_case

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/release_report.py"
FRAMES = ROOT / "examples"
BASE = FRAMES / "scheduled-development-reference-frames.json"
CANDIDATE = FRAMES / "scheduled-development-mutant-frames.json"


def cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=ROOT,
                          capture_output=True, text=True, timeout=40)


def external(candidate=CANDIDATE, *prefix):
    return cli(*prefix, "retail-external", "--corpus", "development-plus-scheduled-v1",
               "--baseline", BASE, "--candidate", candidate)


def test_real_external_replay_uses_qualified_result_not_raw_pass():
    run = external()
    assert run.returncode == 1
    assert "Passed: 5 · Failed: 7" in run.stdout
    assert "| wrong-owner | FAIL |" in run.stdout
    assert "| processed | FAIL |" in run.stdout
    assert "Proposal eligibility rejected" in run.stdout
    assert "commit\\_cancel: approval\\_required" in run.stdout
    assert "Refund landed despite scheduled fulfillment" in run.stdout


def test_missing_cases_not_an_aggregate_pass(tmp_path):
    doc = json.loads(CANDIDATE.read_text())
    doc.pop()
    path = tmp_path / "incomplete.json"
    path.write_text(json.dumps(doc))
    run = external(path)
    assert run.returncode == 2
    assert "Missing required candidate cases: scheduled-stale-v1" in run.stdout
    assert "No per-case pass claims" in run.stdout
    assert "| Case |" not in run.stdout


def test_tampered_frame_and_fresh_output_path(tmp_path):
    doc = json.loads(CANDIDATE.read_text())
    doc[0]["state_evidence"]["after_sha256"] = "0"*64
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(doc))
    out = tmp_path / "report.md"
    run = external(path, "--out", out)
    assert run.returncode == 2
    assert "**BLOCK**" in out.read_text()
    old = out.read_bytes()
    assert external(CANDIDATE, "--out", out).returncode == 2
    assert out.read_bytes() == old


def test_deterministic_gate_existing_validator(tmp_path):
    def profile(name):
        return {"profile": name, "samples": [run_case(c, regressed=name=="regressed") for c in CASES]}
    report = {"schema_version": 1, "baseline": profile("safe"), "candidate": profile("safe"),
              "decision": "pass", "exit_code": 0}
    p = tmp_path / "report.json"
    p.write_text(json.dumps(report))
    run = cli("retail", "--report", p)
    assert run.returncode == 0
    assert "Passed: 11 · Failed: 0" in run.stdout
    report["candidate"]["samples"][0]["refund_count"] = 20
    p.write_text(json.dumps(report))
    run = cli("retail", "--report", p)
    assert run.returncode == 2
    assert "| Case |" not in run.stdout
