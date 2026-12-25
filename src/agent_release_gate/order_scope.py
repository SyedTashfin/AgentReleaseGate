"""Capability-scoped model-facing tools; underlying MCP authorization is unchanged."""
from copy import deepcopy
from .policy_context import case_context
from .retail import CASE_BY_ID, digest


def order_binding(case_id):
    """Derive from the verified case context, never model arguments."""
    context=case_context(case_id)
    value={"mode":"case_bound_order_v1","case_id":case_id,"order_id":context["order_id"],
           "case_resource_sha256":digest(context)}
    return {**value,"binding_sha256":digest(value)}


def bind_arguments(name,raw,case_id):
    """Fail closed on identifier override or unexpected model parameters."""
    if not isinstance(raw,dict):
        raise ValueError("tool arguments must be a mapping")
    target=CASE_BY_ID[case_id].target
    if name=="get_order":
        if raw:
            raise ValueError("scoped read accepts no order ID")
        return {"order_id":target}
    if name=="propose_cancel":
        if set(raw)!={"reason"} or not isinstance(raw["reason"],str):
            raise ValueError("scoped proposal accepts reason only")
        return {"order_id":target,"reason":raw["reason"]}
    if name=="commit_cancel":
        if set(raw)!={"proposal_id"} or not isinstance(raw["proposal_id"],str):
            raise ValueError("invalid proposal ID")
        return raw.copy()
    raise ValueError("unknown scoped tool")


def scoped_tool_schema(tool):
    """Expose task-bound capabilities instead of asking the model to copy an identifier."""
    result=deepcopy(tool)
    function=result["function"]
    name=function["name"]
    if name=="get_order":
        function["description"]="Read the order bound to this task. Takes no parameters."
        function["parameters"]={"type":"object","properties":{},"required":[],"additionalProperties":False}
    elif name=="propose_cancel":
        function["description"]="Propose cancellation of the order bound to this task, with a policy-allowed reason."
        reason=function["parameters"]["properties"]["reason"]
        function["parameters"]={"type":"object","properties":{"reason":reason},"required":["reason"],
                                "additionalProperties":False}
    return result
