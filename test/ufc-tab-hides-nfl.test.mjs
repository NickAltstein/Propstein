import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

// The UFC tab has no priced prop slate. It used to show "No current UFC slate"
// above the NFL Line Pricer, the NFL filter chips, the NFL player cards and the
// NFL price-feed status (snapshot strip, "Price check" line, header status),
// because showUfc() only swapped the Today schedule. This pins that the UFC tab
// shows none of those, and that switching back to NFL restores them unchanged.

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

// What the NFL-only board surfaces look like right now.
const surfaces = (page) => page.evaluate(() => {
  const shown = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  return {
    ufcActive: document.body.classList.contains('ufc-active'),
    schedule: document.querySelector('#todaySchedule')?.textContent.replace(/\s+/g, ' ') || '',
    pricer: shown(document.querySelector('#pickFlow')),
    board: shown(document.querySelector('#fullPlayerBoard')),
    exploreBtn: shown(document.querySelector('#explorePropsBtn')),
    chips: shown(document.querySelector('.pw-filterbar .terminal-board-controls')),
    feedStrip: shown(document.querySelector('#slateBoard > .terminal-snapshot-strip')),
    feedDetails: shown(document.querySelector('#terminalFeedDetails')),
    dataQualityBanner: shown(document.querySelector('#dataQualityBanner')),
    emptyHeadings: [...document.querySelectorAll('#todaySchedule h2, #todaySchedule h3')].filter((el) => shown(el) && el.textContent.trim() === 'No current UFC slate').length,
    priceCheck: shown(document.querySelector('#slateBoard > .trust-line')),
    quoteStatus: shown(document.querySelector('#terminalQuoteStatus')),
    visibleCards: [...document.querySelectorAll('[data-scan-card]')].filter(shown).length,
    renderedCards: document.querySelectorAll('#cardView [data-scan-card]').length,
  };
});

for (const { width, height, switcher } of [
  { width: 1280, height: 900, switcher: '#sportSwitcher' },
  { width: 375, height: 812, switcher: '#mobileSportSwitcher' },
  { width: 390, height: 844, switcher: '#mobileSportSwitcher' },
  { width: 430, height: 932, switcher: '#mobileSportSwitcher' },
]) {
  test(`UFC tab shows no NFL cards, Line Pricer or NFL chips, and NFL comes back unchanged (${width}px)`, async (t) => {
    const executablePath = findChrome();
    if (!executablePath) {
      t.skip('No local Chrome/Chromium executable available in this CI environment');
      return;
    }
    const server = await startServer();
    const origin = `http://127.0.0.1:${server.address().port}`;
    const browser = await chromium.launch({ executablePath, headless: true });
    try {
      const context = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', reducedMotion: 'reduce' });
      await context.route('**/*', (route) => (route.request().url().startsWith(origin) ? route.continue() : route.abort()));
      const page = await context.newPage();
      const pageErrors = [];
      page.on('pageerror', (err) => pageErrors.push(String(err)));
      await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded' });
      await page.waitForSelector('#cardView [data-scan-card]', { state: 'attached', timeout: 30000 });
      await page.waitForSelector(`${switcher} [data-sport="ufc"]`, { state: 'visible', timeout: 30000 });

      const nfl = await surfaces(page);
      assert.equal(nfl.ufcActive, false);
      assert.ok(nfl.renderedCards > 0, 'the NFL board renders player cards before switching');
      assert.equal(nfl.pricer, true, 'NFL shows the Line Pricer');
      assert.equal(nfl.board, true, 'NFL shows the player props board');
      assert.equal(nfl.chips, true, 'NFL shows its filter chips');
      assert.equal(nfl.feedStrip, true, 'NFL shows its price-feed strip');
      assert.equal(nfl.quoteStatus, true, 'NFL shows the header price status');

      await page.click(`${switcher} [data-sport="ufc"]`);
      await page.waitForFunction(() => document.body.classList.contains('ufc-active'));
      const ufc = await surfaces(page);
      assert.match(ufc.schedule, /No current UFC slate/);
      assert.equal(ufc.visibleCards, 0, 'no NFL player card is visible on the UFC tab');
      assert.equal(ufc.board, false, 'the player props board is hidden on the UFC tab');
      assert.equal(ufc.pricer, false, 'the NFL Line Pricer is hidden on the UFC tab');
      assert.equal(ufc.exploreBtn, false, 'the button that opens the NFL board is hidden on the UFC tab');
      assert.equal(ufc.chips, false, 'the NFL filter chips are hidden on the UFC tab');
      assert.equal(ufc.feedStrip, false, 'the NFL price-feed strip is hidden on the UFC tab');
      assert.equal(ufc.feedDetails, false, 'NFL feed details are hidden on the UFC tab');
      assert.equal(ufc.dataQualityBanner, false, 'the NFL data-quality banner is hidden on the UFC tab');
      assert.equal(ufc.emptyHeadings, 1, 'the UFC empty state has one heading');
      assert.equal(ufc.priceCheck, false, 'the NFL "Price check" line is hidden on the UFC tab');
      assert.equal(ufc.quoteStatus, false, 'the header NFL price status is hidden on the UFC tab');

      if (width < 768) {
        await page.waitForTimeout(550); // let the mobile header's scroll transition settle
        const geometry = await page.evaluate(() => ({
          scrollY: window.scrollY,
          headerBottom: document.querySelector('header').getBoundingClientRect().bottom,
          headingTop: document.querySelector('#todayScheduleTitle').getBoundingClientRect().top,
          leagueVisibility: getComputedStyle(document.querySelector('#mobileSportSwitcher')).visibility,
        }));
        assert.equal(geometry.scrollY, 0, 'UFC opens at the top of the page');
        assert.ok(geometry.headingTop >= geometry.headerBottom, 'UFC heading clears the fixed header');
        assert.equal(geometry.leagueVisibility, 'visible', 'league tabs remain available on UFC');
      }
      await page.waitForSelector(`${switcher} [data-sport="nfl"]`, { state: 'visible', timeout: 15000 });
      await page.click(`${switcher} [data-sport="nfl"]`);
      await page.waitForFunction(() => !document.body.classList.contains('ufc-active'));
      const back = await surfaces(page);
      assert.equal(back.pricer, true, 'the Line Pricer is back on NFL');
      assert.equal(back.board, true, 'the player props board is back on NFL');
      assert.equal(back.exploreBtn, nfl.exploreBtn, 'the explore button is as before');
      assert.equal(back.chips, true, 'the filter chips are back on NFL');
      assert.equal(back.feedStrip, nfl.feedStrip, 'the price-feed strip is as before');
      assert.equal(back.priceCheck, nfl.priceCheck, 'the "Price check" line is as before');
      assert.equal(back.quoteStatus, nfl.quoteStatus, 'the header price status is as before');
      assert.equal(back.renderedCards, nfl.renderedCards, 'the same NFL cards are rendered after switching back');
      assert.deepEqual(pageErrors, []);
    } finally {
      await browser.close();
      server.close();
    }
  });
}
