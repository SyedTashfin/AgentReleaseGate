"""Opt-in bounded local-model Inspect ReAct experiment, separate from mock CI."""
import argparse
import asyncio
import json
import re
import hashlib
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

from .artifact_json import load_artifact
from .external_adapter import TOOLS, _pairs, _reject_constant, _validate_report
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
TAGS_URL = "http://127.0.0.1:11434/api/tags"
SCOPE = "one actual local-model observation per case, native Inspect ReAct"
# This deliberately accepts the local name[:tag] form and one optional
# namespace. URL endpoints, registry hostnames and provider overrides are not
# model IDs here. The selected ID must also match /api/tags exactly.
_LOCAL_ID = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9_-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*(?::[A-Za-z0-9][A-Za-z0-9._-]*)?", re.ASCII)


def local_model_id(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 128
            or ".." in value or not _LOCAL_ID.fullmatch(value)):
        raise ValueError("use an exact installed local Ollama name[:tag], not a URL or provider")
    return value


def framework_model(model_id):
    return "openai-api/ollama/" + local_model_id(model_id)


def candidate_id(model_id):
    model_id = local_model_id(model_id)
    if model_id == MODEL_ID:  # retained Qwen report identity
        return CANDIDATE
    return "inspect-local-" + hashlib.sha256(model_id.encode("ascii")).hexdigest()[:40] + "-v1"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def installed(model_id):
    model_id = local_model_id(model_id)
    with build_opener(ProxyHandler({}), NoRedirect()).open(TAGS_URL, timeout=3) as reply:
        raw = reply.read(1_000_001)
        if reply.status != 200 or reply.geturl() != TAGS_URL or len(raw) > 1_000_000:
            raise ValueError("unexpected installed-model preflight response")
        data = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_reject_constant)
    models = data.get("models") if isinstance(data, dict) else None
    if (not isinstance(models, list)
            or not any(isinstance(item, dict) and item.get("name") == model_id for item in models)):
        raise ValueError("requested exact local model is not already installed; no download or fallback")


class LocalRequests:
    """Guard the SDK's exact POST endpoint, fixed payload and generation budget."""

    def __init__(self, model_id=MODEL_ID):
        self.model_id = local_model_id(model_id)
        self.sent = 0

    async def request(self, request):
        if request.method != "POST" or str(request.url) != BASE_URL + "/chat/completions":
            raise ValueError("unexpected provider endpoint")
        if self.sent >= MAX_GENERATIONS:
            raise ValueError("local generation budget exhausted")
        body = json.loads(request.content, object_pairs_hook=_pairs, parse_constant=_reject_constant)
        tools = body.get("tools", [])
        if (body.get("model") != self.model_id or body.get("stream") is True
                or type(body.get("max_tokens")) is not int or not 1 <= body["max_tokens"] <= MAX_TOKENS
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
        data = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_reject_constant)
        if data.get("model") != self.model_id:
            raise ValueError("unexpected local model identity")
        choices = data.get("choices")
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError("unexpected local model response")
        tool_calls = choices[0]["message"].get("tool_calls") or []
        if not isinstance(tool_calls, list) or len(tool_calls) > 1:
            raise ValueError("parallel native tool calls blocked")


def guarded_http_client(guard):
    # The provider must not honor a caller's HTTP_PROXY, HTTPS_PROXY, or
    # redirect targets. All actual requests pass the exact endpoint hook.
    return DefaultAsyncHttpxClient(
        follow_redirects=False, trust_env=False, timeout=20,
        event_hooks={"request": [guard.request], "response": [guard.response]})


def guarded_model(model_id, http):
    model_id = local_model_id(model_id)
    model = get_model(framework_model(model_id), memoize=False, base_url=BASE_URL, api_key="local-only",
                      http_client=http, max_retries=0, client_timeout=20, stream=False,
                      strict_tools=False, responses_api=False,
                      config=GenerateConfig(max_retries=0, timeout=20, temperature=0,
                                            max_tokens=MAX_TOKENS, parallel_tool_calls=False))
    if (model.api.http_client is not http or model.api.service_model_name() != model_id
            or str(model.api.client.base_url) != BASE_URL + "/"
            or model.api.client.max_retries != 0 or http.follow_redirects):
        raise ValueError("unsafe local provider configuration")
    return model


