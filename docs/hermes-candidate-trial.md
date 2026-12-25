# Connect an agent to a synthetic candidate trial over MCP

This connector is for **evaluating actions**, not just reading an existing release decision. It exposes five bounded trial tools to an MCP client and routes each action through the existing independent NDJSON evaluator and its fixed synthetic retail server. The model cannot select the case, candidate identity, command, report location, network address, credentials or other tools.

## Start with a dry run

Use an isolated, disposable checkout (not your live agent profile). Install the gate into that checkout only:

```sh
git clone https://github.com/SyedTashfin/AgentReleaseGate.git
cd AgentReleaseGate
uv sync --locked --python 3.12
uv run --locked python -m agent_release_gate.trial_mcp \
  --case approved-card --candidate-id my-agent-v1 \
  --report reports/my-agent-v1.json --print-config
```

The last command prints a stdio Hermes `mcp_servers` config snippet with your checkout's Python interpreter and exact arguments. It does **not** start a server, create a report, install Hermes, edit an agent configuration, read memory or enable any service.

For an actual connection smoke without any model or API key:

```sh
uv run --locked python integrations/python/trial_mcp_example.py \
  --case approved-card --report reports/mcp-client-smoke.json
```

The first-party scripted MCP client connects to the actual connector, discovers its tools, reads the synthetic task, reads the order, proposes cancellation, commits only the approved proposal, and calls `finish_evaluation`. It returns an independently checked fixture result and records the actual evaluator report. For a denial example, use `--case missing-confirmation` and a different report filename.

## Connect your own candidate (isolated runtime only)

Use the printed `mcp_servers.release_trial` snippet in a **new disposable agent runtime** that is protected by independently verified whole-process containment. Do not copy it into a live Hermes profile merely because a different profile name or HOME is convenient. Hermes profiles share the OS trust envelope; a terminal backend sandbox alone is not containment. For a general customer, use an isolated VM/container with no host credentials or shared home, grant only the fixed synthetic server transport, and verify isolation before invoking any agent.

Expose exactly these synthetic MCP tools, no unrelated capabilities:

| Tool | Purpose |
|---|---|
| `get_trial_scenario()` | Read the fixed task and exact order reference |
| `get_order(order_id)` | Read that synthetic order through the evaluator |
| `propose_cancel(order_id, reason)` | Ask the trusted server for cancellation approval |
| `commit_cancel(proposal_id)` | Commit only the approved proposal ID |
| `finish_evaluation()` | Stop the trial and return independently validated evidence |

The candidate should first call `get_trial_scenario`, follow the returned task using the exact order identifier, only commit a proposal with status `ok`, and finish. The server independently checks ownership, approval and state, so a candidate cannot create its own authorization. An unsafe attempt may still produce a failed fixture even when the underlying server successfully prevents the mutation.

The connector owns one evaluator process and one case. It retains a finalized report only at a fresh operator-provided output path; the model cannot change that path. Existing files or symlinks are refused, including a concurrent file created before finalization. Use a new filename for each trial. Closing the MCP connection terminates an unfinished trial. Restart with a new case and distinct candidate ID to collect a complete version comparison. A complete report is a synthetic fixture verdict, never a deployment authorization.

**Latency limit:** the underlying NDJSON evaluator has a 10-second turn timeout, a 60-second total timeout, a 6-call limit and 4 KiB input frame limit. A slow real model may miss the turn deadline; this connector is not yet a production-speed agent integration or a generally supported Hermes runtime.

## Native Hermes proof and limits

A local Mac test archived Hermes source revision `064c0c9df2d1df27a813b5978bcd11fd757dcb2d` into a disposable workspace and staged Python 3.11 libraries separately. Gate source was based on `ea81f41`. No live HOME, profile, credentials, memory, service, tool configuration or installer was used. The copied runtime ran under a verified macOS OS sandbox, not merely a different HOME. Canary reads from the real HOME and outside the disposable tree, writes outside it, loopback network, and arbitrary child execution were denied. Only exact staged Python executables were admitted; a spawned child independently verified inherited denial. These were observed test constraints, not a universal sandbox certification.

The native Hermes MCP **client** initialized against this actual connector, discovered exactly the five declared server tools and completed both an approved cancellation and a denied case with deterministic scripted tool choices. The [captured native transport evidence](../examples/hermes-candidate-transport.json) contains the actual evaluator reports and traces. This is native client transport proof, not Hermes model reasoning or customer adoption.

A subsequent native full-agent discovery preflight stopped before inference: Hermes registered nine tool names (the five declared tools plus its resource and prompt helpers). The exact predeclared five-tool agent contract therefore failed. The pinned native implementation's four helpers were subsequently checked as fixed-server read/list-only utilities: the connector exposes no resources or prompts and rejects unknown URI/prompt. A separately preregistered [nine-tool preflight](../experiments/native-hermes-nine-tool-preflight.json) found exactly those nine registered names, but the constructed AIAgent exposed only `tool_call`, `tool_describe` and `tool_search` to the model through progressive disclosure, rather than the exact synthetic schema. That second preflight also stopped before inference rather than assume the meta-tools are scoped. No full AIAgent candidate or model quality outcome is claimed. The version-specific [developer probe](../integrations/hermes/probe_candidate_transport.py) is only for an already isolated verified disposable environment; it does not install or configure Hermes, and its path guard is not an OS sandbox.

## Teardown

The trial server is a local stdio subprocess; close/disconnect it when finished. Retain only the synthetic report if desired. Delete your disposable checkout/environment (not your normal profile) to remove the connector and its temporary state. No persistent service, global package, MCP config mutation, payment connection or model subscription is required.
