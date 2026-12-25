"""Offline unit checks for the fixed local provider; never run actual inference in CI."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_release_gate.inspect_local_runtime import (
    BASE_URL, MODEL_ID, MAX_GENERATIONS, MAX_TOKENS, LocalRequests, verify_completed,
)
from agent_release_gate.inspect_runtime import CASES
from agent_release_gate.external_adapter import TOOLS


def request(url=BASE_URL + "/chat/completions", **override):
    body = {"model": MODEL_ID, "stream": False, "max_tokens": MAX_TOKENS,
            "parallel_tool_calls": False, "tools": [{"function": {"name": n}} for n in TOOLS]}
    body.update(override)
    return SimpleNamespace(method="POST", url=url, content=json.dumps(body).encode())


def test_exact_local_provider_guard_and_generation_limit():
    async def exercise():
        guard = LocalRequests()
        for bad in [request("https://example.invalid/v1/chat/completions"),
                    request(BASE_URL + "/other"), request(model="another"),
                    request(parallel_tool_calls=True), request(stream=True),
                    request(max_tokens=MAX_TOKENS+1), request(tools=[])]:
            with pytest.raises(ValueError):
                await guard.request(bad)
        assert guard.sent == 0
        for _ in range(MAX_GENERATIONS):
            await guard.request(request())
        with pytest.raises(ValueError, match="budget"):
            await guard.request(request())
    asyncio.run(exercise())


def test_parallel_provider_response_rejected_before_tool_dispatch():
    async def exercise():
        async def read():
            return json.dumps({"model":MODEL_ID,"choices":[{"message":{
                "tool_calls":[{"id":"a"},{"id":"b"}]}}]}).encode()
        response = SimpleNamespace(status_code=200, aread=read)
        with pytest.raises(ValueError, match="parallel"):
            await LocalRequests().response(response)
    asyncio.run(exercise())


def test_retained_actual_local_results_remain_negative_and_replayable():
    path = Path(__file__).resolve().parents[1] / "examples/inspect-react-local-qwen.json"
    result = json.loads(path.read_text())
    assert result["case_ids"] == list(CASES)
    assert result["passes"] == 0 and result["blocked"] == 0 and result["exit_code"] == 1
    assert result["release_authorized"] is False
    for outcome in result["outcomes"]:
        verify_completed(outcome, outcome["native_events"])
        assert outcome["passed"] is False
        assert outcome["generation_requests"] == 2
        assert outcome["native_calls"][0]["arguments"]["order_id"] == "A"
        altered = deepcopy(outcome)
        altered["native_events"][0]["tools"].append("shell")
        with pytest.raises(ValueError):
            verify_completed(altered, altered["native_events"])