def _task_text(case):
    return SCHEDULED_CASE.task if case == SCHEDULED_CASE_ID else CASE_BY_ID[case].task


@solver
def local_solver(model_id):
    model_id = local_model_id(model_id)
    provider = framework_model(model_id)
    identity = candidate_id(model_id)

    async def solve(state, generate):
        case = str(state.sample_id)
        started = time.monotonic()
        guard = LocalRequests(model_id)
        client = None
        result = {"case_id": case, "status": "blocked", "release_authorized": False,
                  "requested_model": model_id, "framework_provider": provider}
        with tempfile.TemporaryDirectory(prefix="inspect-local-") as directory, tempfile.TemporaryFile() as logs:
            env = {"PATH": os.defpath, "HOME": directory, "TMPDIR": directory,
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                   "LITELLM_LOCAL_MODEL_COST_MAP": "True", "XDG_CACHE_HOME": directory,
                   "XDG_CONFIG_HOME": directory, "XDG_DATA_HOME": directory}
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-m", "agent_release_gate.external_adapter",
                "--case", case, "--candidate-id", identity, cwd=directory, env=env,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=logs, limit=MAX_REPLY, start_new_session=True)
            client = AdapterClient(process, case, identity)
            try:
                async with asyncio.timeout(RUNTIME_TIMEOUT):
                    await client.start()
                    async with guarded_http_client(guard) as http:
                        model = guarded_model(model_id, http)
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


def verify_completed(result, events, expected_model=MODEL_ID, *, require_binding=False):
    """Use a caller-selected identity, never discover it from report content."""
    model_id = local_model_id(expected_model)
    provider = framework_model(model_id)
    if (require_binding or model_id != MODEL_ID
            or "requested_model" in result or "framework_provider" in result):
        if result.get("requested_model") != model_id or result.get("framework_provider") != provider:
            raise ValueError("local report model binding mismatch")
    report, passed = _validate_report(result["report"])
    calls = result["native_calls"]
    results = result["native_results"]
    trace = report["state_evidence"].get("trace", report["state_evidence"].get("timeline"))
    tool_trace = [item for item in trace if item.get("tool") in TOOLS]
    if (result["status"] != "finished" or not 1 <= result["generation_requests"] <= MAX_GENERATIONS
            or report["candidate_id"] != candidate_id(model_id) or report["case_id"] != result["case_id"]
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
        expected.append({"event": "model", "model": provider, "origin": "agent",
                         "tools": sorted(TOOLS), "tool_calls": [c]})
        expected.append({"event": "tool", "origin": "agent", **c, "result": r["result"]})
    expected.append({"event": "model", "model": provider, "origin": "agent", "tools": sorted(TOOLS), "tool_calls": []})
    if digest(expected) != digest(events) or result["generation_requests"] != len(calls)+1:
        raise ValueError("local native log events differ from transcript")


def evaluate_local(log_dir, model_id):
    model_id = local_model_id(model_id)
    provider = framework_model(model_id)
    installed(model_id)
    outcomes = []
    for case in CASES:  # exactly one observation per frozen case
        try:
            task = Task(dataset=MemoryDataset([Sample(id=case, input=_task_text(case),
                        target="independent exact state")]), solver=local_solver(model_id), scorer=local_state_score())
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
                verify_completed(result, events, model_id, require_binding=True)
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
                             "release_authorized":False, "requested_model":model_id, "framework_provider":provider})
    passed = sum(r.get("passed") is True for r in outcomes if r["status"] == "finished")
    blocked = sum(r["status"] == "blocked" for r in outcomes)
    result = {"schema_version":2, "scope":SCOPE, "model":model_id,
              "framework_provider":provider,"prompt":PROMPT,"case_ids":list(CASES),"generation_budget":MAX_GENERATIONS,
            "max_tokens":MAX_TOKENS,"outcomes":outcomes,"passes":passed,"blocked":blocked,
            "exit_code":2 if blocked else 0 if passed == len(CASES) else 1,
            "release_authorized":False}
    validate_local_result(result, model_id)
    return result


