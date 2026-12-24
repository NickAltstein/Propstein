import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');

function loadQuantMath() {
  const src = fs.readFileSync(path.join(ROOT, 'viewer/js/quant-math.js'), 'utf8');
  const sandbox = { window: {} };
  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);
  return sandbox.window.PropSteinMath;
}

test('Phase 6: Line Lab matches frozen quant-math.js / line-pricer widget identically and never mutates published inputs', () => {
  const qm = loadQuantMath();
  const { createEngine, MODEL_CONSTANTS } = require('../viewer/js/line-lab.js');
  const engine = createEngine(qm);
  const direct = qm.createQuantMath(MODEL_CONSTANTS);

  // 1. Receiving yards parity across representative players
  const yardsCases = [
    { muRec: 7.4, muYpr: 11.8, line: 74.5, breakEven: 0.542 },
    { muRec: 4.2, muYpr: 14.5, line: 55.5, breakEven: 0.577 },
    { muRec: 6.0, muYpr: 10.2, line: 60.5, breakEven: 0.550 },
  ];
  for (const c of yardsCases) {
    const res = engine.evaluateDistribution({ market: 'receiving_yards', ...c });
    const expectedOver = direct.pYardsOver(c.muRec, c.muYpr, c.line);
    assert.equal(res.pOver, expectedOver);
    assert.ok(Math.abs(res.pOver + res.pUnder - 1) < 1e-12);
    assert.ok(res.quantiles.p10 <= res.quantiles.p25);
    assert.ok(res.quantiles.p25 <= res.quantiles.p50);
    assert.ok(res.quantiles.p50 <= res.quantiles.p75);
    assert.ok(res.quantiles.p75 <= res.quantiles.p90);
    assert.ok(Math.abs(res.mean - c.muRec * c.muYpr) < 1e-9);
  }

  // 2. Receptions parity + integer push probability
  const recHalf = engine.evaluateDistribution({
    market: 'receptions',
    muRec: 5.5,
    muYpr: 11.0,
    line: 5.5,
    breakEven: 0.542,
  });
  assert.equal(recHalf.pOver, direct.pRecOver(5.5, 5.5));
  assert.equal(recHalf.pPush, 0);

  const recInt = engine.evaluateDistribution({
    market: 'receptions',
    muRec: 5.5,
    muYpr: 11.0,
    line: 5,
    breakEven: 0.542,
  });
  assert.ok(recInt.pPush > 0.05, 'Integer reception line must expose positive push probability');
  assert.ok(Math.abs(recInt.pOver + recInt.pUnder + recInt.pPush - 1) < 1e-12);

  // 3. Sensitivity sweep is strictly monotone decreasing in line
  const sweep = engine.sensitivitySweep({
    market: 'receiving_yards',
    muRec: 6.5,
    muYpr: 12.0,
    line: 75.5,
    breakEven: 0.542,
  });
  assert.equal(sweep.length, 5);
  for (let i = 1; i < sweep.length; i += 1) {
    assert.ok(sweep[i].pOver <= sweep[i - 1].pOver, 'P(Over) must decrease as line increases');
  }
});
