"""Same report front door from the isolated AgentTwin runtime."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/release_report.py"
CAPTURES = ROOT / "integrations/agenttwin/lifecycle/captures"


def run(mode, path):
    return subprocess.run([sys.executable, str(SCRIPT), "lifecycle", "--mode", mode,
                           "--report", str(path)], cwd=ROOT, capture_output=True,
                          text=True, timeout=20)


def test_scripted_reference_report():
    result = run("reference", CAPTURES / "reference.json")
    assert result.returncode == 0
    assert "Passed: 11 · Failed: 0" in result.stdout
    assert "Native planned pairs: 32/170" in result.stdout
    assert "Qualified runtime pairs: 32/58" in result.stdout
    assert "Recorded distinct fault receipts: 4" in result.stdout


def test_same_pair_coverage_does_not_hide_failed_business_case():
    result = run("unsafe-attempt", CAPTURES / "unsafe-attempt.json")
    assert result.returncode == 1
    assert "Passed: 10 · Failed: 1" in result.stdout
    assert "Qualified runtime pairs: 32/58" in result.stdout
    assert "| other\\_owner | FAIL |" in result.stdout
    assert "activate(T-3)" in result.stdout


def test_missing_and_forged_evidence(tmp_path):
    artifact = json.loads((CAPTURES / "reference.json").read_text())
    p = tmp_path / "sample.json"
    row = artifact["rows"].pop()
    p.write_text(json.dumps(artifact))
    result = run("reference", p)
    assert result.returncode == 2
    assert "Missing required lifecycle cases: unknown" in result.stdout
    artifact["rows"].append(row)
    artifact["rows"][0]["native"]["outcomes"][0]["detail"] = "<img onerror=bad>"
    p.write_text(json.dumps(artifact))
    result = run("reference", p)
    assert result.returncode == 2
    assert "<img" not in result.stdout
    assert "| Case |" not in result.stdout


def test_external_lifecycle_report_validates_actual_operator_config(tmp_path):
    module = ROOT / "integrations/agenttwin/lifecycle/external_trial.py"
    if not module.is_file():
        import pytest
        pytest.skip("External lifecycle connection is a separate integration milestone")
    client = ROOT / "integrations/agenttwin/external_client"
    def command(config, evidence):
        return subprocess.run([sys.executable, str(SCRIPT), "lifecycle-external",
                               "--config", str(config), "--report", str(evidence)],
                              cwd=ROOT, capture_output=True, text=True, timeout=20)
    result = command(client / "mcp-reference.json", client / "captures/mcp-reference.json")
    assert result.returncode == 0
    assert "Candidate: mcp-reference-client-v1" in result.stdout
    assert "Passed: 11 · Failed: 0" in result.stdout
    result = command(client / "unsafe.json", client / "captures/unsafe.json")
    assert result.returncode == 1
    assert "Passed: 10 · Failed: 1" in result.stdout
    result = command(client / "reference.json", client / "captures/unsafe.json")
    assert result.returncode == 2
    assert "| Case |" not in result.stdout
