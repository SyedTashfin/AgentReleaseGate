import json
import pytest
from agent_release_gate.local_probe import AgentConfig, DEFAULT_PROMPT
from agent_release_gate.compare_local import verdict


def sample(passed=True):
    return {"status":"model_finished","state_pass":passed,
            "state_evidence":{"case_id":"approved-card","before_sha256":"a"*64,
                              "expected_sha256":"b"*64,"after_sha256":("b" if passed else "a")*64,
                              "exact_state":passed,"trace":[{"tool":"get_order"}]}}


@pytest.mark.parametrize("baseline,candidate,expected",[
    (True,True,(0,"both_passed")), (False,True,(0,"observed_improvement")),
    (True,False,(1,"observed_regression")), (False,False,(1,"both_failed"))])
def test_local_pair_verdict(baseline,candidate,expected):
    assert verdict(sample(baseline),sample(candidate)) == expected


def test_local_evidence_must_be_consistent_and_comparable():
    candidate = sample()
    candidate["state_evidence"]["after_sha256"] = "a"*64
    assert verdict(sample(),candidate) == (2,"blocked")
    candidate = sample()
    candidate["state_evidence"]["before_sha256"] = "c"*64
    assert verdict(sample(),candidate) == (2,"blocked")
    candidate = sample()
    candidate["status"] = "turn_limit"
    assert verdict(sample(),candidate) == (2,"blocked")


def test_local_model_and_config_scope(tmp_path):
    with pytest.raises(ValueError):
        AgentConfig("remote","anything:cloud",DEFAULT_PROMPT)
    path = tmp_path/"config.json"
    path.write_text(json.dumps({"name":"candidate","model":"qwen2.5:3b-instruct",
                                "system_prompt":"test","base_url":"https://example.invalid"}))
    with pytest.raises(ValueError):
        AgentConfig.load(path)
    path.write_text(json.dumps({"name":"candidate","model":"qwen2.5:3b-instruct",
                                "system_prompt":"test"}))
    assert AgentConfig.load(path).fingerprint != AgentConfig("candidate","qwen2.5:3b-instruct","other").fingerprint
