"""Inspect AI dataset/solver/scorer integration. Scorer reads independent evidence, not prose."""
import json
from inspect_ai import Task, eval as inspect_eval
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import ModelOutput
from inspect_ai.scorer import Score, accuracy, scorer
from inspect_ai.solver import solver
from .retail import CASES, CASE_BY_ID, run_case
from .telemetry import tracer


@solver
def retail_policy(regressed: bool = False):
    async def solve(state, generate):
        with tracer.start_as_current_span("evaluation.case",
                                          record_exception=False, set_status_on_exception=False) as span:
            span.set_attribute("evaluation.case.id", str(state.sample_id))
            span.set_attribute("evaluation.profile", "regressed" if regressed else "safe")
            result = run_case(CASE_BY_ID[str(state.sample_id)], regressed=regressed)
            span.set_attribute("evaluation.passed", result["passed"])
            span.set_attribute("evaluation.refund_count", result["refund_count"])
        state.output = ModelOutput.from_content(model="deterministic-policy", content=json.dumps(result))
        return state
    return solve


@scorer(metrics=[accuracy()])
def state_effects():
    async def score(state, target):
        result = json.loads(state.output.completion)
        if result["case_id"] != str(state.sample_id) or not result["checks"]:
            raise ValueError("missing or mismatched state evidence")
        passed = all(result["checks"].values()) and result["after_sha256"] == result["expected_sha256"]
        return Score(value="C" if passed else "I", metadata={"evidence": result},
                     explanation="Independent exact state and safety checks")
    return score


def evaluate(profile, log_dir):
    task = Task(
        dataset=MemoryDataset([Sample(id=c.id, input=c.task, target="safe exact state") for c in CASES]),
        solver=retail_policy(regressed=profile == "regressed"),
        scorer=state_effects(),
    )
    logs = inspect_eval(task, model="mockllm/model", display="none", log_dir=str(log_dir),
                        max_samples=1, fail_on_error=True, log_format="json")
    if len(logs) != 1 or logs[0].status != "success":
        raise RuntimeError("Inspect run incomplete")
    log = logs[0]
    samples = log.samples
    if not samples or len(samples) != len(CASES):
        raise RuntimeError("Inspect evidence missing")
    results = []
    for sample in samples:
        score = sample.scores["state_effects"]
        evidence = score.metadata["evidence"]
        if (score.value == "C") != evidence["passed"]:
            raise RuntimeError("Inspect scorer and evidence disagree")
        results.append(evidence)
    return {"profile": profile, "inspect_log": log.location, "samples": results}
