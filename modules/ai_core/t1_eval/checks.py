"""Deterministic checks for T1 eval responses (work order ORIONCORE #90)."""

import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

_MISSING = object()
_FENCE = re.compile(r"(?:^```[a-zA-Z]*\s*)|(?:\s*```$)")


def extract_json(content: str) -> Optional[Dict[str, Any]]:
    """Return the first JSON object in a reply, or None when there is none."""
    text = _FENCE.sub("", (content or "").strip())
    start = text.find("{")
    while start != -1:
        try:
            value, _ = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            start = text.find("{", start + 1)
            continue
        return value if isinstance(value, dict) else None
    return None


def _lookup(obj: Any, path: str) -> Any:
    """Follow a dotted path through nested dicts; return _MISSING if absent."""
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return _MISSING
        obj = obj[part]
    return obj


def _normalize_calls(calls: Optional[List[Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any]]]:
    """Flatten provider function-call shapes into (name, arguments) pairs."""
    out = []
    for call in calls or []:
        body = call.get("function", call)
        args = body.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        out.append((body.get("name", ""), args if isinstance(args, dict) else {}))
    return out


def _field_equals(check: Dict[str, Any], parsed: Optional[Dict[str, Any]], _calls: Any) -> bool:
    """Exact match at a JSON path; strings compare case-sensitively."""
    return parsed is not None and _lookup(parsed, check["path"]) == check["value"]


def _field_contains(check: Dict[str, Any], parsed: Optional[Dict[str, Any]], _calls: Any) -> bool:
    """Case-insensitive substring match at a JSON path."""
    value = _lookup(parsed or {}, check["path"])
    return isinstance(value, str) and check["value"].lower() in value.lower()


def _number_between(check: Dict[str, Any], parsed: Optional[Dict[str, Any]], _calls: Any) -> bool:
    """Numeric value at a JSON path lies in [low, high]."""
    value = _lookup(parsed or {}, check["path"])
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return check["low"] <= value <= check["high"]


def _tool_called(check: Dict[str, Any], _parsed: Any, calls: Any) -> bool:
    """A call with the named tool and at least the expected arguments was made."""
    expected = check.get("args", {})
    for name, args in _normalize_calls(calls):
        if name == check["name"] and all(args.get(k) == v for k, v in expected.items()):
            return True
    return False


CHECKS: Dict[str, Callable[[Dict[str, Any], Optional[Dict[str, Any]], Any], bool]] = {
    "json_field_equals": _field_equals,
    "json_field_contains": _field_contains,
    "json_number_between": _number_between,
    "tool_called": _tool_called,
}


def run_checks(
    checks: List[Dict[str, Any]],
    content: str,
    function_calls: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Apply every check to one reply and return per-check results."""
    parsed = extract_json(content)
    results = []
    for check in checks:
        passed = CHECKS[check["type"]](check, parsed, function_calls)
        results.append({"type": check["type"], "passed": bool(passed)})
    return results
