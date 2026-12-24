(function () {
  'use strict';

  const Verifier = window.PropsteinReceiptVerifier;
  const Tail = window.PropsteinTail;

  const cardEl = document.getElementById('receiptCard');
  const verifBadgeEl = document.getElementById('verificationBadge');
  const settleBadgeEl = document.getElementById('settlementBadge');
  const explanationEl = document.getElementById('verificationExplanation');
  const detailSectionEl = document.getElementById('receiptDetailSection');
  const downloadBtnEl = document.getElementById('downloadReceiptBtn');
  const lookupForm = document.getElementById('verifyLookupForm');
  const lookupInput = document.getElementById('verifyIdInput');

  let currentReceiptJson = null;
  let currentReceiptId = null;

  function setStatus(verificationStatus, settlementStatus, explanation) {
    const vState = verificationStatus || 'EMPTY';
    const sState = settlementStatus || 'UNKNOWN';
    if (cardEl) {
      cardEl.dataset.verificationStatus = vState;
      cardEl.dataset.settlementStatus = sState;
    }
    if (verifBadgeEl) {
      verifBadgeEl.textContent = `VERIFICATION: ${vState}`;
      verifBadgeEl.className = `verify-state-badge is-${vState.toLowerCase()}`;
    }
    if (settleBadgeEl) {
      settleBadgeEl.textContent = `SETTLEMENT: ${sState}`;
      settleBadgeEl.className = `verify-settlement-badge is-${sState.toLowerCase()}`;
    }
    if (explanationEl) {
      explanationEl.textContent =
        explanation || (Verifier ? Verifier.describeVerificationState(vState) : '');
    }
  }

  function clearDetails() {
    currentReceiptJson = null;
    currentReceiptId = null;
    if (detailSectionEl) detailSectionEl.hidden = true;
    if (downloadBtnEl) downloadBtnEl.disabled = true;
    const ids = [
      'receiptPlayer',
      'receiptPropDetail',
      'receiptEntryLine',
      'receiptCloseLine',
      'receiptClvVal',
      'receiptFairLine',
      'receiptEdgeVal',
      'receiptProbs',
      'receiptHash',
      'recomputedHash',
      'sourceHash',
      'modelVersion',
      'receiptTimestamp',
    ];
    for (const id of ids) {
      const el = document.getElementById(id);
      if (el) el.textContent = '—';
    }
    const clvBadge = document.getElementById('receiptClvBadge');
    if (clvBadge) {
      clvBadge.textContent = 'CLV: —';
      clvBadge.className = 'verify-clv-hero-badge is-neutral';
    }
    const statusEl = document.getElementById('receiptStatus');
    if (statusEl) statusEl.textContent = 'UNKNOWN';
  }

  function renderFields(result, rawRecord) {
    const f = result.fields;
    if (!f || !detailSectionEl) return;
    detailSectionEl.hidden = false;

    const playerLabel = f.playerName
      ? f.team
        ? `${f.playerName} (${f.team})`
        : f.playerName
      : '—';
    document.getElementById('receiptPlayer').textContent = playerLabel;

    const propParts = [];
    if (f.market) propParts.push(String(f.market).toUpperCase());
    if (f.side) propParts.push(f.side);
    if (f.line !== null) propParts.push(f.lineText);
    if (f.opponent) propParts.push(`vs ${f.opponent}`);
    document.getElementById('receiptPropDetail').textContent = propParts.length
      ? propParts.join(' · ')
      : '—';

    const clvBadge = document.getElementById('receiptClvBadge');
    clvBadge.textContent = f.clvPct === null ? 'CLV: —' : `CLV: ${f.clvText}`;
    clvBadge.className =
      'verify-clv-hero-badge ' +
      (f.clvPct === null
        ? 'is-neutral'
        : f.clvPct > 0
          ? 'is-positive'
          : f.clvPct < 0
            ? 'is-negative'
            : 'is-neutral');

    const entryText =
      f.line === null ? '—' : f.book ? `${f.lineText} (${f.book})` : f.lineText;
    document.getElementById('receiptEntryLine').textContent = entryText;
    document.getElementById('receiptCloseLine').textContent = f.closingLineText;
    document.getElementById('receiptClvVal').textContent = f.clvText;
    document.getElementById('receiptFairLine').textContent = f.fairLineText;
    document.getElementById('receiptEdgeVal').textContent = f.edgeText;
    document.getElementById('receiptProbs').textContent = f.probsText;
    document.getElementById('receiptStatus').textContent = result.settlementStatus;

    document.getElementById('receiptHash').textContent = f.receiptHash
      ? `sha256:${f.receiptHash}`
      : '—';
    document.getElementById('recomputedHash').textContent = result.recomputedHash
      ? `sha256:${result.recomputedHash}`
      : 'Not recomputed (no canonical_payload)';
    document.getElementById('sourceHash').textContent = f.sourceHash
      ? `sha256:${f.sourceHash}`
      : '—';
    document.getElementById('modelVersion').textContent = f.modelVersion || '—';
    document.getElementById('receiptTimestamp').textContent = f.timestampUtc || '—';

    currentReceiptJson = rawRecord;
    currentReceiptId = f.receiptId || f.receiptHash || 'receipt';
    if (downloadBtnEl) downloadBtnEl.disabled = false;

    document.title = `${result.verificationStatus} · ${playerLabel} | PropStein`;
  }

  function resolveInitialId() {
    const urlParams = new URLSearchParams(window.location.search);
    const qId = urlParams.get('id') || urlParams.get('alert_id') || urlParams.get('hash');
    if (qId && qId.trim()) return qId.trim();
    const pathParts = window.location.pathname.split('/').filter(Boolean);
    if (pathParts.length >= 2 && pathParts[0] === 'verify') {
      return decodeURIComponent(pathParts[1]);
    }
    return '';
  }

  async function inspectReceipt(rawId) {
    const id = String(rawId || '').trim();
    clearDetails();

    if (!id) {
      setStatus('EMPTY', 'UNKNOWN');
      document.title = 'Receipt Verification · PropStein';
      return;
    }

    if (lookupInput) lookupInput.value = id;

    if (!/^[a-zA-Z0-9._:-]{3,128}$/.test(id)) {
      setStatus('INVALID', 'UNKNOWN');
      document.title = 'Invalid Receipt Identifier · PropStein';
      return;
    }

    setStatus('LOADING', 'UNKNOWN');

    let apiStatus = null;
    let apiError = false;
    let record = null;
    let sourceKind = 'api';
    let committedHash = null;

    // 1. Try API receipt endpoint first
    try {
      const res = await fetch('/api/sniper/receipt/' + encodeURIComponent(id), {
        cache: 'no-store',
      });
      apiStatus = res.status;
      if (res.ok) {
        record = await res.json();
      } else if (res.status >= 500) {
        apiError = true;
      }
    } catch {
      apiError = true;
    }

    // 2. If not found on API and identifier looks like a committed snapshot hex prefix, check committed snapshots
    if (!record && Tail && /^[0-9a-f]{6,64}$/i.test(id)) {
      try {
        const found = await Tail.findSnapshotByHash(id.toLowerCase());
        if (found && found.row) {
          const hit = found.row;
          const hash = String(hit.content_hash || hit.snapshot_id || '').toLowerCase();
          sourceKind = 'committed_snapshot';
          committedHash = hash;
          record = {
            receipt_id: hash.slice(0, 12),
            player_name: hit.player_name || null,
            team: hit.team || null,
            opponent: hit.opponent || null,
            market: hit.market || null,
            side: hit.quote?.evaluation?.best_side || null,
            line: hit.quote?.line ?? null,
            fair_line: hit.projection?.fair_line ?? null,
            book: hit.quote?.book || null,
            created_at: hit.created_at || null,
            model_version: hit.model_version || null,
            receipt_hash: hash,
            source_hash: hit.quote?.content_hash || null,
            status: 'COMMITTED_SNAPSHOT',
            result: hit.settlement?.result || null,
          };
        }
      } catch {
        // leave record null
      }
    }

    if (!record) {
      if (apiStatus === 404 || (!apiError && apiStatus !== null)) {
        setStatus('NOT_FOUND', 'UNKNOWN');
      } else if (apiError) {
        setStatus('UNAVAILABLE', 'UNKNOWN');
      } else {
        setStatus('NOT_FOUND', 'UNKNOWN');
      }
      document.title = `Receipt ${apiError && apiStatus !== 404 ? 'Unavailable' : 'Not Found'} · PropStein`;
      return;
    }

    const result = await Verifier.verifyReceiptRecord(record, {
      sourceKind,
      committedHash,
    });
    setStatus(result.verificationStatus, result.settlementStatus, result.explanation);
    if (result.fields) {
      renderFields(result, record);
    }
  }

  if (lookupForm) {
    lookupForm.addEventListener('submit', (e) => {
      e.preventDefault();
      const id = lookupInput ? lookupInput.value.trim() : '';
      const nextUrl = id ? `/verify?id=${encodeURIComponent(id)}` : '/verify';
      window.history.replaceState({}, '', nextUrl);
      void inspectReceipt(id);
    });
  }

  if (downloadBtnEl) {
    downloadBtnEl.addEventListener('click', () => {
      if (!currentReceiptJson) return;
      const blob = new Blob([JSON.stringify(currentReceiptJson, null, 2)], {
        type: 'application/json',
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `propstein-receipt-${String(currentReceiptId).replace(/[^a-zA-Z0-9_-]/g, '')}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });
  }

  void inspectReceipt(resolveInitialId());
})();
