//! PropStein Rust MLB Quantitative Baseball Engine (`mlb-dist-v1.0-rust`).
//!
//! Zero external crate dependencies. Deterministic exact probability distributions
//! for MLB player props:
//!   - Pitcher Strikeouts (K): Negative Binomial with Log5 matchup + park/umpire.
//!   - Batter Total Bases (TB): Exact discrete DP convolution over per-PA outcomes.
//!   - Batter Hits (H) & Home Runs (HR): Exact Binomial mixture over fractional AB/PA.
//!   - Fail-closed canonical MLB event validation (doubleheaders, pitcher scratch,
//!     series cross-date, weather postponements).

pub mod canonical;
pub mod engine;

pub use canonical::{
    normalize_mlb_team, validate_mlb_event_context, MlbEventValidation, MlbQuarantineReason,
};
pub use engine::{
    log5_probability, park_factors, price_batter_hits, price_batter_home_runs,
    price_batter_total_bases, price_pitcher_strikeouts, BatterProfile, DistributionSummary,
    ParkFactors, PitcherProfile, MLB_MODEL_VERSION,
};
