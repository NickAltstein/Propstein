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

test('sport tabs never show NFL player rows under UFC or MLB empty states', { timeout: 30000 }, async (t) => {
  if (!chrome) return t.skip('Chrome/Chromium unavailable');
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://localhost').pathname;
    const file = path.resolve(root, `.${pathname === '/' ? '/index.html' : pathname}`);
    if (!file.startsWith(`${root}${path.sep}`) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ headless: true, executablePath: chrome });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'domcontentloaded' });
    await page.locator('#mobileSportSwitcher [data-sport="nfl"]').waitFor();
    for (const sport of ['ufc', 'mlb']) {
      await page.locator(`#mobileSportSwitcher [data-sport="${sport}"]`).click();
      await page.waitForFunction((id) => document.body.classList.contains(id === 'ufc' ? 'ufc-active' : 'coming-soon-active'), sport);
      const visibleText = await page.locator('body').innerText();
      assert.doesNotMatch(visibleText, /Jaxon Smith-Njigba|CeeDee Lamb|Amon-Ra St\. Brown/);
      assert.equal(await page.locator('#fullPlayerBoard').isVisible(), false);
      assert.equal(await page.locator('#mobileFilterStrip').isVisible(), false);
      assert.match(visibleText, sport === 'ufc' ? /No current UFC slate/ : /MLB coming soon/);
    }
    await page.locator('#mobileSportSwitcher [data-sport="nfl"]').click();
    await page.waitForFunction(() => !document.body.classList.contains('ufc-active') && !document.body.classList.contains('coming-soon-active'));
    assert.equal(await page.locator('#homeEdgePreview').isVisible(), true);
    await page.evaluate(() => localStorage.setItem('propwire_active_sport', 'nba'));
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#mobileSportSwitcher [data-sport="nba"]').waitFor();
    assert.doesNotMatch(await page.locator('body').innerText(), /Jaxon Smith-Njigba|CeeDee Lamb|Amon-Ra St\. Brown/);
  } finally {
    await browser.close();
    server.close();
  }
});
