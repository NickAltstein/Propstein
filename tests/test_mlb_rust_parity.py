"""Cross-language mathematical parity test: Rust `mlb-engine` vs Python `src/mlb_model`."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from src.mlb_model import (
    BatterProfile,
    PitcherProfile,
    price_batter_total_bases,
    price_pitcher_strikeouts,
)

ROOT = Path(__file__).resolve().parents[1]
RUST_BIN = ROOT / "engines" / "mlb-rust" / "target" / "release" / "mlb-engine"


def test_rust_and_python_pitcher_strikeouts_parity():
    assert RUST_BIN.exists(), f"Build Rust engine first: {RUST_BIN}"
    p = PitcherProfile(
        player_id="mlb_skubal",
        player_name="Tarik Skubal",
        team="DET",
        opponent="SEA",
        throws="L",
        expected_ip=6.2,
        k_rate=0.312,
        opp_lineup_k_rate=0.264,
        park_team="SEA",
        umpire_k_mult=1.03,
    )
    py_res = price_pitcher_strikeouts(p, 6.5)
    out = subprocess.check_output(
        [str(RUST_BIN), "--price-k", "6.2", "0.312", "0.264", "SEA", "1.03", "6.5"],
        text=True,
    )
    rs_res = json.loads(out)
    assert abs(rs_res["mean"] - py_res.mean) < 1e-3
    assert abs(rs_res["fair_line"] - py_res.fair_line) < 1e-2
    assert abs(rs_res["p_over"] - py_res.p_over) < 1e-5
    assert abs(rs_res["p_under"] - py_res.p_under) < 1e-5
    assert abs(rs_res["p_push"] - py_res.p_push) < 1e-5


def test_rust_and_python_batter_total_bases_parity():
    assert RUST_BIN.exists(), f"Build Rust engine first: {RUST_BIN}"
    b = BatterProfile(
        player_id="mlb_ohtani",
        player_name="Shohei Ohtani",
        team="LAD",
        opponent="COL",
        bats="L",
        lineup_slot=1,
        is_home=False,
        park_team="COL",
        single_rate=0.155,
        double_rate=0.062,
        triple_rate=0.008,
        hr_rate=0.072,
    )
    py_res = price_batter_total_bases(b, 1.5)
    out = subprocess.check_output(
        [str(RUST_BIN), "--price-tb", "1", "false", "COL", "0.155", "0.062", "0.008", "0.072", "1.5"],
        text=True,
    )
    rs_res = json.loads(out)
    assert abs(rs_res["mean"] - py_res.mean) < 1e-3
    assert abs(rs_res["fair_line"] - py_res.fair_line) < 1e-2
    assert abs(rs_res["p_over"] - py_res.p_over) < 1e-5
    assert abs(rs_res["p_under"] - py_res.p_under) < 1e-5
    assert abs(rs_res["p_push"] - py_res.p_push) < 1e-5
