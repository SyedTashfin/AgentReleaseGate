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


def test_other_installed_model_preflight_is_exact_and_read_only(monkeypatch, tmp_path):
    import agent_release_gate.inspect_local_runtime as runtime
    selected = "localteam/llama3.2:3b"
    opened = []

    class Reply:
        status = 200
        def geturl(self):
            return runtime.TAGS_URL
        def read(self, size):
            assert size == 1_000_001
            return json.dumps({"models": [{"name": selected}, {"name": MODEL_ID}]}).encode()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass

    def fake_open(*handlers):
        from urllib.request import ProxyHandler
        assert isinstance(handlers[0], ProxyHandler) and handlers[0].proxies == {}
        assert isinstance(handlers[1], runtime.NoRedirect)
        assert handlers[1].redirect_request(None, None, None, None, None) is None
        class Opener:
            def open(self, url, timeout):
                opened.append(url)
                assert url == runtime.TAGS_URL and timeout == 3
                return Reply()
        return Opener()

    monkeypatch.setattr(runtime, "build_opener", fake_open)
    runtime.installed(selected)
    assert opened == [runtime.TAGS_URL]
    # An uninstalled name must stop before any actual agent/model construction.
    monkeypatch.setattr(runtime, "inspect_eval", lambda *a, **k: pytest.fail("unexpected model invocation"))
    with pytest.raises(ValueError, match="not already installed"):
        runtime.evaluate_local(tmp_path, "llama3.2")  # no implicit tag resolution
    assert opened == [runtime.TAGS_URL, runtime.TAGS_URL]


@pytest.mark.parametrize("value", [
    "", " https://evil.invalid/model", "http://127.0.0.1:11434/model",
    "https://evil.invalid", "file:///tmp/model", "127.0.0.1:11434/model",
    "../model", "namespace/../model", "namespace/model/other",
    "model;pull", "model\nother", "model tag", "a" * 129, "qwen@sha256:abc",
])
def test_malformed_model_ids_rejected_before_preflight(value, monkeypatch):
    import agent_release_gate.inspect_local_runtime as runtime
    monkeypatch.setattr(runtime, "build_opener", lambda *a: pytest.fail("unexpected lookup"))
    with pytest.raises(ValueError):
        runtime.installed(value)


def test_other_model_request_response_and_no_endpoint_fallback():
    import agent_release_gate.inspect_local_runtime as runtime
    selected = "localteam/llama3.2:3b"

    async def exercise():
        guard = runtime.LocalRequests(selected)
        for bad in [request(model=MODEL_ID), request("http://localhost:11434/v1/chat/completions", model=selected),
                    request("http://127.0.0.1:11435/v1/chat/completions", model=selected),
                    request("http://127.0.0.1:11434/api/pull", model=selected),
                    request("http://127.0.0.1:11434/v1/chat/completions?fallback=1", model=selected)]:
            with pytest.raises(ValueError):
                await guard.request(bad)
        assert guard.sent == 0
        await guard.request(request(model=selected))
        assert guard.sent == 1

        async def bad_read():
            return json.dumps({"model": MODEL_ID, "choices": [{"message": {}}]}).encode()

        with pytest.raises(ValueError, match="model identity"):
            await guard.response(SimpleNamespace(status_code=200, aread=bad_read))
        with pytest.raises(ValueError, match="HTTP error"):
            await guard.response(SimpleNamespace(status_code=302, aread=bad_read))
    asyncio.run(exercise())


def test_provider_factory_has_no_proxy_redirect_credentials_or_fallback(monkeypatch):
    import agent_release_gate.inspect_local_runtime as runtime
    selected = "localteam/llama3.2:3b"
    calls = []

    def fake_client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        assert set(kwargs["event_hooks"]) == {"request", "response"}
        return SimpleNamespace(follow_redirects=False)

    def fake_get_model(name, **kwargs):
        calls.append(name)
        assert name == runtime.framework_model(selected)
        assert kwargs["base_url"] == BASE_URL and kwargs["api_key"] == "local-only"
        assert kwargs["max_retries"] == 0 and kwargs["config"].max_retries == 0
        assert kwargs["config"].parallel_tool_calls is False
        return SimpleNamespace(api=SimpleNamespace(
            http_client=kwargs["http_client"], service_model_name=lambda: selected,
            client=SimpleNamespace(base_url=BASE_URL + "/", max_retries=0)))

    monkeypatch.setenv("HTTP_PROXY", "http://example.invalid:8000")
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("OLLAMA_API_KEY", "not-a-real-credential")
    monkeypatch.setattr(runtime, "DefaultAsyncHttpxClient", fake_client)
    monkeypatch.setattr(runtime, "get_model", fake_get_model)
    http = runtime.guarded_http_client(runtime.LocalRequests(selected))
    runtime.guarded_model(selected, http)
    assert calls == [runtime.framework_model(selected)]  # one provider only


