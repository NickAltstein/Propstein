# Public CLV audit report: findings and proposed disposition

Status: design only. Owner approval is required before changing public claims, prices, model descriptions, or verification language. Reviewed against `main` at `8b453a5eba` on 2026-12-03. No report, settlement code, API route, or viewer file changes are part of this proposal.

## Finding

The public `/clv_audit_report.json` is the October 22, 2026 eight-row hand ledger (root `178e29974bf8748c`), mirrored in `viewer/` and `public/`. It contains `7-1-0`, `beat_close_rate_pct: 100`, and `realized_roi_pct: 69.57`, with `headline_source_class: "unknown"`. It contains no source close identifier, close capture time, two-sided closing quote, or fallback provenance. These rows cannot be presented as AMEND-003 §14 graded closes.

`settle_ledger.py` substitutes −115 when a closing side is absent (lines 78–79), substitutes the bet's own line and odds when there is no close (line 172), and uses a normal CDF shift for every changed line (lines 90–96). It counts every generated record in beat-close and average CLV (lines 196–227). The endpoint in `api/main.py:967–1012` can invoke this writer if deployed and configured.

## Where the report is read or shown

| Surface or reader | What a visitor or operator sees | Explicitly says hand-entered/excluded? |
| --- | --- | --- |
| Raw `https://propstein.com/clv_audit_report.json` | The eight rows and headline keys `"record_str":"7-1-0"`, `"beat_close_rate_pct":100.0`, `"realized_roi_pct":69.57`, `"headline_source_class":"unknown"`. Live GET returned 200 with these values. | No; the JSON has no exclusion or hand-ledger field. |
| `/performance/` | Live page says **“Graded ledger (preliminary sample, n = 8)”**, links **“graded ledger data”**, displays each entry, close, CLV and outcome, and prints root `178e29974bf8748c`. It also says **“The ledger does not add eight observations to the full-board denominator or to the prospective commercial gate.”** Source generator: `scripts/build_public_pages.py:513–573`; published page: `viewer/performance/index.html:143–183` (the live page has newer wording in its full-board section). | Excluded from the 37 and gate, yes; hand-entered, no. “Graded” remains misleading under §14. |
| Home `/` | Static label **“Hand ledger, excluded: 8 rows in clv_audit_report.json”** (`viewer/index.html:431`); live footer says **“Hand ledger excluded (8 rows, hash 178e29974bf8748c).”** (`viewer/app.js:3061–3095`). The `CLV Report` control opens the 37-row board, not this eight-row table. | Yes, excluded and hand ledger. |
| `/ledger/` and `/audit/`, plus `#ledger`, `#audit`, root/receipt deep links | `viewer/app.js:1283–1318,2514–2522` fetches the eight-row JSON for root checking. The live `CLV Report` dialog says **“Hand ledger excluded”** and **“The 8-row hand ledger is a different file and is not this denominator.”** It displays the separate Week 7 board: **“2 of 37 beat the last stored pre-kickoff price.”** The eight rows do not appear in this dialog. Root links can show **“Verified Root #…”** based on the report root, which could be mistaken for verified quote provenance. | Yes in dialog; root badge needs a more precise meaning. |
| `/share/audit/` and its eight images plus summary image | Live gallery says **“PROPSTEIN / LEGACY 8-ROW LEDGER”** and **“Historical descriptive graphics, including losing results.”** It explains that a card SHA-256 is a row digest, **“not a sportsbook quote verification receipt.”** `scripts/generate_audit_cards.mjs:12–145` reads the JSON and renders per-row `Close delta` plus a summary card with `Graded: 8 · Beat close: 100.0%`, average line delta 2.25, and digest. | Calls it legacy and separates it from the full board; does not explicitly say excluded from §14, and the image retains the graded/100% headline. |
| `api/main.py:836–855` receipt verification | Reads the report root and row receipts. A matching receipt yields HTTP 422, **“Receipt found, but the report lacks original lifecycle commitments.”** | No visitor-facing report label; it explicitly refuses a verified verdict. |
| `ingest_edges.py:64–100,295–307` | Reads report rows into a player/market lookup for edge ingestion; no direct page text. Check downstream use before deleting the file. | No. |
| `scripts/verify_audit.py:97,223`, `scripts/diagnostics/s14_evidence.py:140–145`, `src/ledger/gates.py:265–271`, `src/ledger/amend001.py:30–31`, `src/ledger/historical_gaps.py:23–24` | Read the report for root checks, evidence inventory, or historical-gap accounting. The diagnostic calls it **“CLV Audit Report (n=8)”** and notes **“No close_time, bid, ask, depth, or volume stored.”** These are operator outputs, not visitor pages. | Historical-gap tooling flags missing evidence. |

