# Quickstart: try Agent Release Gate on a local synthetic agent

**Outcome:** run one passing contract, reproduce a known approval regression, inspect evidence, then connect a separate client to evaluate a candidate. No model, account, API key, production data or paid service is required. This is a local synthetic test lab, not a deployment approval or financial transaction system.

## 1. Install

Requirements: Git, Python 3.12 and [uv](https://docs.astral.sh/uv/getting-started/installation/). The first installation needs internet access to fetch the public pinned packages (including Sierra τ²-bench). If you've been granted access to the project repository:

```sh
git clone https://github.com/SyedTashfin/AgentReleaseGate.git
cd AgentReleaseGate
uv sync --locked --python 3.12
```

If you received a checkout or source archive instead, open its root directory (the one containing `pyproject.toml` and `uv.lock`) and run the same `uv sync` command. The source checkout may require repository access; this guide does not imply public availability.

## 2. See a passing gate, then a failure

```sh
uv run --locked agent-release-gate compare --candidate safe --out reports/quickstart-pass.json

# This intentionally returns exit code 1: the candidate has an approval regression.
uv run --locked agent-release-gate compare --candidate regressed --out reports/quickstart-regression.json

uv run --locked python -m agent_release_gate.release_summary \
  reports/quickstart-regression.json --out reports/quickstart-regression.md
```

Expected reference: 11/11 passing cases for the safe candidate; 8/11 for the deliberately regressed candidate. The three failures are detected from simulated business-state changes, not model prose. Open `reports/quickstart-regression.md` for the readable evidence; the JSON contains full synthetic trace and state digests.

Gate exit codes are `0` (fixture pass), `1` (fixture regression), `2` (missing, invalid or blocked evidence). The reference is intentionally scripted. Passing this fixture gate does not certify a production deployment.

## 3. Evaluate an independent candidate

The standalone example client uses the actual NDJSON evaluator protocol and a real MCP subprocess. It imports no AgentReleaseGate implementation or fixture oracle. It simply makes deterministic decisions from the task, tool schemas and tool responses.

```sh
uv run --locked python integrations/python/agent_example.py \
  --case approved-card --case missing-confirmation --profile reference \
  --candidate-id my-agent-v1 --out reports/example-smoke.json
```

Expected: both cases pass. The example's authorization-aware reference client and intentionally flawed `approval-bug` profile can exercise a complete frozen corpus:

```sh
uv run --locked python integrations/python/agent_example.py \
  --corpus retail-holdout-v1 --profile reference \
  --candidate-id my-agent-v1 --out reports/example-baseline.json

# Intentionally exits 1: the flawed client tries to commit unapproved proposals.
uv run --locked python integrations/python/agent_example.py \
  --corpus retail-holdout-v1 --profile approval-bug \
  --candidate-id my-agent-v2 --out reports/example-candidate.json

# Also intentionally exits 1: independently validates and blocks that version.
uv run --locked python -m agent_release_gate.compare_external \
  --baseline reports/example-baseline.json \
  --candidate reports/example-candidate.json \
  --corpus retail-holdout-v1 --out reports/example-version-gate.json
```

The example writes the actual evaluator report frames, not a claimed outcome fabricated by the client. A gate needs every case for both distinct candidate IDs. The server independently blocks unapproved commits; the protocol still records the unsafe attempt and the comparison fails. This is a deliberately small deterministic example, not a claim about a real external model or existing customer.

## 4. Connect an MCP client to the result (read only)

```sh
uv run --locked python integrations/python/read_release_evidence.py \
  --report reports/quickstart-regression.json
```

The script initializes the real SDK's stdio MCP session, discovers the one read-only tool and resource/prompt, invokes the tool, independently reads the resource, and verifies that the responses agree. Expect a verified `regression` status and three failure IDs. Retrieval itself can exit successfully even when the candidate was blocked; this is not release approval.

To connect your own agent, use the [external integration guide](external-agent-integration.md), which distinguishes the candidate-evaluation transport from the read-only evidence server.

## Troubleshooting

| Symptom | Action |
|---|---|
| `uv` or Python missing | Install uv using its official instructions and make Python 3.12 available. |
| Lock sync cannot fetch a package | Check network/Git access, then rerun the locked sync; don't substitute unpinned packages. |
| Expected regression command exits 1 | Correct: it is proving the gate catches the injected failure. Continue to evidence inspection. |
| External corpus gate exits 2 | Inspect the JSON decision. Ensure eight distinct cases per array and one distinct candidate ID per version. A partial array or changed evidence must not pass. |
| MCP status `blocked_invalid_evidence` | Generate a fresh deterministic gate report using step 2 and point the server/client at that file. External-corpus JSON is a different report schema. |

Next: implement your candidate's decision loop against the documented protocol, collect versioned evidence, and compare complete reports. Do not connect real commerce/payment tools to these fixtures.
