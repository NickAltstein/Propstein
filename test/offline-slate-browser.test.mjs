import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const root = path.resolve('viewer');
const chrome = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', chromium.executablePath()]
  .find((candidate) => candidate && fs.existsSync(candidate));

test('reopened offline slate shows cached timestamp without live quotes', { timeout: 60000 }, async (t) => {
  if (!chrome) return t.skip('Chrome/Chromium unavailable');
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://localhost').pathname;
    // Pin the built-in W7 registry, same as the parity harness. The live
    // slate-index now marks W7 historical, and historical slates are not
    // written to the offline cache.
    if (pathname === '/feeds/slate-index.json') return res.writeHead(404).end();
    const file = path.resolve(root, `.${pathname === '/' ? '/index.html' : pathname}`);
    if (!file.startsWith(`${root}${path.sep}`) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
    const type = { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml' }[path.extname(file)];
    res.writeHead(200, { 'Content-Type': type || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, executablePath: chrome });
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: 'allow' });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('requestfailed', (request) => errors.push(`${request.url()}: ${request.failure()?.errorText}`));
    const url = `http://127.0.0.1:${server.address().port}/`;
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => window.__PROP_WIRE_READY__ && localStorage.getItem('propstein_last_viewed_slate_v1'));
    const saved = JSON.parse(await page.evaluate(() => localStorage.getItem('propstein_last_viewed_slate_v1')));
    assert.ok(saved.rows.length > 0);
    await page.evaluate(() => navigator.serviceWorker.ready);
    await context.setOffline(true);
    // Service-worker fetches can still reach a local origin after
    // context.setOffline(), so drop the server to make the origin unreachable.
    await new Promise((resolve) => server.close(resolve));
    await page.reload({ waitUntil: 'load' });
    await page.waitForFunction(() => window.__PROP_WIRE_READY__ && document.querySelector('#offlineSlateNotice')?.hidden === false, null, { timeout: 15000 }).catch(async (error) => {
      const details = await page.evaluate(async () => ({ ready: window.__PROP_WIRE_READY__, online: navigator.onLine, notice: document.querySelector('#offlineSlateNotice')?.textContent, hidden: document.querySelector('#offlineSlateNotice')?.hidden, key: window.__PROP_WIRE_STATE__?.slateKey, cached: localStorage.getItem('propstein_last_viewed_slate_v1')?.length, cache: await caches.keys() }));
      throw new Error(`${error.message}: ${JSON.stringify(details)}; errors: ${errors.slice(-12).join(' | ')}`);
    });
    assert.match(await page.locator('#offlineSlateNotice').textContent(), /Offline saved slate · Last updated .* · Research only\. Live prices unavailable\./);
    assert.equal(await page.evaluate(() => window.__PROP_WIRE_STATE__.odds.quotes.length), 0);
    assert.equal(await page.evaluate(() => window.__PROP_WIRE_STATE__.slate.length), saved.rows.filter((row) => row.context_status !== 'CONTEXT_MISSING' && !String(row.excl_reason || '').trim()).length);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  } finally {
    await browser.close();
    server.close();
  }
});
