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

test('mobile league chips clear the tab strip and final content clears bottom nav', { timeout: 40000 }, async (t) => {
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
    for (const width of [375, 390, 430]) {
      const page = await browser.newPage({ viewport: { width, height: 844 } });
      await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'load' });
      await page.locator('#mobileSportSwitcher .sport-switch-btn').first().waitFor();
      await page.waitForFunction(() => document.body.classList.contains('terminal-ui'));
      const measure = () => page.evaluate(() => {
        const rect = (selector) => document.querySelector(selector).getBoundingClientRect();
        const league = document.querySelector('.mobile-league-nav');
        const main = document.querySelector('#slateBoard');
        const last = [...main.children].filter((element) => getComputedStyle(element).display !== 'none').at(-1);
        return {
          leagueVisible: getComputedStyle(league).display !== 'none',
          leagueBottom: rect('.mobile-league-nav').bottom,
          chipTop: rect('.chip-segment-group[data-eyebrow="MODE"]').top,
          barTop: rect('.mobile-bottom-nav').top,
          barHeight: rect('.mobile-bottom-nav').height,
          lastBottom: last.getBoundingClientRect().bottom,
          bottomPadding: parseFloat(getComputedStyle(main).paddingBottom),
        };
      });
      const top = await measure();
      assert.ok(top.leagueVisible && top.leagueBottom <= top.chipTop, `${width}px top: tabs overlap mode chips`);
      await page.evaluate(() => window.scrollTo(0, 600));
      await page.waitForTimeout(100);
      const mid = await measure();
      assert.ok(!mid.leagueVisible || mid.leagueBottom <= mid.chipTop, `${width}px mid-scroll: tabs overlap mode chips`);
      assert.ok(mid.bottomPadding >= mid.barHeight, `${width}px: insufficient bottom safe-area padding`);
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await page.waitForTimeout(100);
      const end = await measure();
      assert.ok(end.lastBottom <= end.barTop, `${width}px: final content hidden by bottom nav`);
      t.diagnostic(`${width}px: top clearance ${(top.chipTop - top.leagueBottom).toFixed(1)}px; end clearance ${(end.barTop - end.lastBottom).toFixed(1)}px`);
      await page.close();
    }
  } finally {
    await browser.close();
    server.close();
  }
});
