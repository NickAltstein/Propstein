"""PropStein MLB Quantitative Baseball Engine (mlb-model.v1).

Deterministic distributional pricing models for MLB player props:
  - Pitcher Strikeouts (K): Negative Binomial count model with Log5
    pitcher-vs-lineup K% matchup adjustment, platoon factor, park K-factor,
    and umpire strike-zone multiplier.
  - Batter Total Bases (TB): Exact discrete convolution (dynamic programming)
    over plate-appearance outcome probabilities (Out/BB/1B/2B/3B/HR) with
    lineup-slot PA expectations and park/weather factors.
  - Batter Hits (H) & Home Runs (HR): Exact Binomial / Poisson-Binomial over
    expected at-bats.

Calibration posture: UNCALIBRATED_RESEARCH. No live verified edge is claimed
until prospective closing-line-value evidence clears the preregistered gate.
"""

from .canonical import (
    MLB_TEAMS,
    MLBQuarantineReason,
    normalize_mlb_team,
    validate_mlb_event_context,
)
from .engine import (
    MLB_MODEL_VERSION,
    PARK_FACTORS,
    BatterProfile,
    DistributionSummary,
    PitcherProfile,
    log5_probability,
    price_batter_hits,
    price_batter_home_runs,
    price_batter_total_bases,
    price_pitcher_strikeouts,
)

__all__ = [
    "MLB_MODEL_VERSION",
    "MLB_TEAMS",
    "MLBQuarantineReason",
    "PARK_FACTORS",
    "BatterProfile",
    "DistributionSummary",
    "PitcherProfile",
    "log5_probability",
    "normalize_mlb_team",
    "price_batter_hits",
    "price_batter_home_runs",
    "price_batter_total_bases",
    "price_pitcher_strikeouts",
    "validate_mlb_event_context",
]
