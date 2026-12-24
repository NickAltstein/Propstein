/**
 * PropStein Radar ("What Changed?" Intelligence Feed) & Decision Replay Drawer (Phases 7-8)
 *
 * Strictly grounded in published slate/availability records:
 *   - Never fabricates causal explanations for unexplained line moves.
 *   - Distinguishes observed facts, model assumptions, and uncertainty.
 *   - Missing or unverified settlement/closing fields always display UNKNOWN / —.
 */
(() => {
  'use strict';

  function esc(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function renderRadarItems() {
    const body = document.getElementById('radarFeedBody');
    if (!body) return;
    const state = window.__PROP_WIRE_STATE__ || {};
    const activeSport = document.querySelector('[data-sport].active')?.dataset.sport
      || state.sport
      || (typeof localStorage !== 'undefined' ? localStorage.getItem('propwire_active_sport') : null)
      || 'nfl';
    const sport = String(activeSport).toUpperCase();
    const rawInj = Array.isArray(state.injuries)
      ? state.injuries
      : Array.isArray(state.injuries?.items)
        ? state.injuries.items
        : [];

    if (!rawInj.length) {
      body.innerHTML = `<div class="radar-empty">No published availability or context deltas on the current ${esc(sport)} slate. Unexplained price drift is never attributed without a dated source event.</div>`;
      return;
    }

    body.innerHTML = rawInj.slice(0, 12).map((item) => {
      const name = item.player_name || item.player_display_name || item.player || 'Unknown player';
      const team = item.team || '—';
      const status = String(item.status || item.injury_status || 'UPDATED').toUpperCase();
      const impact = String(item.impact || (status === 'OUT' || status === 'PITCH_COUNT_CAP' ? 'HIGH' : 'MEDIUM')).toUpperCase();
      const when = item.reported_at || item.updated_at || 'Timestamp unavailable';
      const detail = item.detail || item.reason || item.notes || 'Observed availability status update; downstream usage impact remains modeled, not guaranteed.';
      return `
        <article class="radar-card">
          <div class="radar-card-head">
            <span class="radar-badge is-${impact.toLowerCase()}">${esc(impact)} MATERIALITY</span>
            <span class="radar-meta">${esc(sport)} · ${esc(team)} · ${esc(status)}</span>
            <span class="radar-time">${esc(when)}</span>
          </div>
          <h3 class="radar-title">${esc(name)}</h3>
          <p class="radar-detail">${esc(detail)}</p>
          <div class="radar-facts">
            <span><strong>Observed:</strong> ${esc(status)}</span>
            <span><strong>Uncertainty:</strong> Role redistribution is modeled; verify lineup before tip/first pitch.</span>
          </div>
        </article>`;
    }).join('');
  }

  function renderDecisionReplay(playerId) {
    const body = document.getElementById('replayBody');
    if (!body) return;
    const state = window.__PROP_WIRE_STATE__ || {};
    const rows = Array.isArray(state.slate) ? state.slate : [];
    const row = rows.find((r) => String(r.player_id) === String(playerId)) || rows[0];
    if (!row) {
      body.innerHTML = '<div class="radar-empty">No slate record loaded to replay.</div>';
      return;
    }
    const name = row.player_display_name || row.player_name || 'Unknown player';
    const fair = row.fair_line_yards ?? row.fair_line_k ?? row.fair_line_tb ?? row.fair_line_rec ?? '—';
    const mean = row.mu_yards ?? row.mu_k ?? row.mu_tb ?? row.mu_rec ?? '—';
    const modelVer = row.model_version || 'nfl-negbin-gamma-v1';
    const cal = row.calibration_status || (row._fixture ? 'UNCALIBRATED_RESEARCH' : 'PUBLISHED_HISTORICAL');

    body.innerHTML = `
      <div class="replay-header-meta">
        <strong>${esc(name)}</strong> · ${esc(row.team || '—')} vs ${esc(row.opponent_team || row.opponent || '—')} · <code>${esc(modelVer)}</code>
      </div>
      <ol class="replay-timeline">
        <li><strong>1. Opening Model Snapshot</strong><span>Fair line: <code>${esc(fair)}</code> · Mean: <code>${esc(mean)}</code> · Calibration: <code>${esc(cal)}</code></span></li>
        <li><strong>2. Availability &amp; Context Gate</strong><span>Context status: <code>${esc(row.context_status || 'AVAILABLE')}</code> · Exclusion reason: <code>${esc(row.excl_reason || 'NONE')}</code></span></li>
        <li><strong>3. Market Quote &amp; Receipt Gate</strong><span>Live verified quote: <code>UNVERIFIED / NONE</code> (unverified quotes fail closed; zero qualification without receipt)</span></li>
        <li><strong>4. Closing Benchmark &amp; CLV</strong><span>Closing line: <code>UNKNOWN</code> · Realized CLV: <code>—</code></span></li>
        <li><strong>5. Settlement &amp; Audit</strong><span>Settlement: <code>UNKNOWN</code> · Inspect independent receipts on <a href="/verify/">/verify/</a> or <a href="/performance/">/performance/</a>.</span></li>
      </ol>`;
  }

  function init() {
    const radarDlg = document.getElementById('radarDialog');
    const replayDlg = document.getElementById('replayDialog');

    document.querySelector('[data-terminal-nav="radar"]')?.addEventListener('click', (e) => {
      if (!radarDlg) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      renderRadarItems();
      radarDlg.showModal();
    }, true);

    document.getElementById('openReplayBtn')?.addEventListener('click', () => {
      if (!replayDlg) return;
      const pid = document.getElementById('pickPlayer')?.value;
      renderDecisionReplay(pid);
      replayDlg.showModal();
    });

    [radarDlg, replayDlg].forEach((dlg) => {
      dlg?.addEventListener('click', (event) => {
        if (event.target === dlg) dlg.close();
      });
    });

    window.PropSteinRadar = { renderRadarItems, renderDecisionReplay };
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
