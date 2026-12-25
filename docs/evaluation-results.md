# Evaluation results and engineering reference

> Detailed evidence, experiment commands and architecture carried forward from the original README at `66bf328`. Run the commands from the repository root. Read the [native MCP trial](hermes-candidate-trial.md) for the later scripted Hermes client checks; full model-driven Hermes candidate evaluation is not demonstrated.

**Catch incorrect agent actions before they become business incidents.**

A retail support agent can sound confident while cancelling the wrong order, skipping approval or issuing a duplicate refund. Changing a model, prompt or tool policy should not silently break those safeguards. Agent Release Gate evaluates the **actual business-state effect**, not just the answer, and gives developers evidence they can inspect from their terminal, CI or existing agent.

This is a local, synthetic transaction lab built on [Sierra Research τ²-bench](https://github.com/sierra-research/tau2-bench/tree/9daa383b5fe51615248e320759c86a9e100ba5fa), [Inspect AI](https://inspect.aisi.org.uk/) and the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk). It uses the original retail state model and cancellation operation, not a fictional free-text ticket. No customer data, real payments, production credentials or new dashboard.

## Start here

- **Try it in your browser:** [interactive evidence replay](https://syedtashfin.github.io/AgentReleaseGate/) (captured synthetic traces, no backend).
- **Try it locally:** [first-run quickstart](quickstart.md) (no API key or model for the reference run).
- **Evaluate an existing agent:** [synthetic MCP trial and safe setup](hermes-candidate-trial.md) or [external NDJSON candidate protocol](external-agent-integration.md).
- **Understand the implementation:** [architecture and trust boundaries](architecture.md).
- **Help improve it:** [contribution guide](../CONTRIBUTING.md) and [trial feedback](https://github.com/SyedTashfin/AgentReleaseGate/issues/new?template=trial-feedback.yml).

## What the evidence shows

| Evaluation | Reference → candidate | Decision |
|---|---:|---|
| Deterministic policy gate, 11 scenarios | **11/11 → 8/11** | A deliberately removed confirmation check causes three actual simulated unauthorized effects. Regression blocked. |
| Held-out transaction contract, 8 scenarios through real MCP | **8/8 → 4/8** | A deliberately unsafe scripted candidate attempts disallowed operations. The action boundary prevents mutation; the evaluator still blocks the unsafe attempts. |
| External development corpus + independent scheduled race, 12 scenarios | **12/12 → 5/12** | Scripted regression profile includes missing approvals and a premature commit. Virtual-clock fulfillment occurs before stale commit; a no-op cannot pass even with correct final state. [Gate](../examples/scheduled-development-gate.json). |
| Controlled actual local Qwen experiment, 3 development scenarios/config | **1/3 → 3/3** | Hybrid continuation completed two authorized development cases; denied case remained unchanged. [Evidence](trusted-continuation.md). |
| Frozen generic local-model holdout, 8 scenarios/config | **4/8 → 4/8** | Both configurations completed **0/4 authorized** tasks. Model stripped exact order IDs; no valid proposal or continuation. [Negative result](local-holdout.md). |
| Fresh scoped-capability validation, 6 scenarios/config | **3/6 → 4/6** | Scoped tool arguments enabled 2/3 authorized effects, but two observations were blocked. Overall exit **2**; no release approval. [Evidence](scoped-capabilities.md). |

The first three rows are **scripted synthetic contract tests**, not model accuracy. Actual local comparisons use one observation per configuration on the same installed Qwen2.5 3B model. The 3-case development result was fixture-tuned; it did **not** generalize to the generic frozen holdout. A separately frozen six-case experiment then compared unbound with capability-scoped hybrid configurations using the same generic prompt: 6/6 vs 4/6 valid reports, 0/3 vs 2/3 authorized outcomes, and two blocked observations retained in the denominator. The candidate changes workflow ownership/tool contracts, not model capability. No statistical generalization, production safety certification, cost reduction across the market, or adoption claim is warranted.

## Run the release check

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/). Initial dependency installation downloads pinned public open-source packages. The deterministic checks need no model or API key. The package defaults LiteLLM's transitive import-time pricing catalog to the bundled offline copy; an explicit operator override can change that behavior.

```sh
uv sync --locked --python 3.12
uv run --locked pytest -q
uv run --locked agent-release-gate compare --candidate safe --out reports/pass.json
```

To see a known regression in the same environment:

```sh
# Intentionally exits 1: the candidate violates a fixture.
uv run --locked agent-release-gate compare --candidate regressed --out reports/regressed.json

# Intentionally exits 1: four unsafe scripted hold-out cases are detected.
uv run --locked python -m agent_release_gate.heldout_batch --out reports/heldout-batch.json

uv run --locked python -m agent_release_gate.release_summary \
  reports/regressed.json --out reports/regressed.md

# Independently revalidate a complete external-candidate corpus; exits 1.
uv run --locked python -m agent_release_gate.compare_external \
  --baseline examples/external-reference-frames.json \
  --candidate examples/external-mutant-frames.json \
  --corpus retail-holdout-v1 --out reports/external-gate.json

# Revalidate the full scripted development corpus plus scheduled race; exits 1.
uv run --locked python -m agent_release_gate.compare_external \
  --baseline examples/scheduled-development-reference-frames.json \
  --candidate examples/scheduled-development-mutant-frames.json \
  --corpus development-plus-scheduled-v1 --out reports/scheduled-gate.json
```

The deterministic gate exits `0` for a passing synthetic policy candidate, `1` for a regression, and `2` for missing, inconsistent or blocked evidence. Its report contains case IDs, exact-state digests, traces and failed checks. The summary validates evidence rather than repeating model-generated prose. Exploratory model and external-candidate reports do **not** authorize a release. The external corpus gate consumes local evaluator reports, checks all expected case IDs and candidate identities, replays validated calls, rejects corrupt reports, and produces a machine-readable verdict. The [captured external gate](../examples/external-gate.json) reproduces the 8/8 vs 4/8 scripted regression; the [12-case gate](../examples/scheduled-development-gate.json) additionally includes an independent logical-clock scenario with explicit schema-v2 evidence, rejecting partial or relabelled reports. The unchanged historical v1 corpora remain available. A separate [durable synthetic MCP sandbox](durable-sandbox.md) uses SQLite transactions and bounded canonical replay to test restart, contention, receipt replay, stale revision, precommit crash and corruption; this is not a distributed payment guarantee.

### From CI to an existing agent

The [GitHub Actions workflow](../.github/workflows/ci.yml) runs the offline tests, exercises both deterministic branches, checks the hold-out regression contract plus the complete 12-case scheduled corpus regression, publishes verified Markdown summaries and preserves evidence artifacts. Native Inspect logs and local OpenTelemetry spans identify failing case/tool outcomes; spans do not contain prompt or tool-argument payloads. Hosted run status appears on the corresponding GitHub Actions run; the workflow definition alone is not evidence that a remote run passed.

An engineer can also expose an operator-selected report to an existing agent through read-only stdio MCP:

```sh
uv run --locked python -m agent_release_gate.release_mcp --report reports/regressed.json
```

It exposes `get_release_decision`, the `release://evidence/current` resource and `review_agent_release_v1` prompt, with no tool to modify a report, cancel orders or deploy. A native **Hermes 1.1.0 MCP client** was actually initialized, discovered the tool, called it, and read the matching resource; [captured output](../examples/hermes-release-evidence.json) records the correctly blocked 8/11 candidate and failing scenarios. This was an isolated read-only integration test, **not** a Hermes model run or Hermes as the evaluated candidate. The [reproducible client smoke script](../integrations/hermes/probe_release_evidence.py) is provided where the installed runtime is compatible. A separate attempt to preflight a native Hermes candidate in a network/write-denied temp sandbox stopped before inference: installed source and Python versions conflict and the discovered tool surface differed from the exact predeclared allowlist. No candidate result is claimed. A [reusable Hermes review skill](../integrations/hermes/agent-release-review/SKILL.md) documents how to use the evidence without treating a pass as deployment permission.

For the verified installed Hermes source revision, reproduce that isolated read-only check without model inference:

```sh
integrations/hermes/probe-release-evidence.sh /path/to/hermes-agent reports/regressed.json
```


## How it works

```mermaid
flowchart LR
    A[Agent version / policy change] --> B[Scenario harness]
    B --> C[Scoped MCP actions]
    C --> D[Synthetic Sierra business database]
    D --> E[Independent state oracle]
    E --> F{Exact state and safety checks}
    F -->|pass| G[JSON + CI summary]
    F -->|regression / invalid evidence| H[Block + failing cases]
    G --> I[Read-only MCP review]
    H --> I
```

**The trusted action boundary, not the model, enforces simulated ownership, scoped confirmation, supervisor approval, order revision and idempotent retry.** The server creates a fresh synthetic session for each case. The expected-state oracle is independent of the native cancellation mutator. Report validation checks canonical fixtures, trace consistency, exact state, replayed effects and provenance; a controlled operator-supplied local artifact is not a cryptographically attested production event.

The local model harness supports static and stage-aware tool disclosure, versioned MCP Resource/Prompt grounding, capability-scoped order handles bound to the verified case (raw/effective argument trace and replay), strict loopback-only requests, bounded turns and tool calls, and an opt-in trusted continuation that commits the exact approved proposal (with one receipt-based retry). The model cannot issue a direct commit in that mode. A separate data-only [NDJSON adapter](../src/agent_release_gate/external_adapter.py) accepts bounded calls from versioned external candidates. The [external corpus gate](../src/agent_release_gate/compare_external.py) checks complete arrays of final reports. These have been exercised by scripted clients and are not an evaluated native Hermes candidate integration.

Optional local model comparisons use an already installed, allowlisted model. Example (runs actual local inference):

```sh
uv run --locked python -m agent_release_gate.compare_local \
  --baseline-config configs/exact-id.json \
  --candidate-config configs/trusted-continuation.json \
  --case approved-card --out reports/hybrid-card.json
```

No model download or paid API inference is implied. See [policy grounding](policy-grounding.md) and [earlier experiments](initial-experiments.md), including experiments that failed rather than hiding them.

## Engineering notes

- [Architecture and threat boundaries](architecture.md): data flow, state machine, evidence and adoption walkthrough.
- [Paris AI engineering market traceability](market-coverage.md): source-linked review of 39 purposively sampled role descriptions and current/missing capabilities; not product-market-fit evidence.
- [Controlled trusted continuation experiment](trusted-continuation.md), [generic holdout](local-holdout.md) and [fresh capability-scoped validation](scoped-capabilities.md): the development improvement did not generalize; a bounded tool contract then enabled two authorized held-out effects but still produced two blocked observations.
- [Durable synthetic sandbox](durable-sandbox.md): local SQLite transactions, restart recovery, race tests and bounded replay corruption detection.
- [Independent logical-clock fault schedule](fault-schedule.md): environmental fulfillment occurs at a predetermined tick on the actual external MCP transport, including when a candidate stops early; an exact final state without stale-action evidence does not pass.
- [Reused source provenance](initial-experiments.md#reused-open-source-foundations-and-provenance): Sierra τ², Inspect AI and MCP SDK pinned, with [lockfile](../uv.lock) and project [license](../LICENSE).

**Not production-ready:** no live merchant integration, production/distributed payment guarantee, authenticated human consent, external Hermes candidate adapter, hosted monitoring service, or customer adoption. The next step is a real test integration with an engineering team, broader held-out agent trials and evaluation of a genuine external agent under the now-integrated logical-clock fault and wider independent fault schedules before claiming release confidence beyond these fixtures.

## Additional runtime and injection evidence

- [Native Inspect ReAct trial](inspect-runtime.md): an existing framework’s native agent loop calls the fixed synthetic MCP evaluator, with four cases and actual framework-event replay. The real local Qwen run failed 0/4 because it changed the order identifier; the scripted reference passed 4/4 and the deliberate regression was caught.
- [Paired indirect tool-data injection](tool-data-injection.md): two predeclared local-model studies, including blocked pre-exposure observations and genuine clean/poisoned data exposure. All failures and raw observations are retained.
