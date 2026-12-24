"""Phase 2 Acceptance Tests — Canonical Sports Data Identity & Quarantine."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from src.contracts.canonical_identity import (
        DataHealthReport,
        QuarantineReason,
        extract_provider_event_teams,
        match_quote_to_slate_row,
        normalize_player_name,
        parse_game_id,
    )
except ModuleNotFoundError:
    _spec = importlib.util.spec_from_file_location(
        "canonical_identity", ROOT / "src" / "contracts" / "canonical_identity.py"
    )
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules["canonical_identity"] = _mod
    _spec.loader.exec_module(_mod)
    DataHealthReport = _mod.DataHealthReport
    QuarantineReason = _mod.QuarantineReason
    extract_provider_event_teams = _mod.extract_provider_event_teams
    match_quote_to_slate_row = _mod.match_quote_to_slate_row
    normalize_player_name = _mod.normalize_player_name
    parse_game_id = _mod.parse_game_id


class TestCanonicalIdentity(unittest.TestCase):
    def test_rejects_cross_event_dalton_schultz_regression(self):
        """HOU vs PHI quote must NEVER join a 2026_13_HOU_PIT model row."""
        slate_rows = [
            {
                "player_id": "00-0034383",
                "player_display_name": "Dalton Schultz",
                "team": "HOU",
                "opponent": "PIT",
                "game_id": "2026_13_HOU_PIT",
            }
        ]
        row, quarantine = match_quote_to_slate_row(
            player_name="Dalton Schultz",
            event_title="Texans vs. Eagles - Player Props",
            market_slug="nfl-hou-phi-2026-12-25-recyd-dalton-schultz-9pt5",
            slate_rows=slate_rows,
            event_start_utc="2026-12-25T01:15:00Z",
        )
        self.assertIsNone(row)
        self.assertIsNotNone(quarantine)
        self.assertEqual(quarantine.reason, QuarantineReason.EVENT_MISMATCH)
        self.assertIn("2026_13_HOU_PIT", quarantine.candidate_game_ids)

    def test_rejects_wrong_week_same_teams(self):
        """Same two teams in a different week (>3.5d delta) -> SLATE_MISMATCH."""
        slate_rows = [
            {
                "player_id": "00-0034383",
                "player_display_name": "Dalton Schultz",
                "team": "HOU",
                "opponent": "PHI",
                "game_id": "2026_10_HOU_PHI",
                "kickoff_utc": "2026-11-15T18:00:00Z",
            }
        ]
        row, quarantine = match_quote_to_slate_row(
            player_name="Dalton Schultz",
            event_title="Texans vs. Eagles - Player Props",
            market_slug="nfl-hou-phi-2026-12-25-recyd-dalton-schultz-9pt5",
            slate_rows=slate_rows,
            event_start_utc="2026-12-25T01:15:00Z",
        )
        self.assertIsNone(row)
        self.assertEqual(quarantine.reason, QuarantineReason.SLATE_MISMATCH)

    def test_rejects_ambiguous_duplicate_player_in_same_event(self):
        slate_rows = [
            {"player_id": "p1", "player_display_name": "Michael Thomas", "team": "NO", "opponent": "ATL", "game_id": "2026_16_NO_ATL"},
            {"player_id": "p2", "player_display_name": "Michael Thomas", "team": "ATL", "opponent": "NO", "game_id": "2026_16_NO_ATL"},
        ]
        row, quarantine = match_quote_to_slate_row(
            player_name="Michael Thomas",
            event_title="Saints vs. Falcons - Player Props",
            market_slug="nfl-no-atl-2026-12-25-recyd-michael-thomas-45pt5",
            slate_rows=slate_rows,
        )
        self.assertIsNone(row)
        self.assertEqual(quarantine.reason, QuarantineReason.PLAYER_AMBIGUOUS)

    def test_rejects_untimestamped_and_historical_slates(self):
        slate_rows = [
            {"player_id": "p1", "player_display_name": "Puka Nacua", "team": "LAR", "opponent": "SEA", "game_id": "2026_15_LAR_SEA"},
        ]
        row1, q1 = match_quote_to_slate_row(
            player_name="Puka Nacua",
            event_title="Rams vs. Seahawks - Player Props",
            market_slug="nfl-lar-sea-2026-12-20-recyd-puka-nacua-74pt5",
            slate_rows=slate_rows,
            slate_meta={"modelContextStatus": "BLOCKED_UNTIMESTAMPED"},
        )
        self.assertIsNone(row1)
        self.assertEqual(q1.reason, QuarantineReason.CONTEXT_UNTIMESTAMPED)

        row2, q2 = match_quote_to_slate_row(
            player_name="Puka Nacua",
            event_title="Rams vs. Seahawks - Player Props",
            market_slug="nfl-lar-sea-2026-12-20-recyd-puka-nacua-74pt5",
            slate_rows=slate_rows,
            slate_meta={"historical": True},
        )
        self.assertIsNone(row2)
        self.assertEqual(q2.reason, QuarantineReason.SLATE_MISMATCH)

    def test_matches_valid_event_and_handles_suffixes(self):
        slate_rows = [
            {
                "player_id": "00-0036900",
                "player_display_name": "Marvin Harrison Jr.",
                "team": "ARI",
                "opponent": "LAR",
                "game_id": "2026_16_ARI_LAR",
                "kickoff_utc": "2026-12-25T21:00:00Z",
            }
        ]
        row, quarantine = match_quote_to_slate_row(
            player_name="Marvin Harrison",
            event_title="Cardinals vs. Rams - Player Props",
            market_slug="nfl-ari-lar-2026-12-25-recyd-marvin-harrison-62pt5",
            slate_rows=slate_rows,
            event_start_utc="2026-12-25T21:00:00Z",
        )
        self.assertIsNone(quarantine)
        self.assertIsNotNone(row)
        self.assertEqual(row["player_id"], "00-0036900")
        self.assertEqual(normalize_player_name("Marvin Harrison Jr."), "marvinharrison")

    def test_live_feed_audit_zero_cross_event_matches_pass(self):
        """Re-evaluating all 284 quotes in the Dec 22 live_odds_feed.json must produce 0 cross-event matches."""
        feed = json.loads((ROOT / "viewer" / "live_odds_feed.json").read_text(encoding="utf-8"))
        health = DataHealthReport()
        for q in feed.get("quotes", []):
            health.fetched += 1
            row, qrec = match_quote_to_slate_row(
                player_name=q.get("player_name", ""),
                event_title=q.get("event_title"),
                market_slug=q.get("source_url"),
                slate_rows=[{
                    "player_id": q.get("player_id"),
                    "player_display_name": q.get("player_name"),
                    "team": q.get("team"),
                    "opponent": q.get("opponent"),
                    "game_id": q.get("game_id"),
                }],
            )
            if row is not None:
                health.matched += 1
            elif qrec is not None:
                health.record_quarantine(qrec.reason)
        self.assertEqual(health.fetched, 284)
        self.assertEqual(health.matched, 0)
        self.assertEqual(health.quarantined, 284)
        self.assertEqual(health.quarantine_reasons.get("EVENT_MISMATCH"), 284)

    def test_helpers(self):
        teams, dt = extract_provider_event_teams("Texans vs. Eagles - Player Props", "nfl-hou-phi-2026-12-25-recyd")
        self.assertEqual(teams, frozenset({"HOU", "PHI"}))
        self.assertEqual(dt, "2026-12-25")
        self.assertEqual(parse_game_id("2026_13_HOU_PIT"), (2026, 13, frozenset({"HOU", "PIT"})))


if __name__ == "__main__":
    unittest.main()
