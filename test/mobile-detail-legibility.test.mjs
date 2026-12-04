import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const root = path.resolve('viewer');
const chrome = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', chromium.executablePath()]
  .find((candidate) => candidate && fs.existsSync(candidate));

for (const width of [375, 390, 430]) {
test(`phone shows the full player name and readable range label (${width}px)`, { timeout: 30000 }, async (t) => {
  if (!chrome) return t.skip('Chrome/Chromium unavailable');
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://localhost').pathname;
    const file = path.resolve(root, `.${pathname === '/' ? '/index.html' : pathname}`);
    if (!file.startsWith(`${root}${path.sep}`) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
    res.writeHead(200, { 'Content-Type': { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png' }[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, executablePath: chrome });
  try {
    const page = await browser.newPage({ viewport: { width, height: 844 }, reducedMotion: 'reduce' });
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#cardView [data-scan-card]', { state: 'attached' });
    await page.locator('#cardView [data-scan-card][aria-label*="Amon-Ra"]').first().evaluate((el) => el.click());
    await page.waitForSelector('#detailDialog[open]');
    const title = await page.locator('#detailDialog .detail-title-name').evaluate((el) => ({
      text: el.textContent.trim(), width: el.clientWidth, contentWidth: el.scrollWidth,
    }));
    assert.match(title.text, /Amon-Ra St\. Brown/);
    assert.ok(title.width >= title.contentWidth, `Player name clips: ${JSON.stringify(title)}`);
    const range = await page.locator('.rf-stat small').filter({ hasText: '80% range' }).first().evaluate((el) => ({
      color: getComputedStyle(el).color,
      background: getComputedStyle(el.closest('.home-edge-card') || el.parentElement).backgroundColor,
    }));
    assert.equal(range.color, 'rgb(157, 163, 171)');
    await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
    assert.equal(await page.locator('.rf-stat small').filter({ hasText: '80% range' }).first().evaluate((el) => getComputedStyle(el).color), 'rgb(71, 85, 105)');
  } finally {
    await browser.close();
    server.close();
  }
});
}
