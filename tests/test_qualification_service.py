"""Phase 3 Acceptance Tests — Single Authoritative Qualification Policy & Readiness."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_mod(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


try:
    from src.services.monetization import readiness
    from src.services.qualification import (
        EDGE_HURDLE,
        compute_expected_return,
        evaluate_qualification,
    )
except ModuleNotFoundError:
    # Avoid eager pydantic imports in src/contracts/__init__.py & src/services/__init__.py
    for pkg in ("src", "src.contracts", "src.services"):
        if pkg not in sys.modules:
            m = types.ModuleType(pkg)
            m.__path__ = [str(ROOT / pkg.replace(".", "/"))]
            sys.modules[pkg] = m
    _load_mod("src.contracts.canonical_identity", "src/contracts/canonical_identity.py")
    _qual = _load_mod("src.services.qualification", "src/services/qualification.py")
    _mon = _load_mod("src.services.monetization", "src/services/monetization.py")
    readiness = _mon.readiness
    EDGE_HURDLE = _qual.EDGE_HURDLE
    compute_expected_return = _qual.compute_expected_return
    evaluate_qualification = _qual.evaluate_qualification


class TestQualificationService(unittest.TestCase):
    def test_qualifies_only_when_all_gates_pass(self):
        ev = compute_expected_return(model_probability=0.65, venue_type="sportsbook", american_odds=-110)
        self.assertGreater(ev, 0.0)
        dec = evaluate_qualification(
            event_id="2026_16_HOU_PHI",
            market_id="receiving_yards:OVER:54.5",
            model_snapshot_id="snap_001",
            quote_receipt_id="rcpt_001",
            verification_status="VERIFIED",
            freshness_status="FRESH",
            model_probability=0.65,
            market_probability=0.52,
            expected_return=ev,
            event_matched=True,
        )
        self.assertTrue(dec.is_qualified)
        self.assertEqual(dec.decision_status, "QUALIFIED")
        self.assertEqual(dec.rejection_reasons, ())
        self.assertAlmostEqual(dec.directional_probability_edge, 0.13, places=4)

    def test_rejects_negative_edge_and_below_10pp_hurdle(self):
        # Negative directional edge (-0.15) must NEVER qualify (unlike abs(edge) >= 0.05)
        dec_neg = evaluate_qualification(
            event_id="2026_16_HOU_PHI",
            market_id="receiving_yards:OVER:54.5",
            model_snapshot_id="snap_001",
            quote_receipt_id="rcpt_001",
            verification_status="VERIFIED",
            freshness_status="FRESH",
            model_probability=0.35,
            market_probability=0.50,
            expected_return=0.05,
        )
        self.assertFalse(dec_neg.is_qualified)
        self.assertTrue(any(r.startswith("EDGE_BELOW_HURDLE") for r in dec_neg.rejection_reasons))

        # 0.099 edge (just under 0.10 hurdle) must be rejected
        dec_boundary = evaluate_qualification(
            event_id="2026_16_HOU_PHI",
            market_id="receiving_yards:OVER:54.5",
            model_snapshot_id="snap_001",
            quote_receipt_id="rcpt_001",
            verification_status="VERIFIED",
            freshness_status="FRESH",
            model_probability=0.599,
            market_probability=0.500,
            expected_return=0.10,
        )
        self.assertFalse(dec_boundary.is_qualified)
        self.assertEqual(EDGE_HURDLE, 0.10)

    def test_rejects_zero_or_negative_ev_even_with_large_edge(self):
        dec = evaluate_qualification(
            event_id="2026_16_HOU_PHI",
            market_id="receiving_yards:UNDER:9.5",
            model_snapshot_id="snap_001",
            quote_receipt_id="rcpt_001",
            verification_status="VERIFIED",
            freshness_status="FRESH",
            model_probability=0.65,
            market_probability=0.50,
            expected_return=-0.12,
        )
        self.assertFalse(dec.is_qualified)
        self.assertTrue(any(r.startswith("NON_POSITIVE_EXPECTED_RETURN") for r in dec.rejection_reasons))

        dec_zero = evaluate_qualification(
            event_id="2026_16_HOU_PHI",
            market_id="receiving_yards:UNDER:9.5",
            model_snapshot_id="snap_001",
            quote_receipt_id="rcpt_001",
            verification_status="VERIFIED",
            freshness_status="FRESH",
            model_probability=0.65,
            market_probability=0.50,
            expected_return=0.0,
        )
        self.assertFalse(dec_zero.is_qualified)

    def test_rejects_observed_stale_and_unmatched_events(self):
        dec = evaluate_qualification(
            event_id="2026_13_HOU_PIT",
            market_id="receiving_yards:OVER:9.5",
            model_snapshot_id="snap_001",
            quote_receipt_id="rcpt_001",
            verification_status="OBSERVED",
            freshness_status="STALE",
            model_probability=0.70,
            market_probability=0.50,
            expected_return=0.20,
            event_matched=False,
        )
        self.assertFalse(dec.is_qualified)
        self.assertIn("NOT_VERIFIED:OBSERVED", dec.rejection_reasons)
        self.assertIn("NOT_FRESH:STALE", dec.rejection_reasons)
        self.assertIn("EVENT_MISMATCH", dec.rejection_reasons)

    def test_venue_specific_expected_return(self):
        # Prediction market binary contract at 0.50 ask with 2% fee on profit
        pm_ev = compute_expected_return(
            model_probability=0.62,
            venue_type="prediction_market",
            prediction_market_ask=0.50,
            prediction_market_fee_rate=0.02,
        )
        self.assertAlmostEqual(pm_ev, 0.62 * 0.98 - 0.38, places=6)

        # DFS 2-pick power play multiplier (3.0x)
        dfs_ev = compute_expected_return(
            model_probability=0.40,
            venue_type="dfs",
            dfs_implied_multiplier=3.0,
        )
        self.assertAlmostEqual(dfs_ev, 0.40 * 2.0 - 0.60, places=6)

    def test_monetization_readiness_rejects_negative_ev_and_mismatched_events(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        valid_hash = "a" * 64
        bad_feed = {
            "feed_status": "LIVE_VERIFIED",
            "updated_at": "2026-12-22T11:55:00Z",
            "quotes": [
                {
                    "book": "BookA",
                    "verification_status": "VERIFIED",
                    "content_hash": valid_hash,
                    "observed_at": "2026-12-22T11:55:00Z",
                    "event_title": "Texans vs. Eagles - Player Props",
                    "game_id": "2026_13_HOU_PIT",
                    "evaluation": {"is_qualified": True, "prob_edge": 0.15, "expected_return": 0.12},
                },
                {
                    "book": "BookB",
                    "verification_status": "VERIFIED",
                    "content_hash": valid_hash,
                    "observed_at": "2026-12-22T11:55:00Z",
                    "event_title": "Texans vs. Eagles - Player Props",
                    "game_id": "2026_16_HOU_PHI",
                    "evaluation": {"is_qualified": True, "prob_edge": 0.15, "expected_return": -0.05},
                },
            ],
        }
        res = readiness(bad_feed, now=now)
        self.assertFalse(res["ready"])
        self.assertEqual(res["verified_qualified_count"], 0)


if __name__ == "__main__":
    unittest.main()
