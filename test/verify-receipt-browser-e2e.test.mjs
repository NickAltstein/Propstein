import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const V = require('../viewer/lib/receipt-verifier.js');
const { chromium } = require('playwright-core');

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');
const VIEWER = path.join(ROOT, 'viewer');

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.jsonl': 'application/x-ndjson; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.webmanifest': 'application/manifest+json',
};

async function startServer() {
  const validLostPayload = {
    alert_id: 'alrt_loss_e2e',
    player_name: 'Sample Receiver',
    market: 'receiving_yards',
    side: 'OVER',
    line: 64.5,
    closing_line: 62.5,
    fair_line: 71.2,
    prob_edge: 0.115,
    p_model: 0.64,
    p_market: 0.525,
    clv_pct: -2.4,
    result: 'LOST',
    status: 'GRADED',
    model_version: 'nfl-rec-v2.1',
    created_at: '2026-11-30T17:15:00Z',
  };
  const validLostHash = await V.sha256Hex(V.canonicalJson(validLostPayload));

  const validZeroPayload = {
    alert_id: 'alrt_zero_e2e',
    player_name: 'Zero CLV Player',
    market: 'receptions',
    side: 'UNDER',
    line: 4.5,
    closing_line: 4.5,
    fair_line: 3.9,
    prob_edge: 0.105,
    p_model: 0.61,
    p_market: 0.505,
    clv_pct: 0.0,
    result: null,
    status: 'PENDING',
    model_version: 'nfl-rec-v2.1',
    created_at: '2026-11-30T17:20:00Z',
  };
  const validZeroHash = await V.sha256Hex(V.canonicalJson(validZeroPayload));

  const tamperedPayload = { ...validLostPayload, alert_id: 'alrt_tampered_e2e', result: 'WON' };

  const fixtures = {
    alrt_loss_e2e: {
      status: 200,
      body: { ...validLostPayload, receipt_hash: validLostHash, canonical_payload: validLostPayload },
    },
    alrt_zero_e2e: {
      status: 200,
      body: { ...validZeroPayload, receipt_hash: validZeroHash, canonical_payload: validZeroPayload },
    },
    alrt_tampered_e2e: {
      status: 200,
      body: { ...tamperedPayload, receipt_hash: validLostHash, canonical_payload: tamperedPayload },
    },
    alrt_timeout_e2e: {
      status: 503,
      body: { detail: 'upstream ledger unavailable' },
    },
  };

  const server = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://127.0.0.1');
    const pathname = u.pathname;

    if (pathname.startsWith('/api/sniper/receipt/')) {
      const id = decodeURIComponent(pathname.slice('/api/sniper/receipt/'.length));
      const fx = fixtures[id];
      if (!fx) {
        res.writeHead(404, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ detail: 'Receipt not found' }));
        return;
      }
      res.writeHead(fx.status, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(fx.body));
      return;
    }

    // Mirror vercel.json rewrites
    let relPath = pathname;
    if (pathname === '/precommit' || pathname === '/precommit/') {
      relPath = '/precommit/index.html';
    } else if (pathname === '/verify' || pathname === '/verify/' || pathname.startsWith('/verify/')) {
      relPath = '/verify.html';
    } else if (pathname.startsWith('/r/') && !pathname.includes('.')) {
      relPath = '/r/index.html';
    } else if (pathname === '/') {
      relPath = '/index.html';
    }

    const filePath = path.join(VIEWER, relPath);
    if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
      res.writeHead(404);
      res.end('Not found');
      return;
    }
    const ext = path.extname(filePath);
    res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
    fs.createReadStream(filePath).pipe(res);
  });

  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address();
  return { server, baseUrl: `http://127.0.0.1:${port}` };
}

test('Phase 3.5 E2E: /verify/, /verify/{id}, /verify/?id=, /r/{hash}, /precommit/ and failure states in Chromium', async () => {
  const { server, baseUrl } = await startServer();
  let browser;
  try {
    const exe = [
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      chromium.executablePath(),
    ].find((p) => p && fs.existsSync(p));
    browser = await chromium.launch({ headless: true, ...(exe ? { executablePath: exe } : {}) });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    // 1. /verify/ renders EMPTY with zero hardcoded winners
    await page.goto(`${baseUrl}/verify/`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'EMPTY', null, { timeout: 5000 });
    assert.equal(await page.getAttribute('#receiptCard', 'data-settlement-status'), 'UNKNOWN');
    const bodyText = await page.textContent('body');
    assert.doesNotMatch(bodyText, /Giannis Antetokounmpo/i);

    // 2. /verify/alrt_loss_e2e renders VERIFIED + LOST + -2.4% CLV
    await page.goto(`${baseUrl}/verify/alrt_loss_e2e`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'VERIFIED', null, { timeout: 5000 });
    assert.equal(await page.getAttribute('#receiptCard', 'data-settlement-status'), 'LOST');
    assert.equal((await page.textContent('#receiptClvVal')).trim(), '-2.4%');

    // 3. /verify/?id=alrt_zero_e2e renders VERIFIED + PENDING + 0.0% CLV
    await page.goto(`${baseUrl}/verify/?id=alrt_zero_e2e`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'VERIFIED', null, { timeout: 5000 });
    assert.equal(await page.getAttribute('#receiptCard', 'data-settlement-status'), 'PENDING');
    assert.equal((await page.textContent('#receiptClvVal')).trim(), '0.0%');

    // 4. Tampered payload renders TAMPERED
    await page.goto(`${baseUrl}/verify/alrt_tampered_e2e`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'TAMPERED', null, { timeout: 5000 });

    // 5. Missing receipt renders NOT_FOUND
    await page.goto(`${baseUrl}/verify/alrt_does_not_exist`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'NOT_FOUND', null, { timeout: 5000 });

    // 6. 503 upstream failure renders UNAVAILABLE
    await page.goto(`${baseUrl}/verify/alrt_timeout_e2e`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'UNAVAILABLE', null, { timeout: 5000 });

    // 7. Invalid identifier renders INVALID
    await page.goto(`${baseUrl}/verify/?id=${encodeURIComponent('bad id!@#$')}`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'INVALID', null, { timeout: 5000 });

    // 8. /precommit/ loads cleanly with zero page errors
    const errors = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await page.goto(`${baseUrl}/precommit/`, { waitUntil: 'domcontentloaded' });
    assert.equal(errors.length, 0, `Unexpected errors on /precommit/: ${errors.join('; ')}`);

    // 9. /r/{hash} loads cleanly with zero page errors
    await page.goto(`${baseUrl}/r/0000000000000000`, { waitUntil: 'domcontentloaded' });
    assert.equal(errors.length, 0, `Unexpected errors on /r/: ${errors.join('; ')}`);
  } finally {
    if (browser) await browser.close();
    server.close();
  }
});
