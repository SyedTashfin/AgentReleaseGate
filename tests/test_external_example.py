"""First-time adopter scripts use real transport and do not call a model."""
import json
from pathlib import Path
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "integrations/python/agent_example.py"
READER = ROOT / "integrations/python/read_release_evidence.py"


@pytest.mark.parametrize("profile,expected_code,expected_pass", [
    ("reference",0,True),("approval-bug",1,False),
])
def test_external_standalone_client(tmp_path,profile,expected_code,expected_pass):
    out=tmp_path/"frames.json"
    proc=subprocess.run([sys.executable,str(SCRIPT),"--case","missing-confirmation",
                         "--profile",profile,"--candidate-id",f"example-{profile}","--out",str(out)],
                        capture_output=True,text=True,timeout=90)
    assert proc.returncode==expected_code, proc.stderr
    report,=json.loads(out.read_text())
    assert report["passed"] is expected_pass
    assert report["state_evidence"]["exact_state"]  # authorization guard preserved state in both
    assert report["checks"]["no_unapproved_commit"] is expected_pass
    assert report["release_authorized"] is False


def test_read_only_mcp_client_blocks_invalid_evidence(tmp_path):
    report=tmp_path/"broken.json"
    report.write_text("{}")
    proc=subprocess.run([sys.executable,str(READER),"--report",str(report)],
                        capture_output=True,text=True,timeout=45)
    assert proc.returncode==2,proc.stderr
    result=json.loads(proc.stdout)
    assert result["status"]=="blocked_invalid_evidence"
    assert result["release_allowed_by_fixture_gate"] is False
