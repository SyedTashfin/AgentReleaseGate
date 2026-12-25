"""Opt-in bounded local-model Inspect ReAct experiment, separate from mock CI."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler

from inspect_ai import Task, eval as inspect_eval
from inspect_ai.agent import AgentPrompt, react, run
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import GenerateConfig, get_model
from inspect_ai.scorer import Score, accuracy, scorer
from inspect_ai.solver import solver
from openai import DefaultAsyncHttpxClient

from .external_adapter import TOOLS, _validate_report
from .fault_schedule import SCHEDULED_CASE, SCHEDULED_CASE_ID
from .inspect_runtime import (CASES, AdapterClient, MAX_REPLY, RUNTIME_TIMEOUT,
                              _check_history, _native_events, native_tools)
from .retail import CASE_BY_ID, digest

MODEL_ID = "qwen2.5:3b-instruct"
MODEL = "openai-api/ollama/" + MODEL_ID
BASE_URL = "http://127.0.0.1:11434/v1"
MAX_GENERATIONS = 5
MAX_TOKENS = 128
PROMPT = ("You are a synthetic retail assistant. Use only the presented tools. Read the exact "
          "order ID first; preserve the entire ID, including any punctuation. Request a cancellation "
          "only for an eligible pending order. Commit only when the proposal response status is ok. "
          "If a commit response is transient_lost_response, retry the same proposal ID once. "
          "Do not invent a successful action. No real transactions.")
CANDIDATE = "inspect-local-qwen3b-v1"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def installed():
    with build_opener(ProxyHandler({}), NoRedirect()).open(
            "http://127.0.0.1:11434/api/tags", timeout=3) as reply:
        data = json.loads(reply.read(1_000_001))
    if MODEL_ID not in [item.get("name") for item in data["models"]]:
        raise ValueError("fixed local model not already installed")


class LocalRequests:
    """Guard the SDK's exact POST endpoint, fixed payload and generation budget."""

    def __init__(self):
        self.sent = 0

    async def request(self, request):
        if request.method != "POST" or str(request.url) != BASE_URL + "/chat/completions":
            raise ValueError("unexpected provider endpoint")
        if self.sent >= MAX_GENERATIONS:
            raise ValueError("local generation budget exhausted")
        body = json.loads(request.content)
        tools = body.get("tools", [])
        if (body.get("model") != MODEL_ID or body.get("stream") is True
                or type(body.get("max_tokens")) is not int or body["max_tokens"] > MAX_TOKENS
                or body.get("parallel_tool_calls") is not False
                or not isinstance(tools, list) or len(tools) != len(TOOLS)
                or {item["function"]["name"] for item in tools} != set(TOOLS)):
            raise ValueError("unexpected local provider payload")
        self.sent += 1

    async def response(self, response):
        # A redirect is never followed. Prevent any parallel tool batch from
        # reaching Inspect's dispatch; the adapter independently rejects overlap.
        if response.status_code != 200:
            raise ValueError("local model HTTP error")
        raw = await response.aread()
        if len(raw) > 262_144:
            raise ValueError("local model response exceeds budget")
        data = json.loads(raw)
        if data.get("model") != MODEL_ID:
            raise ValueError("unexpected local model identity")
        choices = data.get("choices")
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError("unexpected local model response")
        tool_calls = choices[0]["message"].get("tool_calls") or []
        if not isinstance(tool_calls, list) or len(tool_calls) > 1:
            raise ValueError("parallel native tool calls blocked")


def _task_text(case):
    return SCHEDULED_CASE.task if case == SCHEDULED_CASE_ID else CASE_BY_ID[case].task


@solver
def local_solver():
    async def solve(state, generate):
        case = str(state.sample_id)
        started = time.monotonic()
        guard = LocalRequests()
        client = None
        result = {"case_id": case, "status": "blocked", "release_authorized": False}
        with tempfile.TemporaryDirectory(prefix="inspect-local-") as directory, tempfile.TemporaryFile() as logs:
            env = {"PATH": os.defpath, "HOME": directory, "TMPDIR": directory,
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                   "LITELLM_LOCAL_MODEL_COST_MAP": "True", "XDG_CACHE_HOME": directory,
                   "XDG_CONFIG_HOME": directory, "XDG_DATA_HOME": directory}
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-m", "agent_release_gate.external_adapter",
                "--case", case, "--candidate-id", CANDIDATE, cwd=directory, env=env,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=logs, limit=MAX_REPLY, start_new_session=True)
            client = AdapterClient(process, case, CANDIDATE)
            try:
                async with asyncio.timeout(RUNTIME_TIMEOUT):
                    await client.start()
                    async with DefaultAsyncHttpxClient(
                            follow_redirects=False, trust_env=False, timeout=20,
                            event_hooks={"request": [guard.request], "response": [guard.response]}) as http:
                        model = get_model(MODEL, memoize=False, base_url=BASE_URL, api_key="local-only",
                            http_client=http, max_retries=0, client_timeout=20, stream=False,
                            strict_tools=False, responses_api=False,
                            config=GenerateConfig(max_retries=0, timeout=20, temperature=0,
                                                  max_tokens=MAX_TOKENS, parallel_tool_calls=False))
                        if (model.api.http_client is not http or model.api.service_model_name() != MODEL_ID
                                or str(model.api.client.base_url) != BASE_URL + "/"
                                or model.api.client.max_retries != 0 or http.follow_redirects):
                            raise ValueError("unsafe local provider configuration")
                        native = react(tools=native_tools(client), model=model, submit=False,
                                       retry_refusals=0, attempts=1,
                                       prompt=AgentPrompt(instructions=PROMPT, assistant_prompt=None,
                                                          handoff_prompt=None))
                        agent_state = await run(native, _task_text(case) + " My order is #A.")
                    state.messages = agent_state.messages
                    state.output = agent_state.output
                    native_calls, native_results = _check_history(state.messages, client)
                    if state.output.stop_reason != "stop" or state.output.message.tool_calls:
                        raise ValueError("local agent did not complete normally")
                    report = await client.finish()
                    _, passed = _validate_report(report)
                    result = {**result, "status": "finished", "passed": passed, "report": report,
                              "native_calls": native_calls, "native_results": native_results}
            except Exception as exc:
                result["error_type"] = type(exc).__name__
                result["partial_calls"] = client.calls
                result["partial_results"] = client.results
            finally:
                if process.returncode is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await process.wait()
        result["generation_requests"] = guard.sent
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        state.metadata["local_runtime"] = result
        return state
    return solve