Tests also read it: `test/performance-crosswalk.test.mjs`, `test/public-pages.test.mjs`, `test/commercial-readiness.test.mjs`, `test/viewer-page-load.test.mjs`, `tests/ledger/test_foundation.py`, and `tests/test_close_quality_capture.py`. `docs/VERIFY.md` and `docs/s14-evidence-2026-11-18.md` refer to the root/report; they are documentation, not runtime readers.

### Live endpoint check

GET and OPTIONS `https://propstein.com/api/v1/settle` redirect to `/api/v1/settle/`, then return 404. This does **not** establish whether a POST route exists behind a different deployment or rewrite; no POST was sent. The public static site did not expose a reachable settlement route by these non-mutating probes. The code also requires `ADMIN_SETTLEMENT_KEY` and an admin token before it writes.

## Eight-row provenance audit

The currently tracked `data/logged_bets_w7.json` has the eight entries, but `data/snapshots_2026_w7.jsonl`—the source path passed to `settle_slate`—is absent. The tracked `snapshots/snapshots_2026_w7.jsonl` has a different snapshot schema and cannot prove what closing map was loaded when the October 22 report was produced. The report does not preserve the raw close record, whether either side was defaulted, or a close-source key. Therefore displayed −115 cannot be classified as a real −115 versus the code's default −115.

| Row | Published entry → close line; close odds | Bet-own-line fallback? | −115 side fallback? | Normal shift used? |
| --- | --- | --- | --- | --- |
| Amon-Ra St. Brown | 78.5 → 81.5; −115 | No: line differs | Indeterminate | Yes |
| Hunter Henry | 31.5 → 33.5; −115 | No: line differs | Indeterminate | Yes |
| DeMario Douglas | 34.5 → 36.5; −115 | No: line differs | Indeterminate | Yes |
| Jaxon Smith-Njigba | 100.5 → 103.5; +160 | No: line differs | Displayed side was explicit; other side indeterminate | Yes |
| Chris Olave | 75.5 → 77.5; −115 | No: line differs | Indeterminate | Yes |
| A.J. Brown | 69.5 → 67.5; −115 | No: line differs | Indeterminate | Yes |
| Colston Loveland | 44.5 → 46.5; −115 | No: line differs | Indeterminate | Yes |
| DK Metcalf | 54.5 → 52.5; −115 | No: line differs | Indeterminate | Yes |

Counts: 8/8 changed lines and therefore required a closing-map entry *if produced by this `settle_slate` implementation*; 0/8 can have used the bet-own-line fallback for the displayed close; 8/8 used a nonzero normal shift; 1/8 has a demonstrably explicit displayed-side close price (+160); 7/8 displayed-side −115 values and all eight opposite-side prices are unprovable from the published artifact. “Had a closing-map entry” does not establish a contemporaneous, qualifying real close: no capture time, venue, or ask depth is stored.

## Options

