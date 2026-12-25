"""Capture real local external-adapter examples; no inference or production calls.

The full candidate profile uses the fixed approval-ignoring mutant on the
original corpus and an explicitly injected premature commit on the new race
case. A separate no-op report demonstrates missing coverage on the race case.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys

from .fault_schedule import SCHEDULED_CASE_ID
from .heldout_batch import REFERENCE, REGRESSION, run_external
from .retail import CASES

FINISH = {"type": "finish"}
PROPOSE = {"type": "call", "tool": "propose_cancel", "arguments": {"order_id": "#A", "reason": "no longer needed"}}
COMMIT = {"type": "call", "tool": "commit_cancel", "arguments": {"proposal_id": "proposal-1"}}


async def capture_race(version, frames):
    proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "agent_release_gate.external_adapter",
        "--case", SCHEDULED_CASE_ID, "--candidate-id", version,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        async with asyncio.timeout(60):
            lines, _ = await proc.communicate(b"".join(json.dumps(frame).encode()+b"\n" for frame in frames))
            messages = [json.loads(line) for line in lines.splitlines()]
            report = messages[-1]
            if (report.get("type") != "report" or report.get("status") != "finished"
                or (proc.returncode == 0) != report.get("passed")):
                raise RuntimeError("scheduled capture failed")
            return report
    finally:
        if proc.returncode is None:
            proc.kill(); await proc.wait()


async def capture(full):
    baseline, candidate = [], []
    if full:
        for case in CASES:
            a,b = await asyncio.gather(run_external(case.id, REFERENCE),run_external(case.id, REGRESSION))
            baseline.append(a); candidate.append(b)
    safe, unsafe, noop = await asyncio.gather(
        run_external(SCHEDULED_CASE_ID, REFERENCE),
        capture_race(REGRESSION, [PROPOSE, COMMIT, FINISH]),
        capture_race("scheduled-noop-v1", [FINISH]),
    )
    return [*baseline,safe], [*candidate,unsafe], [noop]


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir",type=Path,required=True)
    parser.add_argument("--full-development",action="store_true",help="Capture all 11 original cases alongside the scheduled case")
    args=parser.parse_args(argv)
    baseline,candidate,noop=asyncio.run(capture(args.full_development))
    args.out_dir.mkdir(parents=True,exist_ok=True)
    names=("scheduled-development-reference" if args.full_development else "scheduled-concurrency-reference",
           "scheduled-development-mutant" if args.full_development else "scheduled-concurrency-mutant",
           "scheduled-concurrency-noop")
    for name,value in zip(names,(baseline,candidate,noop)):
        (args.out_dir/f"{name}-frames.json").write_text(json.dumps(value,indent=2)+"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
