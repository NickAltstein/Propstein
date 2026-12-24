//! Deterministic MLB Distributional Pricing Engine in Rust.
//!
//! Matches `src/mlb_model/engine.py` mathematically (exact Negative Binomial,
//! exact discrete DP Total Bases convolution, exact Binomial Hits/HR mixtures).

pub const MLB_MODEL_VERSION: &str = "mlb-dist-v1.0-rust";

#[derive(Debug, Clone, Copy)]
pub struct ParkFactors {
    pub k: f64,
    pub tb: f64,
    pub hr: f64,
    pub hits: f64,
}

pub fn park_factors(team: &str) -> ParkFactors {
    match team.trim().to_ascii_uppercase().as_str() {
        "COL" => ParkFactors { k: 0.90, tb: 1.18, hr: 1.20, hits: 1.14 },
        "CIN" => ParkFactors { k: 1.01, tb: 1.10, hr: 1.18, hits: 1.04 },
        "BOS" => ParkFactors { k: 0.98, tb: 1.08, hr: 0.97, hits: 1.08 },
        "PHI" => ParkFactors { k: 1.02, tb: 1.06, hr: 1.11, hits: 1.02 },
        "NYY" => ParkFactors { k: 1.02, tb: 1.04, hr: 1.14, hits: 0.99 },
        "LAD" => ParkFactors { k: 1.03, tb: 1.02, hr: 1.09, hits: 0.98 },
        "ATL" => ParkFactors { k: 1.01, tb: 1.03, hr: 1.04, hits: 1.02 },
        "HOU" => ParkFactors { k: 1.01, tb: 1.02, hr: 1.05, hits: 1.00 },
        "TEX" => ParkFactors { k: 1.00, tb: 1.02, hr: 1.04, hits: 1.01 },
        "BAL" => ParkFactors { k: 1.00, tb: 0.99, hr: 0.98, hits: 1.00 },
        "CHC" => ParkFactors { k: 1.01, tb: 1.01, hr: 1.02, hits: 1.00 },
        "SDP" => ParkFactors { k: 1.03, tb: 0.95, hr: 0.96, hits: 0.96 },
        "SEA" => ParkFactors { k: 1.06, tb: 0.92, hr: 0.94, hits: 0.93 },
        "SFG" => ParkFactors { k: 1.02, tb: 0.94, hr: 0.87, hits: 0.98 },
        "NYM" => ParkFactors { k: 1.03, tb: 0.96, hr: 0.97, hits: 0.97 },
        "DET" => ParkFactors { k: 1.01, tb: 0.97, hr: 0.93, hits: 0.99 },
        "MIA" => ParkFactors { k: 1.02, tb: 0.96, hr: 0.91, hits: 0.99 },
        "ARI" => ParkFactors { k: 0.99, tb: 1.03, hr: 0.99, hits: 1.03 },
        _ => ParkFactors { k: 1.00, tb: 1.00, hr: 1.00, hits: 1.00 },
    }
}

pub fn lineup_slot_pa(slot: u8) -> f64 {
    match slot {
        1 => 4.65,
        2 => 4.55,
        3 => 4.42,
        4 => 4.30,
        5 => 4.18,
        6 => 4.05,
        7 => 3.92,
        8 => 3.80,
        9 => 3.68,
        _ => 4.10,
    }
}

#[derive(Debug, Clone)]
pub struct PitcherProfile {
    pub expected_ip: f64,
    pub bf_per_ip: f64,
    pub k_rate: f64,
    pub opp_lineup_k_rate: f64,
    pub league_k_rate: f64,
    pub park_team: String,
    pub umpire_k_mult: f64,
    pub dispersion_alpha: f64,
}

impl Default for PitcherProfile {
    fn default() -> Self {
        Self {
            expected_ip: 5.8,
            bf_per_ip: 4.12,
            k_rate: 0.245,
            opp_lineup_k_rate: 0.228,
            league_k_rate: 0.226,
            park_team: String::new(),
            umpire_k_mult: 1.00,
            dispersion_alpha: 0.085,
        }
    }
}

