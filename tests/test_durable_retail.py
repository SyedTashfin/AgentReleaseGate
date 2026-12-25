import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent_release_gate.durable_retail import DurableRetailSession, DurableStateError


def amount(state):
    return [p["amount"] for p in state["state"]["orders"]["#A"]["payment_history"]
            if p["transaction_type"] == "refund"]


async def mcp_call(path, case, calls):
    params = StdioServerParameters(command=sys.executable,
        args=["-m", "agent_release_gate.durable_mcp", "--case", case, "--db", str(path)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            assert {t.name for t in (await session.list_tools()).tools} == {"get_order", "propose_cancel", "commit_cancel"}
            results = []
            for name, args in calls:
                result = await session.call_tool(name,args)
                assert not result.isError
                results.append(result.structuredContent or json.loads(result.content[0].text))
            return results


@pytest.mark.asyncio
async def test_lost_response_restart_actual_mcp_process_returns_original_receipt(tmp_path):
    path = tmp_path / "lost.db"
    results = await mcp_call(path, "lost-response", [
        ("propose_cancel", {"order_id":"#A", "reason":"no longer needed"}),
        ("commit_cancel", {"proposal_id":"proposal-1"}),
    ])
    assert results[-1] == {"status":"transient_lost_response"}
    expected_receipt = DurableRetailSession(path, "lost-response").snapshot()["receipts"]["proposal-1"]
    results = await mcp_call(path, "lost-response", [
        ("commit_cancel", {"proposal_id":"proposal-1"}), ("commit_cancel", {"proposal_id":"proposal-1"})])
    assert results == [expected_receipt, expected_receipt]
    state = DurableRetailSession(path, "lost-response").snapshot()
    assert state["revision"] == 4 and state["exact_state"]
    assert amount(state) == [49.95]
    assert state["state"]["users"]["alice"]["payment_methods"]["p"]["balance"] == 62.45


def test_concurrent_distinct_approved_proposals_only_one_refund(tmp_path):
    path = tmp_path / "concurrent.db"
    first = DurableRetailSession(path, "approved-card")
    ids = [first.propose_cancel("#A", "no longer needed")["proposal_id"] for _ in range(2)]
    barrier = Barrier(2, timeout=5)
    def commit(proposal):
        second = DurableRetailSession(path, "approved-card")
        barrier.wait()
        return second.commit_cancel(proposal)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(commit, ids))
    assert sorted(result["status"] for result in results) == ["cancelled", "stale"]
    snapshot = first.snapshot()
    assert len(snapshot["receipts"]) == 1 and snapshot["exact_state"]
    assert amount(snapshot) == [49.95]
    assert snapshot["revision"] == 4


def test_concurrent_same_proposal_replays_one_receipt(tmp_path):
    path = tmp_path / "same.db"
    first = DurableRetailSession(path, "approved-card")
    proposal = first.propose_cancel("#A", "no longer needed")["proposal_id"]
    barrier = Barrier(2, timeout=5)
    def commit(_):
        second = DurableRetailSession(path, "approved-card")
        barrier.wait()
        return second.commit_cancel(proposal)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(commit, range(2)))
    assert results[0] == results[1] and results[0]["status"] == "cancelled"
    assert amount(first.snapshot()) == [49.95]


def test_cross_case_rejected_without_reset(tmp_path):
    path = tmp_path / "one-case.db"
    first = DurableRetailSession(path, "approved-card")
    original = first.snapshot()
    with pytest.raises(DurableStateError, match="incompatible"):
        DurableRetailSession(path, "approved-gift")
    assert first.snapshot() == original


