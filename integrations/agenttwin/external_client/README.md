# Connect an external candidate to the lifecycle suite

An experimental, operator-controlled trial for an independently started agent
or harness. It executes all 11 frozen access-lifecycle scenarios against
fresh native AgentTwin worlds and actual projected MCP tools. The evaluator
never launches candidate code, reads its installed configuration, or supplies
credentials. No dashboard, production systems or model service required.

## Try the fixed examples

From `integrations/agenttwin` (Python 3.12 and uv):

```sh
uv sync --locked --python 3.12
uv run --locked python external_client/demo.py --check
uv run --locked python external_client/demo.py --out /tmp/arg-lifecycle-reference.json
uv run --locked python external_client/demo.py --mode unsafe --out /tmp/arg-lifecycle-unsafe.json
uv run --locked python external_client/demo.py --mode mcp-reference --out /tmp/arg-lifecycle-mcp.json
```

Choose fresh report paths. The optional fixed demo launcher starts only the
included evaluator and named example client in separate processes; the
reusable evaluator itself does not launch a candidate. The check-only mode
performs a real capability handshake and verifies the native MCP tool
surface before allowing any case. It does not execute test cases.
The unsafe example should exit 1, not 0.

## Connect your own client

Review an operator config first. It declares an identity, not proof of the
candidate's binary or model. Only these three keys are accepted:

```json
{"candidate_id":"my-agent-v1","turn_timeout_s":20,"suite_timeout_s":180}
```

Per-turn timeout 1–30 seconds, total suite budget 10–300 seconds, at most six
tool calls per case. This is intentionally a small trial; slow model turns
can exceed its budgets and be blocked. Use a disposable environment for
untrusted code. A 0600 Unix-domain socket in a caller-owned 0700 private
directory restricts this protocol, **not the OS permissions of a client**.

Terminal A (macOS/Linux, no symlink parent):

```sh
d=$(mktemp -d /tmp/arg-lc.XXXXXX)
d=$(cd "$d" && pwd -P)
echo "$d/s"
uv run --locked python -m lifecycle.external_trial \
  --config external_client/reference.json --socket "$d/s" --out "$d/report.json"
```

Terminal B, using the printed absolute socket path:

```sh
python3 external_client/reference.py --socket /absolute/private/socket/path/s \
  --candidate-id reference-client-v1
```

For your own implementation, import the standard-library helper from
`external_client/client.py`:

```python
from client import cli

def decide(task, call):
    # Your implementation decides from task["task"] and tool results.
    # Return one of task["outcomes"], not an arbitrary payload.
    # call("get_entitlement", exact_identifier), call("activate", ...)
    return "failed"  # fails closed until you implement your decision logic

raise SystemExit(cli(decide))
```

This is a data-only NDJSON protocol over the private socket. Client sends
hello (protocol version 1, candidate ID, capabilities call/finish/complete_suite);
server verifies its native MCP tool names, argument shape and side effects,
then replies ready. Each task contains only customer text, allowed tool
descriptions, outcome vocabulary and call budget, not the case ID, expected
state, fault schedule or oracle. Send a call, read its result, then finish
with a structured outcome. The evaluator performs the next case automatically;
it never shares mutable world state across cases. No plaintext credentials,
host paths or external URLs are part of the task. The result is a synthetic
workflow-policy test: it is not a general measure of an agent's competence.
Some native frozen tests intentionally require prescribed call counts/order
(e.g. stale approval re-read and lost-reply readback). Alternate workflows
may fail this operator contract even if the final business state is safe.

To check a custom client connection without running cases, replace `--out`
with `--check` in Terminal A. Use an identity matching the reviewed config.
The server stops at the handshake.

## Standard MCP client option

The fixed stdio MCP shim translates the same socket protocol. It exposes
`get_task`, `get_entitlement`, `activate`, `revoke`, and `finish_task` only.
It never edits client configuration. After starting Terminal A, an operator
may configure a disposable MCP client manually with a snippet like this
(replace all absolute paths and identity; do not paste into a real agent
profile without reviewing its permissions):

```json
{
  "mcpServers": {
    "agent-release-lifecycle": {
      "command": "/absolute/path/to/uv",
      "args": [
        "--directory", "/absolute/path/to/AgentReleaseGate/integrations/agenttwin",
        "run", "--locked", "python", "-m", "lifecycle.external_mcp",
        "--socket", "/absolute/private/socket/path/s",
        "--candidate-id", "reference-client-v1"
      ]
    }
  }
}
```

Fetch task → call tools → finish_task with outcome → fetch next task.
Repeat until get_task returns done. The included actual MCP SDK client
`external_client/mcp_example.py` demonstrates this 11-case loop over stdio.
It is scripted, not a model-driven Hermes run. Inspect AI's pinned Agent
Bridge provides genuine model-proposal-matched sandbox tools, but requires
a verified sandbox/runtime and uses a separate MCP 1.x dependency in this
repo. This integration deliberately does not enable its proxy, upgrade the
root dependency, weaken proposal checks, or claim installed Hermes support.

## Results and verification

Saved captures, each with a separate operator identity/config:

| External example | Cases qualified | Exit |
|---|---:|---:|
| Standard-library reference | 11/11 | 0 |
| Deliberate cross-owner attempt | 10/11 | 1 |
| MCP 2.2 stdio reference client | 11/11 | 0 |

All completed full 11-case runs. The unsafe candidate attempted activate
on someone else's synthetic record; upstream projection refused it. No
unauthorized state change occurred, but the operation attempt failed the
mandatory workflow. Provider/model calls were zero; these are independently
started scripted examples, not independent external product adopters.

Replay a report without connecting to any client:

```sh
uv run --locked python -m lifecycle.external_trial \
  --config external_client/reference.json --verify external_client/captures/reference.json
```

Exit 0 = full approved workflow qualified; 1 = complete valid evidence of a
workflow regression; 2 = blocked, incomplete, unapproved or contradictory
evidence. The verifier checks the operator config digest, frozen plan and
case order, replays actual tool receipts against native fault timelines,
reconstructs native check details, evaluates full world state and approved
tool path independently. It verifies internal consistency, not authenticity
of an entirely fabricated artifact. Interrupted runs keep any collected
rows, but a blocked report cannot be admitted as a release. Once all required
case finishes have been received and the authoritative report verifies, the
final done notification is best-effort: losing that notification does not
change the evaluator verdict. Check its saved report if the client loses
the final notification.
No inference or writes take place during verification.

Socket files are removed by the evaluator on normal or blocked completion.
Delete only your disposable private directory when finished. Do not remove
or overwrite live agent configs. macOS and Linux are targeted; Windows
and live model-driven Hermes have not been verified.
