//! Canonical MLB team normalization and fail-closed event identity validation.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MlbQuarantineReason {
    TeamUnknown,
    DoubleheaderAmbiguous,
    PitcherChangeInvalidated,
    WeatherPostponed,
    MissingLineupContext,
    GameDateMismatch,
}

impl MlbQuarantineReason {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::TeamUnknown => "TEAM_UNKNOWN",
            Self::DoubleheaderAmbiguous => "DOUBLEHEADER_AMBIGUOUS",
            Self::PitcherChangeInvalidated => "PITCHER_CHANGE_INVALIDATED",
            Self::WeatherPostponed => "WEATHER_POSTPONED",
            Self::MissingLineupContext => "MISSING_LINEUP_CONTEXT",
            Self::GameDateMismatch => "GAME_DATE_MISMATCH",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MlbEventValidation {
    pub valid: bool,
    pub reason: Option<MlbQuarantineReason>,
    pub detail: String,
    pub canonical_game_id: Option<String>,
}

const TEAM_ALIASES: &[(&str, &[&str])] = &[
    ("ARI", &["ari", "az", "arizona", "diamondbacks", "d-backs", "dbacks"]),
    ("ATL", &["atl", "atlanta", "braves"]),
    ("BAL", &["bal", "baltimore", "orioles"]),
    ("BOS", &["bos", "boston", "red sox"]),
    ("CHC", &["chc", "chicago cubs", "cubs"]),
    ("CHW", &["chw", "cws", "chicago white sox", "white sox"]),
    ("CIN", &["cin", "cincinnati", "reds"]),
    ("CLE", &["cle", "cleveland", "guardians"]),
    ("COL", &["col", "colorado", "rockies"]),
    ("DET", &["det", "detroit", "tigers"]),
    ("HOU", &["hou", "houston", "astros"]),
    ("KCR", &["kcr", "kc", "kansas city", "royals"]),
    ("LAA", &["laa", "los angeles angels", "angels"]),
    ("LAD", &["lad", "los angeles dodgers", "dodgers"]),
    ("MIA", &["mia", "miami", "marlins"]),
    ("MIL", &["mil", "milwaukee", "brewers"]),
    ("MIN", &["min", "minnesota", "twins"]),
    ("NYM", &["nym", "new york mets", "mets"]),
    ("NYY", &["nyy", "new york yankees", "yankees"]),
    ("ATH", &["ath", "oak", "athletics", "oakland", "sacramento athletics"]),
    ("PHI", &["phi", "philadelphia", "phillies"]),
    ("PIT", &["pit", "pittsburgh", "pirates"]),
    ("SDP", &["sdp", "sd", "san diego", "padres"]),
    ("SEA", &["sea", "seattle", "mariners"]),
    ("SFG", &["sfg", "sf", "san francisco", "giants"]),
    ("STL", &["stl", "st. louis", "st louis", "cardinals"]),
    ("TBR", &["tbr", "tb", "tampa bay", "rays"]),
    ("TEX", &["tex", "texas", "rangers"]),
    ("TOR", &["tor", "toronto", "blue jays", "jays"]),
    ("WSN", &["wsn", "wsh", "was", "washington", "nationals", "nats"]),
];

pub fn normalize_mlb_team(raw: Option<&str>) -> Option<&'static str> {
    let key = raw?.trim().to_ascii_lowercase();
    if key.is_empty() {
        return None;
    }
    for (code, aliases) in TEAM_ALIASES {
        if aliases.iter().any(|a| *a == key) {
            return Some(code);
        }
    }
    for (code, aliases) in TEAM_ALIASES {
        if aliases.iter().any(|a| a.len() >= 4 && key.contains(a)) {
            return Some(code);
        }
    }
    None
}

#[allow(clippy::too_many_arguments)]
pub fn validate_mlb_event_context(
    game_date: Option<&str>,
    away_team: Option<&str>,
    home_team: Option<&str>,
    doubleheader_game_num: u8,
    is_doubleheader: bool,
    quote_doubleheader_game_num: Option<u8>,
    expected_opposing_pitcher_id: Option<&str>,
    actual_opposing_pitcher_id: Option<&str>,
    weather_status: &str,
    quote_game_date: Option<&str>,
) -> MlbEventValidation {
    let away = normalize_mlb_team(away_team);
    let home = normalize_mlb_team(home_team);
    let (Some(away), Some(home)) = (away, home) else {
        return MlbEventValidation {
            valid: false,
            reason: Some(MlbQuarantineReason::TeamUnknown),
            detail: format!("Unresolved MLB matchup: away={away_team:?}, home={home_team:?}"),
            canonical_game_id: None,
        };
    };
    if away == home {
        return MlbEventValidation {
            valid: false,
            reason: Some(MlbQuarantineReason::TeamUnknown),
            detail: format!("Identical away and home team: {away}"),
            canonical_game_id: None,
        };
    }

    let ws = weather_status.trim().to_ascii_uppercase();
    if matches!(ws.as_str(), "POSTPONED" | "SUSPENDED" | "RAINED_OUT" | "CANCELLED") {
        return MlbEventValidation {
            valid: false,
            reason: Some(MlbQuarantineReason::WeatherPostponed),
            detail: format!("Game status is {weather_status}"),
            canonical_game_id: None,
        };
    }

    let Some(gd) = game_date.map(str::trim).filter(|s| s.len() >= 10) else {
        return MlbEventValidation {
            valid: false,
            reason: Some(MlbQuarantineReason::GameDateMismatch),
            detail: "Missing canonical MLB game_date".to_string(),
            canonical_game_id: None,
        };
    };
    let gd10 = &gd[..10];
    if let Some(qgd) = quote_game_date.map(str::trim).filter(|s| !s.is_empty()) {
        let q10 = if qgd.len() >= 10 { &qgd[..10] } else { qgd };
        if q10 != gd10 {
            return MlbEventValidation {
                valid: false,
                reason: Some(MlbQuarantineReason::GameDateMismatch),
                detail: format!("Series-date mismatch: quote={q10} vs slate={gd10}"),
                canonical_game_id: None,
            };
        }
    }

    if is_doubleheader {
        match quote_doubleheader_game_num {
            Some(n) if (n == 1 || n == 2) && n == doubleheader_game_num => {}
            other => {
                return MlbEventValidation {
                    valid: false,
                    reason: Some(MlbQuarantineReason::DoubleheaderAmbiguous),
                    detail: format!(
                        "Doubleheader requires explicit game_num match (slate=G{doubleheader_game_num}, quote={other:?})"
                    ),
                    canonical_game_id: None,
                };
            }
        }
    }

    if let (Some(exp), Some(act)) = (expected_opposing_pitcher_id, actual_opposing_pitcher_id) {
        if exp.trim() != act.trim() {
            return MlbEventValidation {
                valid: false,
                reason: Some(MlbQuarantineReason::PitcherChangeInvalidated),
                detail: format!("Starting pitcher changed: expected={exp} vs actual={act}"),
                canonical_game_id: None,
            };
        }
    }

    let g_num = if is_doubleheader { doubleheader_game_num } else { 1 };
    MlbEventValidation {
        valid: true,
        reason: None,
        detail: String::new(),
        canonical_game_id: Some(format!("MLB_{gd10}_{away}@{home}_G{g_num}")),
    }
}
