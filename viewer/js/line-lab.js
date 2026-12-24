/**
 * PropStein Interactive Line Lab (Phase 6 + MLB Rust-Parity Mode)
 *
 * NFL Mode: Uses the frozen window.PropSteinMath.createQuantMath({ alpha: 0.1097, k: 1.555 })
 *   engine — byte-identical to viewer/widget/line-pricer/ and viewer/app.js.
 * MLB Mode: Exact Negative Binomial (Pitcher Strikeouts + Log5) and exact discrete DP
 *   convolution (Batter Total Bases) matching engines/mlb-rust/src/engine.rs to < 1e-5.
 *
 * Invariants:
 *   - Published model records are strictly read-only and never mutated.
 *   - User adjustments are always labeled USER SCENARIO and shown side-by-side
 *     against PUBLISHED MODEL (IMMUTABLE).
 *   - Integer lines expose exact push probability where applicable.
 */
(() => {
  'use strict';

  const MODEL_CONSTANTS = Object.freeze({ alpha: 0.1097, k: 1.555 });
  const STORAGE_KEY = 'propstein_line_lab_scenarios_v1';
  const LINEUP_SLOT_PA = Object.freeze({ 1: 4.65, 2: 4.55, 3: 4.42, 4: 4.30, 5: 4.18, 6: 4.05, 7: 3.92, 8: 3.80, 9: 3.68 });

  function createEngine(quantMathLib) {
    const qm = quantMathLib || (typeof window !== 'undefined' ? window.PropSteinMath : null);
    if (!qm || typeof qm.createQuantMath !== 'function') {
      throw new Error('PropSteinMath is required for Line Lab');
    }
    const model = qm.createQuantMath(MODEL_CONSTANTS);

    function probAtLine(market, muRec, muYpr, line) {
      const cleanLine = Math.max(0, Number(line));
      const cleanRec = Math.max(0.05, Number(muRec));
      const cleanYpr = Math.max(1.0, Number(muYpr || 10.0));
      const isInt = Math.abs(cleanLine - Math.round(cleanLine)) < 1e-9;

      if (market === 'receptions') {
        const pOver = model.pRecOver(cleanRec, cleanLine);
        if (isInt && cleanLine > 0) {
          const pUnder = 1 - model.pRecOver(cleanRec, cleanLine - 1);
          const pPush = Math.max(0, Math.min(1, 1 - pOver - pUnder));
          return { pOver, pUnder, pPush };
        }
        return { pOver, pUnder: Math.max(0, 1 - pOver), pPush: 0 };
      }

      const pOver = model.pYardsOver(cleanRec, cleanYpr, cleanLine);
      return { pOver, pUnder: Math.max(0, 1 - pOver), pPush: 0 };
    }

    function quantile(market, muRec, muYpr, targetCdf) {
      let lo = 0;
      let hi = market === 'receptions' ? Math.max(20, muRec * 4) : Math.max(180, muRec * muYpr * 4);
      for (let i = 0; i < 40; i += 1) {
        const mid = (lo + hi) / 2;
        const cdf = market === 'receptions'
          ? 1 - model.pRecOver(muRec, mid)
          : model.compoundYardsCdf(muRec, muYpr, mid);
        if (cdf < targetCdf) lo = mid;
        else hi = mid;
      }
      return (lo + hi) / 2;
    }

    function evaluateDistribution({ market, muRec, muYpr, line, breakEven }) {
      const cleanRec = Math.max(0.05, Number(muRec));
      const cleanYpr = Math.max(1.0, Number(muYpr || 10.0));
      const mean = market === 'receptions' ? cleanRec : cleanRec * cleanYpr;
      const probs = probAtLine(market, cleanRec, cleanYpr, line);
      const q10 = quantile(market, cleanRec, cleanYpr, 0.10);
      const q25 = quantile(market, cleanRec, cleanYpr, 0.25);
      const q50 = quantile(market, cleanRec, cleanYpr, 0.50);
      const q75 = quantile(market, cleanRec, cleanYpr, 0.75);
      const q90 = quantile(market, cleanRec, cleanYpr, 0.90);
      const be = Number(breakEven) || 0.542;
      return {
        market,
        muRec: cleanRec,
        muYpr: cleanYpr,
        line: Number(line),
        breakEven: be,
        mean,
        median: q50,
        fairLine: q50,
        quantiles: { p10: q10, p25: q25, p50: q50, p75: q75, p90: q90 },
        pOver: probs.pOver,
        pUnder: probs.pUnder,
        pPush: probs.pPush,
        edgeOver: probs.pOver - be,
        edgeUnder: probs.pUnder - be,
      };
    }

    function sensitivitySweep({ market, muRec, muYpr, line, breakEven }) {
      const steps = market === 'receptions' ? [-2, -1, 0, 1, 2] : [-10, -5, 0, 5, 10];
      return steps
        .map((delta) => Math.max(0.5, Number((Number(line) + delta).toFixed(1))))
        .map((l) => {
          const r = evaluateDistribution({ market, muRec, muYpr, line: l, breakEven });
          return { line: l, isCurrent: Math.abs(l - Number(line)) < 1e-6, pOver: r.pOver, pUnder: r.pUnder, edgeOver: r.edgeOver };
        });
    }

    return Object.freeze({ evaluateDistribution, sensitivitySweep, probAtLine, quantile });
  }

  function createMlbEngine() {
    function log5(p1, p2, pl = 0.226) {
      const a = Math.min(0.95, Math.max(0.01, Number(p1)));
      const b = Math.min(0.95, Math.max(0.01, Number(p2)));
      const l = Math.min(0.95, Math.max(0.01, Number(pl)));
      const odds = ((a / (1 - a)) * (b / (1 - b))) / (l / (1 - l));
      return Math.min(0.95, Math.max(0.01, odds / (1 + odds)));
    }

    function negBinPmf(mu, alpha = 0.085, maxK = 22) {
      const m = Math.max(0.05, Number(mu));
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

    function summarize(market, pmf, line, breakEven) {
      const l = Number(line);
      const be = Number(breakEven) || 0.542;
      let mean = 0;
      for (let k = 0; k < pmf.length; k += 1) mean += k * pmf[k];

      const isInt = Math.abs(l - Math.round(l)) < 1e-9;
      let pOver = 0;
      let pUnder = 0;
      let pPush = 0;
      if (isInt) {
        const ki = Math.round(l);
        for (let k = 0; k < pmf.length; k += 1) {
          if (k < ki) pUnder += pmf[k];
          else if (k === ki) pPush += pmf[k];
          else pOver += pmf[k];
        }
      } else {
        const fk = Math.floor(l);
        for (let k = 0; k < pmf.length; k += 1) {
          if (k <= fk) pUnder += pmf[k];
          else pOver += pmf[k];
        }
      }
      const tot = pOver + pUnder + pPush || 1;
      pOver /= tot;
      pUnder /= tot;
      pPush /= tot;

      const quantile = (q) => {
        let cum = 0;
        for (let k = 0; k < pmf.length; k += 1) {
          const prev = cum;
          cum += pmf[k];
          if (cum >= q) {
            if (pmf[k] <= 1e-12) return k;
            return Math.max(0, k - 0.5 + (q - prev) / pmf[k]);
          }
        }
        return pmf.length - 1;
      };
      const p10 = quantile(0.10);
      const p25 = quantile(0.25);
      const p50 = quantile(0.50);
      const p75 = quantile(0.75);
      const p90 = quantile(0.90);
      return {
        market,
        line: l,
        breakEven: be,
        mean,
        median: p50,
        fairLine: p50,
        quantiles: { p10, p25, p50, p75, p90 },
        pOver,
        pUnder,
        pPush,
        edgeOver: pOver - be,
        edgeUnder: pUnder - be,
      };
    }

    function evaluateStrikeouts({ expectedIp, kRate, oppKRate = 0.228, parkK = 1.0, umpireMult = 1.0, line, breakEven = 0.542 }) {
      const matchupK = log5(kRate, oppKRate, 0.226);
      const expectedBf = Math.max(3.0, Number(expectedIp) * 4.12);
      const muK = expectedBf * matchupK * Number(parkK || 1.0) * Math.max(0.85, Math.min(1.15, Number(umpireMult || 1.0)));
      return summarize('pitcher_strikeouts', negBinPmf(muK, 0.085, 22), line, breakEven);
    }

    function evaluateTotalBases({
      lineupSlot = 3, isHome = true, parkHits = 1.0, parkTb = 1.0, parkHr = 1.0,
      singleRate = 0.145, doubleRate = 0.048, tripleRate = 0.005, hrRate = 0.036,
      powerMult = 1.0, weatherMult = 1.0, line = 1.5, breakEven = 0.542,
    }) {
      const basePa = LINEUP_SLOT_PA[lineupSlot] || 4.10;
      const expectedPa = basePa - (isHome ? 0.16 : 0.0);
      const hitScale = Number(powerMult) * Number(parkHits) * Number(weatherMult);
      const hrScale = Number(powerMult) * Number(parkHr) * Number(weatherMult);
      let p1 = Math.max(0, Number(singleRate) * hitScale);
      let p2 = Math.max(0, Number(doubleRate) * hitScale * (Number(parkTb) / Math.max(0.8, Number(parkHits))));
      let p3 = Math.max(0, Number(tripleRate) * hitScale);
      let p4 = Math.max(0, Number(hrRate) * hrScale);
      let hitSum = p1 + p2 + p3 + p4;
      if (hitSum > 0.65) {
        const s = 0.65 / hitSum;
        p1 *= s; p2 *= s; p3 *= s; p4 *= s; hitSum = 0.65;
      }
      const kernel = [1 - hitSum, p1, p2, p3, p4];
      const nLo = Math.max(1, Math.floor(expectedPa));
      const wHi = expectedPa - nLo;
      const wLo = 1 - wHi;
      let dLo = [1.0];
      for (let i = 0; i < nLo; i += 1) dLo = convolve(dLo, kernel, 20);
      const dHi = convolve(dLo, kernel, 20);
      const maxLen = Math.max(dLo.length, dHi.length);
      const pmf = new Array(maxLen).fill(0).map((_, k) => wLo * (dLo[k] || 0) + wHi * (dHi[k] || 0));
      return summarize('batter_total_bases', pmf, line, breakEven);
    }

    return Object.freeze({ evaluateStrikeouts, evaluateTotalBases, log5 });
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { createEngine, createMlbEngine, MODEL_CONSTANTS };
  }

  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  window.PropSteinLineLab = { createEngine, createMlbEngine, MODEL_CONSTANTS };

  function initBrowserLineLab() {
    const shell = document.getElementById('lineLabShell');
    const playerSel = document.getElementById('pickPlayer');
    const marketSel = document.getElementById('pickMarket');
    const lineInput = document.getElementById('pickLine');
    const beSel = document.getElementById('pickBreakeven');
    const recSlider = document.getElementById('labRecSlider');
    const yprSlider = document.getElementById('labYprSlider');
    const shareSlider = document.getElementById('labShareSlider');
    const recVal = document.getElementById('labRecVal');
    const yprVal = document.getElementById('labYprVal');
    const shareVal = document.getElementById('labShareVal');
    const yprWrap = document.getElementById('labYprWrap');
    const compareEl = document.getElementById('lineLabCompare');
    const distEl = document.getElementById('lineLabDist');
    const sensEl = document.getElementById('lineLabSensitivity');
    const savedListEl = document.getElementById('labSavedList');
    if (!shell || !playerSel || !marketSel || !lineInput || !beSel || !recSlider || !yprSlider || !shareSlider) return;

    const nflEngine = createEngine(window.PropSteinMath);
    const mlbEngine = createMlbEngine();
    let currentBaseline = null;
    let userModified = false;

    const fmtPct = (v) => `${(Number(v) * 100).toFixed(1)}%`;
    const fmtSignedPct = (v) => `${v >= 0 ? '+' : ''}${(Number(v) * 100).toFixed(1)}%`;
    const fmtNum = (v) => Number(v).toFixed(1);

    function isMlb() {
      return document.querySelector('[data-sport].active')?.dataset.sport === 'mlb'
        || localStorage.getItem('propwire_active_sport') === 'mlb';
    }

    function getActiveRow() {
      const state = window.__PROP_WIRE_STATE__;
      const rows = Array.isArray(state?.slate) ? state.slate : [];
      const pid = playerSel.value;
      return rows.find((r) => String(r.player_id) === String(pid)) || rows[0] || null;
    }

    function setSliderLabels(l1, l2, l3) {
      const spans = shell.querySelectorAll('.line-lab-slider-head > span:first-child');
      if (spans[0]) spans[0].textContent = l1;
      if (spans[1]) spans[1].textContent = l2;
      if (spans[2]) spans[2].textContent = l3;
    }

    function renderComparison(pub, scen, line, unit, sweep) {
      if (compareEl) {
        compareEl.innerHTML = `
          <div class="line-lab-card">
            <span class="line-lab-card-badge">PUBLISHED MODEL · IMMUTABLE</span>
            <div class="line-lab-kpi-grid">
              <div class="line-lab-kpi"><span class="line-lab-kpi-label">Fair (Mean ${fmtNum(pub.mean)})</span><span class="line-lab-kpi-val">${fmtNum(pub.fairLine)} ${unit}</span></div>
              <div class="line-lab-kpi"><span class="line-lab-kpi-label">P(Over ${fmtNum(line)})</span><span class="line-lab-kpi-val">${fmtPct(pub.pOver)}</span></div>
              <div class="line-lab-kpi"><span class="line-lab-kpi-label">vs. Break-Even</span><span class="line-lab-kpi-val ${pub.edgeOver >= 0 ? 'is-pos' : 'is-neg'}">${fmtSignedPct(pub.edgeOver)}</span></div>
            </div>
          </div>
          <div class="line-lab-card is-scenario">
            <span class="line-lab-card-badge">${userModified ? 'USER SCENARIO · ADJUSTED' : 'USER SCENARIO · BASELINE'}</span>
            <div class="line-lab-kpi-grid">
              <div class="line-lab-kpi"><span class="line-lab-kpi-label">Fair (Mean ${fmtNum(scen.mean)})</span><span class="line-lab-kpi-val">${fmtNum(scen.fairLine)} ${unit}</span></div>
              <div class="line-lab-kpi"><span class="line-lab-kpi-label">P(Over ${fmtNum(line)})</span><span class="line-lab-kpi-val">${fmtPct(scen.pOver)}</span></div>
              <div class="line-lab-kpi"><span class="line-lab-kpi-label">vs. Break-Even</span><span class="line-lab-kpi-val ${scen.edgeOver >= 0 ? 'is-pos' : 'is-neg'}">${fmtSignedPct(scen.edgeOver)}</span></div>
            </div>
          </div>`;
      }

      if (distEl) {
        const q = scen.quantiles;
        const maxSpan = Math.max(q.p90 * 1.15, line * 1.15, 1);
        const pctPos = (v) => `${Math.max(0, Math.min(100, (v / maxSpan) * 100)).toFixed(1)}%`;
        const iqrLeft = Math.max(0, Math.min(100, (q.p25 / maxSpan) * 100));
        const iqrWidth = Math.max(2, Math.min(100 - iqrLeft, ((q.p75 - q.p25) / maxSpan) * 100));
        const pushNote = scen.pPush > 0 ? ` · Push ${fmtPct(scen.pPush)}` : '';
        distEl.innerHTML = `
          <div class="line-lab-slider-head">
            <span>Distribution Range (${unit}) · Green = Fair (${fmtNum(scen.fairLine)}) · Amber = Line (${fmtNum(line)})${pushNote}</span>
            <strong>Under ${fmtPct(scen.pUnder)}</strong>
          </div>
          <div class="line-lab-dist-bar" aria-hidden="true">
            <div class="line-lab-dist-iqr" style="left:${iqrLeft.toFixed(1)}%;width:${iqrWidth.toFixed(1)}%"></div>
            <div class="line-lab-marker-fair" style="left:${pctPos(scen.fairLine)}"></div>
            <div class="line-lab-marker-line" style="left:${pctPos(line)}"></div>
          </div>
          <div class="line-lab-quantiles">
            <div>P10<strong>${fmtNum(q.p10)}</strong></div>
            <div>P25<strong>${fmtNum(q.p25)}</strong></div>
            <div>P50<strong>${fmtNum(q.p50)}</strong></div>
            <div>P75<strong>${fmtNum(q.p75)}</strong></div>
            <div>P90<strong>${fmtNum(q.p90)}</strong></div>
          </div>`;
      }

      if (sensEl) {
        sensEl.innerHTML = `
          <table class="line-lab-sens-table" aria-label="Line sensitivity sweep">
            <thead><tr><th>Line (${unit})</th><th>P(Over)</th><th>P(Under)</th><th>Δ vs. Break-Even</th></tr></thead>
            <tbody>
              ${sweep.map((s) => `<tr class="${s.isCurrent ? 'is-active-line' : ''}"><td>${fmtNum(s.line)}</td><td>${fmtPct(s.pOver)}</td><td>${fmtPct(s.pUnder)}</td><td>${fmtSignedPct(s.edgeOver)}</td></tr>`).join('')}
            </tbody>
          </table>`;
      }
    }

    function syncBaselineFromRow(row, resetSliders = true) {
      if (!row) return;
      if (isMlb()) {
        const isPitcher = row.position === 'SP';
        currentBaseline = Object.freeze({
          sport: 'mlb',
          isPitcher,
          playerId: String(row.player_id || ''),
          playerName: String(row.player_display_name || 'Player'),
          expectedIp: Number(row.expected_ip) || 6.0,
          kRate: Number(row.k_rate) || 0.27,
          oppKRate: Number(row.opp_lineup_k_rate) || 0.23,
          parkK: Number(row.park_k_factor) || 1.0,
          umpireMult: Number(row.umpire_k_mult) || 1.0,
          lineupSlot: Number(row.lineup_slot) || 3,
          isHome: Boolean(row.is_home),
          parkTb: Number(row.park_tb_factor) || 1.0,
          parkHr: Number(row.park_hr_factor) || 1.0,
          singleRate: Number(row.single_rate) || 0.145,
          doubleRate: Number(row.double_rate) || 0.048,
          tripleRate: Number(row.triple_rate) || 0.005,
          hrRate: Number(row.hr_rate) || 0.036,
          refLine: isPitcher ? (Number(row.ref_line_k) || 6.5) : 1.5,
        });
        if (resetSliders) {
          if (isPitcher) {
            setSliderLabels('Expected Innings (IP)', 'Pitcher K%', 'Park / Umpire Mult');
            recSlider.min = '3.0'; recSlider.max = '8.0'; recSlider.step = '0.1'; recSlider.value = currentBaseline.expectedIp.toFixed(1);
            yprSlider.min = '14'; yprSlider.max = '40'; yprSlider.step = '0.5'; yprSlider.value = (currentBaseline.kRate * 100).toFixed(1);
            shareSlider.min = '0.85'; shareSlider.max = '1.15'; shareSlider.step = '0.01'; shareSlider.value = currentBaseline.umpireMult.toFixed(2);
          } else {
            setSliderLabels('Lineup Slot (1–9)', 'Power / Hit Mult', 'Park / Weather Mult');
            recSlider.min = '1'; recSlider.max = '9'; recSlider.step = '1'; recSlider.value = String(currentBaseline.lineupSlot);
            yprSlider.min = '0.75'; yprSlider.max = '1.35'; yprSlider.step = '0.02'; yprSlider.value = '1.00';
            shareSlider.min = '0.85'; shareSlider.max = '1.25'; shareSlider.step = '0.02'; shareSlider.value = '1.00';
          }
          lineInput.value = currentBaseline.refLine.toFixed(1);
          userModified = false;
        }
        return;
      }

      const baseRec = Number(row.mu_rec);
      const baseYpr = Number(row.mu_ypr);
      if (!Number.isFinite(baseRec)) return;
      currentBaseline = Object.freeze({
        sport: 'nfl',
        playerId: String(row.player_id || ''),
        playerName: String(row.player_display_name || row.player_name || 'Player'),
        muRec: baseRec,
        muYpr: Number.isFinite(baseYpr) ? baseYpr : 11.0,
        fairYards: Number(row.fair_line_yards),
        fairRec: Number(row.fair_line_rec),
      });
      if (resetSliders) {
        setSliderLabels('Expected Receptions (μ_rec)', 'Yards / Reception (μ_ypr)', 'Target Share / Volume Mult');
        recSlider.min = Math.max(0.5, baseRec * 0.5).toFixed(1);
        recSlider.max = Math.max(baseRec * 1.6, baseRec + 4).toFixed(1);
        recSlider.step = '0.1';
        recSlider.value = baseRec.toFixed(1);
        yprSlider.min = Math.max(4.0, currentBaseline.muYpr * 0.6).toFixed(1);
        yprSlider.max = Math.max(currentBaseline.muYpr * 1.5, currentBaseline.muYpr + 6).toFixed(1);
        yprSlider.step = '0.1';
        yprSlider.value = currentBaseline.muYpr.toFixed(1);
        shareSlider.min = '0.70'; shareSlider.max = '1.40'; shareSlider.step = '0.02'; shareSlider.value = '1.00';
        userModified = false;
      }
    }

    function renderLab() {
      const row = getActiveRow();
      if (!row) return;
      if (!currentBaseline || currentBaseline.playerId !== String(row.player_id)) {
        syncBaselineFromRow(row, true);
      }
      if (!currentBaseline) return;
      const breakEven = Number(beSel.value) || 0.542;

      if (currentBaseline.sport === 'mlb') {
        const pickResEl = document.getElementById('pickResult');
        if (pickResEl) {
          pickResEl.textContent = 'MLB Research Engine (Rust mlb-dist-v1.0 · Uncalibrated): exact Negative Binomial K & discrete PA Total Bases. No live edge claimed.';
        }
        if (yprWrap) yprWrap.hidden = false;
        const line = Number(lineInput.value) || currentBaseline.refLine;
        if (currentBaseline.isPitcher) {
          const ip = Number(recSlider.value);
          const kRate = Number(yprSlider.value) / 100;
          const ump = Number(shareSlider.value);
          if (recVal) recVal.textContent = `${ip.toFixed(1)} IP`;
          if (yprVal) yprVal.textContent = `${(kRate * 100).toFixed(1)}% K`;
          if (shareVal) shareVal.textContent = `${ump.toFixed(2)}×`;
          const pub = mlbEngine.evaluateStrikeouts({
            expectedIp: currentBaseline.expectedIp, kRate: currentBaseline.kRate,
            oppKRate: currentBaseline.oppKRate, parkK: currentBaseline.parkK,
            umpireMult: currentBaseline.umpireMult, line, breakEven,
          });
          const scen = mlbEngine.evaluateStrikeouts({
            expectedIp: ip, kRate, oppKRate: currentBaseline.oppKRate,
            parkK: currentBaseline.parkK, umpireMult: ump, line, breakEven,
          });
          const sweep = [-2, -1, 0, 1, 2].map((d) => Math.max(0.5, Number((line + d).toFixed(1)))).map((l) => {
            const r = mlbEngine.evaluateStrikeouts({ expectedIp: ip, kRate, oppKRate: currentBaseline.oppKRate, parkK: currentBaseline.parkK, umpireMult: ump, line: l, breakEven });
            return { line: l, isCurrent: Math.abs(l - line) < 1e-6, pOver: r.pOver, pUnder: r.pUnder, edgeOver: r.edgeOver };
          });
          renderComparison(pub, scen, line, 'K', sweep);
        } else {
          const slot = Math.round(Number(recSlider.value));
          const pwr = Number(yprSlider.value);
          const wx = Number(shareSlider.value);
          if (recVal) recVal.textContent = `Slot #${slot}`;
          if (yprVal) yprVal.textContent = `${pwr.toFixed(2)}×`;
          if (shareVal) shareVal.textContent = `${wx.toFixed(2)}×`;
          const pub = mlbEngine.evaluateTotalBases({
            lineupSlot: currentBaseline.lineupSlot, isHome: currentBaseline.isHome,
            parkTb: currentBaseline.parkTb, parkHr: currentBaseline.parkHr,
            singleRate: currentBaseline.singleRate, doubleRate: currentBaseline.doubleRate,
            tripleRate: currentBaseline.tripleRate, hrRate: currentBaseline.hrRate,
            line, breakEven,
          });
          const scen = mlbEngine.evaluateTotalBases({
            lineupSlot: slot, isHome: currentBaseline.isHome,
            parkTb: currentBaseline.parkTb, parkHr: currentBaseline.parkHr,
            singleRate: currentBaseline.singleRate, doubleRate: currentBaseline.doubleRate,
            tripleRate: currentBaseline.tripleRate, hrRate: currentBaseline.hrRate,
            powerMult: pwr, weatherMult: wx, line, breakEven,
          });
          const sweep = [0.5, 1.5, 2.0, 2.5, 3.5].map((l) => {
            const r = mlbEngine.evaluateTotalBases({
              lineupSlot: slot, isHome: currentBaseline.isHome,
              parkTb: currentBaseline.parkTb, parkHr: currentBaseline.parkHr,
              singleRate: currentBaseline.singleRate, doubleRate: currentBaseline.doubleRate,
              tripleRate: currentBaseline.tripleRate, hrRate: currentBaseline.hrRate,
              powerMult: pwr, weatherMult: wx, line: l, breakEven,
            });
            return { line: l, isCurrent: Math.abs(l - line) < 1e-6, pOver: r.pOver, pUnder: r.pUnder, edgeOver: r.edgeOver };
          });
          renderComparison(pub, scen, line, 'TB', sweep);
        }
        return;
      }

      const market = marketSel.value || 'receiving_yards';
      const line = Number(lineInput.value) || (market === 'receptions' ? currentBaseline.fairRec : currentBaseline.fairYards) || 50.5;
      if (yprWrap) yprWrap.hidden = market === 'receptions';
      const mult = Number(shareSlider.value) || 1.0;
      const adjRec = Number(recSlider.value) * mult;
      const adjYpr = Number(yprSlider.value);
      if (recVal) recVal.textContent = `${fmtNum(adjRec)} rec`;
      if (yprVal) yprVal.textContent = `${fmtNum(adjYpr)} ypr`;
      if (shareVal) shareVal.textContent = `${mult.toFixed(2)}×`;

      const pub = nflEngine.evaluateDistribution({ market, muRec: currentBaseline.muRec, muYpr: currentBaseline.muYpr, line, breakEven });
      const scen = nflEngine.evaluateDistribution({ market, muRec: adjRec, muYpr: adjYpr, line, breakEven });
      const sweep = nflEngine.sensitivitySweep({ market, muRec: adjRec, muYpr: adjYpr, line, breakEven });
      renderComparison(pub, scen, line, market === 'receptions' ? 'rec' : 'yds', sweep);
    }

    function loadSaved() {
      try {
        const raw = localStorage.getItem(STORAGE_KEY);
        return raw ? JSON.parse(raw) : [];
      } catch { return []; }
    }

    function renderSaved() {
      if (!savedListEl) return;
      const items = loadSaved();
      if (!items.length) { savedListEl.innerHTML = ''; return; }
      savedListEl.innerHTML = items.slice(0, 6).map((item, idx) =>
        `<button type="button" class="line-lab-saved-chip" data-saved-idx="${idx}">${item.playerName} · ${item.line}</button>`
      ).join('');
    }

    [recSlider, yprSlider, shareSlider].forEach((el) => {
      el.addEventListener('input', () => { userModified = true; renderLab(); });
    });
    playerSel.addEventListener('change', () => { currentBaseline = null; setTimeout(renderLab, 20); });
    [marketSel, lineInput, beSel].forEach((el) => {
      el.addEventListener('input', () => renderLab());
      el.addEventListener('change', () => setTimeout(renderLab, 20));
    });
    document.getElementById('labResetBtn')?.addEventListener('click', () => { syncBaselineFromRow(getActiveRow(), true); renderLab(); });
    document.getElementById('labSaveScenarioBtn')?.addEventListener('click', () => {
      if (!currentBaseline) return;
      const items = loadSaved();
      items.unshift({ playerId: currentBaseline.playerId, playerName: currentBaseline.playerName, line: Number(lineInput.value), savedAt: new Date().toISOString() });
      try { localStorage.setItem(STORAGE_KEY, JSON.stringify(items.slice(0, 12))); } catch {}
      renderSaved();
    });

    let tries = 0;
    const poll = setInterval(() => {
      tries += 1;
      const rows = window.__PROP_WIRE_STATE__?.slate;
      if (Array.isArray(rows) && rows.length > 0) {
        if (isMlb() && playerSel.options.length === 0) {
          playerSel.innerHTML = rows.map((r) => `<option value="${r.player_id}">${r.player_display_name} · ${r.position}</option>`).join('');
          marketSel.innerHTML = '<option value="pitcher_strikeouts">Pitcher Strikeouts (K)</option><option value="batter_total_bases">Batter Total Bases (TB)</option>';
        }
        if (playerSel.options.length > 0) {
          clearInterval(poll);
          syncBaselineFromRow(getActiveRow(), true);
          renderLab();
          renderSaved();
        }
      } else if (tries > 60) {
        clearInterval(poll);
      }
    }, 100);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initBrowserLineLab);
  } else {
    initBrowserLineLab();
  }
})();
