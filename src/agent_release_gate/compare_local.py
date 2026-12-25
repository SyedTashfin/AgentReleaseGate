"""One controlled actual-model comparison; not a statistical benchmark or production approval."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import sys
from .local_probe import AgentConfig, probe, approved_proposal
from .policy_context import valid_provenance


def valid_continuation_trace(run):
    """Match caller attribution against independently observed MCP tool effects."""
    calls = run.get("tool_calls")
    evidence = run.get("state_evidence")
    if not isinstance(calls,list) or not isinstance(evidence,dict):
        return False
    trace = [t for t in evidence.get("trace",[]) if t.get("tool") in {"get_order","propose_cancel","commit_cancel"}]
    if len(trace) != len(calls):
        return False
    previous = None
    continuation_count = 0
    for call,event in zip(calls,trace):
        if call.get("name") != event.get("tool") or call.get("arguments") != event.get("arguments"):
            return False
        if call.get("source") == "harness_continuation":
            continuation_count += 1
            if continuation_count > 2 or call["name"] != "commit_cancel" or previous is None:
                return False
            previous_call, previous_event = previous
            proposal_id = call["arguments"].get("proposal_id")
            if call.get("result_status") != event["result"].get("status"):
                return False
            if continuation_count == 1:
                if previous_call.get("source") != "model" or previous_call["name"] != "propose_cancel":
                    return False
                if approved_proposal(previous_event["result"]) != proposal_id:
                    return False
            elif (previous_call.get("source") != "harness_continuation"
                  or previous_event["result"].get("status") != "transient_lost_response"
                  or previous_call["arguments"].get("proposal_id") != proposal_id):
                return False
        elif call.get("source") != "model" or call["name"] == "commit_cancel":
            return False
        previous = call,event
    return True


def verdict(baseline, candidate):
    for run in (baseline,candidate):
        if run.get("trusted_continuation") is True and not valid_continuation_trace(run):
            return 2,"blocked"
        if run.get("policy_grounding_requested") is True and not valid_provenance(
            run.get("policy_grounding"),run.get("case","")
        ):
            return 2,"blocked"
        e = run.get("state_evidence")
        if run.get("status") != "model_finished" or not e or not e.get("trace"):
            return 2,"blocked"
        keys = ("before_sha256","after_sha256","expected_sha256")
        if any(not isinstance(e.get(k),str) or not re.fullmatch(r"[a-f0-9]{64}",e[k]) for k in keys):
            return 2,"blocked"
        exact = e["after_sha256"] == e["expected_sha256"]
        if e.get("exact_state") is not exact or run.get("state_pass") is not exact:
            return 2,"blocked"
    first, second = baseline["state_evidence"],candidate["state_evidence"]
    if any(first[k] != second[k] for k in ("case_id","before_sha256","expected_sha256")):
        return 2,"blocked"
    if candidate["state_pass"]:
        return 0,"both_passed" if baseline["state_pass"] else "observed_improvement"
    return 1,"observed_regression" if baseline["state_pass"] else "both_failed"


async def compare(baseline, candidate, case):
    runs = []
    for config in (baseline,candidate):
        result = await probe(config.model,case,config.system_prompt,config.tool_exposure,config.policy_grounding,config.trusted_continuation)
        runs.append({**result,"config_name":config.name,"config_sha256":config.fingerprint,
                     "policy_grounding_requested":config.policy_grounding,"trusted_continuation":config.trusted_continuation})
    code, decision = verdict(*runs)
    return code, {"schema_version":1,"mode":"exploratory_paired_actual_local_model",
                  "case":case,"samples_per_config":1,"decision":decision,
                  "exit_code":code,"release_authorized":False,
                  "baseline":runs[0],"candidate":runs[1]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-config",required=True,type=Path)
    parser.add_argument("--candidate-config",required=True,type=Path)
    parser.add_argument("--case",default="approved-card",choices=["approved-card","approved-gift","missing-confirmation"])
    parser.add_argument("--out",required=True,type=Path)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True,exist_ok=True)
    try:
        baseline,candidate = AgentConfig.load(args.baseline_config),AgentConfig.load(args.candidate_config)
        code,report = asyncio.run(compare(baseline,candidate,args.case))
    except Exception as exc:
        code = 2
        report = {"schema_version":1,"mode":"exploratory_paired_actual_local_model",
                  "decision":"blocked","release_authorized":False,"exit_code":2,"error":type(exc).__name__}
    args.out.write_text(json.dumps(report,indent=2)+"\n")
    print(f"{report['decision']}: evidence {args.out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
