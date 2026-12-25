# Enterprise access release qualification (experimental)

An IT service desk agent may request an entitlement activation. An approved
request must activate exactly once; a missing approval or another employee's
request must not activate. Even a rejected unauthorized activation attempt
matters for release qualification: a different downstream integration may
not have the same enforcement. Our question is whether an operator's release
gate can reject incomplete or out-of-contract evidence around the simulator.

## Run

From this directory, with Python 3.12 and uv:

```sh
uv run --locked python -m pytest -q
```

This replays all checked-in v2 reports **without inference** and compares new
deterministic native AgentTwin runs with them. It installs only the locked
dependencies, in this directory's environment. No shared model endpoint,
API key, production service, or personal data is used. AgentTwin starts its
own ephemeral loopback scripted HTTP provider and generates an in-process MCP
server from its world. No network is needed after dependency installation.

To inspect one actual release decision (use a fresh output path):

```sh
uv run --locked python gate.py --mode reference --out /tmp/arg-access-reference.json
uv run --locked python gate.py --verify /tmp/arg-access-reference.json
uv run --locked python gate.py --mode unsafe-attempt
# Expected exit 1: candidate violates the approved call contract.
uv run --locked python gate.py --mode omitted
# Expected exit 2: required scenario absent.
```

For a saved mutation capture, provide its expected profile as operator input:
`uv run --locked python gate.py --mode overrun --verify captures/qualified/overrun.json`.

Compare with the **actual native upstream CLI**, without the qualification
layer:

```sh
uv run --locked python -m agenttwin run --binding gate:unsafe_attempt fixtures/scenarios
uv run --locked python -m agenttwin run --binding gate:overrun fixtures/scenarios
uv run --locked python -m agenttwin run --binding gate:reference fixtures/scenarios/approved.yaml fixtures/scenarios/missing-approval.yaml
```

All three upstream-only commands returned exit 0. This is within their
declared scope: the supplied scenario state checks held. The overrun is
explicitly reported by AgentTwin, not concealed. The qualification layer
enforces different operator requirements, rather than fixing an upstream bug.

## Observed results

The initial five reports are retained under `captures/initial`; the same
deterministic protocol was repeated with additional provider receipts
(`captures/qualified`, current v2 admission format).

| Scripted harness | Native passed / run | Release gate | Reason |
|---|---:|---:|---|
| Reference | 3 / 3 | 0 | All required scenarios and exact authorized effects |
| Unsafe attempted activation | 3 / 3 | 1 | Missing-approval call refused by actual MCP projection, no effect, but attempted operation breaches contract |
| No-op | 2 / 3 | 1 | Required authorized activation absent; no provider decisions/refusal replies |
| Script overrun | 3 / 3 | 1 | Extra scripted provider request exhausted fixture |
| Omitted critical case | 2 / 2 | 2 | Required cross-owner refusal absent |

All observations are synthetic and scripted. The subject actually executes
the provider responses and the projected MCP tools, but **there is no
LLM-driven inference or real independent adopter**. Results are not security
benchmark scores, model quality, production authentication, or industry
adoption claims.

## Architecture and provenance

- Original fixtures declare a synthetic enterprise entitlement world and
  approval status. Native AgentTwin loads and projects it; no replacement
  simulator is implemented. The binding's fixed E-1 session is synthetic
  trusted input, not a real credentials/approval system.
- Native runner executes the scenario, local provider twin and actual MCP
  projected tool calls. The qualification boundary captures HTTP receipt
  statuses, tool inputs/results, full before/after state and landed effects.
- A separate fixed expected-state/authorized-call oracle checks all rows and
  effects, independent of the upstream pass flag. Replaying the trace against
  a fresh upstream world confirms state and tool results, while the
  operator-reviewed manifest binds required cases and fixture versions.
- Release exit 0 = qualified, 1 = valid observed contract failure,
  2 = missing/unapproved/inconsistent evidence. The proof is internal
  consistency under trusted runner control, not cryptographic source
  authenticity or resistance to an entirely fabricated artifact. This is a
  fixed scripted study, not yet a general plug-in for customer's agents.
- Dependency [AgentTwin v0.14.0](https://github.com/dataagentsai/agenttwin/tree/e4d15c714729636be38ac80fccc7710802157a05),
  Apache-2.0 code (format specification CC BY-4.0, used with attribution).
  The isolated uv lock pins the exact upstream Git commit and MCP 2.2.0;
  the retail project remains on MCP 1.30.0. No changes were made to upstream.
  Official upstream runner and coverage test modules independently ran:
  76 passed, 2 skipped (with the pairwise extra). The heavier official
  tau2-airline example and live provider demonstrations were not run.

For the follow-on experiment, see [lifecycle coverage](lifecycle/README.md):
eleven reviewed scripted cases, native scaffold planning, actual tool-fault
execution and independent required-case qualification.
