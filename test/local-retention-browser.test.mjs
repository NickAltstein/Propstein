import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const root = path.resolve('viewer');
const chrome = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', chromium.executablePath()]
  .find((candidate) => candidate && fs.existsSync(candidate));
const mime = { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png' };

test('local retention events follow a rendered first-session workflow', { timeout: 30000 }, async (t) => {
  if (!chrome) return t.skip('Chrome/Chromium unavailable');
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://localhost').pathname;
    const file = path.resolve(root, `.${pathname === '/' ? '/index.html' : pathname}`);
    if (!file.startsWith(`${root}${path.sep}`) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
    res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, executablePath: chrome });
  try {
    const page = await browser.newPage();
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'load' });
    await page.waitForFunction(() => window.__PROP_WIRE_READY__ && window.PropSteinLocalAnalytics?.read().visits === 1);
    const firstId = await page.locator('[data-testid="slate-card"][data-player-id]').first().getAttribute('data-player-id');
    assert.ok(firstId);
    await page.evaluate((id) => window.PropSteinTest.openDetail(id), firstId);
    assert.equal(await page.locator('#detailDialog').isVisible(), true);
    await page.evaluate(() => document.querySelector('#detailDialog').close());
    await page.evaluate(() => {
      const input = document.querySelector('#pickLine');
      input.value = String(Number(input.value || 50) + 0.5);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await page.evaluate((id) => window.PropSteinTest.openDetail(id), firstId);
    await page.locator('#modalWatchlistBtn').click();
    const result = await page.evaluate(() => window.PropSteinLocalAnalytics.read());
    assert.equal(result.first_session_completions, 1);
    assert.equal(result.visits, 1);
    assert.deepEqual(Object.keys(result).sort(), ['first_session_completions', 'last_visit_at', 'ledgers_created', 'return_visits', 'visits']);
    await page.locator('#ticketConfirmBtn').click();
    assert.equal(await page.evaluate(() => window.PropSteinLocalAnalytics.read().ledgers_created), 1);
    await page.evaluate(() => sessionStorage.removeItem('propstein_local_visit_v1'));
    await page.reload({ waitUntil: 'load' });
    await page.waitForFunction(() => window.PropSteinLocalAnalytics?.read().visits === 2);
    assert.equal(await page.evaluate(() => window.PropSteinLocalAnalytics.read().return_visits), 1);
  } finally {
    await browser.close();
    server.close();
  }
});
