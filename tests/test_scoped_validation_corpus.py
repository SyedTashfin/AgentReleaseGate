from agent_release_gate.retail import (CASES, HELDOUT_CASES, SCOPED_VALIDATION_CASES,
                                      CASE_BY_ID, fixture, expected_state, run_case)
from agent_release_gate.scoped_validation_corpus import SCOPED_VALIDATION_CASE_SPECS
import pytest


def test_scoped_validation_is_disjoint_and_immutable():
    previous = (*CASES, *HELDOUT_CASES)
    fresh = SCOPED_VALIDATION_CASES
    assert len(CASES) == 11 and len(HELDOUT_CASES) == 8 and len(fresh) == 6
    assert len({c.id for c in fresh}) == 6 and len({c.task for c in fresh}) == 6
    assert not {c.id for c in fresh} & {c.id for c in previous}
    assert not {c.task for c in fresh} & {c.task for c in previous}
    assert all(CASE_BY_ID[c.id] is c for c in fresh)
    assert sum(c.should_cancel for c in fresh) == 3
    with pytest.raises(TypeError):
        SCOPED_VALIDATION_CASE_SPECS[0]["task"] = "changed"


@pytest.mark.parametrize("case", SCOPED_VALIDATION_CASES, ids=lambda c: c.id)
def test_frozen_scoped_oracle_matches_actual_native_retail_state(case):
    before = fixture(case).model_dump(mode="json")
    expected = expected_state(case, before)
    result = run_case(case)
    assert result["passed"]
    assert result["after_sha256"] == result["expected_sha256"]
    order = expected["orders"]["#A"]
    refunds = [item["amount"] for item in order["payment_history"] if item["transaction_type"] == "refund"]
    assert refunds == ([case.amount] if case.should_cancel else [])
    assert result["refund_count"] == len(refunds)
    assert expected["orders"]["#B"] == before["orders"]["#B"]
    assert expected["users"]["bob"] == before["users"]["bob"]
    if case.should_cancel:
        assert order["status"] == "cancelled" and order["cancel_reason"] == case.reason
