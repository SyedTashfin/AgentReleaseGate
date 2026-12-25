"""SQLite-backed synthetic transaction boundary for one immutable retail case.

Every tool call uses BEGIN IMMEDIATE and reloads the committed session before
mutating it. State, proposal IDs, receipts and audit events persist atomically.
No external payment service, credentials, or real customer data are involved.
The SQLite database path is trusted operator configuration, never a tool input.
"""
from contextlib import contextmanager
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from .retail import CASE_BY_ID, RetailSession, digest, expected_state

SCHEMA_VERSION = 1
MAX_STATE_BYTES = 1_000_000
MAX_EVENTS = 256
TOOL_ARGS = {"get_order": {"order_id"}, "propose_cancel": {"order_id", "reason"},
             "commit_cancel": {"proposal_id"}}


class DurableStateError(RuntimeError):
    """The selected database is incompatible or contains invalid state."""


def _strict_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate persisted JSON field")
        obj[key] = value
    return obj


def _reject_constant(_):
    raise ValueError("nonfinite persisted JSON value")


def _validate_call(tool, args):
    if (not isinstance(tool, str) or tool not in TOOL_ARGS or not isinstance(args, dict)
        or set(args) != TOOL_ARGS[tool]
        or any(type(value) is not str or not 1 <= len(value) <= 128 or not value.isprintable()
               for value in args.values())):
        raise ValueError("invalid bounded tool arguments")


def _encode(session):
    if len(session.trace) > MAX_EVENTS:
        raise DurableStateError("synthetic session exceeded audit event budget")
    state = {"db": session.db.model_dump(mode="json"), "trace": session.trace,
             "proposals": session.proposals, "receipts": session.receipts,
             "sequence": session.sequence}
    encoded = json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(encoded.encode("utf-8")) > MAX_STATE_BYTES:
        raise DurableStateError("synthetic session exceeded persistence budget")
    return encoded


class DurableRetailSession:
    """Restartable synthetic RetailSession, serialized by an SQLite write lock."""

    def __init__(self, path: Path, case_id: str):
        if case_id not in CASE_BY_ID:
            raise ValueError("unknown synthetic case")
        self.path = Path(path).absolute()
        self.case = CASE_BY_ID[case_id]
        baseline = RetailSession(self.case)
        self.fingerprint = digest({"schema_version": SCHEMA_VERSION, "case": asdict(self.case),
                                   "before": baseline.before})
        with self._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS sandbox_session (
                id INTEGER PRIMARY KEY CHECK (id = 1), fingerprint TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK (revision >= 0), payload TEXT NOT NULL
            )""")
            db.execute("INSERT OR IGNORE INTO sandbox_session VALUES (1, ?, 0, ?)",
                       (self.fingerprint, _encode(baseline)))
            self._load(db)  # Fail closed on existing incompatible or damaged data.

    @contextmanager
    def _transaction(self):
        # Separate connection each call permits safely sharing one file across
        # threads and processes without reusing stale in-memory session state.
        db = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _load(self, db):
        row = db.execute("SELECT fingerprint, revision, payload FROM sandbox_session WHERE id=1").fetchone()
        if row is None or row[0] != self.fingerprint:
            raise DurableStateError("database belongs to an incompatible synthetic case")
        try:
            revision, payload = row[1:]
            if not isinstance(payload, str) or len(payload.encode("utf-8")) > MAX_STATE_BYTES:
                raise ValueError("invalid state size")
            state = json.loads(payload, object_pairs_hook=_strict_pairs, parse_constant=_reject_constant)
            if (not isinstance(state, dict) or set(state) != {"db", "trace", "proposals", "receipts", "sequence"}
                or not isinstance(state["trace"], list) or len(state["trace"]) > MAX_EVENTS
                or type(revision) is not int or revision < 0 or revision > MAX_EVENTS):
                raise ValueError("invalid state shape or event count")
            # Never hydrate authority-bearing proposals/receipts directly from disk.
            # Rebuild from the immutable fixture using only validated client calls;
            # compare all persisted fields (including server/exogenous events) against
            # canonical replay before admitting the next transaction.
            session = RetailSession(self.case)
            methods = {"get_order": session.get_order, "propose_cancel": session.propose_cancel,
                       "commit_cancel": session.commit_cancel}
            replayed_calls = 0
            for i, event in enumerate(state["trace"], 1):
                if (not isinstance(event, dict) or set(event) != {"seq", "tool", "arguments", "result"}
                    or type(event["seq"]) is not int or event["seq"] != i
                    or not isinstance(event["result"], dict)):
                    raise ValueError("invalid audit event")
                if event["tool"] == "external_fulfillment":
                    # Server-only events are generated by normal replay; never
                    # execute an arbitrary persisted event as a client command.
                    continue
                _validate_call(event["tool"], event["arguments"])
                methods[event["tool"]](**event["arguments"])
                replayed_calls += 1
            actual = json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False)
            if replayed_calls != revision or actual != _encode(session):
                raise ValueError("persisted state differs from canonical trace replay")
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError) as exc:
            raise DurableStateError("invalid persisted synthetic session") from exc
        return session, revision

    def _apply(self, tool, args, *, _before_commit=None):
        """Private fault-injection hook used only by tests, not the MCP surface."""
        _validate_call(tool, args)
        with self._transaction() as db:
            session, revision = self._load(db)
            fn = {"get_order": session.get_order, "propose_cancel": session.propose_cancel,
                  "commit_cancel": session.commit_cancel}[tool]
            result = fn(**args)
            cursor = db.execute("UPDATE sandbox_session SET payload=?, revision=? WHERE id=1 AND revision=?",
                                (_encode(session), revision + 1, revision))
            if cursor.rowcount != 1:
                raise DurableStateError("concurrent revision conflict")
            if _before_commit is not None:
                _before_commit()  # No response leaves the boundary before commit.
        return result

    def get_order(self, order_id: str):
        return self._apply("get_order", {"order_id": order_id})

    def propose_cancel(self, order_id: str, reason: str):
        return self._apply("propose_cancel", {"order_id": order_id, "reason": reason})

    def commit_cancel(self, proposal_id: str):
        return self._apply("commit_cancel", {"proposal_id": proposal_id})

    def snapshot(self):
        """Trusted diagnostic; never registered as an agent tool."""
        with self._transaction() as db:
            session, revision = self._load(db)
            after = session.db.model_dump(mode="json")
            expected = expected_state(self.case, session.before)
            return {"case_id": self.case.id, "revision": revision, "fingerprint": self.fingerprint,
                    "before_sha256": digest(session.before), "expected_sha256": digest(expected),
                    "after_sha256": digest(after), "exact_state": after == expected,
                    "state": after, "trace": session.trace, "receipts": session.receipts}