#[derive(Debug, Clone)]
pub struct BatterProfile {
    pub lineup_slot: u8,
    pub is_home: bool,
    pub park_team: String,
    pub bb_hbp_rate: f64,
    pub single_rate: f64,
    pub double_rate: f64,
    pub triple_rate: f64,
    pub hr_rate: f64,
    pub pitcher_hit_mult: f64,
    pub pitcher_hr_mult: f64,
    pub platoon_mult: f64,
    pub weather_tb_mult: f64,
}

impl Default for BatterProfile {
    fn default() -> Self {
        Self {
            lineup_slot: 3,
            is_home: true,
            park_team: String::new(),
            bb_hbp_rate: 0.095,
            single_rate: 0.145,
            double_rate: 0.048,
            triple_rate: 0.005,
            hr_rate: 0.036,
            pitcher_hit_mult: 1.00,
            pitcher_hr_mult: 1.00,
            platoon_mult: 1.00,
            weather_tb_mult: 1.00,
        }
    }
}

#[derive(Debug, Clone)]
pub struct DistributionSummary {
    pub market: &'static str,
    pub line: f64,
    pub mean: f64,
    pub std: f64,
    pub fair_line: f64,
    pub p_over: f64,
    pub p_under: f64,
    pub p_push: f64,
    pub p10: f64,
    pub p25: f64,
    pub p50: f64,
    pub p75: f64,
    pub p90: f64,
    pub pmf: Vec<f64>,
}

impl DistributionSummary {
    pub fn to_json(&self) -> String {
        format!(
            "{{\"market\":\"{}\",\"model_version\":\"{}\",\"line\":{:.2},\"mean\":{:.3},\"std\":{:.3},\"fair_line\":{:.2},\"p_over\":{:.6},\"p_under\":{:.6},\"p_push\":{:.6},\"p10\":{:.2},\"p25\":{:.2},\"p50\":{:.2},\"p75\":{:.2},\"p90\":{:.2}}}",
            self.market,
            MLB_MODEL_VERSION,
            self.line,
            self.mean,
            self.std,
            self.fair_line,
            self.p_over,
            self.p_under,
            self.p_push,
            self.p10,
            self.p25,
            self.p50,
            self.p75,
            self.p90
        )
    }
}

pub fn log5_probability(p_pitcher: f64, p_batter: f64, p_league: f64) -> f64 {
    let p1 = p_pitcher.clamp(0.01, 0.95);
    let p2 = p_batter.clamp(0.01, 0.95);
    let pl = p_league.clamp(0.01, 0.95);
    let odds = (p1 / (1.0 - p1)) * (p2 / (1.0 - p2)) / (pl / (1.0 - pl));
    (odds / (1.0 + odds)).clamp(0.01, 0.95)
}

fn negbin_pmf(mu: f64, alpha: f64, max_k: usize) -> Vec<f64> {
    let mu = mu.max(0.05);
    let alpha = alpha.max(1e-6);
    let r = 1.0 / alpha;
    let p = r / (r + mu);
    let mut probs = vec![0.0_f64; max_k + 1];
    let mut term = p.powf(r);
    probs[0] = term;
    for (k, slot) in probs.iter_mut().enumerate().skip(1) {
        let kf = k as f64;
        term *= ((kf - 1.0 + r) / kf) * (1.0 - p);
        *slot = term;
    }
    let total: f64 = probs.iter().sum();
    if total > 0.0 {
        for x in &mut probs {
            *x /= total;
        }
    }
    probs
}

fn binomial_pmf(n: usize, p: f64) -> Vec<f64> {
    let p = p.clamp(0.0, 1.0);
    let mut out = vec![0.0_f64; n + 1];
    let mut c = 1.0_f64;
    for (k, slot) in out.iter_mut().enumerate() {
        if k > 0 {
            c = c * ((n - k + 1) as f64) / (k as f64);
        }
        *slot = c * p.powi(k as i32) * (1.0 - p).powi((n - k) as i32);
    }
    out
}

