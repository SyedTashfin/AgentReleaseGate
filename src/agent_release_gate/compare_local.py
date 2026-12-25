"""One controlled actual-model comparison; not a statistical benchmark or production approval."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import sys
from .local_probe import AgentConfig, probe
from .policy_context import valid_provenance


def verdict(baseline, candidate):
    for run in (baseline,candidate):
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
        result = await probe(config.model,case,config.system_prompt,config.tool_exposure,config.policy_grounding)
        runs.append({**result,"config_name":config.name,"config_sha256":config.fingerprint,
                     "policy_grounding_requested":config.policy_grounding})
    code, decision = verdict(*runs)
    return code, {"schema_version":1,"mode":"exploratory_paired_actual_local_model",
                  "case":case,"samples_per_config":1,"decision":decision,
                  "exit_code":code,"release_authorized":False,
                  "baseline":runs[0],"candidate":runs[1]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-config",required=True,type=Path)
    parser.add_argument("--candidate-config",required=True,type=Path)
    parser.add_argument("--case",default="approved-card",choices=["approved-card","missing-confirmation"])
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
