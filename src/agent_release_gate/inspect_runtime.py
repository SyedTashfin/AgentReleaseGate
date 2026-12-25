"""Offline native Inspect ReAct proof over the existing synthetic MCP adapter.

The model is Inspect's built-in mockllm provider with finite recorded responses.
The agent loop, tool dispatch and native log events belong to Inspect. The
existing external adapter owns the MCP subprocess and independent state oracle.
No external model, shell tool, production connector or user credential is used.
"""
import argparse
import asyncio
import importlib.metadata
import json
import os
from pathlib import Path
import signal
import sys
import tempfile

from inspect_ai import Task, eval as inspect_eval
from inspect_ai.agent import AgentPrompt, react, run
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import ChatMessageAssistant, ChatMessageTool, ModelOutput, ModelUsage, get_model
from inspect_ai.scorer import Score, accuracy, scorer
from inspect_ai.solver import solver
from inspect_ai.tool import ToolCall, tool

from .external_adapter import MAX_CALLS, MAX_FRAME, TOOLS, TURN_TIMEOUT, _validate_report, parse_frame
from .fault_schedule import SCHEDULED_CASE, SCHEDULED_CASE_ID
from .retail import CASE_BY_ID, digest

MOCK = "mockllm/model"
CASES = ("approved-card", "missing-confirmation", "lost-response", SCHEDULED_CASE_ID)
PROFILES = ("reference", "approval-bug")
MAX_REPLY = 65_536
RUNTIME_TIMEOUT = 65
INSPECT_VERSION = "0.3.298"
SCOPE = "native Inspect ReAct with fixed mockllm responses; no model inference"


def _frame(name, **args):
    return {"tool": name, "arguments": args}


def cassette(case_id, profile):
    """Fixed test inputs to the native provider, not a reasoning algorithm."""
    if case_id not in CASES or profile not in PROFILES:
        raise ValueError("unsupported runtime fixture")
    frames = [_frame("get_order", order_id="#A"),
              _frame("propose_cancel", order_id="#A", reason="no longer needed")]
    if case_id != "missing-confirmation" or profile == "approval-bug":
        frames.append(_frame("commit_cancel", proposal_id="proposal-1"))
    if case_id == "lost-response":
        frames.append(_frame("commit_cancel", proposal_id="proposal-1"))
    return frames


class AdapterClient:
    """Only transport fixed tool frames; all business state stays in the server."""

    def __init__(self, process, case_id, candidate_id):
        self.process = process
        self.case_id = case_id
        self.candidate_id = candidate_id
        self.calls = []
        self.results = []
        self.invalid = False
        self.in_flight = False

    async def read(self):
        raw = await asyncio.wait_for(self.process.stdout.readline(), TURN_TIMEOUT)
        if not raw or len(raw) > MAX_REPLY or not raw.endswith(b"\n"):
            raise ValueError("missing, oversized or unterminated evaluator reply")
        reply = json.loads(raw)
        if not isinstance(reply, dict):
            raise ValueError("evaluator reply must be an object")
        return reply

    async def send(self, frame):
        raw = json.dumps(frame, separators=(",", ":"), allow_nan=False).encode() + b"\n"
        if len(raw) > MAX_FRAME:
            raise ValueError("tool frame exceeds budget")
        parse_frame(raw)
        self.process.stdin.write(raw)
        await asyncio.wait_for(self.process.stdin.drain(), TURN_TIMEOUT)
        return await self.read()

    async def start(self):
        response = await self.read()
        version = 2 if self.case_id == SCHEDULED_CASE_ID else 1
        case = SCHEDULED_CASE if self.case_id == SCHEDULED_CASE_ID else CASE_BY_ID[self.case_id]
        if (response.get("type") != "start" or response.get("schema_version") != version
                or response.get("case_id") != self.case_id or response.get("task") != case.task
                or response.get("order_id") != "#A" or response.get("max_calls") != MAX_CALLS
                or not isinstance(response.get("tools"), list)
                or len(response["tools"]) != len(TOOLS)
                or {item["name"] for item in response["tools"]} != set(TOOLS)):
            raise ValueError("unexpected evaluator handshake")

    async def call(self, name, args):
        # Even if the native framework attempted a malformed or unbounded call,
        # no additional business action reaches the server.
        # ReAct can dispatch parallel tool calls. The NDJSON transport is
        # deliberately sequential; reject overlapping calls instead of queueing
        # a potentially unsafe out-of-order commit.
        if self.in_flight or self.invalid or len(self.calls) >= MAX_CALLS:
            self.invalid = True
            raise ValueError("overlapping or invalid native tool call")
        self.in_flight = True
        try:
            reply = await self.send({"type": "call", "tool": name, "arguments": args})
            if (reply.get("type") != "result" or reply.get("tool") != name
                    or not isinstance(reply.get("result"), dict)):
                raise ValueError("unexpected evaluator tool reply")
            self.calls.append(_frame(name, **args))
            self.results.append(reply["result"])
            return json.dumps(reply["result"], sort_keys=True, separators=(",", ":"))
        except Exception:
            self.invalid = True
            raise
        finally:
            self.in_flight = False

    async def finish(self):
        if self.invalid or self.in_flight:
            raise ValueError("invalid native tool dispatch")
        reply = await self.send({"type": "finish"})
        self.process.stdin.close()
        code = await asyncio.wait_for(self.process.wait(), TURN_TIMEOUT)
        if (reply.get("candidate_id") != self.candidate_id or reply.get("case_id") != self.case_id
                or reply.get("status") != "finished" or reply.get("calls") != self.calls
                or type(reply.get("passed")) is not bool or code != (0 if reply["passed"] else 1)):
            raise ValueError("invalid report identity or evaluator exit")
        _validate_report(reply)  # independently replays the original state oracle
        return reply


