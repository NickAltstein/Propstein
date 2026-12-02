import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

// Phone header: the league tab strip and the MODE chip well used to overlap by up
// to 5px at 375-768px (52px + 44px rows holding two 50px wells). This pins that
// each row holds its contents and the two never overlap, that the compact
// (scrolled) bar still hides the league strip, and that at full scroll the last
// visible content clears the fixed bottom bar. Text inside a collapsed <details>
// is not shown, so it is not counted (Chrome still gives it a layout box).

const VIEWER_DIR = path.resolve('viewer');
const PINNED_ODDS = path.resolve('test', 'fixtures', 'live_odds_feed_w7_pinned.json');
const MIME = {
  '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css',
  '.json': 'application/json', '.png': 'image/png', '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon', '.webmanifest': 'application/manifest+json',
};

function findChrome() {
  const candidates = [
    process.env.CHROME_PATH,
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/opt/pw-browsers/chromium',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium-browser',
    '/usr/bin/chromium',
  ].filter(Boolean);
  return candidates.find((p) => fs.existsSync(p) && fs.statSync(p).isFile()) || null;
}

function startServer() {
  const server = http.createServer((req, res) => {
    let urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
    if (urlPath.endsWith('/')) urlPath += 'index.html';
    // Fixture data only: the committed live odds feed changes with every refresh.
    const file = urlPath === '/live_odds_feed.json' ? PINNED_ODDS : path.join(VIEWER_DIR, urlPath);
    if (!file.startsWith(VIEWER_DIR) && file !== PINNED_ODDS) { res.writeHead(403); res.end(); return; }
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'content-type': MIME[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server)));
}

const header = (page) => page.evaluate(() => {
  const box = (sel) => {
    const el = document.querySelector(sel);
    if (!el || getComputedStyle(el).display === 'none') return null;
    const r = el.getBoundingClientRect();
    return r.height ? { top: r.top, bottom: r.bottom } : null;
  };
  return {
    nav: box('.pw-filterbar .mobile-league-nav'),
    tabs: box('#mobileSportSwitcher'),
    chipRow: box('.pw-filterbar .terminal-board-controls'),
    modeChips: box('.chip-segment-group[data-eyebrow="MODE"]'),
  };
});

const lastVisibleTextBottom = (page) => page.evaluate(() => {
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  const inClosedDetails = (el) => {
    for (let d = el.closest('details'); d; d = d.parentElement && d.parentElement.closest('details')) {
      if (!d.open && !el.closest('summary')) return true;
    }
    return false;
  };
  let bottom = 0;
  const walker = document.createTreeWalker(document.querySelector('#slateBoard'), NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim()) continue;
    const el = node.parentElement;
    if (!shown(el) || inClosedDetails(el)) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    if (r.height) bottom = Math.max(bottom, r.bottom);
  }
  const bar = document.querySelector('.mobile-bottom-nav');
  const barShown = bar && shown(bar);
  return { bottom, barTop: barShown ? bar.getBoundingClientRect().top : null };
});

for (const width of [375, 390, 430, 768]) {
  test(`phone header rows do not overlap and content clears the bottom bar (${width}px)`, async (t) => {
    const executablePath = findChrome();
    if (!executablePath) {
      t.skip('No local Chrome/Chromium executable available in this CI environment');
      return;
    }
    const server = await startServer();
    const origin = `http://127.0.0.1:${server.address().port}`;
    const browser = await chromium.launch({ executablePath, headless: true });
    try {
      const context = await browser.newContext({ viewport: { width, height: 844 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
      await context.route('**/*', (route) => (route.request().url().startsWith(origin) ? route.continue() : route.abort()));
      const page = await context.newPage();
      await page.goto(`${origin}/`, { waitUntil: 'load' });
      await page.waitForSelector('#cardView [data-scan-card]', { state: 'attached', timeout: 30000 });
      await page.waitForSelector('#mobileSportSwitcher .sport-switch-btn', { state: 'visible', timeout: 30000 });

      const top = await header(page);
      assert.ok(top.nav && top.tabs && top.chipRow && top.modeChips, `${width}px: header rows render`);
      assert.ok(top.tabs.bottom <= top.nav.bottom + 0.5, `${width}px: league tabs (${top.tabs.bottom}) spill out of their row (${top.nav.bottom})`);
      assert.ok(top.modeChips.top >= top.chipRow.top - 0.5 && top.modeChips.bottom <= top.chipRow.bottom + 0.5,
        `${width}px: mode chips (${top.modeChips.top}-${top.modeChips.bottom}) spill out of their row (${top.chipRow.top}-${top.chipRow.bottom})`);
      assert.ok(top.tabs.bottom <= top.modeChips.top + 0.5, `${width}px: league tabs (${top.tabs.bottom}) overlap the mode chips (${top.modeChips.top})`);

      await page.evaluate(() => { document.scrollingElement.style.scrollBehavior = 'auto'; window.scrollTo(0, 900); });
      await page.waitForFunction(() => document.querySelector('.terminal-scrolled'));
      const scrolled = await header(page);
      assert.equal(scrolled.nav, null, `${width}px: the compact bar hides the league strip`);

      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await page.waitForTimeout(300);
      const end = await lastVisibleTextBottom(page);
      assert.ok(end.barTop !== null, `${width}px: the bottom bar is shown`);
      assert.ok(end.bottom > 0 && end.bottom <= end.barTop, `${width}px: last visible content (${end.bottom}) sits under the bottom bar (${end.barTop})`);
    } finally {
      await browser.close();
      server.close();
    }
  });
}
