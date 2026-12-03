import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const root = path.resolve('viewer');
const chrome = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', chromium.executablePath()]
  .find((candidate) => candidate && fs.existsSync(candidate));
const mime = { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png' };

test('phone has a one-tap pricer and three visible model previews', { timeout: 30000 }, async (t) => {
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
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce' });
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#homeEdgeList [data-rf-card]', { state: 'attached' });
    assert.equal(await page.locator('#homePriceLineBtn').isVisible(), true);
    assert.equal(await page.locator('#homeEdgeOpenBoard').isVisible(), true);
    assert.equal(await page.locator('#homeEdgeList [data-rf-card]:visible').count(), 3);
    await page.locator('#homePriceLineBtn').click();
    await page.waitForFunction(() => {
      const rect = document.querySelector('#pickFlow').getBoundingClientRect();
      return rect.top >= 0 && rect.top < innerHeight / 2;
    });
    assert.equal(await page.locator('#pickFlow').isVisible(), true);
    await page.locator('#homeEdgeOpenBoard').click();
    assert.equal(await page.locator('#fullPlayerBoard').isVisible(), true);
  } finally {
    await browser.close();
    server.close();
  }
});
