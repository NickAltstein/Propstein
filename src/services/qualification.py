"""PropStein Single Authoritative Qualification Policy (qualification-decision.v1).

All ingestion adapters publish observations; ONLY this canonical service may
publish qualification decisions.

Enforces the preregistered EDGE_GATE.md methodology:
  - Directional probability advantage >= EDGE_HURDLE (0.10 = 10 percentage points)
  - Strictly positive expected return (expected_return > 0)
  - Canonical event identity matched (zero quarantine reasons)
  - Freshness confirmed (not STALE, valid timestamp)
  - Verification status == VERIFIED (OBSERVED / UNVERIFIED / CONFLICT / STALE fail closed)
  - Venue-specific payout / fee mechanics (sportsbook vs DFS vs prediction_market)
  - Never qualifies from an absolute negative edge.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

QUALIFICATION_POLICY_VERSION = "qualification-decision.v1"
EDGE_HURDLE = 0.10  # Preregistered in docs/EDGE_GATE.md §12 — do not alter without amendment


def american_to_decimal(odds: int) -> Optional[float]:
    if not isinstance(odds, (int, float)) or odds == 0 or (-100 < odds < 100):
        return None
    if odds > 0:
        return 1.0 + (float(odds) / 100.0)
    return 1.0 + (100.0 / abs(float(odds)))


def compute_expected_return(
    *,
    model_probability: float,
    venue_type: str = "sportsbook",
    american_odds: Optional[int] = None,
    prediction_market_ask: Optional[float] = None,
    prediction_market_fee_rate: float = 0.0,
    dfs_implied_multiplier: Optional[float] = None,
    push_probability: float = 0.0,
) -> Optional[float]:
    """Venue-specific expected return calculation (per 1.0 unit risked)."""
    if not (0.0 <= model_probability <= 1.0):
        return None
    if not (0.0 <= push_probability <= 1.0):
        return None

    venue = venue_type.strip().lower()
    if venue == "prediction_market":
        if prediction_market_ask is None or not (0.0 < prediction_market_ask < 1.0):
            return None
        # Buying a binary contract at ask p pays (1 - p) net on win (minus fee on winnings)
        # and loses p on loss; per 1 unit risked, gross decimal payout = 1 / p.
        net_win_per_dollar = ((1.0 - prediction_market_ask) * (1.0 - max(0.0, prediction_market_fee_rate))) / prediction_market_ask
        loss_prob = max(0.0, 1.0 - model_probability - push_probability)
        return (model_probability * net_win_per_dollar) - loss_prob

    if venue == "dfs":
        if dfs_implied_multiplier is None or dfs_implied_multiplier <= 1.0:
            return None
        loss_prob = max(0.0, 1.0 - model_probability - push_probability)
        return (model_probability * (dfs_implied_multiplier - 1.0)) - loss_prob

    # Standard sportsbook American odds
    if american_odds is None:
        return None
    dec = american_to_decimal(int(american_odds))
    if dec is None:
        return None
    loss_prob = max(0.0, 1.0 - model_probability - push_probability)
    return (model_probability * (dec - 1.0)) - loss_prob


@dataclass(frozen=True)
class QualificationDecision:
    decision_id: str
    policy_version: str
    event_id: str
    market_id: str
    model_snapshot_id: str
    quote_receipt_id: Optional[str]
    verification_status: str
    freshness_status: str
    model_probability: Optional[float]
    market_probability: Optional[float]
    directional_probability_edge: Optional[float]
    expected_return: Optional[float]
    decision_status: str  # "QUALIFIED" | "REJECTED"
    rejection_reasons: Tuple[str, ...]
    evaluated_at: str

    @property
    def is_qualified(self) -> bool:
        return self.decision_status == "QUALIFIED"

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["is_qualified"] = self.is_qualified
        d["rejection_reasons"] = list(self.rejection_reasons)
        return d


def evaluate_qualification(
    *,
    event_id: Optional[str],
    market_id: Optional[str],
    model_snapshot_id: Optional[str],
    quote_receipt_id: Optional[str],
    verification_status: Optional[str],
    freshness_status: Optional[str],
    model_probability: Optional[float],
    market_probability: Optional[float],
    expected_return: Optional[float],
    event_matched: bool = True,
    quarantine_reasons: Sequence[str] = (),
    market_supported: bool = True,
    edge_hurdle: float = EDGE_HURDLE,
    evaluated_at: Optional[datetime] = None,
) -> QualificationDecision:
    """Single canonical qualification gate. Fail-closed on every missing/invalid input."""
    now_iso = (evaluated_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    reasons: List[str] = []

    v_status = str(verification_status or "UNVERIFIED").strip().upper()
    f_status = str(freshness_status or "UNKNOWN").strip().upper()

    if not event_id:
        reasons.append("MISSING_EVENT_ID")
    if not market_id:
        reasons.append("MISSING_MARKET_ID")
    if not model_snapshot_id:
        reasons.append("MISSING_MODEL_SNAPSHOT_ID")
    if not quote_receipt_id:
        reasons.append("MISSING_QUOTE_RECEIPT_ID")
    if not market_supported:
        reasons.append("UNSUPPORTED_MARKET")
    if not event_matched:
        reasons.append("EVENT_MISMATCH")
    for qr in quarantine_reasons:
        if qr and qr not in reasons:
            reasons.append(str(qr))

    if v_status != "VERIFIED":
        reasons.append(f"NOT_VERIFIED:{v_status}")
    if f_status != "FRESH":
        reasons.append(f"NOT_FRESH:{f_status}")

    dir_edge: Optional[float] = None
    if (
        model_probability is None
        or market_probability is None
        or not (0.0 <= float(model_probability) <= 1.0)
        or not (0.0 <= float(market_probability) <= 1.0)
    ):
        reasons.append("MISSING_OR_INVALID_PROBABILITIES")
    else:
        # Directional edge for the evaluated side: model_prob - market_prob.
        # NEVER uses abs(); a negative directional edge can never qualify.
        dir_edge = round(float(model_probability) - float(market_probability), 6)
        if dir_edge < edge_hurdle:
            reasons.append(f"EDGE_BELOW_HURDLE:{dir_edge:.4f}<{edge_hurdle:.2f}")

    if expected_return is None:
        reasons.append("MISSING_EXPECTED_RETURN")
    elif float(expected_return) <= 0.0:
        reasons.append(f"NON_POSITIVE_EXPECTED_RETURN:{float(expected_return):.4f}")

    decision_status = "QUALIFIED" if not reasons else "REJECTED"
    id_src = f"{QUALIFICATION_POLICY_VERSION}|{event_id}|{market_id}|{model_snapshot_id}|{quote_receipt_id}|{now_iso}"
    decision_id = "dec_" + hashlib.sha256(id_src.encode("utf-8")).hexdigest()[:16]

    return QualificationDecision(
        decision_id=decision_id,
        policy_version=QUALIFICATION_POLICY_VERSION,
        event_id=str(event_id or ""),
        market_id=str(market_id or ""),
        model_snapshot_id=str(model_snapshot_id or ""),
        quote_receipt_id=str(quote_receipt_id) if quote_receipt_id else None,
        verification_status=v_status,
        freshness_status=f_status,
        model_probability=round(float(model_probability), 6) if model_probability is not None else None,
        market_probability=round(float(market_probability), 6) if market_probability is not None else None,
        directional_probability_edge=dir_edge,
        expected_return=round(float(expected_return), 6) if expected_return is not None else None,
        decision_status=decision_status,
        rejection_reasons=tuple(reasons),
        evaluated_at=now_iso,
    )
