"""FastAPI router for the PropStein Rust-backed MLB Quantitative Baseball Engine.

Executes the compiled zero-dependency Rust binary (`engines/mlb-rust/target/release/mlb-engine`)
when available, falling back transparently to the mathematically identical Python engine
(`src/mlb_model`) if the native binary is absent on a deployment target.

Posture: UNCALIBRATED_RESEARCH. Never returns live verified edge claims.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.mlb_model import (
    MLB_MODEL_VERSION,
    PARK_FACTORS,
    BatterProfile,
    PitcherProfile,
    price_batter_total_bases,
    price_pitcher_strikeouts,
    validate_mlb_event_context,
)

ROOT = Path(__file__).resolve().parents[1]
RUST_BIN = ROOT / "engines" / "mlb-rust" / "target" / "release" / "mlb-engine"

mlb_api_router = APIRouter(prefix="/api/mlb", tags=["mlb-engine"])


class StrikeoutPriceRequest(BaseModel):
    expected_ip: float = Field(..., gt=0.1, le=9.0)
    k_rate: float = Field(..., gt=0.01, lt=0.75)
    opp_lineup_k_rate: float = Field(0.228, gt=0.05, lt=0.50)
    park_team: str = Field("", max_length=16)
    umpire_k_mult: float = Field(1.0, ge=0.85, le=1.15)
    line: float = Field(..., ge=0.0, le=20.0)


class TotalBasesPriceRequest(BaseModel):
    lineup_slot: int = Field(3, ge=1, le=9)
    is_home: bool = True
    park_team: str = Field("", max_length=16)
    single_rate: float = Field(0.145, ge=0.0, le=0.40)
    double_rate: float = Field(0.048, ge=0.0, le=0.25)
    triple_rate: float = Field(0.005, ge=0.0, le=0.10)
    hr_rate: float = Field(0.036, ge=0.0, le=0.20)
    line: float = Field(..., ge=0.0, le=12.0)


class EventValidateRequest(BaseModel):
    game_date: str | None = None
    away_team: str | None = None
    home_team: str | None = None
    doubleheader_game_num: int = 1
    is_doubleheader: bool = False
    quote_doubleheader_game_num: int | None = None
    expected_opposing_pitcher_id: str | None = None
    actual_opposing_pitcher_id: str | None = None
    weather_status: str = "SCHEDULED"
    quote_game_date: str | None = None


def _run_rust_cli(args: list[str]) -> dict[str, Any] | None:
    if not RUST_BIN.is_file():
        return None
    try:
        out = subprocess.check_output(
            [str(RUST_BIN), *args],
            text=True,
            timeout=2.0,
        )
        return json.loads(out)
    except Exception:
        return None


@mlb_api_router.get("/health")
def mlb_engine_health() -> dict[str, Any]:
    rust_available = RUST_BIN.is_file()
    return {
        "status": "ok",
        "engine_backend": "rust" if rust_available else "python_fallback",
        "model_version": "mlb-dist-v1.0-rust" if rust_available else MLB_MODEL_VERSION,
        "calibration_status": "UNCALIBRATED_RESEARCH",
        "parks_indexed": len(PARK_FACTORS),
    }


@mlb_api_router.post("/price/strikeouts")
def api_price_strikeouts(req: StrikeoutPriceRequest) -> dict[str, Any]:
    park = req.park_team.strip().upper() or "NEUTRAL"
    rust_res = _run_rust_cli([
        "--price-k",
        f"{req.expected_ip}",
        f"{req.k_rate}",
        f"{req.opp_lineup_k_rate}",
        park,
        f"{req.umpire_k_mult}",
        f"{req.line}",
    ])
    if rust_res is not None:
        return {
            **rust_res,
            "engine_backend": "rust",
            "calibration_status": "UNCALIBRATED_RESEARCH",
        }
    py_res = price_pitcher_strikeouts(
        PitcherProfile(
            player_id="api",
            player_name="api",
            team="",
            opponent="",
            throws="R",
            expected_ip=req.expected_ip,
            k_rate=req.k_rate,
            opp_lineup_k_rate=req.opp_lineup_k_rate,
            park_team=park,
            umpire_k_mult=req.umpire_k_mult,
        ),
        req.line,
    )
    return {
        "market": py_res.market,
        "model_version": py_res.model_version,
        "line": py_res.line,
        "mean": py_res.mean,
        "std": py_res.std,
        "fair_line": py_res.fair_line,
        "p_over": py_res.p_over,
        "p_under": py_res.p_under,
        "p_push": py_res.p_push,
        "p10": py_res.p10,
        "p25": py_res.p25,
        "p50": py_res.p50,
        "p75": py_res.p75,
        "p90": py_res.p90,
        "engine_backend": "python_fallback",
        "calibration_status": "UNCALIBRATED_RESEARCH",
    }


@mlb_api_router.post("/price/total-bases")
def api_price_total_bases(req: TotalBasesPriceRequest) -> dict[str, Any]:
    park = req.park_team.strip().upper() or "NEUTRAL"
    rust_res = _run_rust_cli([
        "--price-tb",
        f"{req.lineup_slot}",
        "true" if req.is_home else "false",
        park,
        f"{req.single_rate}",
        f"{req.double_rate}",
        f"{req.triple_rate}",
        f"{req.hr_rate}",
        f"{req.line}",
    ])
    if rust_res is not None:
        return {
            **rust_res,
            "engine_backend": "rust",
            "calibration_status": "UNCALIBRATED_RESEARCH",
        }
    py_res = price_batter_total_bases(
        BatterProfile(
            player_id="api",
            player_name="api",
            team="",
            opponent="",
            bats="R",
            lineup_slot=req.lineup_slot,
            is_home=req.is_home,
            park_team=park,
            single_rate=req.single_rate,
            double_rate=req.double_rate,
            triple_rate=req.triple_rate,
            hr_rate=req.hr_rate,
        ),
        req.line,
    )
    return {
        "market": py_res.market,
        "model_version": py_res.model_version,
        "line": py_res.line,
        "mean": py_res.mean,
        "std": py_res.std,
        "fair_line": py_res.fair_line,
        "p_over": py_res.p_over,
        "p_under": py_res.p_under,
        "p_push": py_res.p_push,
        "p10": py_res.p10,
        "p25": py_res.p25,
        "p50": py_res.p50,
        "p75": py_res.p75,
        "p90": py_res.p90,
        "engine_backend": "python_fallback",
        "calibration_status": "UNCALIBRATED_RESEARCH",
    }


@mlb_api_router.post("/validate-event")
def api_validate_mlb_event(req: EventValidateRequest) -> dict[str, Any]:
    res = validate_mlb_event_context(
        game_date=req.game_date,
        away_team=req.away_team,
        home_team=req.home_team,
        doubleheader_game_num=req.doubleheader_game_num,
        is_doubleheader=req.is_doubleheader,
        quote_doubleheader_game_num=req.quote_doubleheader_game_num,
        expected_opposing_pitcher_id=req.expected_opposing_pitcher_id,
        actual_opposing_pitcher_id=req.actual_opposing_pitcher_id,
        weather_status=req.weather_status,
        quote_game_date=req.quote_game_date,
    )
    return {
        "valid": res.valid,
        "reason": res.reason.value if res.reason else None,
        "detail": res.detail,
        "canonical_game_id": res.canonical_game_id,
    }
