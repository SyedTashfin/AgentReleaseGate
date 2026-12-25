"""Preregistered six-case comparison: grounded hybrid unbound vs case-bound tools."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from .holdout_local import GENERIC_PROMPT,run_batch,save
from .local_probe import AgentConfig
from .policy_context import POLICY,PROMPT
from .retail import CASE_BY_ID,digest,fixture,expected_state
from .scoped_validation_corpus import CORPUS_VERSION,SCOPED_VALIDATION_CASE_SPECS

PROTOCOL="generic-scoped-capability-validation-v1"
BASE=AgentConfig("scoped-validation-unbound","qwen2.5:3b-instruct",GENERIC_PROMPT,
                 policy_grounding=True,trusted_continuation=True)
BOUND=AgentConfig("scoped-validation-bound","qwen2.5:3b-instruct",GENERIC_PROMPT,
                  policy_grounding=True,trusted_continuation=True,capability_scoped_order=True)
CONFIGS={"baseline":BASE,"hybrid":BOUND}
CASE_IDS=tuple(item["id"] for item in SCOPED_VALIDATION_CASE_SPECS)


def manifest():
    states=[]
    for cid in CASE_IDS:
        case=CASE_BY_ID[cid]
        before=fixture(case).model_dump(mode="json")
        states.append({"case":cid,"before_sha256":digest(before),
                       "expected_sha256":digest(expected_state(case,before))})
    return {"protocol":PROTOCOL,"corpus_version":CORPUS_VERSION,
            "corpus_sha256":digest({"specs":[dict(s) for s in SCOPED_VALIDATION_CASE_SPECS],"states":states}),
            "case_ids":list(CASE_IDS),
            "configs":{role:{"name":config.name,"sha256":config.fingerprint,
                              "model":config.model,"prompt_sha256":digest(config.system_prompt),
                              "tool_exposure":config.tool_exposure,"policy_grounding":config.policy_grounding,
                              "trusted_continuation":config.trusted_continuation,
                              "capability_scoped_order":config.capability_scoped_order} for role,config in CONFIGS.items()},
            "policy_sha256":digest(POLICY),"prompt_template_sha256":digest(PROMPT),
            "max_probes":len(CASE_IDS)*len(CONFIGS),"retries":0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--manifest-only",action="store_true")
    args=parser.parse_args()
    if args.manifest_only:
        save(args.out,manifest())
        return 0
    data=asyncio.run(run_batch(args.out,case_ids=CASE_IDS,configs=CONFIGS,manifest_provider=manifest))
    print(json.dumps(data["summary"],indent=2))
    return 0 if all(data["summary"]["roles"][r]["valid"]==len(CASE_IDS) for r in CONFIGS) else 2


if __name__=="__main__":
    sys.exit(main())
