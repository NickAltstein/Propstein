"""Deterministic MLB Distributional Pricing Engine (mlb-model.v1).

Zero Monte Carlo noise:
  - Pitcher Strikeouts: Exact Negative Binomial PMF/CDF with Log5 matchup math.
  - Batter Total Bases: Exact discrete DP convolution over per-PA outcome weights.
  - Batter Hits & Home Runs: Exact Binomial PMF/CDF over expected at-bats.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

MLB_MODEL_VERSION = "mlb-dist-v1.0-research"

# 3-year Statcast-style park factor indices (1.00 = neutral; >1.00 favors offense/K)
PARK_FACTORS: dict[str, dict[str, float]] = {
    "COL": {"k": 0.90, "tb": 1.18, "hr": 1.20, "hits": 1.14},
    "CIN": {"k": 1.01, "tb": 1.10, "hr": 1.18, "hits": 1.04},
    "BOS": {"k": 0.98, "tb": 1.08, "hr": 0.97, "hits": 1.08},
    "PHI": {"k": 1.02, "tb": 1.06, "hr": 1.11, "hits": 1.02},
    "NYY": {"k": 1.02, "tb": 1.04, "hr": 1.14, "hits": 0.99},
    "LAD": {"k": 1.03, "tb": 1.02, "hr": 1.09, "hits": 0.98},
    "ATL": {"k": 1.01, "tb": 1.03, "hr": 1.04, "hits": 1.02},
    "HOU": {"k": 1.01, "tb": 1.02, "hr": 1.05, "hits": 1.00},
    "TEX": {"k": 1.00, "tb": 1.02, "hr": 1.04, "hits": 1.01},
    "BAL": {"k": 1.00, "tb": 0.99, "hr": 0.98, "hits": 1.00},
    "CHC": {"k": 1.01, "tb": 1.01, "hr": 1.02, "hits": 1.00},
    "SDP": {"k": 1.03, "tb": 0.95, "hr": 0.96, "hits": 0.96},
    "SEA": {"k": 1.06, "tb": 0.92, "hr": 0.94, "hits": 0.93},
    "SFG": {"k": 1.02, "tb": 0.94, "hr": 0.87, "hits": 0.98},
    "NYM": {"k": 1.03, "tb": 0.96, "hr": 0.97, "hits": 0.97},
    "DET": {"k": 1.01, "tb": 0.97, "hr": 0.93, "hits": 0.99},
    "MIA": {"k": 1.02, "tb": 0.96, "hr": 0.91, "hits": 0.99},
    "ARI": {"k": 0.99, "tb": 1.03, "hr": 0.99, "hits": 1.03},
}

DEFAULT_PARK = {"k": 1.00, "tb": 1.00, "hr": 1.00, "hits": 1.00}

# Expected Plate Appearances by batting order slot (1..9)
LINEUP_SLOT_PA: dict[int, float] = {
    1: 4.65,
    2: 4.55,
    3: 4.42,
    4: 4.30,
    5: 4.18,
    6: 4.05,
    7: 3.92,
    8: 3.80,
    9: 3.68,
}


@dataclass(frozen=True)
class PitcherProfile:
    player_id: str
    player_name: str
    team: str
    opponent: str
    throws: str  # "R" | "L"
    expected_ip: float
    bf_per_ip: float = 4.12
    k_rate: float = 0.245
    opp_lineup_k_rate: float = 0.228
    league_k_rate: float = 0.226
    park_team: str | None = None
    umpire_k_mult: float = 1.00
    dispersion_alpha: float = 0.085  # NegBin overdispersion for pitch-count/hook variance


@dataclass(frozen=True)
class BatterProfile:
    player_id: str
    player_name: str
    team: str
    opponent: str
    bats: str  # "R" | "L" | "S"
    lineup_slot: int = 3
    is_home: bool = True
    park_team: str | None = None
    # Per-PA baseline rates (must sum <= 1.0; remainder is out)
    bb_hbp_rate: float = 0.095
    single_rate: float = 0.145
    double_rate: float = 0.048
    triple_rate: float = 0.005
    hr_rate: float = 0.036
    # Matchup adjustments (1.0 = neutral)
    pitcher_hit_mult: float = 1.00
    pitcher_hr_mult: float = 1.00
    platoon_mult: float = 1.00
    weather_tb_mult: float = 1.00


@dataclass(frozen=True)
class DistributionSummary:
    market: str
    line: float
    mean: float
    std: float
    fair_line: float
    p_over: float
    p_under: float
    p_push: float
    p10: float
    p25: float
    p50: float
    p75: float
    p90: float
    pmf: tuple[float, ...]
    model_version: str = MLB_MODEL_VERSION


def log5_probability(p_pitcher: float, p_batter: float, p_league: float = 0.226) -> float:
    """Bill James Log5 odds-ratio combination, clamped strictly inside (0.01, 0.95)."""
    p1 = min(0.95, max(0.01, float(p_pitcher)))
    p2 = min(0.95, max(0.01, float(p_batter)))
    pl = min(0.95, max(0.01, float(p_league)))
    odds1 = p1 / (1.0 - p1)
    odds2 = p2 / (1.0 - p2)
    oddsl = pl / (1.0 - pl)
    combined_odds = (odds1 * odds2) / oddsl
    prob = combined_odds / (1.0 + combined_odds)
    return min(0.95, max(0.01, prob))


def _negbin_pmf(mu: float, alpha: float, max_k: int = 25) -> list[float]:
    mu = max(0.05, float(mu))
    alpha = max(1e-6, float(alpha))
    r = 1.0 / alpha
    p = r / (r + mu)
    probs = [0.0] * (max_k + 1)
    term = p ** r
    probs[0] = term
    for k in range(1, max_k + 1):
        term *= ((k - 1.0 + r) / k) * (1.0 - p)
        probs[k] = term
    total = sum(probs)
    if total > 0:
        probs = [x / total for x in probs]
    return probs


def _binomial_pmf(n: int, p: float) -> list[float]:
    p = min(1.0, max(0.0, float(p)))
    n = max(1, int(n))
    return [math.comb(n, k) * (p ** k) * ((1.0 - p) ** (n - k)) for k in range(n + 1)]


def _summarize_discrete(market: str, pmf: list[float], line: float) -> DistributionSummary:
    mean = sum(k * pk for k, pk in enumerate(pmf))
    var = sum(((k - mean) ** 2) * pk for k, pk in enumerate(pmf))
    std = math.sqrt(max(0.0, var))

    is_int = abs(line - round(line)) < 1e-9
    if is_int:
        k_int = int(round(line))
        p_under = sum(pmf[k] for k in range(0, max(0, min(k_int, len(pmf)))))
        p_push = pmf[k_int] if 0 <= k_int < len(pmf) else 0.0
        p_over = sum(pmf[k] for k in range(max(0, k_int + 1), len(pmf)))
    else:
        floor_k = math.floor(line)
        p_under = sum(pmf[k] for k in range(0, max(0, min(floor_k + 1, len(pmf)))))
        p_push = 0.0
        p_over = sum(pmf[k] for k in range(max(0, floor_k + 1), len(pmf)))

    # Clamp numerical noise so p_over + p_under + p_push == 1.0
    total = p_over + p_under + p_push
    if total > 0:
        p_over, p_under, p_push = p_over / total, p_under / total, p_push / total

    def _quantile(q: float) -> float:
        cum = 0.0
        for k, pk in enumerate(pmf):
            prev = cum
            cum += pk
            if cum >= q:
                if pk <= 1e-12:
                    return float(k)
                frac = (q - prev) / pk
                return round(max(0.0, k - 0.5 + frac), 2)
        return float(len(pmf) - 1)

    p10 = _quantile(0.10)
    p25 = _quantile(0.25)
    p50 = _quantile(0.50)
    p75 = _quantile(0.75)
    p90 = _quantile(0.90)

    return DistributionSummary(
        market=market,
        line=float(line),
        mean=round(mean, 3),
        std=round(std, 3),
        fair_line=round(p50, 2),
        p_over=round(p_over, 6),
        p_under=round(p_under, 6),
        p_push=round(p_push, 6),
        p10=p10,
        p25=p25,
        p50=p50,
        p75=p75,
        p90=p90,
        pmf=tuple(round(x, 6) for x in pmf),
    )


def price_pitcher_strikeouts(profile: PitcherProfile, line: float) -> DistributionSummary:
    """Exact Negative Binomial strikeout pricing with Log5 matchup + park/umpire."""
    park = PARK_FACTORS.get(profile.park_team or "", DEFAULT_PARK)
    matchup_k = log5_probability(profile.k_rate, profile.opp_lineup_k_rate, profile.league_k_rate)
    expected_bf = max(3.0, profile.expected_ip * profile.bf_per_ip)
    mu_k = expected_bf * matchup_k * park["k"] * max(0.85, min(1.15, profile.umpire_k_mult))
    pmf = _negbin_pmf(mu_k, profile.dispersion_alpha, max_k=22)
    return _summarize_discrete("pitcher_strikeouts", pmf, line)


def _convolve(a: list[float], b: list[float], max_len: int = 24) -> list[float]:
    out = [0.0] * min(max_len + 1, len(a) + len(b) - 1)
    for i, ai in enumerate(a):
        if ai == 0.0:
            continue
        for j, bj in enumerate(b):
            if i + j < len(out):
                out[i + j] += ai * bj
    return out


def price_batter_total_bases(profile: BatterProfile, line: float) -> DistributionSummary:
    """Exact discrete DP convolution of per-PA total-bases outcomes (0,1,2,3,4)."""
    park = PARK_FACTORS.get(profile.park_team or "", DEFAULT_PARK)
    base_pa = LINEUP_SLOT_PA.get(profile.lineup_slot, 4.10)
    # Home teams bat in the bottom of the 9th ~50% of games -> ~0.16 fewer PA on avg
    expected_pa = base_pa - (0.16 if profile.is_home else 0.0)

    hit_scale = profile.pitcher_hit_mult * profile.platoon_mult * park["hits"] * profile.weather_tb_mult
    hr_scale = profile.pitcher_hr_mult * profile.platoon_mult * park["hr"] * profile.weather_tb_mult

    p1 = max(0.0, profile.single_rate * hit_scale)
    p2 = max(0.0, profile.double_rate * hit_scale * park["tb"] / max(0.8, park["hits"]))
    p3 = max(0.0, profile.triple_rate * hit_scale)
    p4 = max(0.0, profile.hr_rate * hr_scale)
    hit_sum = p1 + p2 + p3 + p4
    if hit_sum > 0.65:
        scale = 0.65 / hit_sum
        p1, p2, p3, p4 = p1 * scale, p2 * scale, p3 * scale, p4 * scale
        hit_sum = 0.65
    p0 = 1.0 - hit_sum
    pa_kernel = [p0, p1, p2, p3, p4]

    # Blend floor(PA) and ceil(PA) linearly to preserve exact fractional PA expectation
    n_lo = max(1, math.floor(expected_pa))
    n_hi = n_lo + 1
    w_hi = expected_pa - n_lo
    w_lo = 1.0 - w_hi

    dist_lo = [1.0]
    for _ in range(n_lo):
        dist_lo = _convolve(dist_lo, pa_kernel, max_len=20)
    dist_hi = _convolve(dist_lo, pa_kernel, max_len=20)

    max_len = max(len(dist_lo), len(dist_hi))
    pmf = [
        w_lo * (dist_lo[k] if k < len(dist_lo) else 0.0)
        + w_hi * (dist_hi[k] if k < len(dist_hi) else 0.0)
        for k in range(max_len)
    ]
    return _summarize_discrete("batter_total_bases", pmf, line)


def price_batter_hits(profile: BatterProfile, line: float) -> DistributionSummary:
    """Exact Binomial mixture over fractional expected at-bats."""
    park = PARK_FACTORS.get(profile.park_team or "", DEFAULT_PARK)
    base_pa = LINEUP_SLOT_PA.get(profile.lineup_slot, 4.10) - (0.16 if profile.is_home else 0.0)
    expected_ab = max(1.0, base_pa * (1.0 - min(0.25, profile.bb_hbp_rate)))
    raw_hit_pa = profile.single_rate + profile.double_rate + profile.triple_rate + profile.hr_rate
    p_hit_ab = min(0.50, max(0.05, (raw_hit_pa / max(0.65, 1.0 - profile.bb_hbp_rate)) * profile.pitcher_hit_mult * profile.platoon_mult * park["hits"]))

    n_lo = max(1, math.floor(expected_ab))
    n_hi = n_lo + 1
    w_hi = expected_ab - n_lo
    w_lo = 1.0 - w_hi
    d_lo = _binomial_pmf(n_lo, p_hit_ab)
    d_hi = _binomial_pmf(n_hi, p_hit_ab)
    pmf = [
        w_lo * (d_lo[k] if k < len(d_lo) else 0.0)
        + w_hi * (d_hi[k] if k < len(d_hi) else 0.0)
        for k in range(len(d_hi))
    ]
    return _summarize_discrete("batter_hits", pmf, line)


def price_batter_home_runs(profile: BatterProfile, line: float = 0.5) -> DistributionSummary:
    """Exact Binomial mixture for Batter Home Runs (default O/U 0.5)."""
    park = PARK_FACTORS.get(profile.park_team or "", DEFAULT_PARK)
    base_pa = LINEUP_SLOT_PA.get(profile.lineup_slot, 4.10) - (0.16 if profile.is_home else 0.0)
    p_hr_pa = min(0.18, max(0.002, profile.hr_rate * profile.pitcher_hr_mult * profile.platoon_mult * park["hr"] * profile.weather_tb_mult))

    n_lo = max(1, math.floor(base_pa))
    n_hi = n_lo + 1
    w_hi = base_pa - n_lo
    w_lo = 1.0 - w_hi
    d_lo = _binomial_pmf(n_lo, p_hr_pa)
    d_hi = _binomial_pmf(n_hi, p_hr_pa)
    pmf = [
        w_lo * (d_lo[k] if k < len(d_lo) else 0.0)
        + w_hi * (d_hi[k] if k < len(d_hi) else 0.0)
        for k in range(len(d_hi))
    ]
    return _summarize_discrete("batter_home_runs", pmf, line)
