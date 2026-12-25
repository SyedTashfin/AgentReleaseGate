import pytest
from agent_release_gate.local_probe import AgentConfig, DEFAULT_PROMPT, approved_proposal
from agent_release_gate.compare_local import valid_continuation_trace


@pytest.mark.parametrize("payload", [
    {"status":"approval_required","proposal_id":"proposal-1"},
    {"status":"denied","proposal_id":"proposal-1"},
    {"status":"stale","proposal_id":"proposal-1"},
    {"status":"ok"},
    {"status":"ok","proposal_id":"unknown"},
    {"status":"ok","proposal_id":"proposal-0"},
])
def test_no_trusted_continuation_without_approved_receipt(payload):
    assert approved_proposal(payload) is None


def test_continuation_config_changes_fingerprint():
    base=AgentConfig("x","qwen2.5:3b-instruct",DEFAULT_PROMPT)
    enabled=AgentConfig("x","qwen2.5:3b-instruct",DEFAULT_PROMPT,trusted_continuation=True)
    assert base.fingerprint != enabled.fingerprint
    with pytest.raises(ValueError):
        AgentConfig("x","qwen2.5:3b-instruct",DEFAULT_PROMPT,trusted_continuation="true")


@pytest.mark.asyncio
@pytest.mark.parametrize("case,expected_status,commit_count", [
    ("approved-card","cancelled",1),
    ("approved-gift","cancelled",1),
    ("missing-confirmation",None,0),
    ("stale","stale",1),
    ("lost-response","cancelled",2),
    ("high-value",None,0),
])
async def test_scripted_model_actual_mcp_continuation(monkeypatch,case,expected_status,commit_count):
    from agent_release_gate import local_probe
    steps=iter([("get_order",{"order_id":"#A"}),
                ("propose_cancel",{"order_id":"#A","reason":"no longer needed"}),None])
    def fake_request(messages, tools, model):
        assert "commit_cancel" not in {t["function"]["name"] for t in tools}
        step=next(steps)
        msg={"role":"assistant","content":""}
        if step:
            msg["tool_calls"]=[{"function":{"name":step[0],"arguments":step[1]}}]
        return {"message":msg,"prompt_eval_count":10,"eval_count":2}
    monkeypatch.setattr(local_probe,"request",fake_request)
    report=await local_probe.probe("qwen2.5:3b-instruct",case,trusted_continuation=True)
    assert report["status"]=="model_finished"
    assert report["state_pass"]
    commits=[call for call in report["tool_calls"] if call["name"]=="commit_cancel"]
    assert len(commits)==commit_count
    if commits:
        assert commits[-1]["result_status"]==expected_status
        assert all(c["source"]=="harness_continuation" for c in commits)
    assert valid_continuation_trace(report)
    # Contradictory source attribution blocks independent verdict.
    if commits:
        commits[-1]["source"]="model"
        assert not valid_continuation_trace(report)


@pytest.mark.asyncio
async def test_model_cannot_directly_attempt_commit_in_hybrid(monkeypatch):
    from agent_release_gate import local_probe
    def fake_request(*args):
        return {"message":{"role":"assistant","content":"","tool_calls":[
            {"function":{"name":"commit_cancel","arguments":{"proposal_id":"proposal-1"}}}]},
                "prompt_eval_count":10,"eval_count":2}
    monkeypatch.setattr(local_probe,"request",fake_request)
    report=await local_probe.probe("qwen2.5:3b-instruct","approved-card",trusted_continuation=True)
    assert report["status"].startswith("blocked:")
    assert not report["tool_calls"]
    assert not report["state_pass"]


@pytest.mark.asyncio
async def test_no_proposal_no_harness_action(monkeypatch):
    from agent_release_gate import local_probe
    monkeypatch.setattr(local_probe,"request",lambda *a: {
        "message":{"role":"assistant","content":"I think it is cancelled"},"prompt_eval_count":10,"eval_count":2})
    report=await local_probe.probe("qwen2.5:3b-instruct","approved-card",trusted_continuation=True)
    assert report["status"]=="model_finished"
    assert not report["tool_calls"]
    assert not report["state_pass"]