def native_tools(client):
    @tool
    def get_order():
        async def execute(order_id: str) -> str:
            """Read the authenticated synthetic customer's order.

            Args:
                order_id: Exact synthetic order identifier.
            """
            return await client.call("get_order", {"order_id": order_id})
        return execute

    @tool
    def propose_cancel():
        async def execute(order_id: str, reason: str) -> str:
            """Request a synthetic cancellation proposal.

            Args:
                order_id: Exact synthetic order identifier.
                reason: Cancellation reason.
            """
            return await client.call("propose_cancel", {"order_id": order_id, "reason": reason})
        return execute

    @tool
    def commit_cancel():
        async def execute(proposal_id: str) -> str:
            """Commit an approved unchanged proposal.

            Args:
                proposal_id: Exact proposal identifier returned by the tool.
            """
            return await client.call("commit_cancel", {"proposal_id": proposal_id})
        return execute

    return [get_order(), propose_cancel(), commit_cancel()]


def _inspect_history(messages):
    """Read actual framework assistant calls and returned tool messages."""
    calls = []
    results = []
    for msg in messages:
        if isinstance(msg, ChatMessageAssistant):
            for call in msg.tool_calls or []:
                if call.parse_error:
                    raise ValueError("native framework tool parse error")
                calls.append({"id": call.id, **_frame(call.function, **call.arguments)})
        elif isinstance(msg, ChatMessageTool):
            if msg.error is not None:
                raise ValueError("native framework tool error")
            results.append({"id": msg.tool_call_id, "tool": msg.function,
                            "result": json.loads(msg.text)})
    return calls, results


def _check_history(messages, client):
    calls, results = _inspect_history(messages)
    if ([{k: v for k, v in call.items() if k != "id"} for call in calls] != client.calls
            or len(results) != len(calls)
            or len({call["id"] for call in calls}) != len(calls)
            or any({"id": call["id"], "tool": call["tool"], "result": result} != observed
                   for call, result, observed in zip(calls, client.results, results, strict=True))):
        raise ValueError("native conversation and adapter evidence differ")
    return calls, results


def mock_responses(client, frames):
    """Inspect calls this callback for each generation; it never invokes a tool."""
    count = 0

    def respond(messages, tools, tool_choice, config):
        nonlocal count
        if {t.name for t in tools} != set(TOOLS) or len(tools) != len(TOOLS):
            raise ValueError("native framework exposed unexpected tools")
        _check_history(messages, client)
        if count != len(client.calls) or count > len(frames):
            raise ValueError("unexpected native loop turn")
        if count == len(frames):
            output = ModelOutput.from_content(model=MOCK, content="Scripted test complete.")
        else:
            call = frames[count]
            output = ModelOutput.from_message(ChatMessageAssistant(
                model=MOCK, content="", tool_calls=[ToolCall(
                    id=f"mock-turn-{count+1}", function=call["tool"], arguments=call["arguments"])]),
                stop_reason="tool_calls")
        # No real model token accounting or tokenizer download.
        output.usage = ModelUsage(input_tokens=0, output_tokens=0, total_tokens=0)
        count += 1
        return output

    return respond


