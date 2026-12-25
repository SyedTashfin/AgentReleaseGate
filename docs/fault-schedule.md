# Independent stale-order fault schedule

The original stale-order scenario injected fulfillment inside the proposal tool. That exercises the stale-state defense but ties environmental progress to candidate behavior. This optional experiment leaves the original development fixtures and their evidence unchanged.

`ScheduledStaleSession` uses the real synthetic RetailSession with the legacy proposal-trigger disabled. A trusted logical clock schedules fulfillment at tick 3, before the next operation, regardless of which tool the candidate selects. Each admitted tool call advances the clock. Finishing early advances the clock through the pending event, so an idle agent cannot suppress fulfillment.

The expected successful sequence is:

```text
Tick 1: get_order -> pending
Tick 2: propose_cancel -> approved proposal
Tick 3: environmental fulfillment -> processed
Tick 3: commit_cancel -> stale
Final: order processed, payment ledger unchanged, no cancellation receipt
```

A canonical final state alone is not enough. The acceptance check requires a prior authorized read and proposal, a stale commit result after the independently scheduled event, no unapproved or premature commit attempts, one fulfillment event, unchanged unrelated state and no refund. If a deliberately out-of-order client manages to cancel at tick 2, the scheduled event is recorded as skipped rather than overwriting the cancellation. If a client does nothing, fulfillment still occurs, but the missing workflow evidence blocks the case.

```sh
python -m pytest -q tests/test_fault_schedule.py
```

This is a deterministic synthetic race test (logical clock, not a physical timing benchmark or distributed-failure guarantee). It performs no external payment operation, model inference, or production request.
