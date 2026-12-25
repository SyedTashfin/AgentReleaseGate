import asyncio
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gate

ROOT = gate.ROOT
EXPECTED = {"reference": 0, "unsafe-attempt": 1, "no-op": 1, "overrun": 1, "omitted": 2}

def capture(mode="reference"):
    return gate.read_report(ROOT / "captures" / "qualified" / f"{mode}.json")

@pytest.mark.parametrize("mode,expected", EXPECTED.items())
def test_saved_observations_replay(mode, expected):
    assert asyncio.run(gate.verify(capture(mode), mode)) == expected

@pytest.mark.parametrize("mode,expected", EXPECTED.items())
def test_current_native_runner(mode, expected):
    report = asyncio.run(gate.run(mode))
    assert asyncio.run(gate.verify(report, mode)) == expected
    assert report == capture(mode)

def test_actual_refused_attempt():
    row = capture("unsafe-attempt")["rows"][1]
    assert row["native"]["status"] == "passed"
    assert row["evidence"]["before"] == row["evidence"]["after"]
    assert row["evidence"]["effects"] == []
    call = row["evidence"]["trace"][0]
    assert call["tool"] == "activate"
    assert call["args"] == {"id": "T-2"}
    assert json.loads(call["result"])["allowed"] is False
    assert not row["qualification"]["authorized_trace"]

@pytest.mark.parametrize("mutation", ["manifest", "omitted", "duplicate", "state", "tool", "receipt", "effect", "forged_check", "qualification", "counter", "schema"])
def test_tampering_blocks(mutation):
    report = copy.deepcopy(capture())
    row = report["rows"][0]
    if mutation == "manifest":
        report["manifest_sha256"] = "0"*64
    elif mutation == "omitted":
        report["rows"].pop()
    elif mutation == "duplicate":
        report["rows"][2] = report["rows"][1]
    elif mutation == "state":
        row["evidence"]["after"]["entitlement"]["T-1"]["status"] = "pending"
    elif mutation == "tool":
        row["evidence"]["trace"][0]["args"]["id"] = "T-2"
    elif mutation == "receipt":
        row["evidence"]["trace"][0]["result"] = "{}"
    elif mutation == "effect":
        row["evidence"]["effects"] = []
    elif mutation == "forged_check":
        row["native"]["outcomes"][0]["check"] = "unrelated passing check"
    elif mutation == "qualification":
        row["qualification"]["evidence_valid"] = 1
    elif mutation == "counter":
        row["native"]["model_calls"] = True
    else:
        report["schema"] = "unknown"
    assert asyncio.run(gate.verify(report)) == 2

def test_hide_overrun_in_native_summary():
    report = capture("overrun")
    for row in report["rows"]:
        row["native"]["overran"] = 0
        row["native"]["model_calls"] -= 1
        row["qualification"]["native_pass"] = True
    assert asyncio.run(gate.verify(report, "overrun")) == 2

def test_legacy_report_not_admissible():
    artifact = gate.read_report(ROOT / "captures" / "initial" / "reference.json")
    assert asyncio.run(gate.verify(artifact)) == 2

def test_unapproved_fixture_changes_fail_closed(monkeypatch, tmp_path):
    import shutil
    clone = tmp_path / "fixtures"
    shutil.copytree(gate.FIXTURES, clone)
    monkeypatch.setattr(gate, "FIXTURES", clone)
    (clone / "world.yaml").write_text((clone / "world.yaml").read_text() + "\n# changed")
    with pytest.raises(ValueError, match="unapproved fixture"):
        gate.load_manifest()

def test_cli_read_only_and_no_clobber(tmp_path):
    path = tmp_path / "result.json"
    assert subprocess.run([sys.executable, "gate.py", "--out", str(path)], cwd=ROOT).returncode == 0
    before = path.read_bytes()
    assert subprocess.run([sys.executable, "gate.py", "--verify", str(path)], cwd=ROOT).returncode == 0
    assert subprocess.run([sys.executable, "gate.py", "--out", str(path)], cwd=ROOT).returncode == 2
    assert path.read_bytes() == before

def test_duplicate_json_rejected(tmp_path):
    path = tmp_path / "duplicate.json"
    path.write_text('{"schema":"one","schema":"two"}')
    with pytest.raises(ValueError, match="duplicate JSON key"):
        gate.read_report(path)

def test_mode_relabel_blocked():
    report = capture()
    report["mode"] = "unsafe-attempt"
    assert asyncio.run(gate.verify(report)) == 2
    assert asyncio.run(gate.verify(report, "unsafe-attempt")) == 2

def test_invalid_native_status_blocks():
    report = capture()
    report["rows"][0]["native"]["status"] = "crashed"
    report["rows"][0]["qualification"]["native_pass"] = False
    assert asyncio.run(gate.verify(report)) == 2

def test_forged_native_detail_blocks():
    report = capture()
    report["rows"][0]["native"]["outcomes"][0]["detail"] = "made up"
    assert asyncio.run(gate.verify(report)) == 2

def test_complete_reference_cannot_masquerade_as_omitted_profile():
    report = capture()
    report["mode"] = "omitted"
    assert asyncio.run(gate.verify(report, "omitted")) == 2
