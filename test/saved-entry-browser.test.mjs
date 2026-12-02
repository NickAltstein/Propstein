import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const root = path.resolve('viewer');
const chrome = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', chromium.executablePath()]
  .find((candidate) => candidate && fs.existsSync(candidate));

test('saved players are one tap away and saved states explain their contents', { timeout: 30000 }, async (t) => {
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
    for (const width of [375, 390, 430]) {
      const page = await browser.newPage({ viewport: { width, height: 844 } });
      await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'load' });
      await page.waitForFunction(() => window.__PROP_WIRE_READY__);
      const saved = page.locator('#headerSavedBtn');
      const savedLayout = await saved.evaluate((element) => ({ display: getComputedStyle(element).display, parent: getComputedStyle(element.parentElement).display, rect: element.getBoundingClientRect().toJSON() }));
      assert.equal(await saved.isVisible(), true, JSON.stringify(savedLayout));
      const overlaps = await page.evaluate(() => {
        const savedBox = document.querySelector('#headerSavedBtn').getBoundingClientRect();
        return ['headerSearchTrigger', 'terminalQuoteStatus', 'frontMenuBtn'].filter((id) => {
          const box = document.getElementById(id)?.getBoundingClientRect();
          return box && box.width && box.height && savedBox.left < box.right && savedBox.right > box.left;
        });
      });
      assert.deepEqual(overlaps, [], `${width}px header overlap`);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `${width}px overflow`);
      await saved.click();
      assert.equal(await saved.getAttribute('aria-pressed'), 'true');
      assert.match(await page.locator('#emptyState').textContent(), /Star a player to keep their model projection and available quote/);
      await page.locator('#bottomNavLedger').evaluate((button) => button.click());
      assert.equal(await page.locator('#portfolioDialog').evaluate((dialog) => dialog.open), true);
      assert.match(await page.locator('#portfolioContent').textContent(), /Auto-grading off/);
      assert.match(await page.locator('#portfolioContent').textContent(), /No tickets recorded yet/);
      await page.close();
    }
  } finally {
    await browser.close();
    server.close();
  }
});
