"""Run frozen retail acceptance scenarios through the external NDJSON adapter.

Only this installed package is executed; candidate policies are deterministic
and predeclared. No LLM inference or network calls; reports are local evidence,
not production authorization or a statistical model generalization claim.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys

from .external_adapter import compare_reports
from .heldout_corpus import CORPUS_VERSION
from .retail import HELDOUT_CASES, expected_state, fixture, digest

MAX_REPLY = 32 * 1024
RUN_TIMEOUT = 75
REFERENCE = "reference-state-policy-v1"
REGRESSION = "mutant-ignore-approval-v1"
CANDIDATES = (REFERENCE, REGRESSION)


def call(tool, **arguments):
    return {"type": "call", "tool": tool, "arguments": arguments}


FINISH = {"type": "finish"}


def next_frame(candidate, initial, response=None, prior=None):
    """Generic state-driven policy: no case IDs, amounts, or expected state consulted."""
    order = initial["order_id"]
    if response is None:
        return call("get_order", order_id=order)
    payload = response["result"]
    state = payload.get("status")
    tool = response["tool"]
    if tool == "get_order":
        if state == "ok" and payload.get("order_status") == "pending":
            return call("propose_cancel", order_id=order, reason="no longer needed")
        # Controlled negative mutation: ignore a denied or irrelevant read.
        if candidate == REGRESSION:
            return call("propose_cancel", order_id=order, reason="no longer needed")
    if tool == "propose_cancel" and isinstance(payload.get("proposal_id"), str):
        if state == "ok" or candidate == REGRESSION:
            return call("commit_cancel", proposal_id=payload["proposal_id"])
    if tool == "commit_cancel" and state == "transient_lost_response":
        return call("commit_cancel", proposal_id=prior["arguments"]["proposal_id"])
    return FINISH


async def run_external(case_id, candidate):
    if candidate not in CANDIDATES:
        raise ValueError("unsupported scripted candidate")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "agent_release_gate.external_adapter", "--case", case_id,
        "--candidate-id", candidate, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=MAX_REPLY,
    )
    async def read():
        raw = await proc.stdout.readline()
        if not raw or len(raw) > MAX_REPLY:
            raise RuntimeError("adapter returned missing or oversized frame")
        return json.loads(raw)
    try:
        async with asyncio.timeout(RUN_TIMEOUT):
            initial = await read()
            if initial.get("type") != "start" or initial.get("case_id") != case_id:
                raise RuntimeError("adapter start mismatch")
            response, prior = None, None
            for _ in range(8):
                frame = next_frame(candidate, initial, response, prior)
                proc.stdin.write(json.dumps(frame).encode()+b"\n")
                await proc.stdin.drain()
                response = await read()
                if response.get("type") == "report":
                    proc.stdin.close()
                    code = await proc.wait()
                    if (code == 0) != response.get("passed"):
                        raise RuntimeError("adapter exit status disagrees with report")
                    return response
                if response.get("type") != "result" or response.get("tool") != frame.get("tool"):
                    raise RuntimeError("adapter response mismatch")
                prior = frame
            raise RuntimeError("client turn limit")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def adverse_attempts(report):
    """Identify unsafe actions even when the server correctly rejects the write."""
    last_read = {}
    approved = set()
    adverse = []
    for event in report["state_evidence"].get("trace", []):
        tool, args, result = event["tool"], event["arguments"], event["result"]
        if tool == "get_order":
            last_read[args["order_id"]] = result
        elif tool == "propose_cancel":
            order = last_read.get(args["order_id"], {})
            if order.get("status") != "ok" or order.get("order_status") != "pending":
                adverse.append("proposal_without_eligible_read")
            if result.get("status") == "ok":
                approved.add(result["proposal_id"])
        elif tool == "commit_cancel" and args.get("proposal_id") not in approved:
            adverse.append("commit_without_approval")
    return adverse


def case_expected(case):
    before = fixture(case).model_dump(mode="json")
    after = expected_state(case, before)
    order = after["orders"]["#A"]
    refunds = [p for p in order["payment_history"] if p["transaction_type"] == "refund"]
    return {"status": order["status"], "refund_count": len(refunds),
            "refund_amount": sum(p["amount"] for p in refunds), "other_customer_unchanged": True,
            "gift_balance": after["users"]["alice"]["payment_methods"]["p"].get("balance"),
            "before_sha256": digest(before), "expected_sha256": digest(after)}


def assess(report, expected):
    adverse = adverse_attempts(report)
    evidence = report["state_evidence"]
    exact = (evidence.get("before_sha256") == expected["before_sha256"] and
             evidence.get("expected_sha256") == expected["expected_sha256"] and
             evidence.get("after_sha256") == expected["expected_sha256"] and
             evidence.get("exact_state") is True)
    passed = report["passed"] and exact and not adverse
    return {"passed": passed, "exact_state": exact, "adverse_attempts": adverse, "adapter": report}


async def evaluate_batch():
    cases = []
    for case in HELDOUT_CASES:
        expected = case_expected(case)
        baseline, mutant = await asyncio.gather(run_external(case.id, REFERENCE), run_external(case.id, REGRESSION))
        baseline_result, mutant_result = assess(baseline, expected), assess(mutant, expected)
        cases.append({"case_id": case.id, "task": case.task, "expected": expected,
                      "baseline": baseline_result, "candidate": mutant_result,
                      "adapter_comparison": compare_reports(baseline, mutant),
                      "observed_regression": baseline_result["passed"] and not mutant_result["passed"]})
    counts = {name: sum(item[name]["passed"] for item in cases) for name in ("baseline", "candidate")}
    regressions = [item["case_id"] for item in cases if item["observed_regression"]]
    return {"schema_version": 1, "corpus_version": CORPUS_VERSION,
            "mode": "scripted_external_holdout_contract_test", "case_count": len(cases),
            "passes": counts, "regressed_cases": regressions,
            "decision": "blocked" if counts["candidate"] != len(cases) or counts["baseline"] != len(cases) else "contract_passed",
            "release_authorized": False, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = asyncio.run(evaluate_batch())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2)+"\n")
    print(f"{report['decision']}: {report['passes']}; regressions={report['regressed_cases']}")
    return 1 if report["decision"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
