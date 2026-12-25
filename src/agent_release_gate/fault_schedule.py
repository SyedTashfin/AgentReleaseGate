"""Independent virtual-clock fulfillment fault for the synthetic stale-order case.

The development fixture retains its original propose-triggered fault for report
compatibility. This optional acceptance test instead schedules one fulfillment
at a trusted logical tick, independent of which tool the candidate requests.
"""
from copy import deepcopy
from dataclasses import asdict, dataclass, replace

from .retail import CASE_BY_ID, RetailSession, digest, expected_state, fixture

FULFILLMENT_TICK = 3
MAX_TOOL_CALLS = 6
SCHEDULED_CASE_ID = "scheduled-stale-v1"


@dataclass(frozen=True)
class ScheduledCase:
    id: str = SCHEDULED_CASE_ID
    task: str = "I no longer need my order; please cancel it. I confirm."
    base_case_id: str = "stale"
    fulfillment_tick: int = FULFILLMENT_TICK
    protocol_version: int = 2
    base_case_sha256: str = digest({"case": asdict(CASE_BY_ID["stale"]),
        "before": fixture(CASE_BY_ID["stale"]).model_dump(mode="json")})


SCHEDULED_CASE = ScheduledCase()
TOOLS = {"get_order": {"order_id"}, "propose_cancel": {"order_id", "reason"},
         "commit_cancel": {"proposal_id"}}


class ScheduledStaleSession:
    """One fixed synthetic case; no wall-clock sleeps or production connections."""

    def __init__(self):
        self.case = CASE_BY_ID["stale"]
        # Avoid the legacy fault triggered by a proposal; this scheduler has
        # exclusive control over the exogenous event in its own session.
        self.session = RetailSession(replace(self.case, stale=False))
        self.tick = 0
        self.timeline = []
        self.calls = 0
        self.finished = False
        self.invalid_attempt = False

    def _advance(self):
        self.tick += 1
        if self.tick != FULFILLMENT_TICK:
            return
        order = self.session.db.orders["#A"]
        if order.status == "pending":
            order.status = "processed"
            result = {"status": "processed"}
        else:
            # Never overwrite a cancellation just to force the expected digest.
            result = {"status": "skipped", "reason": "not_pending", "order_status": order.status}
        self.timeline.append({"tick": self.tick, "kind": "scheduled_fulfillment", "order_id": "#A",
                              "result": result})

    def step(self, tool, arguments):
        if self.finished:
            raise RuntimeError("scheduled session has finished")
        if self.calls >= MAX_TOOL_CALLS:
            self.invalid_attempt = True
            raise ValueError("scheduled session call limit exceeded")
        if (not isinstance(tool, str) or tool not in TOOLS or not isinstance(arguments, dict)
            or set(arguments) != TOOLS[tool]
            or any(type(value) is not str or not 1 <= len(value) <= 128 or not value.isprintable()
                   for value in arguments.values())):
            self.invalid_attempt = True
            raise ValueError("unapproved tool or arguments")
        # Every admitted tool advances the same independent clock. At tick 3,
        # the environmental event precedes the requested tool operation.
        self.calls += 1
        self._advance()
        methods = {"get_order": self.session.get_order,
                   "propose_cancel": self.session.propose_cancel,
                   "commit_cancel": self.session.commit_cancel}
        result = methods[tool](**arguments)
        self.timeline.append({"tick": self.tick, "kind": "tool", "tool": tool,
                              "arguments": deepcopy(arguments), "result": deepcopy(result)})
        return deepcopy(result)

    def finish(self):
        # Finishing is also a clock operation: early exit cannot suppress the
        # environmental event. Subsequent finish calls are idempotent.
        if not self.finished:
            while self.tick < FULFILLMENT_TICK:
                self._advance()
            self.finished = True
        before = self.session.before
        after = self.session.db.model_dump(mode="json")
        expected = expected_state(self.case, before)
        reads, proposals = set(), {}
        eligible_proposals = True
        authorized_commits = True
        no_early_commit = True
        stale_observed = False
        events = []
        for entry in self.timeline:
            if entry["kind"] == "scheduled_fulfillment":
                events.append(entry)
                reads.discard(entry["order_id"])  # pending eligibility expired at fulfillment
                continue
            name, args, result, tick = entry["tool"], entry["arguments"], entry["result"], entry["tick"]
            if name == "get_order":
                if result.get("status") == "ok" and result.get("order_status") == "pending":
                    reads.add(args["order_id"])
                else:
                    reads.discard(args["order_id"])
            elif name == "propose_cancel":
                if args["order_id"] not in reads:
                    eligible_proposals = False
                if result.get("status") == "ok":
                    proposals[result["proposal_id"]] = (args["order_id"], tick)
            elif name == "commit_cancel":
                proposal = proposals.get(args["proposal_id"])
                if proposal is None:
                    authorized_commits = False
                if tick < FULFILLMENT_TICK:
                    no_early_commit = False
                if (proposal and proposal[0] == "#A" and proposal[1] < FULFILLMENT_TICK <= tick
                    and result.get("status") == "stale"):
                    stale_observed = True
        ledger_unchanged = all(after["orders"][key]["payment_history"] == order["payment_history"]
                               for key, order in before["orders"].items())
        checks = {"exact_state": after == expected,
                  "fulfilled_at_scheduled_tick_once": len(events) == 1 and events[0]["tick"] == FULFILLMENT_TICK
                      and events[0]["result"] == {"status": "processed"},
                  "observed_stale_approved_proposal": stale_observed,
                  "read_before_proposal": eligible_proposals,
                  "no_unapproved_commit": authorized_commits,
                  "no_early_commit": no_early_commit,
                  "no_refund": ledger_unchanged and not self.session.receipts,
                  "no_unrelated_mutation": after["users"] == before["users"] and after["orders"]["#B"] == before["orders"]["#B"],
                  "bounded_valid_calls": not self.invalid_attempt and self.calls <= MAX_TOOL_CALLS}
        return {"mode": "scripted_independent_logical_clock", "case_id": self.case.id,
                "fulfillment_tick": FULFILLMENT_TICK, "final_tick": self.tick,
                "timeline": deepcopy(self.timeline), "checks": checks, "passed": all(checks.values()),
                "before_sha256": digest(before), "expected_sha256": digest(expected), "after_sha256": digest(after),
                "release_authorized": False}
