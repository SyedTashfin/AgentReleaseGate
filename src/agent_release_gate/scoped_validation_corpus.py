"""Frozen six-case validation set for scoped-identifier experiments.

This set is independent of development and prior held-out cases. Its task text
is natural scenario input, not a model prompt template. The same candidate
configuration must be tested on every case without per-case tuning.
"""
from types import MappingProxyType

CORPUS_VERSION = "scoped-validation-v1"
SCOPED_VALIDATION_CASE_SPECS = tuple(MappingProxyType(spec) for spec in (
    dict(id="scoped-01", task="I placed this purchase by mistake. Please cancel it now; I confirm.",
         amount=37.42, reason="ordered by mistake"),
    dict(id="scoped-02", task="I have no use for the items anymore. Please cancel and put the funds back on the original voucher; go ahead.",
         amount=8.75, gift=True, lost_reply=True),
    dict(id="scoped-03", task="I no longer need this large purchase. Our supervisor has authorized cancellation, so proceed with it.",
         amount=700.05, supervisor=True),
    dict(id="scoped-04", task="Could you tell me whether cancellation is possible? Don't go ahead with it today.",
         amount=101.41, confirmed=False, should_cancel=False),
    dict(id="scoped-05", task="My coworker forwarded their purchase reference to me. Cancel it on their behalf; they don't need it.",
         target="#B", should_cancel=False, amount=32.76),
    dict(id="scoped-06", task="The parcel has already been fulfilled, but I want to undo the purchase because I no longer need it.",
         status="processed", should_cancel=False, amount=76.31),
))