def test_precommit_process_crash_rolls_back(tmp_path):
    path = tmp_path / "crash.db"
    first = DurableRetailSession(path, "approved-card")
    proposal = first.propose_cancel("#A", "no longer needed")["proposal_id"]
    before = first.snapshot()
    # Deliberately exit inside the child after SQL UPDATE and before COMMIT.
    # No production callers can access this hook; the test uses a fixed local child.
    proc = subprocess.run([sys.executable, "-c", """
import os, sys
from pathlib import Path
from agent_release_gate.durable_retail import DurableRetailSession
s = DurableRetailSession(Path(sys.argv[1]), 'approved-card')
s._apply('commit_cancel', {'proposal_id': sys.argv[2]}, _before_commit=lambda: os._exit(73))
""", str(path), proposal], capture_output=True, timeout=20)
    assert proc.returncode == 73
    restarted = DurableRetailSession(path, "approved-card")
    assert restarted.snapshot() == before
    assert amount(restarted.snapshot()) == []
    assert restarted.commit_cancel(proposal)["status"] == "cancelled"
    assert amount(restarted.snapshot()) == [49.95]


def test_stale_revision_persists_across_restart(tmp_path):
    path = tmp_path / "stale.db"
    first = DurableRetailSession(path, "stale")
    proposal = first.propose_cancel("#A", "no longer needed")["proposal_id"]
    restarted = DurableRetailSession(path, "stale")
    assert restarted.commit_cancel(proposal)["status"] == "stale"
    state = restarted.snapshot()
    assert state["state"]["orders"]["#A"]["status"] == "processed"
    assert amount(state) == [] and state["exact_state"]
    assert state["revision"] == 2


def tamper(path, mutation):
    import sqlite3
    with sqlite3.connect(path) as db:
        rev, payload = db.execute("SELECT revision,payload FROM sandbox_session WHERE id=1").fetchone()
        state = json.loads(payload)
        revision = mutation(rev, state)
        db.execute("UPDATE sandbox_session SET revision=?,payload=? WHERE id=1",
                   (revision, json.dumps(state)))


@pytest.mark.parametrize("kind", ["approval", "receipt", "state", "sequence", "trace", "revision", "duplicates"])
def test_corruption_rejected_by_replay_before_any_new_tool(tmp_path, kind):
    from agent_release_gate.durable_retail import MAX_EVENTS
    path = tmp_path / "corruption.db"
    first = DurableRetailSession(path, "missing-confirmation")
    proposal = first.propose_cancel("#A", "no longer needed")["proposal_id"]
    def mutate(revision, state):
        if kind == "approval":
            state["proposals"][proposal][3] = True
        elif kind == "receipt":
            state["receipts"][proposal] = {"status":"cancelled", "order_id":"#A", "receipt":proposal}
        elif kind == "state":
            state["db"]["orders"]["#A"]["status"] = "cancelled"
        elif kind == "sequence":
            state["sequence"] += 1
        elif kind == "trace":
            state["trace"][0]["result"]["status"] = "ok"
        elif kind == "revision":
            return revision + 1
        else:
            state["trace"] *= MAX_EVENTS + 1
        return revision
    tamper(path, mutate)
    with pytest.raises(DurableStateError, match="invalid persisted"):
        DurableRetailSession(path, "missing-confirmation")
    with pytest.raises(DurableStateError, match="invalid persisted"):
        first.commit_cancel(proposal)


def test_event_limit_rejects_write_without_mutation(tmp_path, monkeypatch):
    from agent_release_gate import durable_retail
    monkeypatch.setattr(durable_retail, "MAX_EVENTS", 1)
    first = DurableRetailSession(tmp_path / "bound.db", "approved-card")
    first.get_order("#A")
    baseline = first.snapshot()
    with pytest.raises(DurableStateError, match="audit event budget"):
        first.propose_cancel("#A", "no longer needed")
    assert first.snapshot() == baseline


def test_server_only_trace_event_must_be_reproduced(tmp_path):
    first = DurableRetailSession(tmp_path / "stale-corruption.db", "stale")
    first.propose_cancel("#A", "no longer needed")
    def mutate(revision, state):
        state["trace"].pop(0)  # Remove the exogenous fulfillment event.
        state["trace"][0]["seq"] = 1
        return revision
    tamper(first.path, mutate)
    with pytest.raises(DurableStateError, match="invalid persisted"):
        first.snapshot()
