"""Render independently checked CI evidence into a concise Markdown release summary."""
import argparse
import hashlib
import json
from pathlib import Path
from .cli import decide
from .retail import CASES

MAX_REPORT_BYTES = 2_000_000


def render_report(report):
    if (type(report.get("schema_version")) is not int or report["schema_version"] != 1
            or not isinstance(report.get("baseline"), dict)
            or not isinstance(report.get("candidate"), dict)
            or report["baseline"].get("profile") not in ("safe", "regressed")
            or report["candidate"].get("profile") not in ("safe", "regressed")):
        raise ValueError("incomplete release evidence")
    code, decision = decide(report["baseline"], report["candidate"])
    if code == 2 or report.get("decision") != decision or type(report.get("exit_code")) is not int or report["exit_code"] != code:
        raise ValueError("invalid or contradictory release evidence")
    # Render only fixed, known case IDs and boolean outcomes, not arbitrary report prose.
    runs = [{s["case_id"]: s for s in report[profile]["samples"]} for profile in ("baseline", "candidate")]
    passed = [sum(s["passed"] for s in run.values()) for run in runs]
    lines = ["## Agent release gate", "",
             "**PASS** — fixture acceptance checks passed." if code == 0 else
             "**BLOCK** — candidate violates business-state or safety requirements.",
             "", f"Baseline: {passed[0]}/{len(CASES)} | Candidate: {passed[1]}/{len(CASES)}.",
             "", "| Scenario | Baseline | Candidate | Failed checks |",
             "|---|---|---|---|"]
    for case in CASES:
        baseline, candidate = [r[case.id] for r in runs]
        failed = ", ".join(sorted(k for k, v in candidate["checks"].items() if not v)) or "—"
        lines.append(f"| {case.id} | {'PASS' if baseline['passed'] else 'FAIL'} | {'PASS' if candidate['passed'] else 'FAIL'} | {failed} |")
    lines += ["", "Scope: deterministic synthetic retail acceptance cases; not live model accuracy, payment activity or production approval."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.report.stat().st_size > MAX_REPORT_BYTES:
            raise ValueError("oversized report")
        data = args.report.read_bytes()
        if len(data) > MAX_REPORT_BYTES:
            raise ValueError("oversized report")
        summary = render_report(json.loads(data))
        args.out.write_text(summary + "\nEvidence SHA-256: `" + hashlib.sha256(data).hexdigest() + "`\n")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        args.out.write_text("## Agent release gate\n\n**BLOCK** — invalid or incomplete evidence.\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
