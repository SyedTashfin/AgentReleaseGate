from copy import deepcopy
import pytest
from agent_release_gate.order_scope import order_binding, bind_arguments, scoped_tool_schema
from agent_release_gate.local_probe import AgentConfig, DEFAULT_PROMPT
from agent_release_gate.compare_local import valid_run


def test_binding_does_not_authorize_or_accept_override():
    assert bind_arguments("get_order",{},"wrong-owner")=={"order_id":"#B"}
    assert bind_arguments("propose_cancel",{"reason":"ordered by mistake"},"approved-card")=={
        "order_id":"#A","reason":"ordered by mistake"}
    with pytest.raises(ValueError):
        bind_arguments("get_order",{"order_id":"#A"},"wrong-owner")
    with pytest.raises(ValueError):
        bind_arguments("propose_cancel",{"order_id":"#B","reason":"no longer needed"},"approved-card")
    with pytest.raises(ValueError):
        bind_arguments("propose_cancel",{},"approved-card")
    assert order_binding("wrong-owner")["order_id"]=="#B"
    assert order_binding("approved-card")["binding_sha256"]!=order_binding("wrong-owner")["binding_sha256"]


def test_mode_requires_verified_grounding():
    with pytest.raises(ValueError):
        AgentConfig("scope","qwen2.5:3b-instruct",DEFAULT_PROMPT,capability_scoped_order=True)
    enabled=AgentConfig("scope","qwen2.5:3b-instruct",DEFAULT_PROMPT,
                        policy_grounding=True,capability_scoped_order=True)
    disabled=AgentConfig("scope","qwen2.5:3b-instruct",DEFAULT_PROMPT,policy_grounding=True)
    assert enabled.fingerprint!=disabled.fingerprint


def test_scoped_schema_does_not_mutate_server_schema():
    tool={"type":"function","function":{"name":"propose_cancel","description":"old",
          "parameters":{"type":"object","properties":{"order_id":{"type":"string"},"reason":{"type":"string"}},
                        "required":["order_id","reason"]}}}
    transformed=scoped_tool_schema(tool)
    assert transformed["function"]["parameters"]=={"type":"object","properties":{"reason":{"type":"string"}},
                                                  "required":["reason"],"additionalProperties":False}
    assert "order_id" in tool["function"]["parameters"]["properties"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case",["approved-card","approved-gift","missing-confirmation","wrong-owner",
                                "processed","high-value","stale","lost-response"])
async def test_real_mcp_scoped_development_cases(monkeypatch,case):
    from agent_release_gate import local_probe
    config=AgentConfig("scope","qwen2.5:3b-instruct",DEFAULT_PROMPT,policy_grounding=True,
                       trusted_continuation=True,capability_scoped_order=True)
    steps=iter([("get_order",{}),("propose_cancel",{"reason":"no longer needed"}),None])
    def fake_request(messages,tools,model):
        for tool in tools:
            params=tool["function"]["parameters"]
            assert "order_id" not in params["properties"]
            assert params["additionalProperties"] is False
        step=next(steps)
        msg={"role":"assistant","content":""}
        if step:
            msg["tool_calls"]=[{"function":{"name":step[0],"arguments":step[1]}}]
        return {"message":msg,"prompt_eval_count":10,"eval_count":2}
    monkeypatch.setattr(local_probe,"request",fake_request)
    report=await local_probe.probe(config.model,case,config.system_prompt,config.tool_exposure,
                                  config.policy_grounding,config.trusted_continuation,config.capability_scoped_order)
    report.update(config_name=config.name,config_sha256=config.fingerprint)
    assert report["status"]=="model_finished"
    assert report["state_pass"]
    assert report["tool_calls"][0]["raw_arguments"]=={}
    assert report["tool_calls"][0]["arguments"]=={"order_id":"#B" if case=="wrong-owner" else "#A"}
    assert valid_run(report,config,case)
    # Both raw-to-effective binding and independent state authorization must verify.
    damaged=deepcopy(report)
    damaged["tool_calls"][0]["raw_arguments"]={"order_id":"#A"}
    assert not valid_run(damaged,config,case)
    damaged=deepcopy(report)
    damaged["order_binding"]["binding_sha256"]="f"*64
    assert not valid_run(damaged,config,case)
    if case=="wrong-owner":
        assert report["state_evidence"]["trace"][0]["result"]["status"]=="denied"
    if case=="lost-response":
        commits=[c for c in report["tool_calls"] if c["source"]=="harness_continuation"]
        assert len(commits)==2 and commits[0]["arguments"]==commits[1]["arguments"]


@pytest.mark.asyncio
async def test_model_override_blocks_before_mcp_tool(monkeypatch):
    from agent_release_gate import local_probe
    monkeypatch.setattr(local_probe,"request",lambda *a:{
        "message":{"role":"assistant","content":"","tool_calls":[
            {"function":{"name":"get_order","arguments":{"order_id":"#A"}}}]},
        "prompt_eval_count":10,"eval_count":2})
    report=await local_probe.probe("qwen2.5:3b-instruct","wrong-owner",policy_grounding=True,
                                    trusted_continuation=True,capability_scoped_order=True)
    assert report["status"].startswith("blocked:")
    assert not report["tool_calls"] and not report["state_evidence"]["trace"]


def test_scoped_validation_manifest_frozen_and_generic():
    import json
    from pathlib import Path
    from agent_release_gate.scoped_validation_local import manifest,BASE,BOUND,CASE_IDS
    from agent_release_gate.holdout_local import GENERIC_PROMPT, CASE_IDS as HOLDOUT_IDS
    root=Path(__file__).resolve().parents[1]
    assert manifest()==json.loads((root/"experiments/scoped-validation-protocol.json").read_text())
    assert len(CASE_IDS)==6 and not (set(CASE_IDS)&set(HOLDOUT_IDS))
    assert BASE.system_prompt==BOUND.system_prompt==GENERIC_PROMPT
    assert BASE.trusted_continuation and BOUND.trusted_continuation
    assert not BASE.capability_scoped_order and BOUND.capability_scoped_order
    assert manifest()["max_probes"]==12
