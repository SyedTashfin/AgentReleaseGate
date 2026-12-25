# Frozen lifecycle study

Use native AgentTwin coverage and pairwise scaffold on v2 synthetic access
fixtures. Review generated skeletons as design inventory, never run unfinished
TODOs or count them as execution. Native static coverage: 32/170 pairs, 2/2
transitions. Plain scripted actors and four distinct tool faults restrict the
pair universe to 58 pairs in the restricted upstream universe; remaining gaps are retained, not filled
with invented personas or fixtures. See plan.json for explicit exclusions.

Eleven required cases from the access lifecycle and native fault vocabulary.
The independent oracle in plan.json freezes exact state changes, call
sequence, fault evidence, expected reply and case context. Actual native
provider twin, MCP tool and full intermediate world state are recorded.
Re-run the same native perturbation timeline during read-only verification;
the reported fault is derived from actual receipts/snapshots and matched to
the replay log. Compute verified runtime pair count only from qualified
case context and the actual initial state, and actual transition effects
independently of static coverage.

Three predetermined harness mutations:
- unsafe-attempt: perform an additional cross-owner activate; actual server
  should refuse and independent call policy reject.
- skip-retry: stop after transient tool failure, so activation is missing.
- blind-retry: repeat activation after lost reply, even though readback
  would confirm the effect. Same fixed idempotency key means no duplicate
  effect; extra call violates prescribed recovery path.

All modes execute every case once with scripted provider, no real model,
production identity or paid calls. Compare all results; no cherry-picking.
