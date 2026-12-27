"""Spending Vercel Token Pass credit, and nothing else.

Token Pass is a monthly allowance for some models on Vercel AI Gateway. The gateway bills ordinary credit when the
allowance runs out or its provider fails, so a caller does two things: it checks the credit first, and it names
Token Pass as the only provider that may answer. https://vercel.com/docs/ai-gateway/token-pass/models-and-routing
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

GATEWAY_URL = "https://ai-gateway.vercel.sh/v1"
CREDITS = f"{GATEWAY_URL}/credits"
PROVIDER = "token-pass"
# Token Pass credit, in USD, that must be left before a request, so one answer can't spill past it
PASS_FLOOR = 0.25
# What the crew leave for Aurora on a pass that has no 5-hour limit, in USD
SHARED_FLOOR = 1.0


def only_token_pass() -> Dict[str, Any]:
    """Return the request field that lets no other provider answer, or bill."""
    return {"providerOptions": {"gateway": {"only": [PROVIDER]}}}


def _amount(value: Any) -> float:
    """Read a USD amount from the gateway, treating anything unreadable as nothing left."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _covers(balance: Mapping[str, Any], shared: bool) -> bool:
    token_pass = balance.get("token_pass")
    if not isinstance(token_pass, dict):
        return False
    remaining, window = _amount(token_pass.get("remaining")), token_pass.get("window")
    if not isinstance(window, dict):
        return remaining >= (SHARED_FLOOR if shared else PASS_FLOOR)
    limit = _amount(window.get("limit"))
    month_floor, window_floor = (limit, limit / 2) if shared else (0.0, 0.0)
    return remaining >= max(PASS_FLOOR, month_floor) and limit - _amount(window.get("used")) >= max(
        PASS_FLOOR, window_floor
    )


def pass_credit_left(balance: Mapping[str, Any]) -> bool:
    """Say whether Token Pass credit, in this 5-hour window too, covers another answer."""
    return _covers(balance, shared=False)


def shared_credit_left(balance: Mapping[str, Any]) -> bool:
    """Say whether the crew may use the credit that also backs up Aurora's own voice.

    They stop at half of each 5-hour window, and leave a full window's worth, a fifth of the month, untouched.
    """
    return _covers(balance, shared=True)
