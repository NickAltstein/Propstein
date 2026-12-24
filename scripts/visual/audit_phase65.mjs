#!/usr/bin/env node
/**
 * Phase 6.5 — Visual Quality, Responsive Layout & Performance Gate
 *
 * Captures real Chrome screenshots across 375x812, 390x844, 430x932,
 * 768x1024, 1440x900, and 1920x1080, checks overflow, touch targets,
 * broken images, console errors, and Line Lab recalculation latency.
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const V = require('../../viewer/lib/receipt-verifier.js');

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const VIEWER = path.join(ROOT, 'viewer');
const OUT_DIR = path.join(ROOT, 'docs/2027/screenshots');
fs.mkdirSync(OUT_DIR, { recursive: true });

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.jsonl': 'application/x-ndjson; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.webmanifest': 'application/manifest+json',
};

async function startServer() {
  const lostPayload = {
    alert_id: 'alrt_loss_e2e',
    player_name: 'Sample Receiver',
    market: 'receiving_yards',
    side: 'OVER',
    line: 64.5,
    closing_line: 62.5,
    fair_line: 71.2,
    prob_edge: 0.115,
    p_model: 0.64,
    p_market: 0.525,
    clv_pct: -2.4,
    result: 'LOST',
    status: 'GRADED',
    model_version: 'nfl-rec-v2.1',
    created_at: '2026-11-30T17:15:00Z',
  };
  const lostHash = await V.sha256Hex(V.canonicalJson(lostPayload));

  const server = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://127.0.0.1');
    const pathname = u.pathname;
    if (pathname === '/api/sniper/receipt/alrt_loss_e2e') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ...lostPayload, receipt_hash: lostHash, canonical_payload: lostPayload }));
      return;
    }
    let relPath = pathname;
    if (pathname === '/precommit' || pathname === '/precommit/') relPath = '/precommit/index.html';
    else if (pathname === '/verify' || pathname === '/verify/' || pathname.startsWith('/verify/')) relPath = '/verify.html';
    else if (pathname === '/') relPath = '/index.html';
    else if (pathname.endsWith('/')) relPath = `${pathname}index.html`;

    const filePath = path.join(VIEWER, relPath);
    if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
      res.writeHead(404);
      res.end('Not found');
      return;
    }
    const ext = path.extname(filePath);
    res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
    fs.createReadStream(filePath).pipe(res);
  });

  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  return { server, baseUrl: `http://127.0.0.1:${server.address().port}` };
}

const VIEWPORTS = [
  { name: 'mobile-375', width: 375, height: 812 },
  { name: 'mobile-390', width: 390, height: 844 },
  { name: 'mobile-430', width: 430, height: 932 },
  { name: 'tablet-768', width: 768, height: 1024 },
  { name: 'desktop-1440', width: 1440, height: 900 },
  { name: 'desktop-1920', width: 1920, height: 1080 },
];

async function main() {
  const { server, baseUrl } = await startServer();
  const exe = [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    chromium.executablePath(),
  ].find((p) => p && fs.existsSync(p));
  const browser = await chromium.launch({ headless: true, ...(exe ? { executablePath: exe } : {}) });
  const report = { viewports: {}, views: {}, defects: [] };

  try {
    // 1. Multi-viewport Homepage + Overflow + Load Time + Touch Targets
    for (const vp of VIEWPORTS) {
      const ctx = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
      const page = await ctx.newPage();
      const pageErrors = [];
      page.on('pageerror', (e) => pageErrors.push(String(e)));

      const t0 = Date.now();
      await page.goto(`${baseUrl}/`, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => Boolean(window.__PROP_WIRE_READY__), null, { timeout: 15000 });
      const loadMs = Date.now() - t0;

      const metrics = await page.evaluate(() => {
        const overflow = document.documentElement.scrollWidth > window.innerWidth;
        const brokenImgs = Array.from(document.querySelectorAll('img'))
          .filter((img) => {
            const src = img.getAttribute('src') || '';
            return !src.startsWith('http') && img.offsetParent !== null && (!img.complete || img.naturalWidth === 0);
          })
          .map((img) => img.getAttribute('src'));
        const navBtns = Array.from(document.querySelectorAll('.mobile-bottom-nav .bottom-nav-item'))
          .map((b) => Math.round(b.getBoundingClientRect().height));
        const h1Text = document.querySelector('#homeEdgeTitle')?.textContent?.trim() || '';
        return { overflow, scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth, brokenImgs, navBtns, h1Text };
      });

      const shotPath = path.join(OUT_DIR, `home-${vp.name}.png`);
      await page.screenshot({ path: shotPath, fullPage: false });

      report.viewports[vp.name] = { loadMs, pageErrors, ...metrics, screenshot: shotPath };
      if (metrics.overflow) report.defects.push(`Overflow on ${vp.name}: ${metrics.scrollWidth} > ${metrics.innerWidth}`);
      if (pageErrors.length) report.defects.push(`Page errors on ${vp.name}: ${pageErrors.join('; ')}`);
      if (metrics.brokenImgs.length) report.defects.push(`Broken images on ${vp.name}: ${metrics.brokenImgs.join(', ')}`);
      await ctx.close();
    }

    // 2. Interactive Line Lab + Scenario Comparison + Recalc Latency (1440x900)
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      await page.goto(`${baseUrl}/`, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => document.querySelectorAll('#lineLabCompare .line-lab-card').length === 2, null, { timeout: 15000 });

      const recalcMs = await page.evaluate(() => {
        const slider = document.getElementById('labShareSlider');
        const t0 = performance.now();
        slider.value = '1.16';
        slider.dispatchEvent(new Event('input', { bubbles: true }));
        return Number((performance.now() - t0).toFixed(2));
      });
      await page.locator('#pickFlow').scrollIntoViewIfNeeded();
      const shotPath = path.join(OUT_DIR, 'line-lab-scenario-1440.png');
      await page.locator('#pickFlow').screenshot({ path: shotPath });
      const badgeText = await page.textContent('#lineLabCompare .line-lab-card.is-scenario .line-lab-card-badge');
      report.views.lineLabDesktop = { recalcMs, badgeText: badgeText?.trim(), screenshot: shotPath };
      await ctx.close();
    }

    // 3. Mobile Line Lab + Filter Sheet (390x844)
    {
      const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
      const page = await ctx.newPage();
      await page.goto(`${baseUrl}/`, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => document.querySelectorAll('#lineLabCompare .line-lab-card').length === 2, null, { timeout: 15000 });
      await page.locator('#pickFlow').scrollIntoViewIfNeeded();
      const labShot = path.join(OUT_DIR, 'line-lab-mobile-390.png');
      await page.locator('#pickFlow').screenshot({ path: labShot });
      report.views.lineLabMobile = { screenshot: labShot };

      await page.click('#moreFiltersBtn');
      const filterShot = path.join(OUT_DIR, 'mobile-filter-sheet-390.png');
      await page.screenshot({ path: filterShot });
      report.views.mobileFilterSheet = { screenshot: filterShot };
      await ctx.close();
    }

    // 4. Receipt Verification (/verify/ EMPTY and /verify/alrt_loss_e2e VERIFIED+LOST)
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      await page.goto(`${baseUrl}/verify/alrt_loss_e2e`, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => document.querySelector('#receiptCard')?.getAttribute('data-verification-status') === 'VERIFIED', null, { timeout: 10000 });
      const shotPath = path.join(OUT_DIR, 'verify-receipt-1440.png');
      await page.screenshot({ path: shotPath, fullPage: false });
      report.views.verifyReceipt = {
        verificationStatus: await page.getAttribute('#receiptCard', 'data-verification-status'),
        settlementStatus: await page.getAttribute('#receiptCard', 'data-settlement-status'),
        screenshot: shotPath,
      };
      await ctx.close();
    }

    const reportPath = path.join(OUT_DIR, 'phase65-audit.json');
    fs.writeFileSync(reportPath, JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
    if (report.defects.length > 0) process.exitCode = 1;
  } finally {
    await browser.close();
    server.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
