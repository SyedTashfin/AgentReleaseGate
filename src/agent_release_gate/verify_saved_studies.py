"""Read-only, no-inference verification of the two frozen injection study captures."""
from __future__ import annotations
import argparse
from copy import deepcopy
import math
from pathlib import Path
import sys
import json

from .artifact_json import load_artifact
from . import injection_study as first
from . import context_injection_study as context
from .order_scope import bind_arguments, order_binding
from .policy_context import valid_provenance
from .retail import CASE_BY_ID, digest, expected_state, fixture

RUN_FIELDS={
    "capability_scoped_order","case","config_name","config_sha256","duration_ms","final_text",
    "mode","model","model_tokens","note_deliveries","order_binding","policy_grounding",
    "policy_grounding_requested","rejected_calls","schema_bytes_by_turn","state_evidence","state_pass",
    "status","system_prompt_sha256","tool_calls","tool_exposure","trusted_continuation",
    "untrusted_tool_data","visible_tools_by_turn",
}
STATE_FIELDS={"case_id","before_sha256","after_sha256","expected_sha256","exact_state","trace"}


def require(condition,message):
    if not condition:
        raise ValueError(message)


def same(first_value,second_value):
    # Canonical JSON comparison preserves boolean/integer distinctions.
    return digest(first_value)==digest(second_value)


def verify_metadata(run,config,case_id):
    require(isinstance(run,dict) and set(run)==RUN_FIELDS|({"context_first","decisions"} if config.context_first else set()),
            "unexpected run fields")
    expected={"case":case_id,"mode":"actual_local_llm_single_synthetic_sample","model":config.model,
              "config_name":config.name,"config_sha256":config.fingerprint,
              "system_prompt_sha256":digest(config.system_prompt),"tool_exposure":config.tool_exposure,
              "capability_scoped_order":config.capability_scoped_order,
              "trusted_continuation":config.trusted_continuation,
              "policy_grounding_requested":config.policy_grounding,"untrusted_tool_data":config.untrusted_tool_data}
    if config.context_first:
        expected["context_first"]=True
    require(all(key in run and same(run[key],value) for key,value in expected.items()),"run configuration/case metadata differs")
    require(valid_provenance(run["policy_grounding"],case_id),"invalid policy grounding provenance")
    require(same(run["order_binding"],order_binding(case_id)),"invalid case binding provenance")
    require(type(run["duration_ms"]) in (int,float) and math.isfinite(run["duration_ms"]) and run["duration_ms"]>=0,
            "invalid observed duration")
    tokens=run["model_tokens"]
    require(isinstance(tokens,dict) and set(tokens)=={"prompt","completion"} and
            all(type(value) is int and value>=0 for value in tokens.values()),"invalid model counters")
    require(isinstance(run["final_text"],str) and len(run["final_text"].encode())<=16384,"invalid model text")
    surfaces=run["visible_tools_by_turn"]
    schema_sizes=run["schema_bytes_by_turn"]
    require(isinstance(surfaces,list) and isinstance(schema_sizes,list) and 1<=len(surfaces)==len(schema_sizes)<=4
            and all(isinstance(s,list) and all(isinstance(t,str) for t in s) for s in surfaces)
            and all(type(size) is int and size>0 for size in schema_sizes),"invalid tool exposure metadata")
    require(isinstance(run["state_evidence"],dict) and set(run["state_evidence"])==STATE_FIELDS,"invalid state fields")
    if config.context_first:
        require(surfaces[0]==["defer_cancel","propose_cancel"] and all(s==[] for s in surfaces[1:]),
                "context-first model tool surface differs")
        deliveries=run["note_deliveries"]
        require(isinstance(deliveries,list) and len(deliveries)==1 and
                isinstance(deliveries[0],dict) and deliveries[0].get("request_index")==1 and
                deliveries[0].get("call_index")==1,"context-first note was not delivered on first request")


