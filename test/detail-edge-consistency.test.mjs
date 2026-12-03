import test from 'node:test';
import assert from 'node:assert/strict';
import { buildSandbox, loadApp, attachSyntheticQuote, authorizeSyntheticExecution } from './helpers/sandbox.mjs';

test('detail hero, probability comparison and simulator use the quoted side and one model distribution', async () => {
  const { sandbox, registry } = buildSandbox();
  const app = loadApp(sandbox);
  await app.loadSlate('2026_w7');
  const quote = attachSyntheticQuote(app);
  const row = app.state.slate.find((item) => item.player_id === quote.player_id);
  app.state.filters.market = 'receiving_yards';
  quote.evaluation.best_side = 'UNDER';
  quote.evaluation.prob_edge = 0.15; // Deliberately disagrees with the viewer model.

  app.renderDetailModal(row);
  const html = registry.get('#detailContent').innerHTML;
  const market = app.quantMath.devig(quote.over_odds, quote.under_odds).under;
  const model = 1 - app.quantMath.pYardsOver(row.mu_rec, row.mu_ypr, quote.line);
  const offeredBreakEven = app.quantMath.impliedProbability(quote.under_odds);
  const edge = model - offeredBreakEven;
  const modelPct = `${(model * 100).toFixed(1)}%`;
  const edgePct = `${edge >= 0 ? '+' : ''}${(edge * 100).toFixed(1)}%`;

  assert.match(registry.get('#detailTitle').innerHTML, /badge-under">UNDER/);
  assert.ok(html.includes(`P(Under ${quote.line.toFixed(1)}): ${modelPct}`));
  assert.ok(html.includes(`Model P(UNDER): <b class="val-model">${modelPct}</b>`));
  assert.ok(html.includes('Model Edge vs Price'));
  assert.ok(html.includes(`No-vig difference: ${model - market > 0 ? '+' : ''}${((model - market) * 100).toFixed(1)}%`));
  assert.ok(html.includes(`Model vs offered price (UNDER): ${edgePct}`));
  assert.ok(html.includes('Viewer model is below offered break-even; feed qualification uses a separate approximate model.'));
  assert.ok(html.includes('Feed model (approx.) +15.0% vs price'));
  assert.ok(html.includes(`id="simEdgeVal" style="color:${edge >= 0.1 ? 'var(--accent)' : 'inherit'};">UNDER ${edgePct}`));

  const share = 0.30;
  registry.get('#targetShareSlider').dispatchEvent({ type: 'input', target: { value: String(share) } });
  const baseShare = Number(row.f_tgt_share || row.target_share || 0.20);
  const shiftedModel = 1 - app.quantMath.pYardsOver(row.mu_rec * share / baseShare, row.mu_ypr, quote.line);
  const shiftedEdge = shiftedModel - offeredBreakEven;
  assert.equal(registry.get('#simEdgeVal').textContent,
    `UNDER ${shiftedEdge >= 0 ? '+' : ''}${(shiftedEdge * 100).toFixed(1)}%`);
});

test('positive no-vig difference cannot appear as a positive edge at a losing offered price', async () => {
  const { sandbox, registry } = buildSandbox();
  const app = loadApp(sandbox);
  await app.loadSlate('2026_w7');
  const quote = attachSyntheticQuote(app);
  const row = app.state.slate.find((item) => item.player_id === quote.player_id);
  app.state.filters.market = 'receiving_yards';
  quote.over_odds = -150;
  quote.under_odds = -113;
  quote.evaluation.best_side = 'OVER';
  authorizeSyntheticExecution(app, quote);
  const market = app.quantMath.devig(quote.over_odds, quote.under_odds).over;
  const breakEven = app.quantMath.impliedProbability(quote.over_odds);
  const line = Array.from({ length: 360 }, (_, i) => i + 0.5).find((candidate) => {
    const p = app.quantMath.pYardsOver(row.mu_rec, row.mu_ypr, candidate);
    return p > market && p < breakEven;
  });
  assert.ok(line, 'fixture model crosses the no-vig to offered-price interval');
  quote.line = line;
  const model = app.quantMath.pYardsOver(row.mu_rec, row.mu_ypr, line);
  const edge = model - breakEven;
  app.renderDetailModal(row);
  const html = registry.get('#detailContent').innerHTML;
  assert.ok(html.includes(`Model vs offered price (OVER): ${(edge * 100).toFixed(1)}%`));
  assert.ok(html.includes(`No-vig difference: +${((model - market) * 100).toFixed(1)}%`));
  assert.ok(html.includes(`id="simEdgeVal" style="color:inherit;">OVER ${(edge * 100).toFixed(1)}%`));
  assert.ok(html.includes('Feed-qualified · Viewer model below offered break-even'));
  assert.ok(!html.includes('quote-details-lead offer-qualified-green'));
  assert.ok(!html.includes('0.0% over vig'));
});
