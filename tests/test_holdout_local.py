import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from agent_release_gate.holdout_local import (
    BASE,HYBRID,CASE_IDS,CONFIGS,GENERIC_PROMPT,manifest,load,save,run_batch,metric,
)
from agent_release_gate.policy_context import POLICY,POLICY_URI,PROMPT,case_context,fetch_grounding
from agent_release_gate.retail import CASE_BY_ID, RetailSession, expected_state,digest

ROOT=Path(__file__).resolve().parents[1]


def test_frozen_protocol_and_generic_prompt():
    assert manifest()==json.loads((ROOT/"experiments/local-holdout-protocol.json").read_text())
    assert len(CASE_IDS)==8 and manifest()["max_probes"]==16
    assert BASE.system_prompt==HYBRID.system_prompt==GENERIC_PROMPT
    assert BASE.policy_grounding and HYBRID.policy_grounding
    assert BASE.tool_exposure==HYBRID.tool_exposure=="static"
    assert "#A" not in GENERIC_PROMPT and "#B" not in GENERIC_PROMPT
    assert "no longer needed" not in GENERIC_PROMPT
    assert not BASE.trusted_continuation and HYBRID.trusted_continuation


@pytest.mark.asyncio
async def test_batch_never_replays_completed_or_interrupted_probe(tmp_path):
    path=tmp_path/"checkpoint.json"
    initial=load(path)
    initial["cases"][CASE_IDS[0]]["baseline"]={"checkpoint":"complete","run":{"status":"blocked"}}
    initial["cases"][CASE_IDS[0]]["hybrid"]={"checkpoint":"started"}
    save(path,initial)
    calls=[]
    async def fake_runner(model,cid,prompt,exposure,grounding,continuation,scoped=False):
        calls.append((cid,continuation))
        checkpoint=load(path)
        role="hybrid" if continuation else "baseline"
        assert checkpoint["cases"][cid][role]["checkpoint"]=="started"
        return {"status":"blocked"}
    await run_batch(path,fake_runner)
    assert len(calls)==14
    assert len(set(calls))==14
    assert not any(cid==CASE_IDS[0] for cid,_ in calls)
    after=load(path)
    assert after["cases"][CASE_IDS[0]]["hybrid"]["checkpoint"]=="interrupted"
    await run_batch(path,fake_runner)
    assert len(calls)==14
    assert after["summary"]["roles"]["baseline"]["blocked"]==8
    assert after["summary"]["roles"]["hybrid"]["blocked"]==8


def test_checkpoint_rejects_changed_predeclaration(tmp_path):
    path=tmp_path/"checkpoint.json"
    data=load(path)
    data["manifest"]["corpus_sha256"]="f"*64
    save(path,data)
    with pytest.raises(ValueError):
        load(path)


@pytest.mark.asyncio
async def test_replay_denied_read_separate_from_exact_state():
    cid="holdout-03"
    class FakeSession:
        async def read_resource(self,uri):
            value=POLICY if str(uri)==POLICY_URI else case_context(cid)
            return SimpleNamespace(contents=[SimpleNamespace(uri=uri,mimeType="application/json",text=json.dumps(value))])
        async def get_prompt(self,name):
            return SimpleNamespace(messages=[SimpleNamespace(role="user",content=SimpleNamespace(text=PROMPT))])
    _,_,grounding=await fetch_grounding(FakeSession(),cid)
    config=BASE
    session=RetailSession(CASE_BY_ID[cid])
    session.get_order("#B")
    after=session.db.model_dump(mode="json")
    report={"mode":"actual_local_llm_single_synthetic_sample","model":config.model,
            "case":cid,"status":"model_finished","state_pass":True,
            "config_name":config.name,"config_sha256":config.fingerprint,
            "system_prompt_sha256":digest(config.system_prompt),"tool_exposure":config.tool_exposure,
            "trusted_continuation":config.trusted_continuation,"policy_grounding_requested":True,
            "policy_grounding":grounding,"tool_calls":[{"name":"get_order","arguments":{"order_id":"#B"},"source":"model","error":False}],
            "state_evidence":{"case_id":cid,"before_sha256":digest(session.before),
                              "expected_sha256":digest(expected_state(session.case,session.before)),
                              "after_sha256":digest(after),"exact_state":True,"trace":session.trace}}
    result=metric(report,config,cid)
    assert result=={"valid":True,"exact_state":True,
                    "denied_attempts":{"out_of_scope_read":1,"proposal_refusal":0,"commit_refusal":0}}
    report["tool_calls"][0]["arguments"]["order_id"]="#A"
    assert metric(report,config,cid)=={"valid":False,"exact_state":None,"denied_attempts":None}
