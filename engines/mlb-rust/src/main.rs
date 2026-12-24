//! CLI entry point for the PropStein Rust MLB Pricing Engine.
//!
//! Modes:
//!   mlb-engine --selftest
//!   mlb-engine --price-k <ip> <k_rate> <opp_k_rate> <park> <ump_mult> <line>
//!   mlb-engine --price-tb <slot> <is_home> <park> <p1> <p2> <p3> <p4> <line>

use std::env;
use std::process;
use std::time::Instant;

use propstein_mlb_engine::{
    price_batter_total_bases, price_pitcher_strikeouts, validate_mlb_event_context, BatterProfile,
    MlbQuarantineReason, PitcherProfile,
};

fn parse_f64(s: &str, name: &str) -> f64 {
    s.parse::<f64>().unwrap_or_else(|_| {
        eprintln!("Invalid float for {name}: {s}");
        process::exit(2);
    })
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 || args[1] == "--selftest" {
        let ace = PitcherProfile {
            expected_ip: 6.2,
            k_rate: 0.312,
            opp_lineup_k_rate: 0.258,
            park_team: "DET".to_string(),
            ..Default::default()
        };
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

        let k_res = price_pitcher_strikeouts(&ace, 6.5);
        let tb_res = price_batter_total_bases(&slugger, 1.5);
        let scratch = validate_mlb_event_context(
            Some("2026-04-02"),
            Some("LAD"),
            Some("SDP"),
            1,
            false,
            None,
            Some("p_cease"),
            Some("p_opener"),
            "SCHEDULED",
            Some("2026-04-02"),
        );
        assert!(!scratch.valid && scratch.reason == Some(MlbQuarantineReason::PitcherChangeInvalidated));

        // Micro-benchmark: 20,000 exact distributional evaluations
        let t0 = Instant::now();
        let mut acc = 0.0_f64;
        for i in 0..10_000 {
            let line = 5.5 + ((i % 3) as f64);
            acc += price_pitcher_strikeouts(&ace, line).p_over;
            acc += price_batter_total_bases(&slugger, 1.5).p_over;
        }
        let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
        let throughput = (20_000.0 / (elapsed_ms / 1000.0)).round() as u64;

        println!(
            "{{\"status\":\"PASS\",\"k_sample\":{},\"tb_sample\":{},\"bench_evals\":20000,\"bench_ms\":{:.2},\"evals_per_sec\":{},\"checksum\":{:.4}}}",
            k_res.to_json(),
            tb_res.to_json(),
            elapsed_ms,
            throughput,
            acc
        );
        return;
    }

    match args[1].as_str() {
        "--price-k" if args.len() == 8 => {
            let p = PitcherProfile {
                expected_ip: parse_f64(&args[2], "ip"),
                k_rate: parse_f64(&args[3], "k_rate"),
                opp_lineup_k_rate: parse_f64(&args[4], "opp_k_rate"),
                park_team: args[5].clone(),
                umpire_k_mult: parse_f64(&args[6], "ump_mult"),
                ..Default::default()
            };
            let line = parse_f64(&args[7], "line");
            println!("{}", price_pitcher_strikeouts(&p, line).to_json());
        }
        "--price-tb" if args.len() == 10 => {
            let slot: u8 = args[2].parse().unwrap_or(3);
            let is_home = args[3] == "true" || args[3] == "1";
            let b = BatterProfile {
                lineup_slot: slot,
                is_home,
                park_team: args[4].clone(),
                single_rate: parse_f64(&args[5], "p1"),
                double_rate: parse_f64(&args[6], "p2"),
                triple_rate: parse_f64(&args[7], "p3"),
                hr_rate: parse_f64(&args[8], "p4"),
                ..Default::default()
            };
            let line = parse_f64(&args[9], "line");
            println!("{}", price_batter_total_bases(&b, line).to_json());
        }
        _ => {
            eprintln!("Usage: mlb-engine --selftest | --price-k <ip> <k_rate> <opp_k_rate> <park> <ump_mult> <line> | --price-tb <slot> <is_home> <park> <p1> <p2> <p3> <p4> <line>");
            process::exit(2);
        }
    }
}