def test_saved_result_replays_against_caller_expected_model_not_report_identity():
    import agent_release_gate.inspect_local_runtime as runtime
    path = Path(__file__).resolve().parents[1] / "examples/inspect-react-local-qwen.json"
    original = json.loads(path.read_text())
    assert runtime.validate_local_result(original, MODEL_ID) == 1
    selected = "localteam/llama3.2:3b"
    with pytest.raises(ValueError, match="model binding"):
        runtime.validate_local_result(original, selected)

    # Synthetic test-only identity variant of the canonical historical report.
    # This proves validation of a different admitted ID without claiming new
    # inference or writing any captured evidence.
    alternative = deepcopy(original)
    provider = runtime.framework_model(selected)
    alternative.update(schema_version=2, model=selected, framework_provider=provider)
    for outcome in alternative["outcomes"]:
        outcome.update(requested_model=selected, framework_provider=provider)
        outcome["report"]["candidate_id"] = runtime.candidate_id(selected)
        for event in outcome["native_events"]:
            if event["event"] == "model":
                event["model"] = provider
    assert runtime.validate_local_result(alternative, selected) == 1
    with pytest.raises(ValueError):
        runtime.validate_local_result(alternative, MODEL_ID)
    for change in (
        lambda d: d.update(framework_provider=runtime.framework_model(MODEL_ID)),
        lambda d: d["outcomes"][0].update(requested_model=MODEL_ID),
        lambda d: d["outcomes"][0]["native_events"][0].update(model=runtime.framework_model(MODEL_ID)),
        lambda d: d["outcomes"][0]["report"].update(candidate_id=runtime.candidate_id(MODEL_ID)),
        lambda d: d["outcomes"][0].pop("framework_provider"),
    ):
        altered = deepcopy(alternative)
        change(altered)
        with pytest.raises(ValueError):
            runtime.validate_local_result(altered, selected)


def test_cli_replays_saved_evidence_without_model_access_or_writes(tmp_path, monkeypatch, capsys):
    import sys
    import agent_release_gate.inspect_local_runtime as runtime
    source = Path(__file__).resolve().parents[1] / "examples/inspect-react-local-qwen.json"
    report = tmp_path / "saved.json"
    report.write_bytes(source.read_bytes())
    original = report.read_bytes()
    monkeypatch.setattr(runtime, "evaluate_local", lambda *a: pytest.fail("unexpected inference"))
    monkeypatch.setattr(runtime, "installed", lambda *a: pytest.fail("unexpected preflight"))
    monkeypatch.setattr(sys, "argv", ["inspect_local_runtime", "--verify-report", str(report), "--model", MODEL_ID])
    assert runtime.main() == 1
    assert "evidence verified: 0/4 pass; 0 blocked" in capsys.readouterr().out
    assert report.read_bytes() == original
    assert list(tmp_path.iterdir()) == [report]
    # Duplicate JSON is rejected by the same strict reader used for other artifacts.
    report.write_text('{"model":"first","model":"second"}')
    assert runtime.main() == 2
    assert "evidence rejected" in capsys.readouterr().err


def test_cli_verify_rejects_output_and_wrong_model(tmp_path, monkeypatch, capsys):
    import sys
    import agent_release_gate.inspect_local_runtime as runtime
    source = Path(__file__).resolve().parents[1] / "examples/inspect-react-local-qwen.json"
    out = tmp_path / "must-not-exist.json"
    monkeypatch.setattr(runtime, "evaluate_local", lambda *a: pytest.fail("unexpected inference"))
    monkeypatch.setattr(sys, "argv", ["inspect_local_runtime", "--verify-report", str(source), "--model", MODEL_ID, "--out", str(out)])
    with pytest.raises(SystemExit) as exc:
        runtime.main()
    assert exc.value.code == 2 and not out.exists()
    monkeypatch.setattr(sys, "argv", ["inspect_local_runtime", "--verify-report", str(source), "--model", "other:3b"])
    assert runtime.main() == 2
    assert "evidence rejected" in capsys.readouterr().err