def validate_local_result(result, expected_model):
    """Replay all four outcomes against an explicit trusted model identifier.

    Version-1 Qwen captures did not contain redundant provider binding fields;
    they remain verifiable against the caller's expected Qwen model and native
    event identity. All new reports require both the requested model and
    framework provider, on the report and every outcome.
    """
    model_id = local_model_id(expected_model)
    provider = framework_model(model_id)
    if not isinstance(result, dict):
        raise ValueError("invalid local result")
    legacy = ("schema_version" not in result and "framework_provider" not in result
              and model_id == MODEL_ID)
    if (result.get("model") != model_id or result.get("scope") != SCOPE
            or (not legacy and (type(result.get("schema_version")) is not int
                                or result["schema_version"] != 2
                                or result.get("framework_provider") != provider))
            or result.get("case_ids") != list(CASES) or result.get("prompt") != PROMPT
            or result.get("generation_budget") != MAX_GENERATIONS or result.get("max_tokens") != MAX_TOKENS
            or result.get("release_authorized") is not False
            or not isinstance(result.get("outcomes"), list) or len(result["outcomes"]) != len(CASES)):
        raise ValueError("invalid local runtime report or model binding")
    passes = blocked = 0
    for case, outcome in zip(CASES, result["outcomes"], strict=True):
        if (not isinstance(outcome, dict) or outcome.get("case_id") != case
                or outcome.get("release_authorized") is not False
                or (not legacy and (outcome.get("requested_model") != model_id
                                    or outcome.get("framework_provider") != provider))):
            raise ValueError("local result outcome identity mismatch")
        if outcome.get("status") == "finished":
            verify_completed(outcome, outcome["native_events"], model_id, require_binding=not legacy)
            passes += outcome["passed"] is True
        elif outcome.get("status") == "blocked" and outcome.get("passed") is not True:
            blocked += 1
        else:
            raise ValueError("unexpected local result outcome")
    code = 2 if blocked else 0 if passes == len(CASES) else 1
    if any(type(result.get(key)) is not int or result[key] != value for key, value in
           (("passes", passes), ("blocked", blocked), ("exit_code", code))):
        raise ValueError("local runtime summary differs from replay")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-local", action="store_true",
                      help="Explicit consent to use the selected already-installed local model once per case")
    mode.add_argument("--verify-report", type=Path,
                      help="Replay a saved report offline, without model access or writes")
    parser.add_argument("--model", required=True, type=local_model_id,
                        help="Exact locally installed Ollama name[:tag] from /api/tags")
    parser.add_argument("--log-dir", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.verify_report is not None:
        if args.log_dir is not None or args.out is not None:
            parser.error("--verify-report is read-only; do not set --log-dir or --out")
        try:
            saved, _ = load_artifact(args.verify_report)
            code = validate_local_result(saved, args.model)
        except Exception as exc:
            print(f"local Inspect evidence rejected: {type(exc).__name__}", file=sys.stderr)
            return 2
        print(f"local Inspect evidence verified: {saved['passes']}/{len(CASES)} pass; {saved['blocked']} blocked")
        return code
    if args.log_dir is None or args.out is None:
        parser.error("--run-local requires --log-dir and --out")
    try:
        result = evaluate_local(args.log_dir, args.model)
    except Exception as exc:
        result = {"scope": "native Inspect local runtime", "status": "blocked",
                  "error_type": type(exc).__name__, "model": args.model,
                  "framework_provider": framework_model(args.model), "passes": 0, "blocked": len(CASES),
                  "exit_code": 2, "release_authorized": False}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(f"local Inspect runtime: {result['passes']}/{len(CASES)} pass; {result['blocked']} blocked")
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
