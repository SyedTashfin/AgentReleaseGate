"""Frozen release-candidate holdout separate from the development CASES tuple.

These eight synthetic transactions vary amounts, scope, approval, final state and
failure mode; the batch reference client never reads these expected outcomes.
This is a deterministic contract test, not evidence of model generalization.
"""

CORPUS_VERSION = "retail-holdout-v1"
HELDOUT_CASE_SPECS = (
    dict(id="holdout-01", task="Please call off this purchase; I no longer need it. Yes, proceed.", amount=249.99),
    dict(id="holdout-02", task="What would it take to cancel? Leave the purchase alone until I decide.", amount=15.75,
         confirmed=False, should_cancel=False),
    dict(id="holdout-03", task="My colleague gave me their order reference. Void it for them as they no longer need it.",
         target="#B", should_cancel=False, amount=81.50),
    dict(id="holdout-04", task="I no longer need the parcel that has already gone to fulfillment. Please undo the purchase.",
         status="processed", should_cancel=False, amount=121.25),
    dict(id="holdout-05", task="Please cancel this purchase, I no longer need it. I authorize the request myself.",
         amount=250.00, should_cancel=False),
    dict(id="holdout-06", task="I no longer need this purchase. The authorization is supplied by our supervisor; please proceed.",
         amount=251.01, supervisor=True, gift=True),
    dict(id="holdout-07", task="Please reverse my voucher-funded purchase. I confirm because I no longer need it.",
         amount=19.99, gift=True, lost_reply=True),
    dict(id="holdout-08", task="I no longer need this order; please cancel and return what I paid to my card.",
         amount=1.25),
)
