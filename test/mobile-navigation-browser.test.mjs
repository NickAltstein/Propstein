import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const root = path.resolve('viewer');
const chrome = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', chromium.executablePath()]
  .find((candidate) => candidate && fs.existsSync(candidate));

test('mobile navigation exposes four destinations before anything is saved', { timeout: 30000 }, async (t) => {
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
    await page.waitForFunction(() => document.querySelector('#bottomNavSearch')?.getBoundingClientRect().width > 0);
    assert.deepEqual(await page.locator('.mobile-bottom-nav .bottom-nav-item:visible span:first-of-type').allTextContents(), ['Slate', 'Search', 'Ledger', 'Audit']);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.locator('#bottomNavSearch').click();
    assert.equal(await page.locator('#terminalSearchDialog').evaluate((dialog) => dialog.open), true);
    await page.locator('#terminalSearchClose').click();
    await page.locator('#bottomNavLedger').click();
    assert.equal(await page.locator('#portfolioDialog').evaluate((dialog) => dialog.open), true);
  } finally {
    await browser.close();
    server.close();
  }
});
