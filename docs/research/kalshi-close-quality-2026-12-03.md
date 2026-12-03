# Kalshi close-quality source check — 2026-12-03

This is a source and survival check for a future NBA close-quality decision. It does not approve Kalshi thresholds or add Kalshi closes to the confirmatory sample.

## Price definition

Kalshi's [market orderbook API](https://docs.kalshi.com/api-reference/market/get-market-orderbook) returns YES and NO bids, not asks. The best YES ask is `1 - best NO bid`, with the NO bid's contract size; the best NO ask is `1 - best YES bid`, with the YES bid's contract size. Both sides must be present. The `/markets/{ticker}` summary's `yes_bid_dollars` and `yes_ask_dollars` can disagree with the separately fetched orderbook, so the close capture's `bid`, `ask`, and top-of-book depth now come only from `orderbook_fp`. Missing book sides stay null. New rows carry `price_source: orderbook_fp`; old hash-chained captures are untouched.

## Hash-valid v2 capture survival

The main `data/close_quality_captures.jsonl` chain is valid. The 279 orphaned captures are excluded. For each Kalshi game and market, take the latest v2 capture at or before scheduled start minus five minutes. There are 1,280 such market captures across 91 games. Of these, 327 across 24 games were captured within the preceding ten minutes and have `market.updated_time` within 15 minutes before capture. All 327 have both book sides. The market-summary ask disagrees with the book ask in four of the 327; the market-summary bid disagrees in three.

As a **candidate calculation only**, a maximum sum of implied YES/NO ask probabilities of 1.15 and a $50 minimum on the smaller side's best-ask dollars would retain 147 of those 327 captures across 24 games. The smaller-side dollar depth uses `min(best YES ask × YES ask size, best NO ask × NO ask size)`.

## Remaining gates before Kalshi can grade

1. Confirm that each market's YES/NO outcome maps to the recorded OVER/UNDER selection and settlement line, including inclusive integer thresholds.
2. Record or establish a trustworthy timestamp for the **orderbook**. `market.updated_time` dates the market summary, not the separately fetched book; it cannot prove the book's last update. Keep `max_provider_quote_age_sec` null until this is resolved.
3. Approve Kalshi's numeric spread, depth, and freshness values in a separate amendment. A survival count alone does not authorize a threshold.

Until then `src/contracts/close_quality_config.json` leaves Kalshi's thresholds null, so `CLOSE_UNEVALUABLE` remains the result.
