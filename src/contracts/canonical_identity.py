"""PropStein Canonical Sports Data Identity & Quarantine Contracts (canonical-identity.v1).

Enforces strict canonical event + player + market matching.
Invariant: NEVER join a provider quote to a model row using only player name.
Every rejected/unmatched quote receives an explicit QuarantineReason and is
excluded from verified decisions, alerts, and prospective evidence.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

CANONICAL_IDENTITY_VERSION = "canonical-identity.v1"


class QuarantineReason(str, Enum):
    EVENT_MISMATCH = "EVENT_MISMATCH"
    SLATE_MISMATCH = "SLATE_MISMATCH"
    PLAYER_AMBIGUOUS = "PLAYER_AMBIGUOUS"
    MARKET_MISMATCH = "MARKET_MISMATCH"
    OUTCOME_AMBIGUOUS = "OUTCOME_AMBIGUOUS"
    MISSING_PROVIDER_TIMESTAMP = "MISSING_PROVIDER_TIMESTAMP"
    CONTEXT_UNTIMESTAMPED = "CONTEXT_UNTIMESTAMPED"
    STALE_QUOTE = "STALE_QUOTE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


NFL_TEAM_ALIASES: Dict[str, str] = {
    "ari": "ARI", "arizona": "ARI", "cardinals": "ARI",
    "atl": "ATL", "atlanta": "ATL", "falcons": "ATL",
    "bal": "BAL", "baltimore": "BAL", "ravens": "BAL",
    "buf": "BUF", "buffalo": "BUF", "bills": "BUF",
    "car": "CAR", "carolina": "CAR", "panthers": "CAR",
    "chi": "CHI", "chicago": "CHI", "bears": "CHI",
    "cin": "CIN", "cincinnati": "CIN", "bengals": "CIN",
    "cle": "CLE", "cleveland": "CLE", "browns": "CLE",
    "dal": "DAL", "dallas": "DAL", "cowboys": "DAL",
    "den": "DEN", "denver": "DEN", "broncos": "DEN",
    "det": "DET", "detroit": "DET", "lions": "DET",
    "gb": "GB", "gnb": "GB", "green bay": "GB", "packers": "GB",
    "hou": "HOU", "houston": "HOU", "texans": "HOU",
    "ind": "IND", "indianapolis": "IND", "colts": "IND",
    "jax": "JAX", "jac": "JAX", "jacksonville": "JAX", "jaguars": "JAX",
    "kc": "KC", "kan": "KC", "kansas city": "KC", "chiefs": "KC",
    "lv": "LV", "las": "LV", "oak": "LV", "las vegas": "LV", "raiders": "LV",
    "lac": "LAC", "chargers": "LAC", "la chargers": "LAC",
    "lar": "LAR", "la": "LAR", "rams": "LAR", "la rams": "LAR",
    "mia": "MIA", "miami": "MIA", "dolphins": "MIA",
    "min": "MIN", "minnesota": "MIN", "vikings": "MIN",
    "ne": "NE", "nwe": "NE", "new england": "NE", "patriots": "NE",
    "no": "NO", "nor": "NO", "new orleans": "NO", "saints": "NO",
    "nyg": "NYG", "giants": "NYG", "ny giants": "NYG",
    "nyj": "NYJ", "jets": "NYJ", "ny jets": "NYJ",
    "phi": "PHI", "philadelphia": "PHI", "eagles": "PHI",
    "pit": "PIT", "pittsburgh": "PIT", "steelers": "PIT",
    "sf": "SF", "sfo": "SF", "san francisco": "SF", "49ers": "SF",
    "sea": "SEA", "seattle": "SEA", "seahawks": "SEA",
    "tb": "TB", "tam": "TB", "tampa bay": "TB", "buccaneers": "TB", "bucs": "TB",
    "ten": "TEN", "tennessee": "TEN", "titans": "TEN",
    "was": "WAS", "wsh": "WAS", "washington": "WAS", "commanders": "WAS",
}

_SUFFIX_RE = re.compile(r"\b(jr|sr|ii|iii|iv|v)\.?$", re.IGNORECASE)
_SLUG_MATCHUP_RE = re.compile(r"nfl-([a-z]{2,3})-([a-z]{2,3})-(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_TITLE_VS_RE = re.compile(r"([A-Za-z0-9 .']+?)\s+(?:vs\.?|@|at)\s+([A-Za-z0-9 .']+?)(?:\s*[-–|]|$)", re.IGNORECASE)
_GAME_ID_RE = re.compile(r"^(\d{4})_(\d{1,2})_([A-Z]{2,3})_([A-Z]{2,3})$")


def normalize_team_code(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", raw.lower()).strip()
    if cleaned in NFL_TEAM_ALIASES:
        return NFL_TEAM_ALIASES[cleaned]
    for token in reversed(cleaned.split()):
        if token in NFL_TEAM_ALIASES:
            return NFL_TEAM_ALIASES[token]
    return None


def normalize_player_name(raw: Optional[str]) -> str:
    if not raw:
        return ""
    s = raw.strip().lower()
    s = _SUFFIX_RE.sub("", s).strip()
    return re.sub(r"[^a-z0-9]", "", s)


def parse_utc(value: Any) -> Optional[datetime]:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def parse_game_id(game_id: Optional[str]) -> Optional[Tuple[int, int, FrozenSet[str]]]:
    if not game_id or not isinstance(game_id, str):
        return None
    m = _GAME_ID_RE.match(game_id.strip().upper())
    if not m:
        return None
    season, week = int(m.group(1)), int(m.group(2))
    t1 = normalize_team_code(m.group(3)) or m.group(3)
    t2 = normalize_team_code(m.group(4)) or m.group(4)
    return season, week, frozenset({t1, t2})


def extract_provider_event_teams(
    event_title: Optional[str] = None,
    market_slug: Optional[str] = None,
) -> Tuple[Optional[FrozenSet[str]], Optional[str]]:
    """Extracts canonical team pair and optional YYYY-MM-DD date from provider metadata."""
    slug_date: Optional[str] = None
    if market_slug:
        sm = _SLUG_MATCHUP_RE.search(market_slug)
        if sm:
            t1 = normalize_team_code(sm.group(1))
            t2 = normalize_team_code(sm.group(2))
            slug_date = sm.group(3)
            if t1 and t2 and t1 != t2:
                return frozenset({t1, t2}), slug_date

    if event_title:
        tm = _TITLE_VS_RE.search(event_title)
        if tm:
            t1 = normalize_team_code(tm.group(1))
            t2 = normalize_team_code(tm.group(2))
            if t1 and t2 and t1 != t2:
                return frozenset({t1, t2}), slug_date

    return None, slug_date


@dataclass(frozen=True)
class EventIdentity:
    canonical_event_id: str
    sport: str
    home_team: str
    away_team: str
    scheduled_start_utc: Optional[str]
    raw_provider_event_id: Optional[str] = None
    raw_event_title: Optional[str] = None


@dataclass(frozen=True)
class PlayerIdentity:
    canonical_player_id: str
    display_name: str
    normalized_name: str
    team: str
    position: Optional[str] = None
    raw_provider_player_name: Optional[str] = None
    aliases: Tuple[str, ...] = ()


@dataclass(frozen=True)
class MarketIdentity:
    canonical_market_id: str
    sport: str
    canonical_event_id: str
    canonical_player_id: str
    stat_type: str
    period: str
    line: float
    side: Optional[str] = None
    provider_outcomes: Tuple[str, ...] = ("Over", "Under")


@dataclass(frozen=True)
class QuoteObservation:
    quote_id: str
    market_id: str
    provider: str
    over_odds: int
    under_odds: int
    provider_timestamp_utc: Optional[str]  # Never manufactured from ingested_at_utc
    ingested_at_utc: str
    validated_at_utc: Optional[str] = None
    published_at_utc: Optional[str] = None
    raw_payload_hash: Optional[str] = None


@dataclass(frozen=True)
class ModelSnapshot:
    model_snapshot_id: str
    model_version: str
    canonical_event_id: str
    canonical_player_id: str
    stat_type: str
    fair_line: float
    generated_at_utc: str


@dataclass(frozen=True)
class DecisionRecord:
    decision_id: str
    policy_version: str
    event_id: str
    market_id: str
    model_snapshot_id: str
    quote_receipt_id: Optional[str]
    verification_status: str
    freshness_status: str
    model_probability: float
    market_probability: float
    directional_probability_edge: float
    expected_return: float
    decision_status: str
    rejection_reasons: Tuple[str, ...]
    evaluated_at: str


@dataclass(frozen=True)
class SettlementRecord:
    settlement_id: str
    canonical_event_id: str
    canonical_market_id: str
    actual_value: Optional[float]
    result: str  # PENDING | WON | LOST | PUSH | VOID | UNKNOWN
    settled_at_utc: Optional[str] = None


@dataclass(frozen=True)
class EvidenceReceipt:
    receipt_id: str
    content_hash: str
    source_url: Optional[str]
    captured_at_utc: str
    payload_kind: str


@dataclass(frozen=True)
class QuarantinedRecord:
    raw_player_name: str
    raw_event_title: str
    raw_market_slug: str
    reason: QuarantineReason
    detail: str
    candidate_game_ids: Tuple[str, ...] = ()


@dataclass
class DataHealthReport:
    schema_version: str = CANONICAL_IDENTITY_VERSION
    fetched: int = 0
    parsed: int = 0
    matched: int = 0
    quarantined: int = 0
    receipt_matched: int = 0
    verified: int = 0
    eligible: int = 0
    qualified: int = 0
    alerted: int = 0
    settled: int = 0
    evaluable: int = 0
    quarantine_reasons: Dict[str, int] = field(default_factory=dict)

    def record_quarantine(self, reason: QuarantineReason) -> None:
        self.quarantined += 1
        key = reason.value
        self.quarantine_reasons[key] = self.quarantine_reasons.get(key, 0) + 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def match_quote_to_slate_row(
    *,
    player_name: str,
    event_title: Optional[str],
    market_slug: Optional[str],
    slate_rows: Sequence[Dict[str, Any]],
    event_start_utc: Optional[str] = None,
    slate_meta: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[QuarantinedRecord]]:
    """Matches a provider quote to a canonical model slate row.

    Enforces:
      1. Blocked/untimestamped or historical slates cannot produce live matches.
      2. Provider event team-pair MUST be extracted and MUST match the slate row's game_id teams.
      3. Never joins on player name alone.
      4. Ambiguous multiple matches for the same event are quarantined as PLAYER_AMBIGUOUS.
      5. Kickoff date mismatch (>3 days) is quarantined as SLATE_MISMATCH.
    """
    raw_title = str(event_title or "")
    raw_slug = str(market_slug or "")

    if slate_meta:
        ctx_status = str(slate_meta.get("modelContextStatus") or "").upper()
        if ctx_status == "BLOCKED_UNTIMESTAMPED":
            return None, QuarantinedRecord(
                raw_player_name=player_name,
                raw_event_title=raw_title,
                raw_market_slug=raw_slug,
                reason=QuarantineReason.CONTEXT_UNTIMESTAMPED,
                detail="Active slate modelContextStatus is BLOCKED_UNTIMESTAMPED.",
            )
        if slate_meta.get("historical") is True:
            return None, QuarantinedRecord(
                raw_player_name=player_name,
                raw_event_title=raw_title,
                raw_market_slug=raw_slug,
                reason=QuarantineReason.SLATE_MISMATCH,
                detail="Cannot match live quote against a historical slate.",
            )

    provider_teams, slug_date = extract_provider_event_teams(raw_title, raw_slug)
    if not provider_teams:
        return None, QuarantinedRecord(
            raw_player_name=player_name,
            raw_event_title=raw_title,
            raw_market_slug=raw_slug,
            reason=QuarantineReason.EVENT_MISMATCH,
            detail="Could not extract canonical 2-team event identity from provider metadata.",
        )

    norm_target = normalize_player_name(player_name)
    if not norm_target:
        return None, QuarantinedRecord(
            raw_player_name=player_name,
            raw_event_title=raw_title,
            raw_market_slug=raw_slug,
            reason=QuarantineReason.PLAYER_AMBIGUOUS,
            detail="Blank or unparseable player name.",
        )

    name_matches: List[Dict[str, Any]] = []
    for row in slate_rows:
        candidates = {
            normalize_player_name(row.get("player_display_name")),
            normalize_player_name(row.get("player_name")),
        }
        for alias in (row.get("aliases") or []):
            candidates.add(normalize_player_name(alias))
        candidates.discard("")
        if norm_target in candidates:
            name_matches.append(row)

    if not name_matches:
        return None, QuarantinedRecord(
            raw_player_name=player_name,
            raw_event_title=raw_title,
            raw_market_slug=raw_slug,
            reason=QuarantineReason.INSUFFICIENT_EVIDENCE,
            detail="No model row found for normalized player name.",
        )

    event_matches: List[Dict[str, Any]] = []
    seen_game_ids: List[str] = []
    for row in name_matches:
        gid = str(row.get("game_id") or "")
        if gid:
            seen_game_ids.append(gid)
        parsed_gid = parse_game_id(gid)
        row_teams: Optional[FrozenSet[str]] = None
        if parsed_gid:
            row_teams = parsed_gid[2]
        else:
            t1 = normalize_team_code(row.get("team"))
            t2 = normalize_team_code(row.get("opponent") or row.get("opponent_team"))
            if t1 and t2 and t1 != t2:
                row_teams = frozenset({t1, t2})
        if row_teams and row_teams == provider_teams:
            event_matches.append(row)

    if not event_matches:
        return None, QuarantinedRecord(
            raw_player_name=player_name,
            raw_event_title=raw_title,
            raw_market_slug=raw_slug,
            reason=QuarantineReason.EVENT_MISMATCH,
            detail=(
                f"Provider event {sorted(provider_teams)} does not match "
                f"model game_id(s) {sorted(set(seen_game_ids))}."
            ),
            candidate_game_ids=tuple(sorted(set(seen_game_ids))),
        )

    if len(event_matches) > 1:
        distinct_ids = {str(r.get("player_id") or r.get("player_display_name")) for r in event_matches}
        if len(distinct_ids) > 1:
            return None, QuarantinedRecord(
                raw_player_name=player_name,
                raw_event_title=raw_title,
                raw_market_slug=raw_slug,
                reason=QuarantineReason.PLAYER_AMBIGUOUS,
                detail=f"Multiple distinct players matched {player_name} in event {sorted(provider_teams)}.",
                candidate_game_ids=tuple(sorted(set(seen_game_ids))),
            )

    matched_row = event_matches[0]

    # Check date proximity (wrong-week guard when both provider date and row kickoff exist)
    row_kickoff = parse_utc(matched_row.get("kickoff_utc") or matched_row.get("game_date_utc"))
    prov_dt = parse_utc(event_start_utc) or (
        parse_utc(f"{slug_date}T00:00:00Z") if slug_date else None
    )
    if row_kickoff and prov_dt:
        delta_days = abs((prov_dt - row_kickoff).total_seconds()) / 86400.0
        if delta_days > 3.5:
            return None, QuarantinedRecord(
                raw_player_name=player_name,
                raw_event_title=raw_title,
                raw_market_slug=raw_slug,
                reason=QuarantineReason.SLATE_MISMATCH,
                detail=(
                    f"Provider event date ({prov_dt.date().isoformat()}) differs from "
                    f"model row kickoff ({row_kickoff.date().isoformat()}) by {delta_days:.1f} days."
                ),
                candidate_game_ids=(str(matched_row.get("game_id") or ""),),
            )

    return matched_row, None


SUPPORTED_NFL_MARKETS = frozenset({"receiving_yards", "receptions"})


def validate_market_and_book(
    *,
    stat_type: Optional[str],
    market_status: str = "OPEN",
    over_ask: Optional[float] = None,
    under_ask: Optional[float] = None,
    min_depth_usd: Optional[float] = None,
    supported_markets: FrozenSet[str] = SUPPORTED_NFL_MARKETS,
) -> Optional[QuarantineReason]:
    """Validates market type, market open status, and two-sided executable book."""
    if not stat_type or stat_type.strip().lower() not in supported_markets:
        return QuarantineReason.MARKET_MISMATCH
    status = str(market_status or "UNKNOWN").strip().upper()
    if status in {"SUSPENDED", "CLOSED", "SETTLED", "HALTED"}:
        return QuarantineReason.INSUFFICIENT_EVIDENCE
    if over_ask is None or under_ask is None:
        return QuarantineReason.OUTCOME_AMBIGUOUS
    if not (0.02 <= float(over_ask) <= 0.98 and 0.02 <= float(under_ask) <= 0.98):
        return QuarantineReason.OUTCOME_AMBIGUOUS
    if min_depth_usd is not None and float(min_depth_usd) <= 0.0:
        return QuarantineReason.INSUFFICIENT_EVIDENCE
    return None
