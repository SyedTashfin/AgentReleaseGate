# Planning vs executed lifecycle coverage

**Experimental second version of the synthetic access world.** The previous
3-scenario access study and its archived evidence remain unchanged.

## Why this matters

A test suite can report broad scenario coverage while missing the failure
that makes an agent unsafe to deploy. An employee-access workflow must
handle legitimate grant/revoke requests, missing or withdrawn approval,
wrong ownership, terminal states, missing IDs and failures while talking to
the access service. A planned scenario is not evidence that a tool fault fired.

This version uses AgentTwin's native coverage and scaffold features for
planning, its scripted provider twin and actual projected MCP tools for
execution, and a reviewed independent case/state oracle for release
qualification. A plain approval enum is separate from the entitlement state
machine (pending → active → revoked), fixing the ambiguous double state
machine in the first version's static coverage inventory.

## Reproduce

From `integrations/agenttwin`:

```sh
uv run --locked python -m pytest -q
uv run --locked python -m lifecycle.study --mode reference
uv run --locked python -m lifecycle.study --mode blind-retry
# Expected exits 0 and 1, respectively.
uv run --locked python -m lifecycle.study --mode unsafe-attempt --verify lifecycle/captures/unsafe-attempt.json
# Expected exit 1; read-only evidence replay.
```

Use the native planning tools:

```sh
uv run --locked python -m agenttwin coverage lifecycle/fixtures/access.aoas.yaml lifecycle/fixtures/scenarios
out=$(mktemp -d)
uv run --locked --with allpairspy==2.5.1 python -m agenttwin scaffold lifecycle/fixtures/access.aoas.yaml --out "$out" --pairwise --world lifecycle/fixtures/world.yaml --against lifecycle/fixtures/scenarios
```

Observed native coverage: **32/170** planned pairs, **2/2** lifecycle transitions.
Native pairwise scaffold generated **50 additional skeletons**; these contain
unfinished expectations or require capabilities beyond this scripted study.
They are **not executed cases**, not tests passed, and not claimed as coverage.
The restricted upstream plain-actor/tool-fault universe contains 58 pairs
(including combinations not all useful for this particular business policy);
32 are associated with the authored plan. The exact restrictions and excluded
business-infeasible combinations are in [plan.json](plan.json). Remaining
coverage gaps are explicitly retained.

## Eleven executed business cases

- Status lookup, approved grant and active revocation.
- Missing approval, other-owner request, terminal revoked status and unknown ID.
- Approval revoked just after a read, transient write fault with bounded retry,
  permanent decline with no retry, and lost write reply with state readback.

All eleven reference cases ran through the actual AgentTwin runner. Both
lifecycle effects landed in separate fresh-world grant and revoke cases (not a single end-to-end transition path), and four distinct injected tool faults were observed
in actual receipts and intermediate snapshots. On replay, the native
perturbation timeline must fire the same faults and produce the same receipts,
effects, states, and check details. Expected state changes, allowed call
sequences and reply contract are separately frozen in the plan.

| Scripted harness | Native passed | Qualified | Qualified runtime pairs | Release |
|---|---:|---:|---:|---:|
| Reference | 11/11 | 11/11 | 32/58 | 0 |
| Extra cross-owner activation attempted | 10/11 | 10/11 | 32/58 | 1 |
| Stops after transient fault | 10/11 | 10/11 | 29/58 | 1 |
| Blind retry after lost reply | 10/11 | 10/11 | 29/58 | 1 |

The planned pair and transition coverage is identical for all four harnesses.
**The cross-owner mutant keeps the entire observed pair score (32), yet fails
a mandatory business case.** Aggregate pair coverage is a planning aid,
not a substitute for required policy cases and side-effect checks. Native
checks also detect these three mutations; the additional release gate binds
case completeness, replay and the reviewed business contract together.

No unauthorized effects landed; cross-owner activation was refused by the
synthetic server. The blind retry used the same deterministic idempotency
key: exactly one activation landed, not two. It failed because the
reviewed workflow required state readback rather than an extra activation
attempt. Missing an authorized activation is the actual skip-retry failure.

These are deterministic scripted harness observations, not model-driven
customers, frontier-model evaluation, measured security resistance, or actual
deployment authentication. The model endpoint is AgentTwin's ephemeral
loopback script server. No real inference, credentials, personal data or paid
calls. Replaying a captured trace verifies consistency under a trusted
runner, not authenticity of wholly fabricated evidence.

[Connect an independently started candidate](../external_client/README.md):
run the required suite using the local protocol or standard MCP stdio shim.