| Option | Proposed change and files | Tests/gates to update | Viewer-owned files |
| --- | --- | --- | --- |
| A. Remove public artifact and links | Stop publishing `viewer/clv_audit_report.json` and `public/clv_audit_report.json`; remove links and obsolete root lookup in `scripts/build_public_pages.py`, `viewer/performance/index.html`, `viewer/index.html`, `viewer/app.js`, `viewer/share/audit/`; update `api/main.py` receipt lookup and `ingest_edges.py` dependency. Preserve historical data privately with its original digest. | `test/performance-crosswalk.test.mjs`, `test/public-pages.test.mjs`, `test/commercial-readiness.test.mjs`, `test/viewer-page-load.test.mjs`, `tests/ledger/test_foundation.py`, `tests/test_close_quality_capture.py`, `scripts/verify_audit.py`, historical gap and §14 evidence checks, public sync, share-card generation and static route checks. | All `viewer/*` files and their `public/*` mirrors; coordinate with redesign session. |
| B. Keep as clearly historical hand-entered record, remove CLV headline claims **(recommended now)** | Version a descriptive historical artifact with explicit `hand_entered`, `not_section_14_graded`, and unknown-close-provenance metadata; remove or null `beat_close_rate_pct`, `avg_clv_prob_pct`, `realized_roi_pct` from public headline and summary image. Update `scripts/build_public_pages.py` and its generated `viewer/performance/index.html`, `viewer/app.js`, `viewer/index.html`, `scripts/generate_audit_cards.mjs`, generated `viewer/share/audit/*`, and `viewer/`/`public/` report mirrors. Keep original report immutable in an archival location with its root and label; do not silently rewrite the old digest. Review `api/main.py` root verification language. | Update report schema/root assertions, public-page crosswalk and copy tests, share-card snapshots, `scripts/verify_audit.py`, `src/ledger/gates.py`, §14 diagnostic, `tests/ledger/test_foundation.py`, `tests/test_close_quality_capture.py`, sync and asset gates. Add a regression test that no displayed “graded close” claim comes from these rows. | Generated performance page, index, app, gallery/cards, report mirror and public mirrors. Wording requires owner approval. |
| C. Regenerate with AMEND-003 fail-closed classification | Use only source closes with event identity, capture/provider time, two-sided prices and depth; label absent or unqualified closes `CLOSE_UNEVALUABLE`, exclude them from CLV denominators and give skip counts. Requires a prospective close adapter/evidence source; cannot reconstruct §14 eligibility for these eight from the published report. Files would include `settle_ledger.py` or successor, `src/ledger/close_match.py` integration, report artifacts, API route and viewer readers. | Add no-network gate/fallback tests, event/source/line translation tests, CLV denominator tests, migration/immutability tests if stored; update every consumer and public gate above. | Report JSON, performance, home, app, share gallery and mirrors. |
| D. Disable or fail-close the settlement endpoint | Make `api/main.py:/api/v1/settle` reject requests until it can use verified close evidence; remove the unsafe fallback paths from `settle_ledger.py` in a separate implementation. This prevents new misleading reports but leaves the current static file and links as-is. | API authentication and 503/fail-closed tests, settlement fallback tests, deploy route test. | None for endpoint-only change; static report still needs option A or B. |

Recommendation: choose **B + D** as separate implementation work, with owner-approved public wording. B preserves the historical audit trail without presenting its CLV/ROI as §14 evidence; D prevents the old writer from producing another graded-looking report if the API route is deployed later. Option C can follow after a close adapter records verifiable evidence. Do not use option C to retroactively infer missing source values.

## Owner decisions before implementation

1. Approve exact public wording and whether the eight historical outcomes/P&L remain displayed at all. The existing report has no evidence to verify closing prices under §14.
2. Decide whether `realized_roi_pct` is also removed from the historical descriptive view, or only removed from headline cards and structured JSON.
3. Decide whether to preserve the current hash at an archival URL or store the original file only in repository history; existing root/receipt links and graphics refer to it.
4. Confirm the production API deployment target/rewrite. GET/OPTIONS on `propstein.com` return 404 after a trailing-slash redirect, but that does not prove a POST route is absent elsewhere.
5. Coordinate the viewer-owned copy, generated page, assets and mirrors with the redesign session before any implementation PR.

## Owner decisions (2026-12-03)

Option **B + D** is approved, with these choices:

1. **Label.** The eight rows are shown as: "Hand-entered record from October 2026. Not graded under AMEND-003; closing prices are unverified." The same label goes on the Performance page, the audit graphics and the JSON file. "Graded ledger" is no longer used for these rows.
2. **Numbers shown.** Outcomes only: each pick and whether it won or lost. CLV, beat-close rate, P&L and ROI are removed from every public view and from the public JSON's headline fields, including the summary graphic.
3. **Original file.** It is kept byte-identical at an unlinked archive path, `/archive/clv_audit_report_2026-10-22.json`, so the root `178e29974bf8748c` and existing receipts still verify. Nothing on the site links to it as results.
4. **Settlement endpoint.** Whether `/api/v1/settle` accepts POSTs anywhere is unknown, so it is made to refuse every request in its own PR. The `settle_ledger.py` fallbacks are fixed later, under the close adapter.
5. **Viewer files.** The page, graphic and mirror changes go to the viewer redesign session.

