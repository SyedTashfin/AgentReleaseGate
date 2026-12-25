"""Generate static, read-only browser data from checked-in synthetic evidence."""
import argparse
import hashlib
import json
from pathlib import Path

from agent_release_gate.compare_external import compare_corpus, CORPORA
from agent_release_gate.external_adapter import _validate_report

ROOT = Path(__file__).resolve().parents[2]
SITE = Path(__file__).resolve().parent
CORPUS = "development-plus-scheduled-v1"
FILES = {
    "reference": "scheduled-development-reference-frames.json",
    "candidate": "scheduled-development-mutant-frames.json",
    "gate": "scheduled-development-gate.json",
}


def build():
    raw = {name: (ROOT / "examples" / path).read_bytes() for name, path in FILES.items()}
    files = {name: json.loads(value) for name, value in raw.items()}
    code, gate = compare_corpus(files["reference"], files["candidate"], CORPUS)
    recorded = files["gate"]
    assert code == 1 and gate == {k: v for k, v in recorded.items() if k != "input_sha256"}, "captured gate differs from canonical replay"
    assert recorded["input_sha256"] == {
        "baseline": hashlib.sha256(raw["reference"]).hexdigest(),
        "candidate": hashlib.sha256(raw["candidate"]).hexdigest(),
    }, "source file hashes differ"
    cases = {case.id: case for case in CORPORA[CORPUS]}
    by_id = {name: {report["case_id"]: report for report in files[name]} for name in ("reference", "candidate")}
    records = []
    for case in gate["cases"]:
        key = case["case_id"]
        record = {"id": key, "task": cases[key].task, "comparison": case["comparison"]}
        for name in ("reference", "candidate"):
            report = by_id[name][key]
            _, effective_pass = _validate_report(report)
            evidence = report["state_evidence"]
            failed = [check for check, ok in report["checks"].items() if not ok]
            # Schema v1 keeps the original per-report checks for compatibility;
            # canonical gate replay separately rejects ineligible proposals.
            if report["passed"] and not effective_pass:
                failed.append("eligible_proposals")
            record[name] = {
                "passed": effective_pass,
                "failed": failed,
                "trace": evidence.get("timeline", evidence.get("trace")),
                "expected": evidence["expected_sha256"],
                "actual": evidence["after_sha256"],
                "exact": evidence["after_sha256"] == evidence["expected_sha256"],
                "report": report,
            }
        records.append(record)
    result = {"gate": recorded, "cases": records, "source_files": FILES}
    payload = json.dumps(result, ensure_ascii=True, sort_keys=True, separators=(",", ":")).replace("<", "\\u003c")
    return "/* Generated from canonical captured evidence. Do not edit by hand. */\nwindow.RELEASE_REPLAY = " + payload + ";\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    destination = SITE / "replay-data.js"
    content = build()
    if args.check:
        assert destination.read_text() == content, "static replay is out of sync"
        print("Static replay matches checked-in evidence and canonical gate.")
    else:
        destination.write_text(content)