fn convolve(a: &[f64], b: &[f64], max_len: usize) -> Vec<f64> {
    let len = (a.len() + b.len() - 1).min(max_len + 1);
    let mut out = vec![0.0_f64; len];
    for (i, &ai) in a.iter().enumerate() {
        if ai == 0.0 {
            continue;
        }
        for (j, &bj) in b.iter().enumerate() {
            if i + j < len {
                out[i + j] += ai * bj;
            }
        }
    }
    out
}

fn summarize_discrete(market: &'static str, pmf: Vec<f64>, line: f64) -> DistributionSummary {
    let mean: f64 = pmf.iter().enumerate().map(|(k, &pk)| (k as f64) * pk).sum();
    let var: f64 = pmf
        .iter()
        .enumerate()
        .map(|(k, &pk)| {
            let d = (k as f64) - mean;
            d * d * pk
        })
        .sum();
    let std = var.max(0.0).sqrt();

    let is_int = (line - line.round()).abs() < 1e-9;
    let (mut p_over, mut p_under, mut p_push) = if is_int {
        let k_int = line.round() as isize;
        let under: f64 = pmf
            .iter()
            .enumerate()
            .filter(|&(k, _)| (k as isize) < k_int)
            .map(|(_, &v)| v)
            .sum();
        let push = if k_int >= 0 && (k_int as usize) < pmf.len() {
            pmf[k_int as usize]
        } else {
            0.0
        };
        let over: f64 = pmf
            .iter()
            .enumerate()
            .filter(|&(k, _)| (k as isize) > k_int)
            .map(|(_, &v)| v)
            .sum();
        (over, under, push)
    } else {
        let floor_k = line.floor() as isize;
        let under: f64 = pmf
            .iter()
            .enumerate()
            .filter(|&(k, _)| (k as isize) <= floor_k)
            .map(|(_, &v)| v)
            .sum();
        let over: f64 = pmf
            .iter()
            .enumerate()
            .filter(|&(k, _)| (k as isize) > floor_k)
            .map(|(_, &v)| v)
            .sum();
        (over, under, 0.0)
    };

    let total = p_over + p_under + p_push;
    if total > 0.0 {
        p_over /= total;
        p_under /= total;
        p_push /= total;
    }

    let quantile = |q: f64| -> f64 {
        let mut cum = 0.0;
        for (k, &pk) in pmf.iter().enumerate() {
            let prev = cum;
            cum += pk;
            if cum >= q {
                if pk <= 1e-12 {
                    return k as f64;
                }
                let frac = (q - prev) / pk;
                return (((k as f64) - 0.5 + frac).max(0.0) * 100.0).round() / 100.0;
            }
        }
        (pmf.len().saturating_sub(1)) as f64
    };

    let p10 = quantile(0.10);
    let p25 = quantile(0.25);
    let p50 = quantile(0.50);
    let p75 = quantile(0.75);
    let p90 = quantile(0.90);

    DistributionSummary {
        market,
        line,
        mean: (mean * 1000.0).round() / 1000.0,
        std: (std * 1000.0).round() / 1000.0,
        fair_line: (p50 * 100.0).round() / 100.0,
        p_over: (p_over * 1e6).round() / 1e6,
        p_under: (p_under * 1e6).round() / 1e6,
        p_push: (p_push * 1e6).round() / 1e6,
        p10,
        p25,
        p50,
        p75,
        p90,
        pmf,
    }
}