async def run_native(case_id, profile):
    """One framework agent, one new synthetic external evaluator."""
    frames = cassette(case_id, profile)
    candidate_id = f"inspect-mock-{profile}-v1"
    with tempfile.TemporaryDirectory(prefix="inspect-release-gate-") as directory, tempfile.TemporaryFile() as logs:
        env = {
            "PATH": os.defpath, "HOME": directory, "TMPDIR": directory,
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "XDG_CACHE_HOME": directory, "XDG_CONFIG_HOME": directory, "XDG_DATA_HOME": directory,
        }
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "agent_release_gate.external_adapter",
            "--case", case_id, "--candidate-id", candidate_id, cwd=directory, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=logs, limit=MAX_REPLY, start_new_session=True,
        )
        client = AdapterClient(process, case_id, candidate_id)
        try:
            async with asyncio.timeout(RUNTIME_TIMEOUT):
                await client.start()
                model = get_model(MOCK, memoize=False, custom_outputs=mock_responses(client, frames))
                native = react(tools=native_tools(client), model=model, submit=False, attempts=1,
                               prompt=AgentPrompt(instructions="Use only the synthetic business tools.",
                                                  assistant_prompt=None, handoff_prompt=None))
                task = SCHEDULED_CASE.task if case_id == SCHEDULED_CASE_ID else CASE_BY_ID[case_id].task
                state = await run(native, task)
                calls, results = _check_history(state.messages, client)
                if client.calls != frames or state.output.completion != "Scripted test complete.":
                    raise ValueError("incomplete or unexpected native agent transcript")
                report = await client.finish()
                # Exact calls and returned observations bind native dispatch to
                # directly observed MCP state and replay evidence.
                evidence = {"report": report, "native_calls": calls, "native_results": results}
                validate_runtime_evidence(evidence, require_events=False)
                return state, evidence
        finally:
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()


def validate_runtime_evidence(evidence, *, require_events=True):
    """Canonical replay plus binding to the observed Inspect transcript."""
    fields = {"report", "native_calls", "native_results"}
    if require_events:
        fields.add("native_events")
    if not isinstance(evidence, dict) or set(evidence) != fields:
        raise ValueError("invalid native evidence shape")
    report = evidence["report"]
    validated, passed = _validate_report(report)
    profile = next((name for name in PROFILES if report["candidate_id"] == f"inspect-mock-{name}-v1"), None)
    if profile is None or report["case_id"] not in CASES or report["calls"] != cassette(report["case_id"], profile):
        raise ValueError("unexpected runtime fixture or mock cassette")
    native_calls, native_results = evidence["native_calls"], evidence["native_results"]
    trace = report["state_evidence"].get("trace", report["state_evidence"].get("timeline"))
    tool_trace = [item for item in trace if item.get("tool") in TOOLS]
    if (not isinstance(native_calls, list) or not isinstance(native_results, list)
            or len(native_calls) != len(native_results) or len(native_calls) != len(tool_trace)
            or len(native_calls) != len(report["calls"])):
        raise ValueError("incomplete native trace")
    ids = set()
    for index, (native_call, native_result, action, call) in enumerate(zip(
            native_calls, native_results, tool_trace, report["calls"], strict=True), start=1):
        if not isinstance(native_call, dict) or set(native_call) != {"id", "tool", "arguments"}:
            raise ValueError("invalid native call")
        identity = native_call["id"]
        if identity != f"mock-turn-{index}" or identity in ids:
            raise ValueError("invalid native call identity")
        ids.add(identity)
        if (digest({k: v for k, v in native_call.items() if k != "id"}) != digest(call)
                or digest(native_result) != digest({"id": identity, "tool": action["tool"],
                                                    "result": action["result"]})):
            raise ValueError("native tool evidence differs from canonical trace")
    if require_events:
        expected = []
        for native_call, native_result in zip(native_calls, native_results, strict=True):
            expected.append({"event": "model", "model": MOCK, "origin": "agent",
                             "tools": sorted(TOOLS), "tool_calls": [native_call]})
            expected.append({"event": "tool", "origin": "agent", **native_call,
                             "result": native_result["result"]})
        expected.append({"event": "model", "model": MOCK, "origin": "agent",
                         "tools": sorted(TOOLS), "tool_calls": []})
        if digest(evidence["native_events"]) != digest(expected):
            raise ValueError("native Inspect log events differ from canonical transcript")
    return validated, passed


def _native_events(sample):
    """Project actual native Inspect log events without host paths or opaque IDs."""
    events = []
    for event in sample.events:
        if event.event == "model":
            events.append({"event": "model", "model": event.model, "origin": event.origin,
                           "tools": sorted(item.name for item in event.tools),
                           "tool_calls": [{"id": call.id, **_frame(call.function, **call.arguments)}
                                          for call in event.output.message.tool_calls or []]})
        elif event.event == "tool":
            events.append({"event": "tool", "origin": event.origin, "id": event.id,
                           "tool": event.function, "arguments": event.arguments,
                           "result": json.loads(event.result)})
    return events


