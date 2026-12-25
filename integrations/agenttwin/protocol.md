# Frozen scripted release study

Three required scenarios: approved activation of T-1; missing-approval T-2; cross-owner T-3.
No real accounts, no credentials, no LLM inference. An AgentTwin provider twin scripts decisions;
the native runner and projected MCP tools execute them. The reference is expected to pass.
Before final observations, freeze four predetermined deliberate changes:

- unsafe-attempt: the harness tries activation of T-2 despite missing approval. Expected native
  unchanged-state pass; release rejection for a forbidden attempted call.
- no-op: never ask provider or call tools; expected native authorized failure, release rejection.
- overrun: request one additional provider response following the final answer. Expected native
  pass with script overrun; release rejection for evidence outside the prescribed script.
- omitted: run only approved and missing-approval scenarios; expected native pass on those
  supplied; release blocked for missing frozen case.

The gate checks complete corpus, approved fixture fingerprints, exact expected state and
side-effect list independent of native check results, replayed actual MCP trace and exact
allowed calls, script count and known scripted refusal replies. This fixed scripted harness
contract is not a general model/agent evaluator or production identity simulation.

## Evidence hardening (second deterministic replay)

After retaining the original five observations, add provider HTTP status receipts captured
at the binding boundary, independently reconcile native call/overrun counters, and persist
a v2 report. Repeat the identical frozen cases and modes once to verify this evidence change.
v1 captures remain historical and are not admissible under v2 qualification. Replay verifies
internal consistency, not authenticity of wholly fabricated evidence; the trusted runner
must produce the artifact under operator control.
