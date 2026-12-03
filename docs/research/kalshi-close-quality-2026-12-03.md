# Kalshi close-quality source check — 2026-12-03

This is a source and survival check for a future NBA close-quality decision. It does not approve Kalshi thresholds or add Kalshi closes to the confirmatory sample.

## Price definition

Kalshi's [market orderbook API](https://docs.kalshi.com/api-reference/market/get-market-orderbook) returns YES and NO bids, not asks. The best YES ask is `1 - best NO bid`, with the NO bid's contract size; the best NO ask is `1 - best YES bid`, with the YES bid's contract size. Both sides must be present. The `/markets/{ticker}` summary's `yes_bid_dollars` and `yes_ask_dollars` can disagree with the separately fetched orderbook, so the close capture's `bid`, `ask`, and top-of-book depth now come only from `orderbook_fp`. Missing book sides stay null. New rows carry `price_source: orderbook_fp`; old hash-chained captures are untouched.

## Outcome mapping check

The [Kalshi market API](https://docs.kalshi.com/api-reference/market/get-market) supplies `strike_type`, `floor_strike`, title, and settlement rules. A live KXNBAPTS contract titled “Trey Lyles: 10+ points” had `strike_type: greater`, `floor_strike: 9.5`, and a primary rule resolving YES when he records 10 or more points. Thus YES maps to Over 9.5 and NO to Under 9.5 when the market settles normally. Its secondary rule settles to a fair price if the player is inactive or never takes the court, so the rule text must travel with any entry/close comparison. All 100 open KXNBAPTS markets inspected on 2026-12-03 had half-point floor strikes; this is a sample, not a guarantee.

New KXNBAPTS captures now include `outcome_mapping` only when the greater-than strike, half-point line, title threshold, and primary rule agree and both rule texts are present. The mapping includes a hash of both rules. A whole-number strike is rejected: an exact integer result wins one binary side, while a sportsbook whole-number line would push. Older captures lack this mapping and are not retroactively certified.

New NBA entry quotes use the same mapping check and carry the same rules hash. Markets with a missing or conflicting rule or a whole-number floor are skipped instead of being presented as a two-sided over/under line. The viewer still labels these quotes unverified; this metadata does not qualify a close by itself.

## Order-book timing check

The public [REST orderbook response](https://docs.kalshi.com/api-reference/market/get-market-orderbook) contains bid levels without a book-update timestamp. A live response on 2026-12-03 had only `orderbook_fp` in its JSON; its HTTP `Date` header dated the response, not the last book change. `market.updated_time` dates the separately fetched market summary and cannot substitute for a book timestamp. Kalshi's authenticated [WebSocket orderbook channel](https://docs.kalshi.com/websockets/orderbook-updates) supplies `sending_ts_ms` on snapshots and `ts_ms` on deltas. No WebSocket capture is implemented here. A threshold based on provider book-update age remains unsupported by the REST capture path.

## Hash-valid v2 capture survival

The main `data/close_quality_captures.jsonl` chain is valid. The 279 orphaned captures are excluded. For each Kalshi game and market, take the latest v2 capture at or before scheduled start minus five minutes. There are 1,280 such market captures across 91 games. Of these, 327 across 24 games were captured within the preceding ten minutes and have `market.updated_time` within 15 minutes before capture. All 327 have both book sides. The market-summary ask disagrees with the book ask in four of the 327; the market-summary bid disagrees in three.

As a **candidate calculation only**, a maximum sum of implied YES/NO ask probabilities of 1.15 and a $50 minimum on the smaller side's best-ask dollars would retain 147 of those 327 captures across 24 games. The smaller-side dollar depth uses `min(best YES ask × YES ask size, best NO ask × NO ask size)`.

On the later 2026-12-03 main-chain file, 1,295 Kalshi game/market pairs have a latest pre-cutoff v2 capture; 1,050 across 76 games are within ten minutes of T-5 and have both book sides. Without treating the separate market-summary update time as a book timestamp, **484** of those meet a 1.05 implied-probability sum ceiling and $50 smaller-side depth, versus **491** at 1.15 and $50. This suggests 1.05 as the more selective *candidate* Kalshi ceiling if a REST snapshot-as-of-time policy is approved. The 10-minute capture window and $50 floor are candidate values too. These historical rows do not carry a validated outcome mapping or book-update time, so none of these counts is confirmatory close evidence.

## Remaining gates before Kalshi can grade

1. Make the ledger's future entry-to-close adapter require matching `outcome_mapping` and settlement-rule hashes. New entry and close records carry them, but no ledger call site consumes them yet; older records are not certified.
2. Decide whether to add authenticated WebSocket book capture or to define freshness from a successful REST snapshot's response time rather than a last-change time. Keep `max_provider_quote_age_sec` null until a compatible policy is approved and implemented.
3. Approve Kalshi's numeric spread, depth, and freshness values in a separate amendment. Candidate values from this check are 1.05, $50, and a ten-minute maximum age of a successfully fetched REST book at the T-5 cutoff. A survival count alone does not authorize them.

Until then `src/contracts/close_quality_config.json` leaves Kalshi's thresholds null, so `CLOSE_UNEVALUABLE` remains the result.
