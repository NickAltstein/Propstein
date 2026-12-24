#!/usr/bin/env python3
"""Generate deterministic MLB Opening-Week research fixtures using src/mlb_model.

Every emitted row carries `_fixture: true` and `calibration_status: "UNCALIBRATED_RESEARCH"`
so the viewer always renders the honest research-fixture disclosure and never claims
a live verified edge before prospective CLV evidence is collected.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mlb_model import (  # noqa: E402
    MLB_MODEL_VERSION,
    PARK_FACTORS,
    BatterProfile,
    PitcherProfile,
    price_batter_hits,
    price_batter_home_runs,
    price_batter_total_bases,
    price_pitcher_strikeouts,
)

SLATE_DATE = "2026-04-02"
VIEWER = ROOT / "viewer"

GAMES = [
    {
        "game_id": f"MLB_{SLATE_DATE}_NYY@BOS_G1",
        "away_team": "NYY",
        "home_team": "BOS",
        "park_team": "BOS",
        "commence_time": f"{SLATE_DATE}T18:10:00Z",
        "weather": "54°F · Wind 9 mph out to LF",
        "away_sp": "Gerrit Cole (R)",
        "home_sp": "Garrett Crochet (L)",
        "_fixture": True,
    },
    {
        "game_id": f"MLB_{SLATE_DATE}_LAD@COL_G1",
        "away_team": "LAD",
        "home_team": "COL",
        "park_team": "COL",
        "commence_time": f"{SLATE_DATE}T20:10:00Z",
        "weather": "62°F · Coors Altitude · Wind 11 mph out to RF",
        "away_sp": "Yoshinobu Yamamoto (R)",
        "home_sp": "Kyle Freeland (L)",
        "_fixture": True,
    },
    {
        "game_id": f"MLB_{SLATE_DATE}_DET@SEA_G1",
        "away_team": "DET",
        "home_team": "SEA",
        "park_team": "SEA",
        "commence_time": f"{SLATE_DATE}T22:10:00Z",
        "weather": "56°F · Retractable Roof Closed",
        "away_sp": "Tarik Skubal (L)",
        "home_sp": "Logan Gilbert (R)",
        "_fixture": True,
    },
    {
        "game_id": f"MLB_{SLATE_DATE}_ATL@PHI_G1",
        "away_team": "ATL",
        "home_team": "PHI",
        "park_team": "PHI",
        "commence_time": f"{SLATE_DATE}T19:05:00Z",
        "weather": "59°F · Clear · Wind 6 mph L-to-R",
        "away_sp": "Chris Sale (L)",
        "home_sp": "Zack Wheeler (R)",
        "_fixture": True,
    },
]

PITCHERS = [
    (PitcherProfile("mlb_skubal", "Tarik Skubal", "DET", "SEA", "L", 6.2, k_rate=0.312, opp_lineup_k_rate=0.264, park_team="SEA", umpire_k_mult=1.03), 6.5, f"MLB_{SLATE_DATE}_DET@SEA_G1"),
    (PitcherProfile("mlb_gilbert", "Logan Gilbert", "SEA", "DET", "R", 6.3, k_rate=0.278, opp_lineup_k_rate=0.242, park_team="SEA", umpire_k_mult=1.03), 6.5, f"MLB_{SLATE_DATE}_DET@SEA_G1"),
    (PitcherProfile("mlb_crochet", "Garrett Crochet", "BOS", "NYY", "L", 5.8, k_rate=0.338, opp_lineup_k_rate=0.236, park_team="BOS", umpire_k_mult=1.01), 6.5, f"MLB_{SLATE_DATE}_NYY@BOS_G1"),
    (PitcherProfile("mlb_wheeler", "Zack Wheeler", "PHI", "ATL", "R", 6.4, k_rate=0.285, opp_lineup_k_rate=0.244, park_team="PHI", umpire_k_mult=1.00), 6.5, f"MLB_{SLATE_DATE}_ATL@PHI_G1"),
    (PitcherProfile("mlb_sale", "Chris Sale", "ATL", "PHI", "L", 6.0, k_rate=0.315, opp_lineup_k_rate=0.232, park_team="PHI", umpire_k_mult=1.00), 6.5, f"MLB_{SLATE_DATE}_ATL@PHI_G1"),
    (PitcherProfile("mlb_yamamoto", "Yoshinobu Yamamoto", "LAD", "COL", "R", 5.7, k_rate=0.282, opp_lineup_k_rate=0.258, park_team="COL", umpire_k_mult=0.99), 5.5, f"MLB_{SLATE_DATE}_LAD@COL_G1"),
]

BATTERS = [
    (BatterProfile("mlb_ohtani", "Shohei Ohtani", "LAD", "COL", "L", 1, False, "COL", 0.125, 0.155, 0.062, 0.008, 0.072, pitcher_hit_mult=1.08, pitcher_hr_mult=1.10, platoon_mult=0.97), "DH", 2.5, f"MLB_{SLATE_DATE}_LAD@COL_G1"),
    (BatterProfile("mlb_betts", "Mookie Betts", "LAD", "COL", "R", 2, False, "COL", 0.120, 0.165, 0.060, 0.005, 0.044, pitcher_hit_mult=1.10, pitcher_hr_mult=1.08, platoon_mult=1.07), "IF", 1.5, f"MLB_{SLATE_DATE}_LAD@COL_G1"),
    (BatterProfile("mlb_judge", "Aaron Judge", "NYY", "BOS", "R", 2, False, "BOS", 0.165, 0.135, 0.058, 0.002, 0.082, pitcher_hit_mult=0.92, pitcher_hr_mult=0.96, platoon_mult=1.08), "OF", 1.5, f"MLB_{SLATE_DATE}_NYY@BOS_G1"),
    (BatterProfile("mlb_soto", "Juan Soto", "NYY", "BOS", "L", 3, False, "BOS", 0.180, 0.145, 0.052, 0.004, 0.056, pitcher_hit_mult=0.90, pitcher_hr_mult=0.94, platoon_mult=0.93), "OF", 1.5, f"MLB_{SLATE_DATE}_NYY@BOS_G1"),
    (BatterProfile("mlb_harper", "Bryce Harper", "PHI", "ATL", "L", 3, True, "PHI", 0.132, 0.152, 0.064, 0.003, 0.050, pitcher_hit_mult=0.91, pitcher_hr_mult=0.94, platoon_mult=0.92), "IF", 1.5, f"MLB_{SLATE_DATE}_ATL@PHI_G1"),
    (BatterProfile("mlb_acuna", "Ronald Acuna Jr.", "ATL", "PHI", "R", 1, False, "PHI", 0.112, 0.178, 0.056, 0.006, 0.052, pitcher_hit_mult=0.94, pitcher_hr_mult=0.95, platoon_mult=1.02), "OF", 1.5, f"MLB_{SLATE_DATE}_ATL@PHI_G1"),
    (BatterProfile("mlb_rodriguez", "Julio Rodriguez", "SEA", "DET", "R", 2, True, "SEA", 0.078, 0.168, 0.050, 0.005, 0.044, pitcher_hit_mult=0.88, pitcher_hr_mult=0.90, platoon_mult=1.06), "OF", 1.5, f"MLB_{SLATE_DATE}_DET@SEA_G1"),
    (BatterProfile("mlb_devers", "Rafael Devers", "BOS", "NYY", "L", 3, True, "BOS", 0.105, 0.150, 0.066, 0.004, 0.052, pitcher_hit_mult=0.96, pitcher_hr_mult=0.98, platoon_mult=1.06), "IF", 1.5, f"MLB_{SLATE_DATE}_NYY@BOS_G1"),
]

INJURIES = [
    {
        "player_id": "mlb_freeman",
        "player_name": "Freddie Freeman",
        "team": "LAD",
        "opponent": "COL",
        "status": "QUESTIONABLE",
        "detail": "Ankle soreness — lineup confirmation pending; if OUT, Shohei Ohtani & Mookie Betts PA protection shifts.",
        "impact": "MEDIUM",
        "reported_at": f"{SLATE_DATE}T14:30:00Z",
        "_fixture": True,
    },
    {
        "player_id": "mlb_cole_pitch",
        "player_name": "Gerrit Cole",
        "team": "NYY",
        "opponent": "BOS",
        "status": "PITCH_COUNT_CAP",
        "detail": "Opening-week 85-pitch cap noted by manager; reduces expected IP by ~0.5 IP.",
        "impact": "HIGH",
        "reported_at": f"{SLATE_DATE}T15:00:00Z",
        "_fixture": True,
    },
]


def build() -> None:
    rows: list[dict] = []
    for p, ref_line, gid in PITCHERS:
        dist = price_pitcher_strikeouts(p, ref_line)
        park = PARK_FACTORS.get(p.park_team or "", {"k": 1.0})
        rows.append({
            "player_id": p.player_id,
            "player_display_name": p.player_name,
            "team": p.team,
            "opponent_team": p.opponent,
            "position": "SP",
            "game_id": gid,
            "game_date": SLATE_DATE,
            "primary_market": "pitcher_strikeouts",
            "expected_ip": p.expected_ip,
            "k_rate": p.k_rate,
            "opp_lineup_k_rate": p.opp_lineup_k_rate,
            "park_team": p.park_team,
            "park_k_factor": park["k"],
            "umpire_k_mult": p.umpire_k_mult,
            "mu_k": dist.mean,
            "sd_k": dist.std,
            "fair_line_k": dist.fair_line,
            "p10_k": dist.p10,
            "p90_k": dist.p90,
            "ref_line_k": ref_line,
            "p_over_ref_k": dist.p_over,
            "model_version": MLB_MODEL_VERSION,
            "calibration_status": "UNCALIBRATED_RESEARCH",
            "_fixture": True,
        })

    for b, pos, ref_tb, gid in BATTERS:
        tb = price_batter_total_bases(b, ref_tb)
        hits = price_batter_hits(b, 0.5)
        hr = price_batter_home_runs(b, 0.5)
        park = PARK_FACTORS.get(b.park_team or "", {"tb": 1.0, "hr": 1.0, "hits": 1.0})
        rows.append({
            "player_id": b.player_id,
            "player_display_name": b.player_name,
            "team": b.team,
            "opponent_team": b.opponent,
            "position": pos,
            "game_id": gid,
            "game_date": SLATE_DATE,
            "primary_market": "batter_total_bases",
            "lineup_slot": b.lineup_slot,
            "is_home": b.is_home,
            "bats": b.bats,
            "park_team": b.park_team,
            "park_tb_factor": park["tb"],
            "park_hr_factor": park["hr"],
            "single_rate": b.single_rate,
            "double_rate": b.double_rate,
            "triple_rate": b.triple_rate,
            "hr_rate": b.hr_rate,
            "platoon_mult": b.platoon_mult,
            "mu_tb": tb.mean,
            "sd_tb": tb.std,
            "fair_line_tb": tb.fair_line,
            "p10_tb": tb.p10,
            "p90_tb": tb.p90,
            "mu_hits": hits.mean,
            "sd_hits": hits.std,
            "fair_line_hits": hits.fair_line,
            "p_over_hit_05": hits.p_over,
            "mu_hr": hr.mean,
            "p_over_hr_05": hr.p_over,
            "model_version": MLB_MODEL_VERSION,
            "calibration_status": "UNCALIBRATED_RESEARCH",
            "_fixture": True,
        })

    (VIEWER / f"mlb_slate_{SLATE_DATE}.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    (VIEWER / f"mlb_games_{SLATE_DATE}.json").write_text(json.dumps(GAMES, indent=2) + "\n", encoding="utf-8")
    (VIEWER / f"mlb_injuries_{SLATE_DATE}.json").write_text(json.dumps(INJURIES, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} MLB research rows, {len(GAMES)} games, {len(INJURIES)} availability items.")


if __name__ == "__main__":
    build()
