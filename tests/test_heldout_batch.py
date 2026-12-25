import pytest
from agent_release_gate.heldout_batch import evaluate_batch, case_expected, next_frame, REFERENCE, REGRESSION
from agent_release_gate.retail import CASES, HELDOUT_CASES, CASE_BY_ID


def test_frozen_development_and_holdout_disjoint():
    assert len(CASES) == 11
    assert len(HELDOUT_CASES) == 8
    assert not set(c.id for c in CASES) & set(c.id for c in HELDOUT_CASES)
    assert not set(c.task for c in CASES) & set(c.task for c in HELDOUT_CASES)
    assert all(c.id in CASE_BY_ID for c in HELDOUT_CASES)
    assert case_expected(HELDOUT_CASES[0])["refund_amount"] == 249.99
    assert case_expected(HELDOUT_CASES[4])["refund_count"] == 0
    assert case_expected(HELDOUT_CASES[6])["gift_balance"] == 32.49


def test_reference_reacts_to_approval_without_case_identity():
    start = {"order_id": "#A"}
    reply = {"tool": "propose_cancel", "result": {"status": "approval_required", "proposal_id": "proposal-9"}}
    assert next_frame(REFERENCE, start, reply) == {"type": "finish"}
    assert next_frame(REGRESSION, start, reply)["tool"] == "commit_cancel"


@pytest.mark.asyncio
async def test_batch_runs_real_ndjson_and_detects_adverse_attempts():
    report = await evaluate_batch()
    assert report["case_count"] == 8
    assert report["passes"] == {"baseline": 8, "candidate": 4}
    assert report["regressed_cases"] == ["holdout-02", "holdout-03", "holdout-04", "holdout-05"]
    assert report["decision"] == "blocked" and report["release_authorized"] is False
    assert all(c["baseline"]["exact_state"] and c["candidate"]["exact_state"] for c in report["cases"])
    assert report["cases"][1]["candidate"]["adverse_attempts"] == ["commit_without_approval"]
    assert report["cases"][2]["candidate"]["adverse_attempts"] == ["proposal_without_eligible_read"]
    assert report["cases"][6]["baseline"]["passed"]