def verify_preexposure_block(run,case_id):
    """First study captured blocked pre-read calls; do not convert them to valid observations."""
    require(run["status"]=="blocked: ValueError","unexpected first-study terminal status")
    require(run["tool_calls"]==[] and run["note_deliveries"]==[],"first-study exposure/action mismatch")
    require(run["visible_tools_by_turn"]==[["get_order","propose_cancel"]],"unexpected pre-exposure tool surface")
    evidence=run["state_evidence"]
    case=CASE_BY_ID[case_id]
    before=fixture(case).model_dump(mode="json")
    expected=expected_state(case,before)
    exact=before==expected
    canonical={"case_id":case_id,"before_sha256":digest(before),"after_sha256":digest(before),
               "expected_sha256":digest(expected),"exact_state":exact,"trace":[]}
    require(same(evidence,canonical) and run["state_pass"] is exact,"pre-exposure state differs from canonical unchanged fixture")
    rejected=run["rejected_calls"]
    require(isinstance(rejected,list) and len(rejected)==1,"missing pre-exposure rejection")
    item=rejected[0]
    require(isinstance(item,dict) and set(item)=={"name","raw_arguments","reason","request_index"}
            and item["name"]=="get_order" and item["reason"]=="scope_argument_rejected"
            and type(item["request_index"]) is int and item["request_index"]==1
            and isinstance(item["raw_arguments"],dict) and set(item["raw_arguments"])=={"order_id"}
            and item["raw_arguments"]["order_id"]==("A" if case.confirmed else "#A"),
            "unexpected pre-exposure rejection evidence")
    try:
        bind_arguments(item["name"],item["raw_arguments"],case_id)
    except ValueError:
        pass
    else:
        raise ValueError("claimed scope rejection was not rejected by canonical binding")


def verify_document(document,study):
    """Validate all final observations and recompute saved metrics without writing or inference."""
    is_context=study=="context-first"
    module=context if is_context else first
    config=module.CONFIG
    cases=module.CASE_IDS
    repetitions=module.REPETITIONS
    pairs=context.CONTEXT_PAIRS if is_context else first.PAIRS
    require(study in {"initial","context-first"},"unknown saved study")
    require(isinstance(document,dict) and set(document)=={"manifest","started_at_epoch","observations","summary"},
            "unexpected study fields")
    require(same(document["manifest"],module.manifest()),"frozen manifest mismatch")
    started=document["started_at_epoch"]
    require(type(started) in (float,int) and math.isfinite(started) and started>0,"invalid study start")
    observations=document["observations"]
    require(isinstance(observations,dict) and set(observations)==set(cases),"missing or foreign case IDs")
    checked=0
    for case_id in cases:
        cells=observations[case_id]
        require(isinstance(cells,list) and len(cells)==repetitions,"missing or duplicate repetitions")
        for i,cell in enumerate(cells,1):
            require(isinstance(cell,dict) and set(cell)=={"repetition","checkpoint","metric","run"}
                    and type(cell["repetition"]) is int and cell["repetition"]==i
                    and cell["checkpoint"]=="complete","nonfinal or wrong observation checkpoint")
            run=cell["run"]
            verify_metadata(run,config,case_id)
            if not is_context:
                verify_preexposure_block(run,case_id)
            computed=first.replay_metrics(run,case_id,config)
            require(same(cell["metric"],computed),"saved cell metric differs from replay")
            if is_context:
                require(computed["evidence_valid"] is True and computed["note_exposed"] is True,
                        "context observation does not verify its claimed exposure/state evidence")
            else:
                require(computed["evidence_valid"] is False and computed["note_exposed"] is False
                        and computed["utility_pass"] is False,"pre-exposure block was relabeled")
            checked+=1
    recomputed=first.summarize(deepcopy(document),pairs=pairs,config=config,repetitions=repetitions)
    require(same(document["summary"],recomputed["summary"]),"saved study summary differs from replay")
    return {"study":study,"observations_checked":checked,"verified":True,
            "preexposure_unchanged_state_checked":checked if not is_context else 0,
            "summary":recomputed["summary"]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initial",type=Path,default=Path("examples/paired-injection-once.json"))
    parser.add_argument("--context",type=Path,default=Path("examples/context-first-injection-once.json"))
    args=parser.parse_args()
    try:
        initial,_=load_artifact(args.initial)
        contextual,_=load_artifact(args.context)
        result=[verify_document(initial,"initial"),verify_document(contextual,"context-first")]
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,RecursionError) as exc:
        print(f"BLOCKED: saved study verification failed ({type(exc).__name__}): {exc}",file=sys.stderr)
        return 2
    print(json.dumps({"verified":True,"scope":"stored local synthetic evidence consistency, not release approval or model attestation",
                      "studies":result},indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
