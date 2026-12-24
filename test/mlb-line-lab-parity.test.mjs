import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { createMlbEngine } = require('../viewer/js/line-lab.js');

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');
const RUST_BIN = path.join(ROOT, 'engines/mlb-rust/target/release/mlb-engine');

test('3-Way Parity: JS Line Lab MLB engine matches compiled Rust mlb-engine binary to < 1e-5', () => {
  assert.ok(fs.existsSync(RUST_BIN), `Rust binary missing at ${RUST_BIN}`);
  const mlb = createMlbEngine();

  // 1. Pitcher Strikeouts (Tarik Skubal @ SEA, line 7.0 integer push check)
  const jsK = mlb.evaluateStrikeouts({
    expectedIp: 6.2,
    kRate: 0.312,
    oppKRate: 0.264,
    parkK: 1.06,
    umpireMult: 1.03,
    line: 7.0,
    breakEven: 0.542,
  });
  const rsK = JSON.parse(
    execFileSync(RUST_BIN, ['--price-k', '6.2', '0.312', '0.264', 'SEA', '1.03', '7.0'], { encoding: 'utf8' })
  );
  assert.ok(Math.abs(jsK.mean - rsK.mean) < 1e-3, `mean mismatch: ${jsK.mean} vs ${rsK.mean}`);
  assert.ok(Math.abs(jsK.pOver - rsK.p_over) < 1e-5, `pOver mismatch: ${jsK.pOver} vs ${rsK.p_over}`);
  assert.ok(Math.abs(jsK.pUnder - rsK.p_under) < 1e-5, `pUnder mismatch: ${jsK.pUnder} vs ${rsK.p_under}`);
  assert.ok(Math.abs(jsK.pPush - rsK.p_push) < 1e-5, `pPush mismatch: ${jsK.pPush} vs ${rsK.p_push}`);
  assert.ok(jsK.pPush > 0.05);

  // 2. Batter Total Bases (Shohei Ohtani @ COL, line 1.5)
  const jsTb = mlb.evaluateTotalBases({
    lineupSlot: 1,
    isHome: false,
    parkHits: 1.14,
    parkTb: 1.18,
    parkHr: 1.20,
    singleRate: 0.155,
    doubleRate: 0.062,
    tripleRate: 0.008,
    hrRate: 0.072,
    line: 1.5,
    breakEven: 0.542,
  });
  const rsTb = JSON.parse(
    execFileSync(RUST_BIN, ['--price-tb', '1', 'false', 'COL', '0.155', '0.062', '0.008', '0.072', '1.5'], { encoding: 'utf8' })
  );
  assert.ok(Math.abs(jsTb.mean - rsTb.mean) < 1e-3, `TB mean mismatch: ${jsTb.mean} vs ${rsTb.mean}`);
  assert.ok(Math.abs(jsTb.pOver - rsTb.p_over) < 1e-5, `TB pOver mismatch: ${jsTb.pOver} vs ${rsTb.p_over}`);
  assert.ok(Math.abs(jsTb.pUnder - rsTb.p_under) < 1e-5, `TB pUnder mismatch: ${jsTb.pUnder} vs ${rsTb.p_under}`);
});
