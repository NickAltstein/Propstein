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

test('feed details count failed clauses and distinguish ladder offers', { timeout: 30000 }, async (t) => {
  if (!chrome) return t.skip('Chrome/Chromium unavailable');
  const feed = JSON.parse(fs.readFileSync(path.join(root, 'live_odds_feed.json'), 'utf8'));
  const marketQuotes = feed.quotes.filter((quote) => quote.market === 'receiving_yards');
  const failed = marketQuotes.filter((quote) => (quote.verification_clauses || []).some((clause) => clause.passed === false) || quote.verification_status === 'REJECTED');
  assert.ok(failed.length, 'fixture must contain failed verification clauses');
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
    await page.goto(`http://127.0.0.1:${server.address().port}/`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('#terminalFeedDetailsContent')?.textContent?.includes('quotes received'));
    const text = await page.locator('#terminalFeedDetailsContent').textContent();
    assert.match(text, new RegExp(`${marketQuotes.length} quotes received · 0 verified · ${failed.length} quotes with failed checks`));
    assert.doesNotMatch(text, /V[123]_|does_not_qualify|not_evaluable/);
    const ladder = marketQuotes.find((quote) => marketQuotes.some((other) => other !== quote && other.player_name === quote.player_name && other.line !== quote.line));
    assert.ok(ladder, 'fixture must include a ladder with distinct lines');
    const rows = await page.locator('#terminalFeedDetailsContent li').allTextContents();
    const samePlayer = rows.filter((row) => row.includes(ladder.player_name));
    assert.ok(samePlayer.length >= 2);
    assert.ok(samePlayer.some((row) => row.includes(Number(ladder.line).toFixed(1)) && row.includes('Polymarket') && /Over|Under/.test(row)));
    assert.ok(samePlayer.every((row) => row.includes('feed clob.polymarket.com')));
    const sourceLinks = await page.locator('#terminalFeedDetailsContent li a').count();
    assert.equal(sourceLinks, marketQuotes.length, 'every current offer has its own market source link');
    assert.match(await page.locator('#terminalFeedDetailsContent li a').first().getAttribute('href'), /^https:\/\/polymarket\.com\/market\//);
    assert.ok(new Set(samePlayer).size > 1, 'ladder rows must differ visibly');
  } finally {
    await browser.close();
    server.close();
  }
});
