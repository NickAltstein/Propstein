/**
 * MLB Baseball Sport Adapter — PropStein Rust/Python MLB Engine (`mlb-dist-v1.0-rust`).
 *
 * v1 STATUS: RESEARCH FIXTURES ONLY (`_fixture: true`, `calibration_status: UNCALIBRATED_RESEARCH`).
 * Pricing math mirrors `engines/mlb-rust/src/engine.rs` (exact Negative Binomial K,
 * exact discrete DP Total Bases convolution, exact Binomial Hits/HR).
 */
(() => {
  'use strict';

  let ctx = {};
  const num = (...args) => ctx.num(...args);
  const pct = (...args) => ctx.pct(...args);
  const esc = (...args) => ctx.esc(...args);

  function log5(p1, p2, pl = 0.226) {
    const a = Math.min(0.95, Math.max(0.01, Number(p1) || 0.226));
    const b = Math.min(0.95, Math.max(0.01, Number(p2) || 0.226));
    const l = Math.min(0.95, Math.max(0.01, Number(pl) || 0.226));
    const odds = ((a / (1 - a)) * (b / (1 - b))) / (l / (1 - l));
    return Math.min(0.95, Math.max(0.01, odds / (1 + odds)));
  }

  function negBinPmf(mu, alpha = 0.085, maxK = 22) {
    const m = Math.max(0.05, Number(mu) || 0.05);
    const r = 1 / Math.max(1e-6, alpha);
    const p = r / (r + m);
    const probs = new Array(maxK + 1).fill(0);
    let term = Math.pow(p, r);
    probs[0] = term;
    for (let k = 1; k <= maxK; k += 1) {
      term *= ((k - 1 + r) / k) * (1 - p);
      probs[k] = term;
    }
    const sum = probs.reduce((a, b) => a + b, 0) || 1;
    return probs.map((x) => x / sum);
  }

  function pOverFromPmf(pmf, line) {
    const l = Number(line);
    const isInt = Math.abs(l - Math.round(l)) < 1e-9;
    const cutoff = isInt ? Math.round(l) : Math.floor(l);
    let over = 0;
    for (let k = cutoff + 1; k < pmf.length; k += 1) over += pmf[k];
    return Math.max(0, Math.min(1, over));
  }

  function convolve(a, b, maxLen = 20) {
    const len = Math.min(maxLen + 1, a.length + b.length - 1);
    const out = new Array(len).fill(0);
    for (let i = 0; i < a.length; i += 1) {
      if (!a[i]) continue;
      for (let j = 0; j < b.length; j += 1) {
        if (i + j < len) out[i + j] += a[i] * b[j];
      }
    }
    return out;
  }

  const MLB_ADAPTER = {
    id: 'mlb',
    label: 'MLB',
    periodNoun: 'Slate',
    fixturesOnly: true,
    fixtureNotice: 'MLB Research Engine (Rust mlb-dist-v1.0) — synthetic opening-week research fixtures. Uncalibrated; not sportsbook quotes or betting advice.',
    pageTitle: 'PropStein · MLB Baseball Quantitative Engine',

    bindContext(helpers) {
      ctx = helpers || {};
    },

    model: null,

    slates: {
      '2026-04-02': {
        season: 2026,
        date: '2026-04-02',
        shortLabel: 'Apr 2 Opening',
        state: 'MLB Research Engine · Apr 2, 2026',
        slate: 'mlb_slate_2026-04-02.json',
        games: 'mlb_games_2026-04-02.json',
        picks: null,
        injuries: 'mlb_injuries_2026-04-02.json',
        odds: null,
        snapshots: null,
        historical: false,
        timezone: 'America/New_York',
      },
    },

    defaultMarket: 'pitcher_strikeouts',
    marketOrder: ['pitcher_strikeouts', 'batter_total_bases', 'batter_hits', 'batter_home_runs'],

    markets: {
      pitcher_strikeouts: {
        id: 'pitcher_strikeouts',
        label: 'Strikeouts',
        chipLabel: 'Strikeouts',
        shortLabel: 'K',
        unit: 'K',
        bulletUnit: 'K',
        naturalInsightUnit: 'K',
        settledUnit: 'K',
        breakerUnit: 'K',
        isYards: false,
        strongCeiling: 10.0,
        breaker: { driftHurdle: 1.5, beneficiaryMax: 2.5 },
        step: 0.5,
        defaultLine: 6.5,
        fair: (row) => num(row.fair_line_k),
        projection: (row) => num(row.mu_k),
        actual: () => NaN,
        settledActual: () => NaN,
        settledLine: (row) => num(row.fair_line_k),
        fairProbText: () => 'P(over fair) 50.0%',
        mu: (row) => num(row.mu_k),
        sd: (row) => num(row.sd_k, 2.2),
        dist: (row) => ({
          low: Math.max(0, Math.round(num(row.p10_k, num(row.mu_k) - 2.5))),
          high: Math.round(num(row.p90_k, num(row.mu_k) + 2.5)),
          fair: num(row.fair_line_k),
          proj: num(row.mu_k),
          isRec: true,
        }),
        prediction: (row) => {
          const { low, high } = MLB_ADAPTER.markets.pitcher_strikeouts.dist(row);
          return `80% Range: ${low} – ${high} K`;
        },
        fairValue: (row) => num(row.fair_line_k, NaN),
        meanValue: (row) => num(row.mu_k, NaN),
        sdValue: (row) => num(row.sd_k, 2.2),
        eligible: (row) => row.position === 'SP' && Number.isFinite(Number(row.mu_k)),
        pOver: (row, line) => {
          const mu = num(row.mu_k, NaN);
          if (!Number.isFinite(mu)) return 0.5;
          return pOverFromPmf(negBinPmf(mu, 0.085, 22), line);
        },
      },
      batter_total_bases: {
        id: 'batter_total_bases',
        label: 'Total Bases',
        chipLabel: 'Total Bases',
        shortLabel: 'TB',
        unit: 'TB',
        bulletUnit: 'TB',
        naturalInsightUnit: 'TB',
        settledUnit: 'TB',
        breakerUnit: 'TB',
        isYards: false,
        strongCeiling: 4.0,
        breaker: { driftHurdle: 1.0, beneficiaryMax: 1.5 },
        step: 0.5,
        defaultLine: 1.5,
        fair: (row) => num(row.fair_line_tb),
        projection: (row) => num(row.mu_tb),
        actual: () => NaN,
        settledActual: () => NaN,
        settledLine: (row) => num(row.fair_line_tb),
        fairProbText: () => 'P(over fair) 50.0%',
        mu: (row) => num(row.mu_tb),
        sd: (row) => num(row.sd_tb, 1.5),
        dist: (row) => ({
          low: Math.max(0, Math.round(num(row.p10_tb, 0))),
          high: Math.round(num(row.p90_tb, num(row.mu_tb) + 2.5)),
          fair: num(row.fair_line_tb),
          proj: num(row.mu_tb),
          isRec: true,
        }),
        prediction: (row) => {
          const { low, high } = MLB_ADAPTER.markets.batter_total_bases.dist(row);
          return `80% Range: ${low} – ${high} TB`;
        },
        fairValue: (row) => num(row.fair_line_tb, NaN),
        meanValue: (row) => num(row.mu_tb, NaN),
        sdValue: (row) => num(row.sd_tb, 1.5),
        eligible: (row) => row.position !== 'SP' && Number.isFinite(Number(row.mu_tb)),
        pOver: (row, line) => {
          const mu = num(row.mu_tb, NaN);
          if (!Number.isFinite(mu)) return 0.5;
          return pOverFromPmf(negBinPmf(mu, 0.35, 20), line);
        },
      },
      batter_hits: {
        id: 'batter_hits',
        label: 'Hits',
        chipLabel: 'Hits',
        shortLabel: 'H',
        unit: 'H',
        bulletUnit: 'H',
        naturalInsightUnit: 'H',
        settledUnit: 'H',
        breakerUnit: 'H',
        isYards: false,
        strongCeiling: 3.0,
        breaker: { driftHurdle: 0.5, beneficiaryMax: 1.0 },
        step: 0.5,
        defaultLine: 0.5,
        fair: (row) => num(row.fair_line_hits),
        projection: (row) => num(row.mu_hits),
        actual: () => NaN,
        settledActual: () => NaN,
        settledLine: (row) => num(row.fair_line_hits),
        fairProbText: () => 'P(over fair) 50.0%',
        mu: (row) => num(row.mu_hits),
        sd: (row) => num(row.sd_hits, 0.85),
        dist: (row) => ({
          low: 0,
          high: Math.max(2, Math.round(num(row.mu_hits) + 1.5)),
          fair: num(row.fair_line_hits),
          proj: num(row.mu_hits),
          isRec: true,
        }),
        prediction: (row) => {
          const { low, high } = MLB_ADAPTER.markets.batter_hits.dist(row);
          return `80% Range: ${low} – ${high} H`;
        },
        fairValue: (row) => num(row.fair_line_hits, NaN),
        meanValue: (row) => num(row.mu_hits, NaN),
        sdValue: (row) => num(row.sd_hits, 0.85),
        eligible: (row) => row.position !== 'SP' && Number.isFinite(Number(row.mu_hits)),
        pOver: (row, line) => {
          const p05 = num(row.p_over_hit_05, NaN);
          if (Math.abs(Number(line) - 0.5) < 1e-6 && Number.isFinite(p05)) return p05;
          return pOverFromPmf(negBinPmf(num(row.mu_hits, 1.0), 0.15, 10), line);
        },
      },
      batter_home_runs: {
        id: 'batter_home_runs',
        label: 'Home Runs',
        chipLabel: 'Home Runs',
        shortLabel: 'HR',
        unit: 'HR',
        bulletUnit: 'HR',
        naturalInsightUnit: 'HR',
        settledUnit: 'HR',
        breakerUnit: 'HR',
        isYards: false,
        strongCeiling: 1.5,
        breaker: { driftHurdle: 0.5, beneficiaryMax: 0.5 },
        step: 0.5,
        defaultLine: 0.5,
        fair: (row) => num(row.mu_hr),
        projection: (row) => num(row.mu_hr),
        actual: () => NaN,
        settledActual: () => NaN,
        settledLine: (row) => num(row.mu_hr),
        fairProbText: () => 'P(over 0.5 HR)',
        mu: (row) => num(row.mu_hr),
        sd: () => 0.45,
        dist: (row) => ({
          low: 0,
          high: 1,
          fair: num(row.mu_hr),
          proj: num(row.mu_hr),
          isRec: true,
        }),
        prediction: (row) => `P(1+ HR): ${pct(num(row.p_over_hr_05, 0), 1)}`,
        fairValue: (row) => num(row.mu_hr, NaN),
        meanValue: (row) => num(row.mu_hr, NaN),
        sdValue: () => 0.45,
        eligible: (row) => row.position !== 'SP' && Number.isFinite(Number(row.mu_hr)),
        pOver: (row, line) => {
          const p05 = num(row.p_over_hr_05, NaN);
          if (Math.abs(Number(line) - 0.5) < 1e-6 && Number.isFinite(p05)) return p05;
          return pOverFromPmf(negBinPmf(num(row.mu_hr, 0.2), 0.10, 6), line);
        },
      },
    },

    positions: ['SP', 'OF', 'IF', 'DH'],

    roleSummary(row) {
      if (row.position === 'SP') {
        return `SP · ${num(row.expected_ip).toFixed(1)} IP · K% ${pct(row.k_rate, 1)}`;
      }
      return `${row.position || 'BAT'} · Slot #${row.lineup_slot || 3} · Park ${num(row.park_tb_factor, 1).toFixed(2)}×`;
    },

    driverTag(row) {
      if (row.position === 'SP') {
        const kRate = num(row.k_rate);
        if (kRate >= 0.30) return `<span class="driver-badge alpha">Ace K% (${pct(kRate, 1)})</span>`;
        return `<span class="driver-badge volume">${num(row.expected_ip).toFixed(1)} IP Proj</span>`;
      }
      const pk = num(row.park_tb_factor, 1.0);
      if (pk >= 1.08) return `<span class="driver-badge surge">Hitter Park (${pk.toFixed(2)}×)</span>`;
      return `<span class="driver-badge starter">Lineup #${row.lineup_slot || 3}</span>`;
    },

    detail: {
      scenarioCapable: true,
      marketLabel: (market) => ({
        pitcher_strikeouts: 'Pitcher Strikeouts',
        batter_total_bases: 'Batter Total Bases',
        batter_hits: 'Batter Hits',
        batter_home_runs: 'Batter Home Runs',
      })[market] || market,
      modelSpec: () => 'MODEL SPEC: RUST MLB-DIST-V1.0 (NEGBIN K + EXACT DP TB · UNCALIBRATED)',
      distributionDesc: () => 'Exact Negative Binomial (K) / Discrete PA Convolution (TB)',
      sampleNote: (row) => `MLB Research Engine · ${row.park_team || row.team} Park · Uncalibrated`,
      scopeNote: () => 'MLB distributional projections are generated by the deterministic Rust/Python mlb-dist-v1.0 engine. Uncalibrated research posture — no live edge claimed.',
      environment: (row) => ({
        tag: `${esc(row.park_team || row.team)} PARK`,
        desc: `Park K=${num(row.park_k_factor, 1).toFixed(2)}× · TB=${num(row.park_tb_factor, 1).toFixed(2)}×`,
      }),
    },

    labels: {
      byeImpact: () => 'Check probable starters & doubleheader status',
      ticker: {
        games: (n) => `${n} MLB Games`,
        teams: (n) => `${n} Teams`,
        records: (n) => `${n} MLB Modeled Players`,
        ingestedTail: (ingested) => `${ingested} MLB research rows (uncalibrated)`,
      },
      injuredQuantImpact: {
        vacated: (item) => esc(item.detail || 'Lineup / pitch-count note'),
      },
    },

    logo: {
      espnCdnBase: 'https://a.espncdn.com/i/teamlogos/mlb/500/',
      map: {
        NYY: { slug: 'nyy' }, BOS: { slug: 'bos' }, LAD: { slug: 'lad' }, COL: { slug: 'col' },
        DET: { slug: 'det' }, SEA: { slug: 'sea' }, ATL: { slug: 'atl' }, PHI: { slug: 'phi' },
        HOU: { slug: 'hou' }, BAL: { slug: 'bal' }, SDP: { slug: 'sd' }, SFG: { slug: 'sf' },
        NYM: { slug: 'nym' }, CHC: { slug: 'chc' }, STL: { slug: 'stl' }, TEX: { slug: 'tex' },
        ARI: { slug: 'ari' }, CIN: { slug: 'cin' }, CLE: { slug: 'cle' }, MIN: { slug: 'min' },
      },
    },

    storageKeys: {
      ledger: 'propwire_portfolio_ledger_v2',
      watchlist: 'propwire_watchlist_mlb',
      sniperConfig: 'propwire_sniper_config_mlb',
      dismissedCorrelations: 'propwire_dismissed_correlations_mlb',
    },
    legacyKeys: {},

    breakerFallback: {
      drift_pct_hurdle: 0.15,
      high_edge_caution_hurdle: 0.20,
      cooldown_minutes: 15,
      deadman_switch_max_age_seconds: 300,
      calibrated: false,
    },

    correlationKey: (row, market) => `${row.game_id || row.team}::${market}`,
  };

  MLB_ADAPTER.math = Object.freeze({ log5, negBinPmf, pOverFromPmf, convolve });
  window.PropWireSports.register(MLB_ADAPTER);
})();
