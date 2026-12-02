import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const root = path.resolve('viewer');
const chrome = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', chromium.executablePath()]
  .find((candidate) => candidate && fs.existsSync(candidate));

test('quote ages carry a numeric age and color state in cards and player detail', { timeout: 30000 }, async (t) => {
  if (!chrome) return t.skip('Chrome/Chromium unavailable');
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://localhost').pathname;
    const file = path.resolve(root, `.${pathname === '/' ? '/index.html' : pathname}`);
    if (!file.startsWith(`${root}${path.sep}`) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
    const type = { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.json': 'application/json' }[path.extname(file)];
    res.writeHead(200, { 'Content-Type': type || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, executablePath: chrome });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'load' });
    await page.waitForFunction(() => window.__PROP_WIRE_READY__);
    const cardAge = page.locator('#cardView .quote-age').first();
    assert.ok(await cardAge.count(), 'no quote age rendered in player cards');
    assert.match(await cardAge.textContent(), /\d+[mh] ago|Quote time unknown/);
    assert.match(await cardAge.getAttribute('data-quote-age-state'), /^(fresh|aging|stale|unknown)$/);
    const card = cardAge.locator('xpath=ancestor::article[@data-player-id][1]');
    await card.click();
    const detailAge = page.locator('#detailContent .quote-age').first();
    assert.ok(await detailAge.count(), 'no colored quote age in player detail');
    assert.match(await detailAge.textContent(), /\d+[mh] ago|Quote time unknown/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    const desktop = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    await desktop.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'load' });
    await desktop.waitForFunction(() => window.__PROP_WIRE_READY__);
    await desktop.locator('.view-switch [data-view="table"]').click();
    const rowAge = desktop.locator('#slateRows .quote-age').first();
    assert.ok(await rowAge.count(), 'no quote age rendered in player rows');
    assert.match(await rowAge.textContent(), /\d+[mh] ago|Quote time unknown/);
    assert.match(await rowAge.getAttribute('data-quote-age-state'), /^(fresh|aging|stale|unknown)$/);
  } finally {
    await browser.close();
    server.close();
  }
});
