"""Fail-closed outcome mapping for Kalshi's integer NBA points contracts."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
from typing import Any, Mapping

from src.crypto_utils import canonical_json_sha256


_POINTS_TITLE = re.compile(r"^(.+):\s*(\d+)\+ points$", re.IGNORECASE)


def map_nba_points_outcomes(market: Mapping[str, Any]) -> dict[str, Any] | None:
    """Map a documented ``N+ points`` contract to a no-push half-point line.

    YES is Over N-0.5 and NO is Under N-0.5 when the contract settles
    normally. Whole-number strikes and missing or conflicting rules are not
    equivalent to a two-sided sportsbook line and return None.
    """
    if market.get("strike_type") != "greater":
        return None
    try:
        floor = Decimal(str(market["floor_strike"]))
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return None
    if not floor.is_finite() or floor < 0 or floor % 1 != Decimal("0.5"):
        return None

    title = _POINTS_TITLE.fullmatch(str(market.get("title") or "").strip())
    if title is None:
        return None
    player, threshold_text = title.groups()
    threshold = int(threshold_text)
    if floor != Decimal(threshold) - Decimal("0.5"):
        return None

    primary = str(market.get("rules_primary") or "").strip()
    secondary = str(market.get("rules_secondary") or "").strip()
    if not primary or not secondary:
        return None
    expected = re.compile(
        rf"^If {re.escape(player)} records {threshold}\+ points\b.*\bmarket resolves to Yes\.",
        re.IGNORECASE | re.DOTALL,
    )
    if expected.search(primary) is None:
        return None

    return {
        "market": "points",
        "line": float(floor),
        "yes_selection": "OVER",
        "no_selection": "UNDER",
        "settlement_rules_hash": canonical_json_sha256(
            {"rules_primary": primary, "rules_secondary": secondary}
        ),
    }
