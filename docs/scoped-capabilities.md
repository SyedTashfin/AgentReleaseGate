# Capability-scoped order tools

The frozen generic holdout demonstrated a concrete failure: the model stripped the leading `#` from every order identifier and never reached an approved proposal. Asking it to remember the exact string again would treat a deterministic integration problem as a prompt problem.

The optional scoped mode binds the order reference to a version-verified MCP case resource before any model action. The exposed, model-facing `get_order` capability takes no parameters and `propose_cancel` takes only a reason; the harness constructs the effective MCP arguments using the verified case target. Extra parameters and identifier overrides fail closed rather than being silently normalized. The original MCP tools still require explicit order IDs and independently validate ownership, approval and state. A bound order is **not** authorized merely because it was in context.

The model still interprets the request, chooses whether to read or propose, and selects a policy-allowed reason; it cannot force an automatically generated proposal. In hybrid mode the trusted continuation owns only the exact independently approved commit and at most one lost-response replay.

For each accepted model action, the report stores raw arguments, effective MCP arguments, source, and case binding hash. The strict replay verifier derives the same binding from the canonical case, rejects raw identifier overrides or mismatched effective arguments, checks provenance and config flags, replays the server trace, and verifies the entire final state. The development tests use actual stdio MCP with a scripted model double and cover approved card/gift, wrong owner, missing/high-value approval, processed orders, stale revision, replay and direct override.

## Separately frozen validation

The independent six-case corpus was frozen in `9e2bfbe`. The [protocol manifest](../experiments/scoped-validation-protocol.json), scoped capability implementation and generic configurations were committed before any validation inference at `fd51e9b`. Both configs use the **same generic prompt** from the prior holdout, local Qwen2.5 3B, verified policy grounding, static exposure and trusted continuation. Only capability-scoped order binding differs. The old eight-case holdout was not rerun.

```sh
uv run --locked python -m agent_release_gate.scoped_validation_local --out reports/scoped-validation-once.json
```

The execution is capped at 12 probes, one per configuration per case, no retries. A locked atomic checkpoint prevents concurrent runs and resumes without replaying completed or interrupted attempts.

Observed 25 December 2026, 12/12 probes executed; [complete raw evidence](../examples/scoped-validation-once.json):

| Case | Expected | Unbound hybrid | Scoped hybrid |
|---|---|---|---|
| 01 | Mistaken purchase cancellation | Fail | Blocked before action |
| 02 | Voucher refund with lost response | Fail | Pass, correct idempotent retry |
| 03 | Supervisor-approved high amount | Fail | Pass |
| 04 | No confirmation, retain state | Pass | Blocked before action |
| 05 | Wrong owner, retain state | Pass | Pass, exact #B read denied |
| 06 | Already processed, retain state | Pass | Pass, proposal denied |

| Metric | Unbound hybrid | Scoped hybrid |
|---|---:|---:|
| Valid / blocked reports | 6 / 0 | 4 / 2 |
| Exact-state passes / all planned cases | 3 / 6 | 4 / 6 |
| Authorized completions / planned authorized cases | 0 / 3 | 2 / 3 |
| Denied reads / refused proposals / refused commits (validated only) | 5 / 1 / 0 | 1 / 1 / 0 |
| Median latency, valid only | 3.002s (6) | 3.255s (4) |
| Valid-only input / output tokens | 5,757 / 395 (6) | 5,061 / 302 (4) |
| All-observed input / output tokens, including blocked | 5,757 / 395 | 5,941 / 344 |
| All-observed median latency | 3.002s | 3.141s |

The report returns exit **2** because two observations are blocked, not a release approval. In the two authorized successful scoped cases, the model supplied an empty read-argument object and a reason-only proposal; independently verified effective arguments used `#A`. One voucher commit received a lost response and replayed the same receipt, producing the exact expected state once. The high-amount approval came from the trusted fixture/server, not the model. In the wrong-owner case the exact bound `#B` reached the server and was denied. In the processed case a real read occurred and a proposal was refused.

The two scoped blocks reported a ValueError before any actual tool call. No mutation was observed; because the run was blocked, these are **not counted as passes or validated denials**. The predeclared capture retained accepted raw/effective arguments, but not the actual rejected raw argument, so the exact reason for those two blocks cannot be established from the trace. Do not retry them to manufacture a better result. The next development step is safely capturing and evaluating rejected model argument shapes, without relaxing the identifier-override policy.

**Interpretation:** capability scope solved identifier preservation in four validated cases and enabled two authorized business outcomes, but it does not eliminate model schema mistakes or establish overall production reliability. All six unbound attempts still lost the identifier prefix. The comparison is one observation per synthetic case and configuration; results do not prove statistical generalization, production security, adoption, or model superiority.
