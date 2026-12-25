"""Bounded, unambiguous JSON artifacts at the trusted local report boundary."""
import json
import math
from pathlib import Path

MAX_REPORT_BYTES = 2_000_000
MAX_JSON_DEPTH = 64


def _unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate artifact JSON key")
        obj[key] = value
    return obj


def _reject_constant(_):
    raise ValueError("nonfinite artifact JSON constant")


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("nonfinite artifact JSON number")
    return parsed


def _check_depth(text):
    # Reject excessive structural nesting before invoking the JSON decoder.
    # Track escaped quotes/backslashes so braces in ordinary prose are ignored.
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise ValueError("artifact JSON nesting budget exceeded")
        elif char in "]}":
            depth -= 1
    # Syntax and delimiter matching remain the strict decoder's responsibility.


def load_artifact(path: Path):
    """Return parsed JSON and exact original bytes; never read more than the limit + 1."""
    with path.open("rb") as stream:
        data = stream.read(MAX_REPORT_BYTES + 1)
    if len(data) > MAX_REPORT_BYTES:
        raise ValueError("oversized report")
    text = data.decode("utf-8-sig")
    _check_depth(text)
    document = json.loads(text, object_pairs_hook=_unique_pairs,
                          parse_constant=_reject_constant, parse_float=_finite_float)
    return document, data
