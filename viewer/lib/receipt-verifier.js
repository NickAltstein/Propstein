/* PropStein Deterministic Receipt Verifier (receipt-verification.v1)
 * Pure, zero-dependency, fail-closed verification logic shared by /verify, /r/:hash,
 * and Node acceptance tests. No LLM participates in verification or settlement.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.PropsteinReceiptVerifier = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const VERIFICATION_STATES = Object.freeze({
    EMPTY: 'EMPTY',
    LOADING: 'LOADING',
    VERIFIED: 'VERIFIED',
    UNVERIFIED: 'UNVERIFIED',
    NOT_FOUND: 'NOT_FOUND',
    INVALID: 'INVALID',
    TAMPERED: 'TAMPERED',
    INCOMPLETE: 'INCOMPLETE',
    UNAVAILABLE: 'UNAVAILABLE',
  });

  const SETTLEMENT_STATES = Object.freeze({
    PENDING: 'PENDING',
    WON: 'WON',
    LOST: 'LOST',
    PUSH: 'PUSH',
    VOID: 'VOID',
    UNKNOWN: 'UNKNOWN',
  });

  const HEX64_RE = /^[0-9a-f]{64}$/;

  function stripShaPrefix(value) {
    if (typeof value !== 'string') return '';
    return value.trim().toLowerCase().replace(/^sha256:/, '');
  }

  function isValidSha256(value) {
    return HEX64_RE.test(stripShaPrefix(value));
  }

  function canonicalJson(value) {
    if (value === null || typeof value !== 'object') {
      return JSON.stringify(value);
    }
    if (Array.isArray(value)) {
      return '[' + value.map((item) => canonicalJson(item)).join(',') + ']';
    }
    const keys = Object.keys(value).sort();
    return (
      '{' +
      keys
        .filter((k) => value[k] !== undefined)
        .map((k) => JSON.stringify(k) + ':' + canonicalJson(value[k]))
        .join(',') +
      '}'
    );
  }

  async function sha256Hex(text) {
    const bytes = new TextEncoder().encode(String(text));
    const subtle =
      typeof globalThis !== 'undefined' &&
      globalThis.crypto &&
      globalThis.crypto.subtle
        ? globalThis.crypto.subtle
        : null;
    if (!subtle) {
      throw new Error('WebCrypto subtle.digest is unavailable');
    }
    const buf = await subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(buf))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  }

  function finiteOrNull(value) {
    if (value === null || value === undefined || value === '') return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  /**
   * Formats a signed percentage value.
   * - null/undefined/NaN -> '—' (unknown is distinct from zero)
   * - 0 / -0 -> '0.0%' (zero is a valid numerical value)
   * - positive -> '+5.8%'
   * - negative -> '-2.3%' (never '+-2.3%')
   */
  function formatSignedPct(value, decimals = 1) {
    const n = finiteOrNull(value);
    if (n === null) return '—';
    const normalized = Object.is(n, -0) || Math.abs(n) < 1e-12 ? 0 : n;
    const absFixed = Math.abs(normalized).toFixed(decimals);
    if (normalized > 0) return '+' + absFixed + '%';
    if (normalized < 0) return '-' + absFixed + '%';
    return '0.' + '0'.repeat(decimals) + '%';
  }

  function formatNumber(value, decimals = 1, suffix = '') {
    const n = finiteOrNull(value);
    if (n === null) return '—';
    const normalized = Object.is(n, -0) ? 0 : n;
    return normalized.toFixed(decimals) + suffix;
  }

  function formatProbPct(value) {
    const n = finiteOrNull(value);
    if (n === null || n < 0 || n > 1) return '—';
    return Math.round(n * 100) + '%';
  }

  /**
   * Maps raw settlement result/status into the closed SETTLEMENT_STATES set.
   * Missing or unrecognized results ALWAYS map to UNKNOWN — never WON.
   */
  function normalizeSettlement(rawResult, rawStatus) {
    const r = String(rawResult ?? '').trim().toUpperCase();
    const s = String(rawStatus ?? '').trim().toUpperCase();
    if (r === 'WON' || r === 'WIN') return SETTLEMENT_STATES.WON;
    if (r === 'LOST' || r === 'LOSS') return SETTLEMENT_STATES.LOST;
    if (r === 'PUSH' || r === 'TIE') return SETTLEMENT_STATES.PUSH;
    if (r === 'VOID' || r === 'CANCELLED' || r === 'CANCELED' || r === 'DNP') {
      return SETTLEMENT_STATES.VOID;
    }
    if (r === 'PENDING' || s === 'PENDING' || s === 'OPEN' || s === 'UNSETTLED') {
      return SETTLEMENT_STATES.PENDING;
    }
    return SETTLEMENT_STATES.UNKNOWN;
  }

  function describeVerificationState(state) {
    switch (state) {
      case VERIFICATION_STATES.EMPTY:
        return 'Enter a receipt ID or committed SHA-256 snapshot hash to inspect an independent record.';
      case VERIFICATION_STATES.LOADING:
        return 'Fetching receipt record and validating canonical SHA-256 digest…';
      case VERIFICATION_STATES.VERIFIED:
        return 'Digest consistency confirmed: recomputed SHA-256 matches the recorded receipt hash. Digest consistency proves payload integrity against this record; authenticated provenance and independent publication-time proof require a committed ledger/precommit anchor.';
      case VERIFICATION_STATES.UNVERIFIED:
        return 'Record loaded, but no cryptographic digest check could be completed. Treat as unverified observation.';
      case VERIFICATION_STATES.NOT_FOUND:
        return 'No receipt or committed snapshot matches this identifier. Fail-closed: no fallback record is displayed.';
      case VERIFICATION_STATES.INVALID:
        return 'Receipt payload failed schema or hash format validation (expected 64-character lowercase hex SHA-256).';
      case VERIFICATION_STATES.TAMPERED:
        return 'CRITICAL: Recomputed SHA-256 of canonical payload does NOT match the claimed receipt hash. Do not trust this record.';
      case VERIFICATION_STATES.INCOMPLETE:
        return 'Receipt record is missing required identity or hash fields and cannot be marked verified.';
      case VERIFICATION_STATES.UNAVAILABLE:
        return 'Verification backend is currently unreachable. Fail-closed: verification status cannot be confirmed.';
      default:
        return 'Verification state unknown.';
    }
  }

  /**
   * Deterministically validates and verifies a receipt payload.
   *
   * options:
   *   - sourceKind: 'api' | 'committed_snapshot' | 'fixture'
   *   - committedHash: optional 64-hex hash from committed snapshot index
   */
  async function verifyReceiptRecord(data, options = {}) {
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      return {
        verificationStatus: VERIFICATION_STATES.INVALID,
        settlementStatus: SETTLEMENT_STATES.UNKNOWN,
        explanation: describeVerificationState(VERIFICATION_STATES.INVALID),
        digestChecked: false,
        digestMatched: false,
        recomputedHash: null,
        claimedHash: null,
        fields: null,
      };
    }

    const settlementStatus = normalizeSettlement(data.result, data.status);
    const rawReceiptHash = data.receipt_hash || data.snapshot_hash || data.content_hash || '';
    const claimedHash = stripShaPrefix(rawReceiptHash);
    const rawSourceHash = data.source_hash || '';
    const sourceHash = rawSourceHash ? stripShaPrefix(rawSourceHash) : null;

    if (rawReceiptHash && !isValidSha256(rawReceiptHash)) {
      return {
        verificationStatus: VERIFICATION_STATES.INVALID,
        settlementStatus,
        explanation: describeVerificationState(VERIFICATION_STATES.INVALID),
        digestChecked: false,
        digestMatched: false,
        recomputedHash: null,
        claimedHash: rawReceiptHash,
        fields: extractFields(data, claimedHash, sourceHash, settlementStatus),
      };
    }

    if (rawSourceHash && !isValidSha256(rawSourceHash)) {
      return {
        verificationStatus: VERIFICATION_STATES.INVALID,
        settlementStatus,
        explanation: 'Source hash is malformed (expected 64-hex SHA-256).',
        digestChecked: false,
        digestMatched: false,
        recomputedHash: null,
        claimedHash: claimedHash || null,
        fields: extractFields(data, claimedHash, sourceHash, settlementStatus),
      };
    }

    const playerName = typeof data.player_name === 'string' ? data.player_name.trim() : '';
    const line = finiteOrNull(data.line);
    const fields = extractFields(data, claimedHash || null, sourceHash, settlementStatus);

    if (!playerName || !claimedHash) {
      return {
        verificationStatus: VERIFICATION_STATES.INCOMPLETE,
        settlementStatus,
        explanation: describeVerificationState(VERIFICATION_STATES.INCOMPLETE),
        digestChecked: false,
        digestMatched: false,
        recomputedHash: null,
        claimedHash: claimedHash || null,
        fields,
      };
    }

    // Recompute canonical SHA-256 when canonical_payload is attached
    if (data.canonical_payload && typeof data.canonical_payload === 'object') {
      const recomputedHash = await sha256Hex(canonicalJson(data.canonical_payload));
      const matched = recomputedHash === claimedHash;
      const status = matched ? VERIFICATION_STATES.VERIFIED : VERIFICATION_STATES.TAMPERED;
      return {
        verificationStatus: status,
        settlementStatus,
        explanation: describeVerificationState(status),
        digestChecked: true,
        digestMatched: matched,
        recomputedHash,
        claimedHash,
        fields,
      };
    }

    // Committed snapshot match (e.g. /r/:hash matched against committed immutable snapshot file)
    if (options.sourceKind === 'committed_snapshot' && options.committedHash) {
      const expected = stripShaPrefix(options.committedHash);
      const matched = isValidSha256(expected) && expected === claimedHash;
      const status = matched ? VERIFICATION_STATES.VERIFIED : VERIFICATION_STATES.TAMPERED;
      return {
        verificationStatus: status,
        settlementStatus,
        explanation: describeVerificationState(status),
        digestChecked: true,
        digestMatched: matched,
        recomputedHash: expected,
        claimedHash,
        fields,
      };
    }

    // Valid hash present from API without canonical_payload to independently recompute
    if (line === null && !data.market && !data.prop_type) {
      return {
        verificationStatus: VERIFICATION_STATES.INCOMPLETE,
        settlementStatus,
        explanation: describeVerificationState(VERIFICATION_STATES.INCOMPLETE),
        digestChecked: false,
        digestMatched: false,
        recomputedHash: null,
        claimedHash,
        fields,
      };
    }

    return {
      verificationStatus: VERIFICATION_STATES.UNVERIFIED,
      settlementStatus,
      explanation:
        'Record retrieved with a valid 64-hex receipt hash, but no canonical_payload was included for independent client-side digest recomputation.',
      digestChecked: false,
      digestMatched: false,
      recomputedHash: null,
      claimedHash,
      fields,
    };
  }

  function extractFields(data, claimedHash, sourceHash, settlementStatus) {
    const line = finiteOrNull(data.line);
    const closingLine = finiteOrNull(data.closing_line);
    const clvPct = finiteOrNull(data.clv_pct);
    const fairLine = finiteOrNull(data.fair_line);
    const edgePct = finiteOrNull(data.edge_pct);
    const fairProb = finiteOrNull(data.fair_prob);
    const impliedProb = finiteOrNull(data.implied_prob);
    return {
      receiptId: data.alert_id || data.receipt_id || data.snapshot_id || null,
      playerName: typeof data.player_name === 'string' && data.player_name.trim() ? data.player_name.trim() : null,
      team: typeof data.team === 'string' && data.team.trim() ? data.team.trim() : null,
      opponent: typeof data.opponent === 'string' && data.opponent.trim() ? data.opponent.trim() : null,
      market: data.market || data.prop_type || null,
      side: data.side ? String(data.side).toUpperCase() : null,
      line,
      lineText: formatNumber(line, 1),
      closingLine,
      closingLineText: formatNumber(closingLine, 1),
      clvPct,
      clvText: formatSignedPct(clvPct, 1),
      fairLine,
      fairLineText: formatNumber(fairLine, 1),
      edgePct,
      edgeText: formatSignedPct(edgePct, 1),
      fairProb,
      impliedProb,
      probsText:
        fairProb === null && impliedProb === null
          ? '—'
          : formatProbPct(fairProb) + ' / ' + formatProbPct(impliedProb),
      book: data.book || data.sportsbook || null,
      timestampUtc: data.created_at || data.observed_at || data.timestamp_utc || null,
      modelVersion: data.model_version || null,
      receiptHash: claimedHash,
      sourceHash,
      settlementStatus,
    };
  }

  return {
    VERIFICATION_STATES,
    SETTLEMENT_STATES,
    stripShaPrefix,
    isValidSha256,
    canonicalJson,
    sha256Hex,
    finiteOrNull,
    formatSignedPct,
    formatNumber,
    formatProbPct,
    normalizeSettlement,
    describeVerificationState,
    verifyReceiptRecord,
  };
});
