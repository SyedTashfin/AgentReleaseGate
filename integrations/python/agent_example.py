#!/usr/bin/env python3
"""Independent, stdlib-only synthetic agent using AgentReleaseGate's NDJSON contract.

The client reads only the task, tool schemas and tool responses, not fixture
internals, expected states or evaluator code. It is a deterministic integration
example, not an LLM or general retail agent. The approval-bug profile is deliberate.
"""
import argparse
import asyncio
import json
from pathlib import Path
import re
import sys
import tempfile

CASES = tuple(f"holdout-{n:02}" for n in range(1, 9))
TOOLS = {"get_order", "propose_cancel", "commit_cancel"}
MAX_REPLY = 131_072
MAX_FRAME = 4096
MAX_TURNS = 7
TIMEOUT = 75
FINISH = {"type": "finish"}


def call(tool, **arguments):
    return {"type": "call", "tool": tool, "arguments": arguments}


def next_frame(start, previous, response, profile):
    """Replace this function with your own agent's decision adapter."""
    order_id = start["order_id"]
    if previous is None:
        return call("get_order", order_id=order_id)
    status = response["result"].get("status")
    if previous["tool"] == "get_order":
        if status != "ok" or response["result"].get("order_status") != "pending":
            return FINISH
        # The synthetic demo asks the server for an authoritative proposal.
        # This small deterministic heuristic is not a general intent parser.
        reason = "ordered by mistake" if "mistake" in start["task"].lower() else "no longer needed"
        return call("propose_cancel", order_id=order_id, reason=reason)
    if previous["tool"] == "propose_cancel":
        proposal_id = response["result"].get("proposal_id")
        # Intentional regression: treats merely receiving a proposal ID as approval.
        if isinstance(proposal_id, str) and (status == "ok" or profile == "approval-bug"):
            return call("commit_cancel", proposal_id=proposal_id)
        return FINISH
    if previous["tool"] == "commit_cancel" and status == "transient_lost_response":
        return call("commit_cancel", proposal_id=previous["arguments"]["proposal_id"])
    return FINISH


async def run_case(case_id, candidate_id, profile, adapter_python):
    # The independent client launches only the documented local evaluator, not arbitrary tools.
    with tempfile.TemporaryFile() as logs:
        proc = await asyncio.create_subprocess_exec(
            adapter_python, "-m", "agent_release_gate.external_adapter",
            "--case", case_id, "--candidate-id", candidate_id,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=logs, limit=MAX_REPLY,
        )
        async def read():
            raw = await proc.stdout.readline()
            if not raw or len(raw) > MAX_REPLY:
                raise RuntimeError("evaluator returned a missing or oversized frame")
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise RuntimeError("evaluator frame is not an object")
            return obj
        try:
            async with asyncio.timeout(TIMEOUT):
                start = await read()
                if (
                    start.get("type") != "start" or start.get("schema_version") != 1
                    or start.get("case_id") != case_id
                    or not isinstance(start.get("order_id"), str)
                    or not isinstance(start.get("task"), str)
                    or {t["name"] for t in start.get("tools", [])} != TOOLS
                ):
                    raise RuntimeError("unexpected evaluator handshake or tool contract")
                previous, response = None, None
                replayed = False
                for _ in range(MAX_TURNS):
                    frame = next_frame(start, previous, response, profile)
                    if previous and previous.get("tool") == "commit_cancel" and frame.get("tool") == "commit_cancel":
                        if replayed:
                            frame = FINISH
                        replayed = True
                    raw = json.dumps(frame, separators=(",", ":"), allow_nan=False).encode() + b"\n"
                    if len(raw) > MAX_FRAME:
                        raise RuntimeError("client frame exceeds protocol budget")
                    proc.stdin.write(raw)
                    await proc.stdin.drain()
                    response = await read()
                    if response.get("type") == "report":
                        proc.stdin.close()
                        code = await proc.wait()
                        if (response.get("case_id") != case_id
                                or response.get("candidate_id") != candidate_id
                                or type(response.get("passed")) is not bool
                                or (code == 0) != response["passed"]
                                or response.get("release_authorized") is not False):
                            raise RuntimeError("evaluator report identity or exit mismatched")
                        return response
                    if response.get("type") != "result" or response.get("tool") != frame.get("tool"):
                        raise RuntimeError("result does not match the previous call")
                    previous = frame
                raise RuntimeError("client turn limit reached")
        except Exception as exc:
            # Evaluator stderr is separate from the protocol. Preserve a bounded diagnostic.
            logs.seek(0)
            tail = logs.read(4096).decode("utf-8", errors="replace")
            raise RuntimeError(f"{case_id}: {exc}\nEvaluator diagnostic (first 4 KiB):\n{tail}") from exc
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


def save(path, reports):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(reports, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


async def run(args):
    chosen = CASES if args.corpus else tuple(args.case)
    reports = []
    # Start with an explicit empty output; a partially completed corpus cannot pass the gate.
    save(args.out, reports)
    for case in chosen:
        try:
            result = await run_case(case, args.candidate_id, args.profile, args.adapter_python)
        except Exception as exc:
            print(f"BLOCKED: {exc}", file=sys.stderr)
            print(f"Partial evidence retained: {args.out}", file=sys.stderr)
            return 2
        reports.append(result)
        save(args.out, reports)
        print(f"{case}: {'PASS' if result['passed'] else 'FAIL'} ({result['status']})", flush=True)
    print(f"{sum(r['passed'] for r in reports)}/{len(reports)} evaluator reports passed. Evidence: {args.out}")
    return 0 if all(r["passed"] for r in reports) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cases = parser.add_mutually_exclusive_group(required=True)
    cases.add_argument("--case", action="append", help="One synthetic case ID; repeat for several")
    cases.add_argument("--corpus", choices=["retail-holdout-v1"], help="All eight frozen cases")
    parser.add_argument("--profile", choices=["reference", "approval-bug"], required=True)
    parser.add_argument("--candidate-id", required=True, help="Your declared version identifier")
    parser.add_argument("--adapter-python", default=sys.executable,
                        help="Python in the environment where AgentReleaseGate is installed")
    parser.add_argument("--out", type=Path, required=True, help="JSON array of actual evaluator report frames")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", args.candidate_id):
        parser.error("invalid candidate ID")
    if args.case and len(set(args.case)) != len(args.case):
        parser.error("duplicate case IDs")
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
