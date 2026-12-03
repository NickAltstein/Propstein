# AMEND-003: CLV Estimand, Ladder Translation, and Policy Spec Hash

- **Amendment ID:** AMEND-003
- **Effective UTC Timestamp:** `2026-12-04T05:00:00Z`
- **Status:** Defines the estimand for new observations captured at or after the effective timestamp only. No retroactive reinterpretation; `docs/EDGE_GATE.md` thresholds, §1 and §13 are unchanged. The §14 close-quality values were approved on 2026-12-03 (§2a).

## 1. Historical Immutability & Superseding Corrections
Historical rows recorded with `reason_code = 'LINE_CHANGED'` and any observations captured before `2026-12-04T05:00:00Z` remain untouched under pre-amendment rules. The `closing_references_protect_legacy_update` trigger keeps `close_state` and `reason_code` immutable in place; any correction to a recorded close observation must be written as a new superseding row rather than mutating an existing row.

## 2. Close States & Close Quality (Post-Amendment)
- `CLOSE_EXACT`: Closing reference matches entry line (`round(line, 4)`) with valid two-sided closing odds and passes close quality checks.
- `CLOSE_TRANSLATED`: Closing line differs from entry line, and the closing market provides two bracketing quoted ladder rungs (`low_rung.line <= entry_line <= high_rung.line`, `low_rung.line < high_rung.line`). Translation interpolates linearly between the closing de-vigged probabilities of the two neighboring rungs—never a model distribution and never a half-yard heuristic without a neighboring rung. Every `CLOSE_TRANSLATED` output and receipt is labeled `derived: true` with `translation_method_hash`, and any aggregate over translated closes reports a confidence interval.
- `CLOSE_UNEVALUABLE`: any post-amendment close that fails a check below. No later, earlier-substitute or other-venue price is used in its place. Reason codes: `NO_BRACKETING_RUNGS` (line changed with only a single closing number), `INCOMPLETE_PRICE`, `CLOSE_AFTER_CUTOFF`, `CLOSE_CAPTURE_TOO_OLD`, `CLOSE_STALE_QUOTE`, `CLOSE_QUOTE_AFTER_CAPTURE`, `CLOSE_MISSING_CUTOFF_TIMES`, `CLOSE_WIDE_SPREAD`, `CLOSE_MISSING_SPREAD`, `CLOSE_THIN_DEPTH`, `CLOSE_MISSING_DEPTH`, `UNKNOWN_CLOSE_VENUE`, `UNAPPROVED_CLOSE_QUALITY_CONFIG`, and `RUNG_`-prefixed versions of the spread and depth codes when a ladder rung used for translation fails them.

## 2a. §14 close-quality values (approved 2026-12-03)
Stored in `src/contracts/close_quality_config.json` (version `2026.12.03-2`, status `APPROVED`; the freshness limits were added to `2026.12.03-1` on the same day). Set after the 2026-12-03 survival counts.

- **Cutoff offset:** 5 minutes before scheduled start (`close_cutoff_offset_sec: 300`). The close is a capture taken at or before that fixed cutoff. A capture after the cutoff, or a close without both a capture time and a scheduled start, is `CLOSE_UNEVALUABLE`.
- **Capture age (approved 2026-12-03):** the capture may be at most 15 minutes old at the cutoff (`max_capture_age_sec: 900`). Close captures run every 15 minutes, so a 10-minute limit would leave some kickoff times (for example 21:25 UTC) with no qualifying capture.
- **Provider quote age (approved 2026-12-03):** the Polymarket provider update may be at most 15 minutes old when captured (`max_provider_quote_age_sec: 900`).
- The evaluator uses separate `captured_at` and `quoted_at` timestamps; neither can substitute for the other. A missing provider time, a provider time after capture, or an older quote is unevaluable. These limits apply prospectively once this follow-up is merged.
- **Spread ceiling:** implied P(over) + implied P(under) at the quoted prices must be at most 1.15 (`max_sum_implied_prob`), the measure from #311. It is not a bid-ask width.
- **Depth floor:** the smaller side's best-ask dollars must be at least $50 (`min_smaller_side_best_ask_depth_usd`). On the 2026-12-03 feeds no quote met this floor. That outcome is recorded; the floor is not lowered to keep samples.
- **Ladder rungs** used for a translated close must pass the same spread and depth checks.
- **NFL outside reference:** none approved (`nfl_outside_reference: null`). Polymarket is the registered source for the confirmatory NFL entry-to-close comparison. Any independent book price belongs in a separate shadow diagnostic until its source and method are approved.
- **Kalshi:** not part of this decision. Its thresholds stay null, so Kalshi closes are `UNAPPROVED_CLOSE_QUALITY_CONFIG` until its price-side mapping and values are approved.
- **Fail closed:** a missing or non-finite spread or depth measurement, a venue not listed in the config, a null threshold, or a config not marked approved grades nothing.
- **Excluded evidence:** the 279 captures in `data/close_quality_captures_orphaned.jsonl` are excluded from §14 evidence until their chain is reconciled.

## 3. Canonical Closing Snapshot v2
Translated closes are hashed under schema `propwire.closing_snapshot.v2` using canonical JSON SHA-256 (`src/crypto_utils.py`). Legacy `propwire.closing_snapshot.v1` receipts remain valid and unchanged.

## 4. Price CLV Decomposition & Shadow Ledger
- Evaluable price CLV decomposes into `line_component`, `juice_component`, and `book_execution_component`.
- Same line with worse juice scores strictly negative.
- Confirmatory sample (Polymarket vs Polymarket): `book_execution_component = 0.0` identically.
- Shadow ledger (non-confirmatory licensed books): computes `book_execution_component` within a single `quote_source` class against the best tape price at the same `source_ts`. Shadow ledger rows cannot unfreeze paid access or affect confirmatory `N`.

## 5. Qualification Policy in Slate Payload
Slate payloads embed `qualification_policy` with `policy_spec_hash = sha256(canonical_json(params))`. Missing policy or hash mismatch forces all action fields off.
