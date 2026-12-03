"""YES/NO mapping for Kalshi NBA points markets."""

from datetime import datetime, timezone

import pytest

from src.close_quality_capture import normalize_kalshi_capture
from src.kalshi_outcome import map_nba_points_outcomes


MARKET = {
    "ticker": "KXNBAPTS-26DEC02MINLAC-MINTLYLES41-10",
    "title": "Trey Lyles: 10+ points",
    "strike_type": "greater",
    "floor_strike": 9.5,
    "rules_primary": (
        "If Trey Lyles records 10+ points in the Minnesota vs Los Angeles C "
        "Pro Basketball game originally scheduled for Dec 2, 2026, "
        "then the market resolves to Yes."
    ),
    "rules_secondary": (
        "If a player is inactive, or active but never takes the court, "
        "the market settles to a fair price."
    ),
}


def test_10_plus_points_maps_to_over_9_5_and_no_to_under_9_5():
    mapping = map_nba_points_outcomes(MARKET)
    assert mapping is not None
    assert mapping["line"] == 9.5
    assert mapping["yes_selection"] == "OVER"
    assert mapping["no_selection"] == "UNDER"
    assert len(mapping["settlement_rules_hash"]) == 64


@pytest.mark.parametrize("change", [
    {"floor_strike": 10},  # NO wins at exactly 10; sportsbook Under 10.0 pushes
    {"floor_strike": 10.5},
    {"title": "Trey Lyles: 11+ points"},
    {"strike_type": "less"},
    {"rules_primary": "If Trey Lyles records 11+ points, the market resolves to Yes."},
    {"rules_secondary": None},
])
def test_non_equivalent_or_unproven_mapping_fails_closed(change):
    assert map_nba_points_outcomes({**MARKET, **change}) is None


def test_new_capture_records_mapping_without_rewriting_price_source():
    captured = datetime(2026, 12, 3, 3, 20, tzinfo=timezone.utc)
    rec = normalize_kalshi_capture(
        market_id=MARKET["ticker"],
        game_id="nba-20261202-MIN-LAC",
        scheduled_start="2026-12-03T03:30:00Z",
        market_payload={"market": {**MARKET, "updated_time": captured.isoformat()}},
        orderbook_payload={"orderbook_fp": {
            "yes_dollars": [["0.46", "100"]],
            "no_dollars": [["0.49", "50"]],
        }},
        captured_at=captured,
    )
    assert rec["price_source"] == "orderbook_fp"
    assert rec["outcome_mapping"]["line"] == 9.5
    assert (rec["bid"], rec["ask"]) == (0.46, 0.51)


def test_capture_rejects_market_metadata_from_another_ticker():
    rec = normalize_kalshi_capture(
        market_id=MARKET["ticker"],
        game_id="nba-20261202-MIN-LAC",
        scheduled_start="2026-12-03T03:30:00Z",
        market_payload={"market": {**MARKET, "ticker": "KXNBAPTS-OTHER"}},
        orderbook_payload={"orderbook_fp": {"yes_dollars": [], "no_dollars": []}},
        captured_at=datetime(2026, 12, 3, 3, 20, tzinfo=timezone.utc),
    )
    assert rec["outcome_mapping"] is None
