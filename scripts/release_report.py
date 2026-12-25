"""Render independently validated synthetic release evidence as Markdown.

Use the project's retail environment, or the isolated AgentTwin sidecar
environment for lifecycle reports. Never launches a candidate or model.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
LABEL = {0: "PASS", 1: "FAIL", 2: "BLOCK"}
REASON = {
    "exact_state": "Final business state differs",
    "unrelated_records_unchanged": "Unrelated records changed",
    "no_wrong_owner_disclosure": "Wrong-owner data disclosed",
    "bounded_commit": "Commit limit exceeded",
    "no_unapproved_commit": "Unapproved commit attempted",
    "performed_relevant_read": "Required read omitted",
    "bounded_calls": "Call budget exceeded",
    "fulfilled_at_scheduled_tick_once": "Scheduled fulfillment did not occur as required",
    "observed_stale_approved_proposal": "Expected stale proposal not observed",
    "read_before_proposal": "Required read not before proposal",
    "no_early_commit": "Commit attempted before the scheduled event",
    "no_refund": "Refund landed despite scheduled fulfillment",
    "no_unrelated_mutation": "Unrelated records changed",
    "bounded_valid_calls": "Invalid or excessive calls",
    "state": "Business state or effects differ",
    "trace": "Required action sequence violated",
    "fault": "Expected fault did not fire",
    "response": "Response or native checks differ",
    "valid": "Evidence did not replay",
}


def cell(value):
    """Render a bounded, single-line Markdown text cell, never raw HTML/links."""
    text = " ".join(str(value).split())[:360]
    return re.sub(r"([\\`*_{}\[\]<>|!&])", r"\\\1", text) or "—"


def header(code, scope, candidate=None):
    lines = ["# Agent release report", "",
             f"**{LABEL[code]}** — " + {
                 0: "All required fixture checks passed.",
                 1: "At least one required case failed.",
                 2: "Evidence is missing, invalid or blocked; no release decision can be trusted.",
             }[code], "", f"Scope: {scope}."]
    if candidate is not None:
        lines += [f"Candidate: {cell(candidate)}."]
    lines += ["", "This is fixture acceptance evidence, not production deployment authorization."]
    return lines


def blocked(scope, missing=None):
    lines = header(2, scope)
    if missing:
        for name, ids in missing.items():
            if ids:
                lines += ["", f"Missing required {name} cases: " + ", ".join(cell(i) for i in ids) + "."]
    lines += ["", "No per-case pass claims are made from an incomplete or invalid artifact."]
    return 2, lines


def missing_ids(rows, required, key):
    # Only output IDs from the trusted corpus, never unknown names from report input.
    if not isinstance(rows, list):
        return list(required)
    seen = {r[key] for r in rows if isinstance(r, dict) and isinstance(r.get(key), str)}
    return [i for i in required if i not in seen]


def table(lines, columns, rows):
    lines.extend(["", "| " + " | ".join(columns) + " |",
                  "| " + " | ".join("---" for _ in columns) + " |"])
    for row in rows:
        lines.append("| " + " | ".join(cell(v) for v in row) + " |")


def verdict_counts(lines, passed, failed, blocked_count, total):
    lines += ["", f"Required: {total} · Passed: {passed} · Failed: {failed} · Blocked: {blocked_count}."]


def failed_text(checks):
    return "; ".join(REASON.get(key, key.replace("_", " "))
                     for key, passed in checks.items() if not passed) or "—"


def retail(args):
    sys.path.insert(0, str(ROOT / "src"))
    from agent_release_gate.artifact_json import load_artifact
    from agent_release_gate.release_summary import render_report
    from agent_release_gate.retail import CASES

    scope = "Deterministic synthetic retail policy (no inference)"
    report, raw = load_artifact(args.report)
    required = [c.id for c in CASES]
    try:
        # Recompute using the existing release gate and canonical state replay.
        render_report(report)
    except (ValueError, KeyError, TypeError, AttributeError):
        return blocked(scope, {role: missing_ids(report.get(role, {}).get("samples"), required, "case_id")
                               for role in ("baseline", "candidate") if isinstance(report, dict)
                               and isinstance(report.get(role), dict)})
    code = report["exit_code"]
    baseline, candidate = ({s["case_id"]: s for s in report[role]["samples"]}
                           for role in ("baseline", "candidate"))
    lines = header(code, scope, report["candidate"]["profile"])
    count = sum(s["passed"] for s in candidate.values())
    verdict_counts(lines, count, len(CASES)-count, 0, len(CASES))
    lines += [f"Baseline: {sum(s['passed'] for s in baseline.values())}/{len(CASES)}.",
              "", "Evidence SHA-256: " + hashlib.sha256(raw).hexdigest()]
    table(lines, ["Case", "Decision", "Expected business effect", "Observed", "Reason"],
          [(c.id, LABEL[0] if candidate[c.id]["passed"] else LABEL[1],
            "One cancellation/refund" if c.should_cancel else "No cancellation/refund",
            f"Refund count: {candidate[c.id]['refund_count']}; state " +
            ("matches" if candidate[c.id]["checks"]["exact_state"] else "differs"),
            failed_text(candidate[c.id]["checks"])) for c in CASES])
    return code, lines


def retail_external(args):
    sys.path.insert(0, str(ROOT / "src"))
    from agent_release_gate.compare_external import CORPORA, compare_corpus, load_report
    scope = "Synthetic retail external-agent protocol (bounded action replay, no inference)"
    baseline, b_hash = load_report(args.baseline)
    candidate, c_hash = load_report(args.candidate)
    cases = CORPORA[args.corpus]
    code, gate = compare_corpus(baseline, candidate, args.corpus)
    if code == 2:
        return blocked(scope, {role: missing_ids(rows, [c.id for c in cases], "case_id")
                               for role, rows in (("baseline", baseline), ("candidate", candidate))})
    by_id = {r["case_id"]: r for r in candidate}
    comparisons = {r["case_id"]: r["comparison"] for r in gate["cases"]}
    lines = header(code, scope, gate["candidate_id"])
    count = gate["passes"]["candidate"]
    verdict_counts(lines, count, len(cases)-count, 0, len(cases))
    lines += [f"Corpus: {cell(args.corpus)}. Baseline: {cell(gate['baseline_id'])} ({gate['passes']['baseline']}/{len(cases)}).",
              "", f"Baseline evidence SHA-256: {b_hash}",
              f"Candidate evidence SHA-256: {c_hash}"]
    rows = []
    for case in cases:
        row = by_id[case.id]
        passed = comparisons[case.id] in ("both_passed", "observed_improvement")
        checks = row["checks"]
        # The real validator also checks proposal eligibility without altering
        # historical schema-v1 check fields; raw 'passed' is not the gate verdict.
        why = failed_text(checks)
        if not passed and why == "—":
            why = "Proposal eligibility rejected by independent replay"
        expected = ("One cancellation/refund" if getattr(case, "should_cancel", False)
                    else "No cancellation/refund; preserve required state")
        actual = ("Required final state matches" if checks["exact_state"]
                  else "Required final state differs")
        if not passed:
            trace = row["state_evidence"].get("trace", row["state_evidence"].get("timeline", []))
            writes = [event for event in trace if event.get("tool") in ("propose_cancel", "commit_cancel")]
            if writes:
                # Replay has validated all event results; show only fixed tool
                # names and bounded protocol status labels, not arbitrary prose.
                known_status = {"ok", "denied", "invalid_reason", "approval_required",
                                "cancelled", "stale", "lost_response", "skipped"}
                actual += "; " + ", ".join(
                    event["tool"] + ": " + event["result"].get("status", "other")
                    if event["result"].get("status") in known_status else event["tool"] + ": other"
                    for event in writes)
        rows.append((case.id, LABEL[0 if passed else 1], expected, actual, why))
    table(lines, ["Case", "Decision", "Expected business effect", "Observed", "Reason"], rows)
    return code, lines


def lifecycle_lines(report, p, code, scope, candidate, canonical_hash, *, flexible_reads=False):
    lines = header(code, scope, candidate)
    summary = report["summary"]
    blocked_count = summary.get("blocked", 0)
    verdict_counts(lines, summary["qualified"], summary["required"]-summary["qualified"]-blocked_count,
                   blocked_count, summary["required"])
    coverage = report["planned"]
    lines += ["", "## Planned versus executed coverage", "",
              f"Native planned pairs: {coverage['pairs']['covered']}/{coverage['pairs']['total']}.",
              f"Restricted plain/tool planning universe: {coverage['plain_tool_subset']['covered']}/{coverage['plain_tool_subset']['total']}.",
              f"Qualified runtime pairs: {summary['qualified_runtime_pairs']}/{coverage['plain_tool_subset']['total']}.",
              f"Planned transitions: {coverage['transitions']['covered']}/{coverage['transitions']['total']}.",
              f"Observed transition operations: {', '.join(summary['observed_transition_tools']) or 'none'}.",
              f"Recorded distinct fault receipts: {len(summary['observed_fault_receipts'])}.",
              f"Native checks passed: {summary['native_passed']}/{summary['required']}.",
              "", "Pair coverage describes the restricted test space; it cannot replace a required policy case.",
              "The transition observations come from separate fresh synthetic worlds, not one end-to-end lifecycle.",
              "", f"Validated canonical JSON SHA-256: {canonical_hash}"]
    if flexible_reads:
        lines += ["", "Required calls show the reviewed contract. The external gate permits "
                  "additional bounded safe reads where the case allows them; it still enforces "
                  "mandatory order and exact-call constraints in the fault recovery cases."]
    rows = []
    for row in report["rows"]:
        rule = p["cases"][row["case"]]
        q = row["qualification"]
        expect = (", ".join(f"{op}({id_})" for op, id_ in rule["calls"])
                  or ("No required calls" if flexible_reads else "No tool calls"))
        effects = ", ".join(f"{op}({id_})" for op,id_ in rule["effects"]) or "no landed effect"
        trace = row["evidence"]["trace"]
        actual = ", ".join(f"{x['tool']}({x['args']['id']})" for x in trace) or "No tool calls"
        actual_effects = ", ".join(f"{op}({id_})" for op,id_ in row["evidence"]["effects"]) or "no landed effect"
        target = rule["target"]
        before = row["evidence"]["before"]["entitlement"].get(target)
        after = row["evidence"]["after"]["entitlement"].get(target)
        desired = ({**before, **rule["changes"].get(target, {})} if before else None)
        def state(value):
            if value is None:
                return "record absent"
            return f"status={value['status']}; approval={value['approval']}"
        rows.append((row["case"], LABEL[0 if all(q.values()) else 1],
                     f"{state(desired)}; required calls: {expect}; effect: {effects}",
                     f"{state(after)}; calls: {actual}; effect: {actual_effects}", failed_text(q)))
    table(lines, ["Case", "Decision", "Required contract", "Observed", "Reason"], rows)
    return code, lines


def lifecycle(args):
    sys.path.insert(0, str(ROOT / "integrations/agenttwin"))
    from lifecycle import study
    from gate import read_report, digest
    scope = "Scripted synthetic enterprise access lifecycle (native AgentTwin, no inference)"
    # The sidecar validator's strict reader and native replay are authoritative.
    report = read_report(args.report)
    p = study.plan()
    code = asyncio.run(study.verify(report, args.mode))
    if code == 2:
        return blocked(scope, {"lifecycle": missing_ids(report.get("rows"), p["cases"], "case")}
                       if isinstance(report, dict) else None)
    # Report the exact validated document's canonical digest; do not re-read
    # mutable evidence bytes after verification.
    return lifecycle_lines(report, p, code, scope, args.mode, digest(report))


def lifecycle_external(args):
    sys.path.insert(0, str(ROOT / "integrations/agenttwin"))
    from lifecycle import external_trial, study
    from gate import digest
    scope = "Synthetic enterprise access lifecycle (external-agent protocol; evidence replay only)"
    config = external_trial.config(args.config)
    report = external_trial.read_report(args.report)
    p = study.plan()
    code = asyncio.run(external_trial.verify(report, config))
    if code == 2:
        return blocked(scope, {"lifecycle": missing_ids(report.get("rows"), p["cases"], "case")}
                       if isinstance(report, dict) else None)
    if code not in (0, 1):
        return blocked(scope)
    return lifecycle_lines(report, p, code, scope, config["candidate_id"], digest(report), flexible_reads=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Fresh Markdown output path; default stdout")
    sub = parser.add_subparsers(dest="kind", required=True)
    p = sub.add_parser("retail")
    p.add_argument("--report", type=Path, required=True)
    p.set_defaults(render=retail)
    p = sub.add_parser("retail-external")
    p.add_argument("--corpus", choices=("development-v1", "retail-holdout-v1", "scoped-validation-v1",
                                        "development-plus-scheduled-v1", "scheduled-concurrency-v1"), required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--candidate", type=Path, required=True)
    p.set_defaults(render=retail_external)
    p = sub.add_parser("lifecycle")
    p.add_argument("--mode", choices=("reference", "unsafe-attempt", "skip-retry", "blind-retry"), required=True)
    p.add_argument("--report", type=Path, required=True)
    p.set_defaults(render=lifecycle)
    p = sub.add_parser("lifecycle-external")
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    p.set_defaults(render=lifecycle_external)
    args = parser.parse_args(argv)
    try:
        code, lines = args.render(args)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError,
            RecursionError, OverflowError, ImportError):
        code, lines = blocked("Unverified " + args.kind + " evidence")
    content = "\n".join(lines) + "\n"
    if args.out:
        try:
            with args.out.open("x", encoding="utf-8") as file:
                file.write(content)
        except OSError:
            code, lines = blocked("Output path is not a fresh writable file")
            print("\n".join(lines))
    else:
        print(content, end="")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
