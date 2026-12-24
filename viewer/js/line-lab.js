/**
 * PropStein Interactive Line Lab (Phase 6)
 *
 * Uses the frozen window.PropSteinMath.createQuantMath({ alpha: 0.1097, k: 1.555 })
 * engine — byte-identical to viewer/widget/line-pricer/ and viewer/app.js.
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
      const edgeOver = probs.pOver - be;
      const edgeUnder = probs.pUnder - be;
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
        edgeOver,
        edgeUnder,
      };
    }

    function sensitivitySweep({ market, muRec, muYpr, line, breakEven }) {
      const steps = market === 'receptions' ? [-2, -1, 0, 1, 2] : [-10, -5, 0, 5, 10];
      return steps
        .map((delta) => Math.max(0.5, Number((Number(line) + delta).toFixed(1))))
        .map((l) => {
          const r = evaluateDistribution({ market, muRec, muYpr, line: l, breakEven });
          return {
            line: l,
            isCurrent: Math.abs(l - Number(line)) < 1e-6,
            pOver: r.pOver,
            pUnder: r.pUnder,
            edgeOver: r.edgeOver,
          };
        });
    }

    return Object.freeze({ evaluateDistribution, sensitivitySweep, probAtLine, quantile });
  }

  // Export pure engine for Node tests
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { createEngine, MODEL_CONSTANTS };
  }

  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  window.PropSteinLineLab = { createEngine, MODEL_CONSTANTS };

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

    const engine = createEngine(window.PropSteinMath);
    let currentBaseline = null;
    let userModified = false;

    const fmtPct = (v) => `${(Number(v) * 100).toFixed(1)}%`;
    const fmtSignedPct = (v) => `${v >= 0 ? '+' : ''}${(Number(v) * 100).toFixed(1)}%`;
    const fmtNum = (v) => Number(v).toFixed(1);

    function getActiveRow() {
      const state = window.__PROP_WIRE_STATE__;
      const rows = Array.isArray(state?.slate) ? state.slate : [];
      const pid = playerSel.value;
      return rows.find((r) => String(r.player_id) === String(pid)) || rows[0] || null;
    }

    function syncBaselineFromRow(row, resetSliders = true) {
      if (!row) return;
      const baseRec = Number(row.mu_rec);
      const baseYpr = Number(row.mu_ypr);
      if (!Number.isFinite(baseRec)) return;
      currentBaseline = Object.freeze({
        playerId: String(row.player_id || ''),
        playerName: String(row.player_display_name || row.player_name || 'Player'),
        muRec: baseRec,
        muYpr: Number.isFinite(baseYpr) ? baseYpr : 11.0,
        fairYards: Number(row.fair_line_yards),
        fairRec: Number(row.fair_line_rec),
      });
      if (resetSliders) {
        recSlider.min = Math.max(0.5, baseRec * 0.5).toFixed(1);
        recSlider.max = Math.max(baseRec * 1.6, baseRec + 4).toFixed(1);
        recSlider.value = baseRec.toFixed(1);
        yprSlider.min = Math.max(4.0, currentBaseline.muYpr * 0.6).toFixed(1);
        yprSlider.max = Math.max(currentBaseline.muYpr * 1.5, currentBaseline.muYpr + 6).toFixed(1);
        yprSlider.value = currentBaseline.muYpr.toFixed(1);
        shareSlider.value = '1.00';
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

      const market = marketSel.value || 'receiving_yards';
      const line = Number(lineInput.value) || (market === 'receptions' ? currentBaseline.fairRec : currentBaseline.fairYards) || 50.5;
      const breakEven = Number(beSel.value) || 0.542;

      if (yprWrap) yprWrap.hidden = market === 'receptions';

      const mult = Number(shareSlider.value) || 1.0;
      const adjRec = Number(recSlider.value) * mult;
      const adjYpr = Number(yprSlider.value);

      if (recVal) recVal.textContent = `${fmtNum(adjRec)} rec`;
      if (yprVal) yprVal.textContent = `${fmtNum(adjYpr)} ypr`;
      if (shareVal) shareVal.textContent = `${mult.toFixed(2)}×`;

      const pub = engine.evaluateDistribution({
        market,
        muRec: currentBaseline.muRec,
        muYpr: currentBaseline.muYpr,
        line,
        breakEven,
      });
      const scen = engine.evaluateDistribution({
        market,
        muRec: adjRec,
        muYpr: adjYpr,
        line,
        breakEven,
      });

      const unit = market === 'receptions' ? 'rec' : 'yds';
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
        const sweep = engine.sensitivitySweep({ market, muRec: adjRec, muYpr: adjYpr, line, breakEven });
        sensEl.innerHTML = `
          <table class="line-lab-sens-table" aria-label="Line sensitivity sweep">
            <thead><tr><th>Line (${unit})</th><th>P(Over)</th><th>P(Under)</th><th>Δ vs. Break-Even</th></tr></thead>
            <tbody>
              ${sweep.map((s) => `<tr class="${s.isCurrent ? 'is-active-line' : ''}"><td>${fmtNum(s.line)}</td><td>${fmtPct(s.pOver)}</td><td>${fmtPct(s.pUnder)}</td><td>${fmtSignedPct(s.edgeOver)}</td></tr>`).join('')}
            </tbody>
          </table>`;
      }
    }

    function loadSaved() {
      try {
        const raw = localStorage.getItem(STORAGE_KEY);
        return raw ? JSON.parse(raw) : [];
      } catch {
        return [];
      }
    }

    function renderSaved() {
      if (!savedListEl) return;
      const items = loadSaved();
      if (!items.length) {
        savedListEl.innerHTML = '';
        return;
      }
      savedListEl.innerHTML = items.slice(0, 6).map((item, idx) =>
        `<button type="button" class="line-lab-saved-chip" data-saved-idx="${idx}">${item.playerName} · ${item.market === 'receptions' ? 'Rec' : 'Yds'} ${item.line} (${item.muRec.toFixed(1)}×${item.mult.toFixed(2)})</button>`
      ).join('');
      savedListEl.querySelectorAll('[data-saved-idx]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const item = loadSaved()[Number(btn.dataset.savedIdx)];
          if (!item) return;
          if (item.playerId) playerSel.value = item.playerId;
          marketSel.value = item.market;
          lineInput.value = item.line;
          recSlider.value = item.muRec;
          yprSlider.value = item.muYpr;
          shareSlider.value = item.mult;
          userModified = true;
          renderLab();
        });
      });
    }

    [recSlider, yprSlider, shareSlider].forEach((el) => {
      el.addEventListener('input', () => {
        userModified = true;
        renderLab();
      });
    });
    playerSel.addEventListener('change', () => {
      currentBaseline = null;
      setTimeout(renderLab, 20);
    });
    [marketSel, lineInput, beSel].forEach((el) => {
      el.addEventListener('input', () => renderLab());
      el.addEventListener('change', () => setTimeout(renderLab, 20));
    });

    document.getElementById('labResetBtn')?.addEventListener('click', () => {
      syncBaselineFromRow(getActiveRow(), true);
      renderLab();
    });

    document.getElementById('labSaveScenarioBtn')?.addEventListener('click', () => {
      if (!currentBaseline) return;
      const items = loadSaved();
      items.unshift({
        playerId: currentBaseline.playerId,
        playerName: currentBaseline.playerName,
        market: marketSel.value,
        line: Number(lineInput.value),
        muRec: Number(recSlider.value),
        muYpr: Number(yprSlider.value),
        mult: Number(shareSlider.value),
        savedAt: new Date().toISOString(),
      });
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(items.slice(0, 12)));
      } catch {}
      renderSaved();
    });

    document.getElementById('labCopyBtn')?.addEventListener('click', async () => {
      if (!currentBaseline) return;
      const mult = Number(shareSlider.value) || 1.0;
      const text = `PropStein Line Lab (USER SCENARIO) — ${currentBaseline.playerName} | ${marketSel.value} ${lineInput.value} | mu_rec=${(Number(recSlider.value) * mult).toFixed(1)} | mu_ypr=${Number(yprSlider.value).toFixed(1)}`;
      try { await navigator.clipboard?.writeText(text); } catch {}
    });

    document.getElementById('labShareBtn')?.addEventListener('click', async () => {
      if (!currentBaseline) return;
      const u = new URL(window.location.href);
      u.searchParams.set('lab_player', currentBaseline.playerId);
      u.searchParams.set('lab_market', marketSel.value);
      u.searchParams.set('lab_line', lineInput.value);
      u.searchParams.set('lab_rec', recSlider.value);
      u.searchParams.set('lab_ypr', yprSlider.value);
      u.searchParams.set('lab_mult', shareSlider.value);
      u.hash = 'pickFlow';
      try { await navigator.clipboard?.writeText(u.toString()); } catch {}
    });

    // Wait briefly for app.js to populate #pickPlayer from the active slate
    let tries = 0;
    const poll = setInterval(() => {
      tries += 1;
      if (getActiveRow() && playerSel.options.length > 0) {
        clearInterval(poll);
        syncBaselineFromRow(getActiveRow(), true);
        renderLab();
        renderSaved();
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
