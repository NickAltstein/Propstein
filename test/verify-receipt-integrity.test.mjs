import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const V = require('../viewer/lib/receipt-verifier.js');

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');

test('Phase 1: viewer/verify.html contains zero hardcoded winning receipts or invented numbers', () => {
  const html = fs.readFileSync(path.join(ROOT, 'viewer/verify.html'), 'utf8');
  assert.doesNotMatch(html, /Giannis Antetokounmpo/i);
  assert.doesNotMatch(html, /\+5\.8%\s*CLV/i);
  assert.doesNotMatch(html, /GRADED\s*·\s*WON/i);
  assert.doesNotMatch(html, /d8a4f1082c47a98e/);
  assert.match(html, /data-verification-status="EMPTY"/);
  assert.match(html, /data-settlement-status="UNKNOWN"/);
});

test('Phase 1: numeric formatting preserves zero, rejects positive default on missing, and signs negative CLV', () => {
  assert.equal(V.formatSignedPct(null), '—');
  assert.equal(V.formatSignedPct(undefined), '—');
  assert.equal(V.formatSignedPct(''), '—');
  assert.equal(V.formatSignedPct(0), '0.0%');
  assert.equal(V.formatSignedPct(-0), '0.0%');
  assert.equal(V.formatSignedPct(5.8), '+5.8%');
  assert.equal(V.formatSignedPct(-2.3), '-2.3%');
  assert.doesNotMatch(V.formatSignedPct(-2.3), /^\+-/);
  assert.equal(V.formatNumber(0, 1), '0.0');
  assert.equal(V.formatNumber(null, 1), '—');
  assert.equal(V.formatProbPct(0), '0%');
  assert.equal(V.formatProbPct(null), '—');
});

test('Phase 1: settlement status never defaults missing results to WON and preserves LOST / PENDING / PUSH / VOID', () => {
  assert.equal(V.normalizeSettlement(undefined, undefined), 'UNKNOWN');
  assert.equal(V.normalizeSettlement(null, 'GRADED'), 'UNKNOWN');
  assert.equal(V.normalizeSettlement('LOST', 'GRADED'), 'LOST');
  assert.equal(V.normalizeSettlement('LOSS', 'GRADED'), 'LOST');
  assert.equal(V.normalizeSettlement(null, 'PENDING'), 'PENDING');
  assert.equal(V.normalizeSettlement('PENDING', 'PENDING'), 'PENDING');
  assert.equal(V.normalizeSettlement('PUSH', 'GRADED'), 'PUSH');
  assert.equal(V.normalizeSettlement('VOID', 'GRADED'), 'VOID');
  assert.equal(V.normalizeSettlement('WON', 'GRADED'), 'WON');
});

test('Phase 1: valid receipt with matching canonical SHA-256 verifies cleanly and preserves negative CLV & LOST', async () => {
  const canonicalPayload = {
    alert_id: 'alrt_loss_001',
    player_name: 'Sample Receiver',
    market: 'receiving_yards',
    side: 'OVER',
    line: 54.5,
    clv_pct: -2.4,
    result: 'LOST',
  };
  const digest = await V.sha256Hex(V.canonicalJson(canonicalPayload));
  const res = await V.verifyReceiptRecord({
    ...canonicalPayload,
    receipt_hash: digest,
    canonical_payload: canonicalPayload,
  });
  assert.equal(res.verificationStatus, 'VERIFIED');
  assert.equal(res.settlementStatus, 'LOST');
  assert.equal(res.digestChecked, true);
  assert.equal(res.digestMatched, true);
  assert.equal(res.fields.clvText, '-2.4%');
});

test('Phase 1: changed fixture content fails verification as TAMPERED', async () => {
  const canonicalPayload = {
    alert_id: 'alrt_tamper_001',
    player_name: 'Sample Receiver',
    line: 54.5,
    result: 'LOST',
  };
  const originalDigest = await V.sha256Hex(V.canonicalJson(canonicalPayload));
  const tamperedPayload = { ...canonicalPayload, result: 'WON' };
  const res = await V.verifyReceiptRecord({
    ...tamperedPayload,
    receipt_hash: originalDigest,
    canonical_payload: tamperedPayload,
  });
  assert.equal(res.verificationStatus, 'TAMPERED');
  assert.equal(res.digestChecked, true);
  assert.equal(res.digestMatched, false);
});

test('Phase 1: malformed hash -> INVALID; missing hash -> INCOMPLETE; zero CLV preserved', async () => {
  const badHash = await V.verifyReceiptRecord({
    player_name: 'Player A',
    line: 10.5,
    receipt_hash: 'not-a-sha256',
  });
  assert.equal(badHash.verificationStatus, 'INVALID');

  const missingHash = await V.verifyReceiptRecord({
    player_name: 'Player A',
    line: 10.5,
    clv_pct: 0,
    status: 'PENDING',
  });
  assert.equal(missingHash.verificationStatus, 'INCOMPLETE');
  assert.equal(missingHash.settlementStatus, 'PENDING');
  assert.equal(missingHash.fields.clvText, '0.0%');
});

test('Phase 1: committed snapshot verification succeeds only when hashes match', async () => {
  const hash = 'a'.repeat(64);
  const ok = await V.verifyReceiptRecord(
    { player_name: 'Puka Nacua', line: 74.5, receipt_hash: hash, status: 'PENDING' },
    { sourceKind: 'committed_snapshot', committedHash: hash },
  );
  assert.equal(ok.verificationStatus, 'VERIFIED');
  assert.equal(ok.settlementStatus, 'PENDING');

  const mismatch = await V.verifyReceiptRecord(
    { player_name: 'Puka Nacua', line: 74.5, receipt_hash: hash, status: 'PENDING' },
    { sourceKind: 'committed_snapshot', committedHash: 'b'.repeat(64) },
  );
  assert.equal(mismatch.verificationStatus, 'TAMPERED');
});
