"""Canonical MLB identity, doubleheader disambiguation, and fail-closed guards."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

MLB_TEAMS: dict[str, tuple[str, ...]] = {
    "ARI": ("arizona", "diamondbacks", "d-backs", "dbacks", "ari", "az"),
    "ATL": ("atlanta", "braves", "atl"),
    "BAL": ("baltimore", "orioles", "bal"),
    "BOS": ("boston", "red sox", "bos"),
    "CHC": ("chicago cubs", "cubs", "chc"),
    "CHW": ("chicago white sox", "white sox", "chw", "cws"),
    "CIN": ("cincinnati", "reds", "cin"),
    "CLE": ("cleveland", "guardians", "cle"),
    "COL": ("colorado", "rockies", "col"),
    "DET": ("detroit", "tigers", "det"),
    "HOU": ("houston", "astros", "hou"),
    "KCR": ("kansas city", "royals", "kcr", "kc"),
    "LAA": ("los angeles angels", "angels", "laa"),
    "LAD": ("los angeles dodgers", "dodgers", "lad"),
    "MIA": ("miami", "marlins", "mia"),
    "MIL": ("milwaukee", "brewers", "mil"),
    "MIN": ("minnesota", "twins", "min"),
    "NYM": ("new york mets", "mets", "nym"),
    "NYY": ("new york yankees", "yankees", "nyy"),
    "ATH": ("athletics", "oakland", "sacramento athletics", "ath", "oak"),
    "PHI": ("philadelphia", "phillies", "phi"),
    "PIT": ("pittsburgh", "pirates", "pit"),
    "SDP": ("san diego", "padres", "sdp", "sd"),
    "SEA": ("seattle", "mariners", "sea"),
    "SFG": ("san francisco", "giants", "sfg", "sf"),
    "STL": ("st. louis", "st louis", "cardinals", "stl"),
    "TBR": ("tampa bay", "rays", "tbr", "tb"),
    "TEX": ("texas", "rangers", "tex"),
    "TOR": ("toronto", "blue jays", "jays", "tor"),
    "WSN": ("washington", "nationals", "nats", "wsn", "wsh", "was"),
}

_ALIAS_TO_CODE: dict[str, str] = {}
for _code, _aliases in MLB_TEAMS.items():
    _ALIAS_TO_CODE[_code.lower()] = _code
    for _a in _aliases:
        _ALIAS_TO_CODE[_a.lower()] = _code


class MLBQuarantineReason(str, Enum):
    TEAM_UNKNOWN = "TEAM_UNKNOWN"
    DOUBLEHEADER_AMBIGUOUS = "DOUBLEHEADER_AMBIGUOUS"
    PITCHER_CHANGE_INVALIDATED = "PITCHER_CHANGE_INVALIDATED"
    WEATHER_POSTPONED = "WEATHER_POSTPONED"
    MISSING_LINEUP_CONTEXT = "MISSING_LINEUP_CONTEXT"
    GAME_DATE_MISMATCH = "GAME_DATE_MISMATCH"


@dataclass(frozen=True)
class MLBEventValidation:
    valid: bool
    reason: MLBQuarantineReason | None = None
    detail: str = ""
    canonical_game_id: str | None = None


def normalize_mlb_team(raw: str | None) -> str | None:
    if not raw:
        return None
    key = str(raw).strip().lower()
    if key in _ALIAS_TO_CODE:
        return _ALIAS_TO_CODE[key]
    for alias, code in _ALIAS_TO_CODE.items():
        if len(alias) >= 4 and alias in key:
            return code
    return None


def validate_mlb_event_context(
    *,
    game_date: str | None,
    away_team: str | None,
    home_team: str | None,
    doubleheader_game_num: int = 1,
    is_doubleheader: bool = False,
    quote_doubleheader_game_num: int | None = None,
    expected_opposing_pitcher_id: str | None = None,
    actual_opposing_pitcher_id: str | None = None,
    weather_status: str = "SCHEDULED",
    quote_game_date: str | None = None,
) -> MLBEventValidation:
    """Fail-closed validation for MLB player prop event identity.

    Baseball-specific invariants:
      1. Doubleheaders MUST disambiguate Game 1 vs Game 2 explicitly.
      2. A probable-pitcher scratch/change invalidates batter & pitcher props
         modeled against the original starter (fail closed).
      3. Postponed/suspended weather games are quarantined immediately.
      4. Cross-date quotes are rejected (MLB teams play 3-4 game series on
         consecutive days with identical team pairs).
    """
    away = normalize_mlb_team(away_team)
    home = normalize_mlb_team(home_team)
    if not away or not home or away == home:
        return MLBEventValidation(
            valid=False,
            reason=MLBQuarantineReason.TEAM_UNKNOWN,
            detail=f"Unresolved MLB matchup: away={away_team!r}, home={home_team!r}",
        )

    if str(weather_status or "").upper() in {"POSTPONED", "SUSPENDED", "RAINED_OUT", "CANCELLED"}:
        return MLBEventValidation(
            valid=False,
            reason=MLBQuarantineReason.WEATHER_POSTPONED,
            detail=f"Game status is {weather_status}",
        )

    if not game_date:
        return MLBEventValidation(
            valid=False,
            reason=MLBQuarantineReason.GAME_DATE_MISMATCH,
            detail="Missing canonical MLB game_date",
        )

    if quote_game_date and str(quote_game_date)[:10] != str(game_date)[:10]:
        return MLBEventValidation(
            valid=False,
            reason=MLBQuarantineReason.GAME_DATE_MISMATCH,
            detail=f"Series-date mismatch: quote={quote_game_date} vs slate={game_date}",
        )

    if is_doubleheader:
        if quote_doubleheader_game_num not in (1, 2) or quote_doubleheader_game_num != doubleheader_game_num:
            return MLBEventValidation(
                valid=False,
                reason=MLBQuarantineReason.DOUBLEHEADER_AMBIGUOUS,
                detail=(
                    f"Doubleheader requires explicit game_num match "
                    f"(slate=G{doubleheader_game_num}, quote={quote_doubleheader_game_num!r})"
                ),
            )

    if expected_opposing_pitcher_id and actual_opposing_pitcher_id:
        if str(expected_opposing_pitcher_id).strip() != str(actual_opposing_pitcher_id).strip():
            return MLBEventValidation(
                valid=False,
                reason=MLBQuarantineReason.PITCHER_CHANGE_INVALIDATED,
                detail=(
                    f"Starting pitcher changed: expected={expected_opposing_pitcher_id} "
                    f"vs actual={actual_opposing_pitcher_id}"
                ),
            )

    g_suffix = f"G{doubleheader_game_num}" if is_doubleheader else "G1"
    canonical_id = f"MLB_{str(game_date)[:10]}_{away}@{home}_{g_suffix}"
    return MLBEventValidation(valid=True, canonical_game_id=canonical_id)
