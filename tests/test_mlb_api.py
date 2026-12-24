"""FastAPI integration tests for Rust-backed /api/mlb/* endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_mlb_health_reports_rust_backend():
    res = client.get("/api/mlb/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["engine_backend"] == "rust"
    assert body["calibration_status"] == "UNCALIBRATED_RESEARCH"
    assert body["parks_indexed"] >= 18


def test_mlb_strikeouts_endpoint_runs_rust_and_preserves_push():
    res = client.post(
        "/api/mlb/price/strikeouts",
        json={
            "expected_ip": 6.2,
            "k_rate": 0.312,
            "opp_lineup_k_rate": 0.264,
            "park_team": "SEA",
            "umpire_k_mult": 1.03,
            "line": 7.0,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["engine_backend"] == "rust"
    assert body["market"] == "pitcher_strikeouts"
    assert body["p_push"] > 0.05
    assert abs(body["p_over"] + body["p_under"] + body["p_push"] - 1.0) < 1e-5


def test_mlb_total_bases_endpoint_runs_rust():
    res = client.post(
        "/api/mlb/price/total-bases",
        json={
            "lineup_slot": 1,
            "is_home": False,
            "park_team": "COL",
            "single_rate": 0.155,
            "double_rate": 0.062,
            "triple_rate": 0.008,
            "hr_rate": 0.072,
            "line": 1.5,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["engine_backend"] == "rust"
    assert body["market"] == "batter_total_bases"
    assert body["mean"] > 2.5
    assert abs(body["p_over"] + body["p_under"] - 1.0) < 1e-5


def test_mlb_validate_event_quarantines_doubleheader_and_pitcher_scratch():
    res_dh = client.post(
        "/api/mlb/validate-event",
        json={
            "game_date": "2026-04-02",
            "away_team": "CHC",
            "home_team": "STL",
            "is_doubleheader": True,
            "doubleheader_game_num": 2,
            "quote_doubleheader_game_num": None,
        },
    )
    assert res_dh.status_code == 200
    assert res_dh.json()["valid"] is False
    assert res_dh.json()["reason"] == "DOUBLEHEADER_AMBIGUOUS"

    res_sp = client.post(
        "/api/mlb/validate-event",
        json={
            "game_date": "2026-04-02",
            "away_team": "LAD",
            "home_team": "SDP",
            "expected_opposing_pitcher_id": "p_cease",
            "actual_opposing_pitcher_id": "p_opener",
        },
    )
    assert res_sp.status_code == 200
    assert res_sp.json()["valid"] is False
    assert res_sp.json()["reason"] == "PITCHER_CHANGE_INVALIDATED"