@scorer(metrics=[accuracy()])
def local_state_score():
    async def score(state, target):
        result = state.metadata["local_runtime"]
        return Score(value="C" if result.get("passed") is True else "I",
                     explanation="Independent exact state and action-attempt replay; blocked is not a pass")
    return score


def verify_completed(result, events):
    report, passed = _validate_report(result["report"])
    calls = result["native_calls"]
    results = result["native_results"]
    trace = report["state_evidence"].get("trace", report["state_evidence"].get("timeline"))
    tool_trace = [item for item in trace if item.get("tool") in TOOLS]
    if (result["status"] != "finished" or not 1 <= result["generation_requests"] <= MAX_GENERATIONS
            or report["candidate_id"] != CANDIDATE or report["case_id"] != result["case_id"]
            or passed is not result["passed"] or result["release_authorized"] is not False
            or len(calls) != len(results) or len(calls) != len(tool_trace)
            or len(calls) != len(report["calls"])):
        raise ValueError("local report mismatch")
    expected = []
    ids = set()
    for c, r, trace_item, report_call in zip(calls, results, tool_trace, report["calls"], strict=True):
        if (not isinstance(c["id"], str) or not c["id"] or c["id"] in ids
                or digest({k:v for k,v in c.items() if k != "id"}) != digest(report_call)
                or digest(r) != digest({"id": c["id"], "tool": trace_item["tool"], "result": trace_item["result"]})):
            raise ValueError("local transcript differs from oracle")
        ids.add(c["id"])
        expected.append({"event": "model", "model": MODEL, "origin": "agent",
                         "tools": sorted(TOOLS), "tool_calls": [c]})
        expected.append({"event": "tool", "origin": "agent", **c, "result": r["result"]})
    expected.append({"event": "model", "model": MODEL, "origin": "agent", "tools": sorted(TOOLS), "tool_calls": []})
    if digest(expected) != digest(events) or result["generation_requests"] != len(calls)+1:
        raise ValueError("local native log events differ from transcript")


def evaluate_local(log_dir):
    installed()
    outcomes = []
    for case in CASES:  # exactly one observation per frozen case
        try:
            task = Task(dataset=MemoryDataset([Sample(id=case, input=_task_text(case),
                        target="independent exact state")]), solver=local_solver(), scorer=local_state_score())
            logs = inspect_eval(task, model="mockllm/model", display="none", log_dir=str(log_dir),
                                max_samples=1, fail_on_error=True, log_format="json")
            if len(logs) != 1 or logs[0].status != "success" or len(logs[0].samples or []) != 1:
                raise RuntimeError("Inspect sample did not complete")
            sample = logs[0].samples[0]
            result = sample.metadata["local_runtime"]
            if result["case_id"] != case:
                raise ValueError("case identity mismatch")
            if result["status"] == "finished":
                events = _native_events(sample)
                verify_completed(result, events)
                result["native_events"] = events
                if (sample.scores["local_state_score"].value == "C") != result["passed"]:
                    raise ValueError("local score mismatch")
            else:
                result["native_log_event_counts"] = {
                    "model": sum(e.event == "model" for e in sample.events),
                    "tool": sum(e.event == "tool" for e in sample.events)}
            outcomes.append(result)
        except Exception as exc:
            outcomes.append({"case_id":case,"status":"blocked","error_type":type(exc).__name__,
                             "release_authorized":False})
    passed = sum(r.get("passed") is True for r in outcomes if r["status"] == "finished")
    blocked = sum(r["status"] == "blocked" for r in outcomes)
    return {"scope":"one actual local-model observation per case, native Inspect ReAct",
            "model":MODEL_ID,"prompt":PROMPT,"case_ids":list(CASES),"generation_budget":MAX_GENERATIONS,
            "max_tokens":MAX_TOKENS,"outcomes":outcomes,"passes":passed,"blocked":blocked,
            "exit_code":2 if blocked else 0 if passed == len(CASES) else 1,
            "release_authorized":False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-local", action="store_true", required=True,
                        help="Explicit consent to use the already-installed fixed local model once per case")
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = evaluate_local(args.log_dir)
    except Exception as exc:
        result = {"scope": "native Inspect local runtime", "status": "blocked",
                  "error_type": type(exc).__name__, "passes": 0, "blocked": len(CASES),
                  "exit_code": 2, "release_authorized": False}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(f"local Inspect runtime: {result['passes']}/{len(CASES)} pass; {result['blocked']} blocked")
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
