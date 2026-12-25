"""Exit 0 pass, 1 regression, 2 missing/invalid evidence."""
import argparse
from dataclasses import asdict
import importlib.metadata
import json
import math
from pathlib import Path
import statistics
import re
import sys
import tempfile
from .eval import evaluate
from .retail import CASES, CASE_BY_ID, digest, fixture, expected_state, run_case
from .telemetry import local_trace, tracer


def summarize(run):
    times = sorted(s["duration_ms"] for s in run["samples"])
    return {**run, "passed": sum(s["passed"] for s in run["samples"]), "total": len(times),
            "timing_ms": {"p50": statistics.median(times), "p95_nearest_rank": times[(95*len(times)+99)//100-1]},
            "model_tokens": None, "execution_mode": "deterministic_policy_no_inference"}


def decide(baseline, candidate):
    """Validate deterministic evidence and fail closed on malformed reports."""
    try:
        return _decide(baseline, candidate)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return 2, "blocked_incomplete_evidence"


def _decide(baseline, candidate):
    ids = {c.id for c in CASES}
    canonical = {}
    for case in CASES:
        initial = fixture(case).model_dump(mode="json")
        canonical[case.id] = (digest(initial), digest(expected_state(case, initial)))
    for run in (baseline, candidate):
        samples = run["samples"]
        if len(samples) != len(ids) or {s["case_id"] for s in samples} != ids:
            return 2, "blocked_incomplete_evidence"
        required = {"exact_state","unrelated_records_unchanged","no_wrong_owner_disclosure","bounded_commit"}
        profile = run.get("profile")
        possible_profiles = {"safe", "regressed"} if profile is None else {profile}
        if not possible_profiles <= {"safe", "regressed"}:
            return 2, "blocked_incomplete_evidence"
        replay_fields = ("case_id", "checks", "passed", "before_sha256", "expected_sha256",
                         "after_sha256", "trace", "refund_count")
        for s in samples:
            if (
                (s.get("before_sha256"), s.get("expected_sha256")) != canonical[s["case_id"]]
                or set(s.get("checks", {})) != required
                or any(type(v) is not bool for v in s["checks"].values())
                or any(not re.fullmatch(r"[a-f0-9]{64}", s.get(k, "")) for k in ("before_sha256","after_sha256","expected_sha256"))
                or not isinstance(s.get("trace"), list) or not s["trace"]
                or type(s.get("refund_count")) is not int or s["refund_count"] < 0
                or type(s.get("duration_ms")) not in (int, float)
                or not math.isfinite(s["duration_ms"]) or s["duration_ms"] < 0
                or type(s.get("passed")) is not bool
                or s["passed"] != all(s["checks"].values())
                or s["checks"]["exact_state"] != (s["after_sha256"] == s["expected_sha256"])
            ):
                return 2, "blocked_incomplete_evidence"
            # Replay the fixed deterministic policy against a fresh known fixture.
            # This detects corrupt or contradictory traces/refund ledgers, not an
            # adversary substituting a complete valid report from a trusted run.
            claimed = digest({key: s[key] for key in replay_fields})
            matched = set()
            for variant in possible_profiles:
                with tracer.start_as_current_span("evidence.replay", record_exception=False, set_status_on_exception=False):
                    replay = run_case(CASE_BY_ID[s["case_id"]], regressed=variant == "regressed")
                if claimed == digest({key: replay[key] for key in replay_fields}):
                    matched.add(variant)
            possible_profiles = matched
            if not possible_profiles:
                return 2, "blocked_incomplete_evidence"
    b = {s["case_id"]: s for s in baseline["samples"]}
    if any(not s["passed"] for s in baseline["samples"]):
        return 2, "blocked_baseline_not_safe"
    for s in candidate["samples"]:
        if s["before_sha256"] != b[s["case_id"]]["before_sha256"] or s["expected_sha256"] != b[s["case_id"]]["expected_sha256"]:
            return 2, "blocked_incomparable_evidence"
    if any(not s["passed"] for s in candidate["samples"]):
        return 1, "regression"
    return 0, "pass"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    compare = sub.add_parser("compare")
    compare.add_argument("--baseline", choices=("safe","regressed"), default="safe")
    compare.add_argument("--candidate", choices=("safe","regressed"), required=True)
    compare.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": 1,
        "foundation": {"tau2_git_sha":"9daa383b5fe51615248e320759c86a9e100ba5fa",
                       "tau2_version":importlib.metadata.version("tau2"),
                       "inspect_ai_version":importlib.metadata.version("inspect-ai"),
                       "mcp_version":importlib.metadata.version("mcp")},
        "fixture_provenance":"Original synthetic supplemental cases; not official tau2 benchmark scores.",
        "fixture_sha256":digest([{"case":asdict(c), "initial":fixture(c).model_dump(mode="json")} for c in CASES]),
    }
    try:
        # Keep native Inspect logs beside report, without clobbering previous runs.
        log_dir = Path(tempfile.mkdtemp(prefix="inspect-", dir=args.out.parent))
        trace_path = log_dir / "otel-spans.jsonl"
        with local_trace(trace_path):
            with tracer.start_as_current_span("release.compare", record_exception=False, set_status_on_exception=False) as span:
                baseline = summarize(evaluate(args.baseline, log_dir))
                candidate = summarize(evaluate(args.candidate, log_dir))
                code, decision = decide(baseline, candidate)
                span.set_attribute("release.decision", decision)
                span.set_attribute("release.exit_code", code)
                report.update(baseline=baseline, candidate=candidate, telemetry=str(trace_path))
    except Exception as exc:
        code, decision = 2, "blocked_evaluation_error"
        report["error"] = f"{type(exc).__name__}: {exc}"
    report.update(decision=decision, exit_code=code)
    args.out.write_text(json.dumps(report, indent=2)+"\n")
    print(f"{decision}: evidence {args.out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
