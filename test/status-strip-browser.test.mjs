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

test('status strip shows the public gate and opens the full briefing', { timeout: 30000 }, async (t) => {
  if (!chrome) return t.skip('Chrome/Chromium unavailable');
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://localhost').pathname;
    const file = path.resolve(root, `.${pathname === '/' ? '/index.html' : pathname === '/performance/' ? '/performance/index.html' : pathname}`);
    if (!file.startsWith(`${root}${path.sep}`) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
    res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, executablePath: chrome });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'load' });
    await page.waitForFunction(() => document.querySelector('#stripGateStatus')?.textContent?.includes('0/600'));
    assert.equal(await page.locator('#terminalStatusStrip').isVisible(), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, '390px status strip overflows the viewport');
    assert.match(await page.locator('#stripFeedStatus').textContent(), /Polymarket|Unavailable|Blocked|Snapshot/);
    assert.match(await page.locator('#stripVerifiedCount').textContent(), /Verified opportunities: 0/);
    assert.match(await page.locator('#stripGateStatus').textContent(), /0\/600 · mean CLV: —/);
    assert.equal(await page.locator('#firstRunBriefing').isVisible(), false);
    await page.locator('#stripBriefingBtn').click();
    assert.equal(await page.locator('#firstRunBriefing').isVisible(), true);
    await page.locator('#dismissBriefingBtn').click();
    await page.locator('#stripDismissBtn').click();
    assert.equal(await page.locator('#terminalStatusStrip').isVisible(), false);
  } finally {
    await browser.close();
    server.close();
  }
});