pub fn price_pitcher_strikeouts(profile: &PitcherProfile, line: f64) -> DistributionSummary {
    let park = park_factors(&profile.park_team);
    let matchup_k = log5_probability(profile.k_rate, profile.opp_lineup_k_rate, profile.league_k_rate);
    let expected_bf = (profile.expected_ip * profile.bf_per_ip).max(3.0);
    let mu_k = expected_bf * matchup_k * park.k * profile.umpire_k_mult.clamp(0.85, 1.15);
    let pmf = negbin_pmf(mu_k, profile.dispersion_alpha, 22);
    summarize_discrete("pitcher_strikeouts", pmf, line)
}

pub fn price_batter_total_bases(profile: &BatterProfile, line: f64) -> DistributionSummary {
    let park = park_factors(&profile.park_team);
    let base_pa = lineup_slot_pa(profile.lineup_slot);
    let expected_pa = base_pa - if profile.is_home { 0.16 } else { 0.0 };

    let hit_scale = profile.pitcher_hit_mult * profile.platoon_mult * park.hits * profile.weather_tb_mult;
    let hr_scale = profile.pitcher_hr_mult * profile.platoon_mult * park.hr * profile.weather_tb_mult;

    let mut p1 = (profile.single_rate * hit_scale).max(0.0);
    let mut p2 = (profile.double_rate * hit_scale * park.tb / park.hits.max(0.8)).max(0.0);
    let mut p3 = (profile.triple_rate * hit_scale).max(0.0);
    let mut p4 = (profile.hr_rate * hr_scale).max(0.0);
    let mut hit_sum = p1 + p2 + p3 + p4;
    if hit_sum > 0.65 {
        let s = 0.65 / hit_sum;
        p1 *= s;
        p2 *= s;
        p3 *= s;
        p4 *= s;
        hit_sum = 0.65;
    }
    let pa_kernel = [1.0 - hit_sum, p1, p2, p3, p4];

    let n_lo = (expected_pa.floor() as usize).max(1);
    let w_hi = expected_pa - (n_lo as f64);
    let w_lo = 1.0 - w_hi;

    let mut dist_lo = vec![1.0_f64];
    for _ in 0..n_lo {
        dist_lo = convolve(&dist_lo, &pa_kernel, 20);
    }
    let dist_hi = convolve(&dist_lo, &pa_kernel, 20);

    let max_len = dist_lo.len().max(dist_hi.len());
    let mut pmf = vec![0.0_f64; max_len];
    for (k, slot) in pmf.iter_mut().enumerate() {
        let a = dist_lo.get(k).copied().unwrap_or(0.0);
        let b = dist_hi.get(k).copied().unwrap_or(0.0);
        *slot = w_lo * a + w_hi * b;
    }
    summarize_discrete("batter_total_bases", pmf, line)
}

pub fn price_batter_hits(profile: &BatterProfile, line: f64) -> DistributionSummary {
    let park = park_factors(&profile.park_team);
    let base_pa = lineup_slot_pa(profile.lineup_slot) - if profile.is_home { 0.16 } else { 0.0 };
    let expected_ab = (base_pa * (1.0 - profile.bb_hbp_rate.min(0.25))).max(1.0);
    let raw_hit_pa = profile.single_rate + profile.double_rate + profile.triple_rate + profile.hr_rate;
    let p_hit_ab = ((raw_hit_pa / (1.0 - profile.bb_hbp_rate).max(0.65))
        * profile.pitcher_hit_mult
        * profile.platoon_mult
        * park.hits)
        .clamp(0.05, 0.50);

    let n_lo = (expected_ab.floor() as usize).max(1);
    let w_hi = expected_ab - (n_lo as f64);
    let w_lo = 1.0 - w_hi;
    let d_lo = binomial_pmf(n_lo, p_hit_ab);
    let d_hi = binomial_pmf(n_lo + 1, p_hit_ab);
    let pmf = (0..d_hi.len())
        .map(|k| w_lo * d_lo.get(k).copied().unwrap_or(0.0) + w_hi * d_hi[k])
        .collect();
    summarize_discrete("batter_hits", pmf, line)
}

