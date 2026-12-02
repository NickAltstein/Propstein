import test from 'node:test';
import assert from 'node:assert/strict';
import { buildSandbox, loadApp, attachSyntheticQuote } from './helpers/sandbox.mjs';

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
  const edge = model - market;
  const modelPct = `${(model * 100).toFixed(1)}%`;
  const edgePct = `${edge >= 0 ? '+' : ''}${(edge * 100).toFixed(1)}%`;

  assert.match(registry.get('#detailTitle').innerHTML, /badge-under">UNDER/);
  assert.ok(html.includes(`P(Under ${quote.line.toFixed(1)}): ${modelPct}`));
  assert.ok(html.includes(`Model P(UNDER): <b class="val-model">${modelPct}</b>`));
  assert.ok(html.includes(`Model difference on UNDER: ${(edge * 100).toFixed(1)}%`));
  assert.ok(html.includes(`id="simEdgeVal" style="color:${edge >= 0.1 ? 'var(--accent)' : 'inherit'};">UNDER ${edgePct}`));

  const share = 0.30;
  registry.get('#targetShareSlider').dispatchEvent({ type: 'input', target: { value: String(share) } });
  const baseShare = Number(row.f_tgt_share || row.target_share || 0.20);
  const shiftedModel = 1 - app.quantMath.pYardsOver(row.mu_rec * share / baseShare, row.mu_ypr, quote.line);
  const shiftedEdge = shiftedModel - market;
  assert.equal(registry.get('#simEdgeVal').textContent,
    `UNDER ${shiftedEdge >= 0 ? '+' : ''}${(shiftedEdge * 100).toFixed(1)}%`);
});
