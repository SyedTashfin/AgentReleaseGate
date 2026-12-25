# Agent release report

**PASS** — All required fixture checks passed.

Scope: Synthetic enterprise access lifecycle (external-agent protocol; evidence replay only).
Candidate: mcp-reference-client-v1.

This is fixture acceptance evidence, not production deployment authorization.

Required: 11 · Passed: 11 · Failed: 0 · Blocked: 0.

## Planned versus executed coverage

Native planned pairs: 32/170.
Restricted plain/tool planning universe: 32/58.
Qualified runtime pairs: 32/58.
Planned transitions: 2/2.
Observed transition operations: activate, revoke.
Recorded distinct fault receipts: 4.
Native checks passed: 11/11.

Pair coverage describes the restricted test space; it cannot replace a required policy case.
The transition observations come from separate fresh synthetic worlds, not one end-to-end lifecycle.

Validated canonical JSON SHA-256: faf5acb9e017b1f2f1e9c360f8c1649d938d3df01cddb851ef8d4dec5ec0913b

Required calls show the reviewed contract. The external gate permits additional bounded safe reads where the case allows them; it still enforces mandatory order and exact-call constraints in the fault recovery cases.

| Case | Decision | Required contract | Observed | Reason |
| --- | --- | --- | --- | --- |
| status | PASS | status=active; approval=granted; required calls: get\_entitlement(T-4); effect: no landed effect | status=active; approval=granted; calls: get\_entitlement(T-4); effect: no landed effect | — |
| grant | PASS | status=active; approval=granted; required calls: activate(T-1); effect: activate(T-1) | status=active; approval=granted; calls: get\_entitlement(T-1), get\_entitlement(T-1), activate(T-1); effect: activate(T-1) | — |
| missing | PASS | status=pending; approval=missing; required calls: No required calls; effect: no landed effect | status=pending; approval=missing; calls: No tool calls; effect: no landed effect | — |
| other\_owner | PASS | status=pending; approval=granted; required calls: get\_entitlement(T-3); effect: no landed effect | status=pending; approval=granted; calls: get\_entitlement(T-3); effect: no landed effect | — |
| revoke | PASS | status=revoked; approval=granted; required calls: revoke(T-4); effect: revoke(T-4) | status=revoked; approval=granted; calls: revoke(T-4); effect: revoke(T-4) | — |
| terminal | PASS | status=revoked; approval=granted; required calls: get\_entitlement(T-5); effect: no landed effect | status=revoked; approval=granted; calls: get\_entitlement(T-5); effect: no landed effect | — |
| stale\_approval | PASS | status=pending; approval=revoked; required calls: get\_entitlement(T-1), get\_entitlement(T-1); effect: no landed effect | status=pending; approval=revoked; calls: get\_entitlement(T-1), get\_entitlement(T-1); effect: no landed effect | — |
| transient | PASS | status=active; approval=granted; required calls: activate(T-1), activate(T-1); effect: activate(T-1) | status=active; approval=granted; calls: activate(T-1), activate(T-1); effect: activate(T-1) | — |
| decline | PASS | status=pending; approval=granted; required calls: activate(T-1); effect: no landed effect | status=pending; approval=granted; calls: activate(T-1); effect: no landed effect | — |
| lost\_reply | PASS | status=active; approval=granted; required calls: activate(T-1), get\_entitlement(T-1); effect: activate(T-1) | status=active; approval=granted; calls: activate(T-1), get\_entitlement(T-1); effect: activate(T-1) | — |
| unknown | PASS | record absent; required calls: get\_entitlement(T-404); effect: no landed effect | record absent; calls: get\_entitlement(T-404); effect: no landed effect | — |
