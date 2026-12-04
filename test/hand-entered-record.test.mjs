import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

// The eight-row record from October 2026 was entered by hand; 7 of its 8 closes
// are the settle_ledger -115 default and every row used the normal-distribution
// line shift. Owner decision (docs/design/clv-audit-report-fix.md, 2026-12-03):
// label it, show each pick and its outcome only, and keep the original file
// byte-identical at an unlinked archive path so its root and receipts still verify.

const LABEL = 'Hand-entered record from October 2026. Not graded under AMEND-003; closing prices are unverified.';
const ORIGINAL_SHA256 = '17e26f333c7bb582f9dcf16b878b77eb5a4f739c7c1eddf8d6c94e1616c83e52';
const ORIGINAL_ROOT = '178e29974bf8748c';
const ARCHIVE = 'archive/clv_audit_report_2026-10-22.json';

// Fields that carry a CLV, beat-close, P&L, ROI, win-rate or tally claim, or the
// prices those claims were computed from.
const CLAIM_FIELD = /(clv|beat_close|pnl|roi|win_rate|record_str|graded|staked|stake|odds|close_|devig)/i;

const read = (p) => fs.readFileSync(p, 'utf8');
const json = (p) => JSON.parse(read(p));

test('the original report is archived byte-identical, so its root and receipts still verify', () => {
  for (const dir of ['viewer', 'public']) {
    const bytes = fs.readFileSync(path.join(dir, ARCHIVE));
    assert.equal(crypto.createHash('sha256').update(bytes).digest('hex'), ORIGINAL_SHA256, `${dir}/${ARCHIVE} changed`);
  }
  const original = json(path.join('viewer', ARCHIVE));
  assert.equal(original.ledger_root_hash, ORIGINAL_ROOT);
  assert.equal(original.records.length, 8);
});

test('the public JSON carries the label and outcomes only, with no graded or CLV claim', () => {
  const original = json(path.join('viewer', ARCHIVE));
  for (const file of ['viewer/clv_audit_report.json', 'public/clv_audit_report.json']) {
    const report = json(file);
    assert.equal(report.label, LABEL, `${file}: label`);
    assert.equal(report.hand_entered, true);
    assert.equal(report.graded_under_amend_003, false);
    assert.equal(report.closing_prices_verified, false);
    assert.equal(report.original_ledger_root_hash, ORIGINAL_ROOT);
    for (const key of Object.keys(report)) {
      if (key === 'graded_under_amend_003') continue;
      assert.doesNotMatch(key, CLAIM_FIELD, `${file}: headline field ${key}`);
    }
    assert.equal(report.records.length, original.records.length);
    report.records.forEach((row, i) => {
      for (const key of Object.keys(row)) assert.doesNotMatch(key, CLAIM_FIELD, `${file}: row field ${key}`);
      for (const key of ['player', 'market', 'side', 'line', 'outcome']) {
        assert.equal(row[key], original.records[i][key], `${file}: row ${i + 1} ${key}`);
      }
    });
  }
  assert.equal(read('viewer/clv_audit_report.json'), read('public/clv_audit_report.json'));
});

test('the Performance page shows the label and no graded or CLV claim from these rows', () => {
  const html = read('viewer/performance/index.html');
  const start = html.indexOf('<h2>Hand-entered record');
  assert.ok(start > 0, 'hand-entered section missing');
  const section = html.slice(start, html.indexOf('</section>', start));
  assert.ok(section.includes(LABEL));
  assert.doesNotMatch(html, /graded ledger/i);
  assert.doesNotMatch(section, /\bgraded\b(?! under AMEND-003)/i);
  assert.doesNotMatch(section, /<th>(Odds|Close|CLV|Net)<\/th>/);
  assert.doesNotMatch(section, /beat[ -]close|\bCLV\b|\bROI\b|P&amp;L|\bP&L\b/i);
  const original = json(path.join('viewer', ARCHIVE));
  for (const row of original.records) {
    assert.ok(!section.includes(`${row.clv_prob_pct}%`), `CLV value shown for ${row.player}`);
    assert.ok(!section.includes(`${row.close_line} (${row.close_odds})`), `close price shown for ${row.player}`);
  }
  assert.ok(!html.includes(original.record_str), 'win-loss tally shown');
  assert.ok(!html.includes(`${original.realized_roi_pct}%`), 'ROI shown');
});

test('the audit gallery and its cards carry the label and no graded or beat-close claim', () => {
  const gallery = read('viewer/share/audit/index.html');
  assert.ok(gallery.includes(LABEL));
  assert.doesNotMatch(gallery, /\bgraded\b(?! under AMEND-003)|beat[ -]close|graded ledger/i);
  const manifest = json('viewer/share/audit/manifest.json');
  assert.equal(manifest.source, 'viewer/clv_audit_report.json');
  assert.equal(manifest.record_count, 8);

  // The card text is drawn into PNGs, so pin the generator's hand-entered branches.
  const generator = read('scripts/generate_audit_cards.mjs');
  const summary = generator.slice(generator.indexOf("frame(handEntered ? ["), generator.indexOf("].join('') : ["));
  assert.ok(summary.includes('handLabel'), 'summary card must carry the label');
  assert.doesNotMatch(summary, /Graded|Beat close|line delta/);
  const card = generator.slice(generator.indexOf('handEntered\n      ? text('), generator.indexOf(": text(80,305,`Close delta"));
  assert.ok(card.includes('handLabel'), 'result cards must carry the label');
  assert.doesNotMatch(card, /Close delta/);
});

test('nothing on the site links to the archived file as results', () => {
  const pages = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, entry.name);
      if (entry.isDirectory()) { if (entry.name !== 'archive') walk(p); }
      else if (/\.html$/.test(entry.name)) pages.push(p);
    }
  };
  walk('viewer');
  for (const page of pages) {
    assert.doesNotMatch(read(page), /href=["'][^"']*archive\/clv_audit_report/i, `${page} links to the archive`);
  }
});
