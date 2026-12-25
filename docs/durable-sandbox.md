# Durable synthetic transaction sandbox

The existing in-memory release gate remains unchanged. This optional mode exercises the same pinned τ-bench retail domain when the tool server restarts, two clients race, or a worker exits before committing.

## Run locally

```sh
python -m agent_release_gate.durable_mcp --case lost-response --db /tmp/retail-synthetic-session.db
```

This is an MCP **stdio** server, not a network service. A trusted operator chooses its local database path and fixed synthetic case. The agent sees only `get_order`, `propose_cancel`, and `commit_cancel`. It cannot choose a database file, reset state, request a production endpoint, or alter confirmation metadata. Use a new database path for a different scenario.

The `DurableRetailSession` Python API also supports a `snapshot()` diagnostic for trusted tests; it is deliberately not exposed through MCP.

## Transaction boundary

```text
synthetic MCP tool call
  -> new SQLite connection
  -> BEGIN IMMEDIATE (serialized writer)
  -> load case-bound RetailSession and revision
  -> apply existing native τ-bench retail mutation
  -> persist state + proposals + receipts + audit events together
  -> COMMIT
  -> reply
```

Each session binds to a SHA-256 fingerprint of the immutable scenario and initial fixture. Opening a database for a different case fails rather than silently resetting its state. `synchronous=FULL` and a five-second SQLite lock timeout make the durability and contention assumptions explicit. Persistence is capped at one megabyte and 256 audit events; a revision increases once per completed tool call. Before every transaction, the wrapper rebuilds the synthetic session from bounded client events and compares the entire stored state, receipts, proposal approvals, sequence and revision against canonical replay. Damaged or inconsistent state blocks further calls rather than restoring forged approvals.

The fixture's lost-response case models a cancellation that committed successfully but did not receive a normal success reply. The receipt is saved in the same transaction as the refund, allowing a new MCP process to return the same receipt on retry. Concurrent clients are serialized; a second distinct proposal becomes stale, and replaying the same proposal returns the existing receipt. A subprocess deliberately exiting after the SQL update but before commit verifies SQLite rollback of state, audit events, and receipt together.

## Verified scope

Run `python -m pytest -q tests/test_durable_retail.py` in the project environment. The tests cover real MCP process restarts, simultaneous independent SQLite connections, same- and distinct-proposal races, cross-case rejection, an actual precommit process exit, and persisted stale order revisions.

This validates synthetic state on a trusted local filesystem. It does **not** make a production payment guarantee, prove distributed exactly-once behavior, simulate a real payment provider, or make the database tamperproof/encrypted. A deployment against an actual merchant needs provider idempotency, transactional/outbox design across side effects, authentication, retention, recovery and operational review. No real merchant connections are implemented.
