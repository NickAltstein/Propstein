"""Unit & invariant tests for the PropStein MLB Baseball Engine (mlb-model.v1)."""

from __future__ import annotations

import math

from src.mlb_model import (
    BatterProfile,
    MLBQuarantineReason,
    PitcherProfile,
    log5_probability,
    normalize_mlb_team,
    price_batter_hits,
    price_batter_home_runs,
    price_batter_total_bases,
    price_pitcher_strikeouts,
    validate_mlb_event_context,
)


def test_log5_symmetry_and_bounds():
    assert abs(log5_probability(0.226, 0.226, 0.226) - 0.226) < 1e-6
    assert log5_probability(0.32, 0.28, 0.226) > 0.32
    assert log5_probability(0.15, 0.16, 0.226) < 0.15
    assert 0.01 <= log5_probability(0.99, 0.99, 0.226) <= 0.95


def test_pitcher_strikeouts_negbin_invariants_and_push():
    ace = PitcherProfile(
        player_id="mlb_skubal",
        player_name="Tarik Skubal",
        team="DET",
        opponent="CHW",
        throws="L",
        expected_ip=6.2,
        k_rate=0.312,
        opp_lineup_k_rate=0.258,
        park_team="DET",
    )
    half = price_pitcher_strikeouts(ace, 6.5)
    assert abs(half.p_over + half.p_under - 1.0) < 1e-5
    assert half.p_push == 0.0
    assert half.p10 <= half.p25 <= half.p50 <= half.p75 <= half.p90
    assert half.mean > 6.5

    # Integer line must expose strictly positive push probability
    integer = price_pitcher_strikeouts(ace, 7.0)
    assert integer.p_push > 0.05
    assert abs(integer.p_over + integer.p_under + integer.p_push - 1.0) < 1e-5

    # Coors Field (park k=0.90) must reduce expected K vs Seattle (park k=1.06)
    coors = price_pitcher_strikeouts(PitcherProfile(**{**ace.__dict__, "park_team": "COL"}), 6.5)
    seattle = price_pitcher_strikeouts(PitcherProfile(**{**ace.__dict__, "park_team": "SEA"}), 6.5)
    assert seattle.mean > coors.mean
    assert seattle.p_over > coors.p_over


def test_batter_total_bases_exact_convolution_and_park_monotonicity():
    slugger = BatterProfile(
        player_id="mlb_ohtani",
        player_name="Shohei Ohtani",
        team="LAD",
        opponent="COL",
        bats="L",
        lineup_slot=1,
        is_home=False,
        park_team="COL",
        bb_hbp_rate=0.125,
        single_rate=0.155,
        double_rate=0.062,
        triple_rate=0.008,
        hr_rate=0.072,
    )
    tb_coors = price_batter_total_bases(slugger, 1.5)
    assert abs(tb_coors.p_over + tb_coors.p_under - 1.0) < 1e-5
    assert tb_coors.p10 <= tb_coors.p25 <= tb_coors.p50 <= tb_coors.p75 <= tb_coors.p90

    # Integer TB line (2.0) exposes positive push probability
    tb_int = price_batter_total_bases(slugger, 2.0)
    assert tb_int.p_push > 0.05
    assert abs(tb_int.p_over + tb_int.p_under + tb_int.p_push - 1.0) < 1e-5

    # Coors Field produces higher TB mean than T-Mobile Park (SEA)
    tb_sea = price_batter_total_bases(BatterProfile(**{**slugger.__dict__, "park_team": "SEA"}), 1.5)
    assert tb_coors.mean > tb_sea.mean

    # Hits & Home Runs valid distributions
    hits = price_batter_hits(slugger, 0.5)
    hr = price_batter_home_runs(slugger, 0.5)
    assert 0.50 < hits.p_over < 0.90
    assert 0.15 < hr.p_over < 0.50


def test_mlb_canonical_identity_doubleheader_and_pitcher_scratch():
    assert normalize_mlb_team("New York Yankees") == "NYY"
    assert normalize_mlb_team("Padres") == "SDP"
    assert normalize_mlb_team("Diamondbacks") == "ARI"

    # Valid regular game
    ok = validate_mlb_event_context(
        game_date="2026-04-02",
        away_team="NYY",
        home_team="BOS",
        expected_opposing_pitcher_id="p_crochet",
        actual_opposing_pitcher_id="p_crochet",
        quote_game_date="2026-04-02",
    )
    assert ok.valid is True
    assert ok.canonical_game_id == "MLB_2026-04-02_NYY@BOS_G1"

    # Series cross-date mismatch fails closed
    wrong_day = validate_mlb_event_context(
        game_date="2026-04-02",
        away_team="NYY",
        home_team="BOS",
        quote_game_date="2026-04-03",
    )
    assert wrong_day.valid is False
    assert wrong_day.reason == MLBQuarantineReason.GAME_DATE_MISMATCH

    # Doubleheader without explicit G1/G2 fails closed
    dh_ambig = validate_mlb_event_context(
        game_date="2026-04-02",
        away_team="CHC",
        home_team="STL",
        is_doubleheader=True,
        doubleheader_game_num=2,
        quote_doubleheader_game_num=None,
    )
    assert dh_ambig.valid is False
    assert dh_ambig.reason == MLBQuarantineReason.DOUBLEHEADER_AMBIGUOUS

    # Probable-pitcher scratch invalidates prop
    scratch = validate_mlb_event_context(
        game_date="2026-04-02",
        away_team="LAD",
        home_team="SDP",
        expected_opposing_pitcher_id="p_cease",
        actual_opposing_pitcher_id="p_bullpen_opener",
    )
    assert scratch.valid is False
    assert scratch.reason == MLBQuarantineReason.PITCHER_CHANGE_INVALIDATED

    # Weather postponement fails closed
    rainout = validate_mlb_event_context(
        game_date="2026-04-02",
        away_team="PHI",
        home_team="NYM",
        weather_status="POSTPONED",
    )
    assert rainout.valid is False
    assert rainout.reason == MLBQuarantineReason.WEATHER_POSTPONED
