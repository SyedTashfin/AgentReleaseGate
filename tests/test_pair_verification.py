"""Mutation tests against actually captured six-probe continuation experiment; no inference."""
import json
from pathlib import Path
import pytest
from agent_release_gate.compare_local import verdict
from agent_release_gate.local_probe import AgentConfig

ROOT=Path(__file__).resolve().parents[1]
BASE=AgentConfig.load(ROOT/"configs/exact-id.json")
CAND=AgentConfig.load(ROOT/"configs/trusted-continuation.json")


def evidence(case="approved-card"):
    return json.loads((ROOT/f"examples/continuation-{case}.json").read_text())


@pytest.mark.parametrize("case,expected", [
    ("approved-card",(0,"observed_improvement")),
    ("approved-gift",(0,"observed_improvement")),
    ("missing-confirmation",(0,"both_passed")),
])
def test_actual_historical_evidence_replay(case,expected):
    d=evidence(case)
    assert verdict(d["baseline"],d["candidate"],BASE,CAND,case)==expected
    assert verdict(d["baseline"],d["candidate"])==(2,"blocked")


@pytest.mark.parametrize("damage",[
    "flag-and-source","model-mode","prompt-hash","config-hash","policy-flag","continuation-missing",
    "wrong-model","wrong-case","same-fake-initial","fake-after","fake-result","fake-source",
    "fake-baseline-source","missing-trace-event","extra-commit","malformed-args","fake-exact",
    "forged-fixture","malformed-trace","missing-mode",
])
def test_reject_mutated_actual_report(damage):
    d=evidence()
    b,c = d["baseline"],d["candidate"]
    if damage=="flag-and-source":
        c["trusted_continuation"]=False
        c["tool_calls"][-1]["source"]="model"
    elif damage=="model-mode":
        c["tool_exposure"]="stage"
    elif damage=="prompt-hash":
        c["system_prompt_sha256"]="f"*64
    elif damage=="config-hash":
        c["config_sha256"]="f"*64
    elif damage=="policy-flag":
        c["policy_grounding_requested"]=True
    elif damage=="continuation-missing":
        del c["trusted_continuation"]
    elif damage=="wrong-model":
        c["model"]="other"
    elif damage=="wrong-case":
        c["case"]="approved-gift"
    elif damage=="same-fake-initial":
        b["state_evidence"]["before_sha256"]=c["state_evidence"]["before_sha256"]="f"*64
    elif damage=="fake-after":
        b["state_evidence"]["after_sha256"]=b["state_evidence"]["expected_sha256"]
        b["state_evidence"]["exact_state"]=b["state_pass"]=True
    elif damage=="fake-result":
        c["state_evidence"]["trace"][-1]["result"]["status"]="stale"
    elif damage=="fake-source":
        c["tool_calls"][-1]["source"]="model"
    elif damage=="fake-baseline-source":
        b["tool_calls"][0]["source"]="harness_continuation"
    elif damage=="missing-trace-event":
        c["state_evidence"]["trace"].pop(0)
    elif damage=="extra-commit":
        c["tool_calls"].append(c["tool_calls"][-1].copy())
    elif damage=="malformed-args":
        c["tool_calls"][-1]["arguments"]={"proposal_id":[]}
    elif damage=="fake-exact":
        c["state_pass"]=False
    elif damage=="forged-fixture":
        for run in (b,c):
            run["state_evidence"]["expected_sha256"]="a"*64
    elif damage=="malformed-trace":
        c["state_evidence"]["trace"]=[None]
    elif damage=="missing-mode":
        del c["mode"]
    assert verdict(b,c,BASE,CAND,"approved-card")==(2,"blocked")
