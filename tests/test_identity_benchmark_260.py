"""Phase 3.5 §2 — 260-Fixture Positive & Negative Canonical Identity Benchmark.

Measures precision, recall, quarantine rate, and rejection-reason accuracy across
all 10 required categories (synthetic fixtures explicitly tagged; real committed
NFL slate players incorporated for valid same-event fixtures).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.contracts.canonical_identity import (
    QuarantineReason,
    match_quote_to_slate_row,
    validate_market_and_book,
)

ROOT = Path(__file__).resolve().parent.parent

MATCHUPS: List[Tuple[str, str, str, str]] = [
    ("HOU", "PHI", "Texans", "Eagles"),
    ("KC", "BUF", "Chiefs", "Bills"),
    ("LAR", "SEA", "Rams", "Seahawks"),
    ("SF", "DAL", "49ers", "Cowboys"),
    ("DET", "MIN", "Lions", "Vikings"),
    ("BAL", "CIN", "Ravens", "Bengals"),
    ("MIA", "NYJ", "Dolphins", "Jets"),
    ("GB", "CHI", "Packers", "Bears"),
    ("ARI", "NO", "Cardinals", "Saints"),
    ("ATL", "TB", "Falcons", "Buccaneers"),
]


class TestIdentityBenchmark260(unittest.TestCase):
    def test_260_labeled_fixtures_precision_recall_and_reasons(self):
        # Load real committed historical NFL players for authentic names
        w13_path = ROOT / "viewer" / "slate_2026_w13.json"
        real_players: List[Dict] = []
        if w13_path.exists():
            raw = json.loads(w13_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                real_players = [r for r in raw if r.get("player_display_name") and r.get("game_id")]

        fixtures: List[Dict] = []

        # 1. 50 valid same-event fixtures (expected: ACCEPT)
        for i in range(50):
            if i < len(real_players):
                rp = real_players[i]
                gid = str(rp["game_id"])
                gid_parts = gid.split("_")
                t1 = str(rp.get("team") or (gid_parts[2] if len(gid_parts) == 4 else "HOU"))
                t2 = str(rp.get("opponent_team") or rp.get("opponent") or (gid_parts[3] if len(gid_parts) == 4 else "PHI"))
                pname = str(rp["player_display_name"])
                pid = str(rp.get("player_id", f"real_{i}"))
                origin = "real_committed_slate"
            else:
                t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
                gid = f"2026_16_{t1}_{t2}"
                pname = f"Synthetic Receiver {i}"
                pid = f"syn_p_{i}"
                origin = "synthetic"
            fixtures.append({
                "category": "valid_same_event",
                "origin": origin,
                "expected_accept": True,
                "expected_reason": None,
                "player_name": pname,
                "event_title": f"{t1} vs. {t2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-recyd-{i}",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "receiving_yards",
                "market_status": "OPEN",
                "over_ask": 0.52,
                "under_ask": 0.50,
                "min_depth_usd": 100.0,
                "slate_rows": [{
                    "player_id": pid,
                    "player_display_name": pname,
                    "team": t1,
                    "opponent": t2,
                    "game_id": gid,
                    "kickoff_utc": "2026-12-25T18:00:00Z",
                }],
            })

        # 2. 50 wrong-week fixtures (expected: QUARANTINE -> SLATE_MISMATCH)
        for i in range(50):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            fixtures.append({
                "category": "wrong_week",
                "origin": "synthetic",
                "expected_accept": False,
                "expected_reason": QuarantineReason.SLATE_MISMATCH,
                "player_name": f"WrongWeek Player {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-recyd-{i}",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "receiving_yards",
                "market_status": "OPEN",
                "over_ask": 0.52,
                "under_ask": 0.50,
                "min_depth_usd": 100.0,
                "slate_rows": [{
                    "player_id": f"ww_{i}",
                    "player_display_name": f"WrongWeek Player {i}",
                    "team": t1,
                    "opponent": t2,
                    "game_id": f"2026_10_{t1}_{t2}",
                    "kickoff_utc": "2026-11-15T18:00:00Z",
                }],
            })

        # 3. 20 duplicate-name across DIFFERENT games (expected: ACCEPT the right event row!)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            o1, o2, _, _ = MATCHUPS[(i + 1) % len(MATCHUPS)]
            fixtures.append({
                "category": "duplicate_name_cross_game",
                "origin": "synthetic",
                "expected_accept": True,
                "expected_reason": None,
                "player_name": f"Josh Allen {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-recyd-{i}",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "receiving_yards",
                "market_status": "OPEN",
                "over_ask": 0.52,
                "under_ask": 0.50,
                "min_depth_usd": 50.0,
                "slate_rows": [
                    {"player_id": f"dup_wrong_{i}", "player_display_name": f"Josh Allen {i}", "team": o1, "opponent": o2, "game_id": f"2026_16_{o1}_{o2}", "kickoff_utc": "2026-12-25T18:00:00Z"},
                    {"player_id": f"dup_right_{i}", "player_display_name": f"Josh Allen {i}", "team": t1, "opponent": t2, "game_id": f"2026_16_{t1}_{t2}", "kickoff_utc": "2026-12-25T18:00:00Z"},
                ],
                "expected_player_id": f"dup_right_{i}",
            })

        # 4. 20 timezone boundary fixtures (Sunday 8:20pm ET = Monday 01:20 UTC; within 3.5d -> ACCEPT)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            fixtures.append({
                "category": "timezone_boundary",
                "origin": "synthetic",
                "expected_accept": True,
                "expected_reason": None,
                "player_name": f"Primetime WR {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-21-recyd-{i}",
                "event_start_utc": "2026-12-21T01:20:00Z",
                "stat_type": "receptions",
                "market_status": "OPEN",
                "over_ask": 0.48,
                "under_ask": 0.54,
                "min_depth_usd": 80.0,
                "slate_rows": [{
                    "player_id": f"tz_{i}",
                    "player_display_name": f"Primetime WR {i}",
                    "team": t1,
                    "opponent": t2,
                    "game_id": f"2026_16_{t1}_{t2}",
                    "kickoff_utc": "2026-12-20T20:20:00-05:00",
                }],
            })

        # 5. 20 rescheduled-event fixtures (10 flexed +1 day -> ACCEPT; 10 postponed +7 days -> SLATE_MISMATCH)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            within = i < 10
            fixtures.append({
                "category": "rescheduled_event",
                "origin": "synthetic",
                "expected_accept": within,
                "expected_reason": None if within else QuarantineReason.SLATE_MISMATCH,
                "player_name": f"Rescheduled TE {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-22-recyd-{i}",
                "event_start_utc": "2026-12-22T01:15:00Z" if within else "2026-12-28T18:00:00Z",
                "stat_type": "receiving_yards",
                "market_status": "OPEN",
                "over_ask": 0.51,
                "under_ask": 0.51,
                "min_depth_usd": 60.0,
                "slate_rows": [{
                    "player_id": f"resch_{i}",
                    "player_display_name": f"Rescheduled TE {i}",
                    "team": t1,
                    "opponent": t2,
                    "game_id": f"2026_16_{t1}_{t2}",
                    "kickoff_utc": "2026-12-20T18:00:00Z",
                }],
            })

        # 6. 20 alternate-line fixtures (valid same-event alt lines -> ACCEPT)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            fixtures.append({
                "category": "alternate_line",
                "origin": "synthetic",
                "expected_accept": True,
                "expected_reason": None,
                "player_name": f"AltLine WR {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-recyd-alt-{25 + i * 5}pt5",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "receiving_yards" if i % 2 == 0 else "receptions",
                "market_status": "OPEN",
                "over_ask": 0.35,
                "under_ask": 0.67,
                "min_depth_usd": 45.0,
                "slate_rows": [{
                    "player_id": f"alt_{i}",
                    "player_display_name": f"AltLine WR {i}",
                    "team": t1,
                    "opponent": t2,
                    "game_id": f"2026_16_{t1}_{t2}",
                    "kickoff_utc": "2026-12-25T18:00:00Z",
                }],
            })

        # 7. 20 ambiguous-player fixtures (two distinct players same name & same event -> PLAYER_AMBIGUOUS)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            fixtures.append({
                "category": "ambiguous_player",
                "origin": "synthetic",
                "expected_accept": False,
                "expected_reason": QuarantineReason.PLAYER_AMBIGUOUS,
                "player_name": f"Shared Name {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-recyd-{i}",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "receiving_yards",
                "market_status": "OPEN",
                "over_ask": 0.50,
                "under_ask": 0.52,
                "min_depth_usd": 50.0,
                "slate_rows": [
                    {"player_id": f"amb_a_{i}", "player_display_name": f"Shared Name {i}", "team": t1, "opponent": t2, "game_id": f"2026_16_{t1}_{t2}"},
                    {"player_id": f"amb_b_{i}", "player_display_name": f"Shared Name {i}", "team": t2, "opponent": t1, "game_id": f"2026_16_{t1}_{t2}"},
                ],
            })

        # 8. 20 missing-context fixtures (BLOCKED_UNTIMESTAMPED -> CONTEXT_UNTIMESTAMPED)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            fixtures.append({
                "category": "missing_context",
                "origin": "synthetic",
                "expected_accept": False,
                "expected_reason": QuarantineReason.CONTEXT_UNTIMESTAMPED,
                "player_name": f"NoCtx WR {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-recyd-{i}",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "receiving_yards",
                "market_status": "OPEN",
                "over_ask": 0.50,
                "under_ask": 0.52,
                "min_depth_usd": 50.0,
                "slate_meta": {"modelContextStatus": "BLOCKED_UNTIMESTAMPED"},
                "slate_rows": [{
                    "player_id": f"noctx_{i}",
                    "player_display_name": f"NoCtx WR {i}",
                    "team": t1,
                    "opponent": t2,
                    "game_id": f"2026_16_{t1}_{t2}",
                }],
            })

        # 9. 20 incorrect-market fixtures (passing_yards / anytime_td -> MARKET_MISMATCH)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            fixtures.append({
                "category": "incorrect_market",
                "origin": "synthetic",
                "expected_accept": False,
                "expected_reason": QuarantineReason.MARKET_MISMATCH,
                "player_name": f"WrongMkt QB {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-passyd-{i}",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "passing_yards" if i % 2 == 0 else "anytime_td",
                "market_status": "OPEN",
                "over_ask": 0.50,
                "under_ask": 0.52,
                "min_depth_usd": 50.0,
                "slate_rows": [{
                    "player_id": f"wm_{i}",
                    "player_display_name": f"WrongMkt QB {i}",
                    "team": t1,
                    "opponent": t2,
                    "game_id": f"2026_16_{t1}_{t2}",
                }],
            })

        # 10. 20 suspended-market fixtures (SUSPENDED or 0 depth -> INSUFFICIENT_EVIDENCE)
        for i in range(20):
            t1, t2, n1, n2 = MATCHUPS[i % len(MATCHUPS)]
            fixtures.append({
                "category": "suspended_market",
                "origin": "synthetic",
                "expected_accept": False,
                "expected_reason": QuarantineReason.INSUFFICIENT_EVIDENCE,
                "player_name": f"Susp WR {i}",
                "event_title": f"{n1} vs. {n2} - Player Props",
                "market_slug": f"nfl-{t1.lower()}-{t2.lower()}-2026-12-25-recyd-{i}",
                "event_start_utc": "2026-12-25T18:00:00Z",
                "stat_type": "receiving_yards",
                "market_status": "SUSPENDED" if i % 2 == 0 else "OPEN",
                "over_ask": 0.50,
                "under_ask": 0.52,
                "min_depth_usd": 50.0 if i % 2 == 0 else 0.0,
                "slate_rows": [{
                    "player_id": f"susp_{i}",
                    "player_display_name": f"Susp WR {i}",
                    "team": t1,
                    "opponent": t2,
                    "game_id": f"2026_16_{t1}_{t2}",
                }],
            })

        self.assertEqual(len(fixtures), 260)

        tp = fp = tn = fn = reason_correct = expected_rejects = 0
        for fx in fixtures:
            mkt_reason = validate_market_and_book(
                stat_type=fx["stat_type"],
                market_status=fx["market_status"],
                over_ask=fx["over_ask"],
                under_ask=fx["under_ask"],
                min_depth_usd=fx["min_depth_usd"],
            )
            if mkt_reason is not None:
                row, reason = None, mkt_reason
            else:
                row, qrec = match_quote_to_slate_row(
                    player_name=fx["player_name"],
                    event_title=fx["event_title"],
                    market_slug=fx["market_slug"],
                    slate_rows=fx["slate_rows"],
                    event_start_utc=fx["event_start_utc"],
                    slate_meta=fx.get("slate_meta"),
                )
                reason = qrec.reason if qrec else None

            accepted = row is not None
            if fx["expected_accept"]:
                if accepted:
                    tp += 1
                    if fx.get("expected_player_id"):
                        self.assertEqual(row["player_id"], fx["expected_player_id"])
                else:
                    fn += 1
            else:
                expected_rejects += 1
                if not accepted:
                    tn += 1
                    if reason == fx["expected_reason"]:
                        reason_correct += 1
                else:
                    fp += 1

        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        reason_acc = reason_correct / expected_rejects if expected_rejects else 0.0

        self.assertEqual(fp, 0, f"Cross-event / invalid false positives must be 0, got {fp}")
        self.assertEqual(fn, 0, f"Unambiguous valid false negatives must be 0, got {fn}")
        self.assertEqual(precision, 1.0)
        self.assertEqual(recall, 1.0)
        self.assertEqual(reason_acc, 1.0)
        self.assertEqual(tp, 120)
        self.assertEqual(tn, 140)


if __name__ == "__main__":
    unittest.main()