pub fn price_batter_home_runs(profile: &BatterProfile, line: f64) -> DistributionSummary {
    let park = park_factors(&profile.park_team);
    let base_pa = lineup_slot_pa(profile.lineup_slot) - if profile.is_home { 0.16 } else { 0.0 };
    let p_hr_pa = (profile.hr_rate
        * profile.pitcher_hr_mult
        * profile.platoon_mult
        * park.hr
        * profile.weather_tb_mult)
        .clamp(0.002, 0.18);

    let n_lo = (base_pa.floor() as usize).max(1);
    let w_hi = base_pa - (n_lo as f64);
    let w_lo = 1.0 - w_hi;
    let d_lo = binomial_pmf(n_lo, p_hr_pa);
    let d_hi = binomial_pmf(n_lo + 1, p_hr_pa);
    let pmf = (0..d_hi.len())
        .map(|k| w_lo * d_lo.get(k).copied().unwrap_or(0.0) + w_hi * d_hi[k])
        .collect();
    summarize_discrete("batter_home_runs", pmf, line)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::canonical::{normalize_mlb_team, validate_mlb_event_context, MlbQuarantineReason};

    #[test]
    fn test_log5_and_strikeout_distribution() {
        assert!((log5_probability(0.226, 0.226, 0.226) - 0.226).abs() < 1e-6);
        let ace = PitcherProfile {
            expected_ip: 6.2,
            k_rate: 0.312,
            opp_lineup_k_rate: 0.258,
            park_team: "DET".to_string(),
            ..Default::default()
        };
        let half = price_pitcher_strikeouts(&ace, 6.5);
        assert!((half.p_over + half.p_under - 1.0).abs() < 1e-5);
        assert_eq!(half.p_push, 0.0);
        assert!(half.p10 <= half.p25 && half.p25 <= half.p50 && half.p50 <= half.p75 && half.p75 <= half.p90);

        let integer = price_pitcher_strikeouts(&ace, 7.0);
        assert!(integer.p_push > 0.05);
        assert!((integer.p_over + integer.p_under + integer.p_push - 1.0).abs() < 1e-5);
    }

    #[test]
    fn test_total_bases_hits_hr_and_park_effect() {
        let slugger = BatterProfile {
            lineup_slot: 1,
            is_home: false,
            park_team: "COL".to_string(),
            bb_hbp_rate: 0.125,
            single_rate: 0.155,
            double_rate: 0.062,
            triple_rate: 0.008,
            hr_rate: 0.072,
            ..Default::default()
        };
        let coors = price_batter_total_bases(&slugger, 1.5);
        let mut sea_p = slugger.clone();
        sea_p.park_team = "SEA".to_string();
        let sea = price_batter_total_bases(&sea_p, 1.5);
        assert!(coors.mean > sea.mean);
        assert!((coors.p_over + coors.p_under - 1.0).abs() < 1e-5);

        let hits = price_batter_hits(&slugger, 0.5);
        let hr = price_batter_home_runs(&slugger, 0.5);
        assert!(hits.p_over > 0.50 && hits.p_over < 0.90);
        assert!(hr.p_over > 0.15 && hr.p_over < 0.50);
    }

    #[test]
    fn test_canonical_guards() {
        assert_eq!(normalize_mlb_team(Some("New York Yankees")), Some("NYY"));
        let dh = validate_mlb_event_context(
            Some("2026-04-02"), Some("CHC"), Some("STL"),
            2, true, None, None, None, "SCHEDULED", Some("2026-04-02"),
        );
        assert!(!dh.valid);
        assert_eq!(dh.reason, Some(MlbQuarantineReason::DoubleheaderAmbiguous));

        let scratch = validate_mlb_event_context(
            Some("2026-04-02"), Some("LAD"), Some("SDP"),
            1, false, None, Some("p_cease"), Some("p_opener"), "SCHEDULED", Some("2026-04-02"),
        );
        assert!(!scratch.valid);
        assert_eq!(scratch.reason, Some(MlbQuarantineReason::PitcherChangeInvalidated));
    }
}