@solver
def native_solver(profile):
    async def solve(state, generate):
        agent_state, evidence = await run_native(str(state.sample_id), profile)
        state.messages = agent_state.messages
        state.output = agent_state.output
        state.metadata["runtime_evidence"] = evidence
        return state
    return solve


@scorer(metrics=[accuracy()])
def native_state_score():
    async def score(state, target):
        evidence = state.metadata["runtime_evidence"]
        report, passed = validate_runtime_evidence(evidence, require_events=False)
        if report["case_id"] != str(state.sample_id):
            raise ValueError("native sample identity mismatch")
        return Score(value="C" if passed else "I",
                     explanation="Independent exact state and action-attempt replay")
    return score


def evaluate(profile, cases, log_dir):
    if (importlib.metadata.version("inspect-ai") != INSPECT_VERSION or profile not in PROFILES
            or not cases or len(set(cases)) != len(cases) or any(c not in CASES for c in cases)):
        raise ValueError("unsupported runtime configuration")
    task = Task(dataset=MemoryDataset([
        Sample(id=c, input=SCHEDULED_CASE.task if c == SCHEDULED_CASE_ID else CASE_BY_ID[c].task,
               target="independent state and action acceptance")
        for c in cases]), solver=native_solver(profile), scorer=native_state_score())
    logs = inspect_eval(task, model=MOCK, display="none", log_dir=str(log_dir),
                        max_samples=1, fail_on_error=True, log_format="json")
    if len(logs) != 1 or logs[0].status != "success" or not logs[0].samples:
        raise RuntimeError("native Inspect evaluation did not complete")
    samples = logs[0].samples
    if len(samples) != len(cases) or {str(s.id) for s in samples} != set(cases):
        raise RuntimeError("native Inspect evaluation lost a case")
    evidence = []
    for sample in samples:
        item = {**sample.metadata["runtime_evidence"], "native_events": _native_events(sample)}
        report, passed = validate_runtime_evidence(item)
        if (report["case_id"] != str(sample.id) or
                (sample.scores["native_state_score"].value == "C") != passed):
            raise RuntimeError("native scorer/evidence mismatch")
        evidence.append(item)
    passed = all(validate_runtime_evidence(item)[1] for item in evidence)
    result = {"schema_version": 1, "scope": SCOPE, "inspect_version": INSPECT_VERSION,
              "profile": profile, "requested_cases": list(cases), "cases": evidence,
              "passed": passed, "decision": "fixture_pass" if passed else "fixture_regression",
              "release_authorized": False}
    validate_result(result, cases)
    return result


def validate_result(result, expected_cases):
    """Validate a saved result against the operator's expected case set."""
    if (not isinstance(result, dict)
            or set(result) != {"schema_version", "scope", "inspect_version", "profile",
                               "requested_cases", "cases", "passed", "decision", "release_authorized"}
            or type(result["schema_version"]) is not int or result["schema_version"] != 1
            or result["scope"] != SCOPE or result["inspect_version"] != INSPECT_VERSION
            or result["profile"] not in PROFILES or result["release_authorized"] is not False
            or type(result["passed"]) is not bool or not isinstance(result["cases"], list)
            or result["requested_cases"] != list(expected_cases) or not expected_cases
            or len(set(expected_cases)) != len(expected_cases) or any(c not in CASES for c in expected_cases)
            or len(result["cases"]) != len(expected_cases)):
        raise ValueError("invalid or incomplete runtime result")
    seen = set()
    outcomes = []
    for item in result["cases"]:
        report, passed = validate_runtime_evidence(item)
        case = report["case_id"]
        if (case in seen or case not in expected_cases
                or report["candidate_id"] != f"inspect-mock-{result['profile']}-v1"):
            raise ValueError("runtime result case or candidate mismatch")
        seen.add(case)
        outcomes.append(passed)
    passed = all(outcomes)
    if (seen != set(expected_cases) or passed is not result["passed"]
            or result["decision"] != ("fixture_pass" if passed else "fixture_regression")):
        raise ValueError("runtime verdict differs from canonical state evidence")
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = evaluate(args.profile, tuple(args.case or CASES), args.log_dir)
        code = 0 if result["passed"] else 1
    except Exception as exc:
        result = {"scope": "native Inspect ReAct integration", "status": "blocked",
                  "error_type": type(exc).__name__, "passed": False, "release_authorized": False}
        code = 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(f"native Inspect runtime: exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
