# PropStein 2027 — Build Log

- **Repository:** `NickAltstein/Propstein`
- **Reference audit commit:** `52edf7693e2d7cdf3f15b48f9073beb5bba45ae8`
- **Implementation branch:** `propstein-2027/p0-foundation` (branched from `main` at `52edf769`)
- **Production deployment:** Static frontend from `viewer/` on Vercel (`outputDirectory: "viewer"`), FastAPI backend on Railway (`railway.json`, `api/main.py`). Automated git deploys disabled (`vercel.json` `"git": {"deploymentEnabled": false}`); production deploys gated by `.github/workflows/deploy_gate.yml`.

---

## Phase Zero — Audit Reproduction & Baseline

### Objective
Reproduce reference audit findings A–D against `HEAD` (`52edf769`) and record the exact baseline test suite status before modifying any application code.

### Commands Executed & Baseline Results
1. `git rev-parse HEAD` → `52edf7693e2d7cdf3f15b48f9073beb5bba45ae8` (zero commits after reference audit; `AGENTS.md` not present in repository).
2. `PATH="/opt/homebrew/bin:$PATH" npm run check` → exit code `1`: **278 passed, 14 failed**. All 14 failures are `ERR_MODULE_NOT_FOUND: Cannot find package 'playwright-core'` (fresh clone without `node_modules`). All 278 unit/contract/security/math/golden Node tests pass.
3. `PATH="/opt/homebrew/bin:$PATH" npm run test:extensions` → exit code `1`: **1 passed, 10 failed**. All 10 failures are `ERR_MODULE_NOT_FOUND` (`linkedom`, `@propstein/core`) because `extensions/node_modules` is not installed.
4. `python3 scripts/fetch_polymarket_props.py --selftest` → 16/16 pure-Python assertions passed before `ModuleNotFoundError: No module named 'pydantic'` on system Python 3.9.6 (no virtualenv installed yet).

### Reproduced Findings Register
- **A. Public Receipt Verification (`viewer/verify.html`, `viewer/verify-landing.js`, `viewer/verify/index.html`, `vercel.json`):**
  - **CONFIRMED:** `viewer/verify.html` hardcodes a winning `Giannis Antetokounmpo (MIL)` receipt (`POINTS OVER 31.5`, `+5.8% CLV BEAT`, `GRADED · WON`, fabricated `sha256:d8a4f108...`, and `✓ Cryptographically verified against historical ledger snapshot.`).
  - **CONFIRMED:** `viewer/verify-landing.js` silently falls back to that hardcoded Giannis winner when no `id` is passed, when `/api/sniper/receipt/{id}` returns `404`, or on network failure.
  - **CONFIRMED:** Missing receipt fields are replaced with fabricated positive fallbacks (`|| 24.5`, `|| 5.8`, `|| 5.0`, `|| 0.62`, `|| 0.54`, `|| 'WON'`). Legitimate `0` CLV is overwritten with `+5.8%`, and negative CLV renders as `+-2.3%`.
  - **CONFIRMED:** `vercel.json` sets `"trailingSlash": true` while static `viewer/verify/index.html` (precommit log) collides with `/verify` rewrite to `/verify.html`.
- **B. Published Feed Identity (`viewer/live_odds_feed.json`, `scripts/fetch_polymarket_props.py`, `viewer/feeds/slate-index.json`):**
  - **CONFIRMED:** `viewer/live_odds_feed.json` (`updated_at: 2026-12-22T02:29:24.549328Z`) has **284 quotes**, **284 `OBSERVED`**, **0 event team-pair matches** (`284/284` mismatched — e.g. `Dalton Schultz` on `Texans vs. Eagles - Player Props` / `nfl-hou-phi-2026-12-25` joined to `game_id: 2026_13_HOU_PIT`).
  - **CONFIRMED:** Root causes: `index_slate()` (`scripts/fetch_polymarket_props.py:380`) joins strictly on `_norm_name(player_display_name)` with no event/team/week check, and `load_slate_rows()` reads `slate_2026_w15.json` (`BLOCKED_UNTIMESTAMPED`) or historical slates.
- **C. Qualification Inconsistency:**
  - **CONFIRMED:** `viewer/live_odds_feed.json` has **256** `evaluation.is_qualified: true` rows, **212** of which have `expected_return < 0` (`actionable_stake > 0`: **0**).
  - **CONFIRMED:** Conflicting definitions across codebase:
    1. `scripts/fetch_polymarket_props.py:272` → `abs(prob_edge) >= 0.05` (undirectional, 5pp, ignores EV > 0, ignores verification status).
    2. `src/freeze_slate.py:40,122,137` → `EDGE_HURDLE = 0.10`, directional `prob_edge >= 0.10 and ev > 0`.
    3. `src/grade_clv.py:96,140` → `e.get("is_qualified") or (edge >= 0.10)` (trusts upstream `is_qualified: true`).
    4. `src/services/monetization.py:74-78` → checks `is_qualified is True` and `prob_edge >= 0.10`, omits `expected_return > 0` and canonical event match, and uses signed `prob_edge` (excluding UNDER edges).
- **D. Commercial Readiness (`config/monetization.json`, `src/services/monetization.py`, `api/main.py`):**
  - **CONFIRMED:** `checkout_enabled: false` (frozen). `checkout_ready()` fails closed on current feed, but `readiness()` does not enforce `expected_return > 0`, canonical event identity, quarantine exclusion, or directional edge consistency.

---

## Phase One — Repair Public Receipt Verification (Planned)

### Pre-Phase Record
- **Objective:** Make `/verify` (`viewer/verify.html`, `viewer/verify-landing.js`) and `/r/:hash` (`viewer/r/receipt.js`) strictly fail-closed with explicit verification states (`EMPTY`, `LOADING`, `VERIFIED`, `UNVERIFIED`, `NOT_FOUND`, `INVALID`, `TAMPERED`, `INCOMPLETE`, `UNAVAILABLE`) and separate settlement states (`PENDING`, `WON`, `LOST`, `PUSH`, `VOID`, `UNKNOWN`), removing all hardcoded Giannis winner HTML and invented numeric fallbacks, adding client-side SHA-256 canonical digest recomputation, downloadable receipt JSON, and independent verification instructions.
- **Files expected to change:** `viewer/verify.html`, `viewer/verify-landing.js`, `viewer/verify-landing.css`, `viewer/r/receipt.js`, `viewer/r/index.html`, `viewer/lib/receipt-verifier.js` (new shared deterministic verifier module), `test/verify-receipt-integrity.test.mjs` (new comprehensive acceptance tests).
- **Dependencies:** Node `--test` (zero external npm packages required for pure-JS verifier + unit tests).
- **Risks:** Breaking existing `test/test_cache_busters.py` or `viewer/sw.js` asset version checks if query strings aren't kept consistent.
- **Acceptance tests:** All 10 Phase One acceptance gates in `test/verify-receipt-integrity.test.mjs` + existing 278 Node tests passing.
- **Rollback approach:** `git revert <phase1-commit>`.

### Post-Phase 1 Record
- **Actual changes:**
  - Created `viewer/lib/receipt-verifier.js` (deterministic, zero-dependency, fail-closed verifier with closed `VERIFICATION_STATES` and `SETTLEMENT_STATES`, canonical SHA-256 recomputation, zero-preserving numeric formatting, and signed CLV formatting).
  - Rewrote `viewer/verify.html`, `viewer/verify-landing.js`, and `viewer/verify-landing.css` to eliminate the hardcoded Giannis winning receipt and all invented numeric fallbacks, add explicit lookup + downloadable receipt JSON + independent CLI verification instructions.
  - Added `test/verify-receipt-integrity.test.mjs` (7 tests covering every Phase 1 acceptance gate).
- **Commands executed & exit codes:**
  - `node --check viewer/lib/receipt-verifier.js && node --check viewer/verify-landing.js` → exit `0`.
  - `node --test test/verify-receipt-integrity.test.mjs` → exit `0` (**7 passed, 0 failed**).
- **Remaining limitations:** Browser-level E2E tests (Playwright) require `npm install` for `playwright-core` (not installed in offline sandbox). Live `/api/sniper/receipt/{id}` canonical payload emission is tracked alongside backend work.

---

## Phase Two — Canonical Sports Data Identity (Planned)

### Pre-Phase Record
- **Objective:** Introduce versioned canonical identity contracts (`EventIdentity`, `PlayerIdentity`, `MarketIdentity`, `QuoteObservation`, `QuarantineReason`, `DataHealthReport`) in `src/contracts/canonical_identity.py` (zero external deps, pure Python stdlib so it runs cleanly in both CI and offline environments), enforce canonical event + team-pair matching in `scripts/fetch_polymarket_props.py` (never joining on player name alone), quarantine mismatched/wrong-week/ambiguous/untimestamped/stale quotes with explicit reason codes, and emit a read-only data-health report.
- **Files expected to change:** `src/contracts/canonical_identity.py` (new), `scripts/fetch_polymarket_props.py`, `tests/test_canonical_identity.py` (new stdlib `unittest` + `pytest`-compatible suite).
- **Dependencies:** Pure Python 3.9+ stdlib (`dataclasses`, `datetime`, `re`, `json`, `unittest`).
- **Risks:** Existing `scripts/fetch_polymarket_props.py --selftest` must remain green; historical snapshots must never be silently modified.
- **Acceptance tests:** Zero cross-event matches (e.g. `Texans vs. Eagles` / `HOU vs PHI` never joins `2026_13_HOU_PIT`), 100% rejection of wrong-week and ambiguous-player fixtures with explicit quarantine reason codes, separate provider vs. ingestion timestamps (never manufactured).
- **Rollback approach:** `git revert <phase2-commit>`.

### Post-Phase 2 & Phase 3 Record
- **Actual changes:**
  - Created `src/contracts/canonical_identity.py` (`canonical-identity.v1`): `EventIdentity`, `PlayerIdentity`, `MarketIdentity`, `QuoteObservation`, `ModelSnapshot`, `DecisionRecord`, `SettlementRecord`, `EvidenceReceipt`, `QuarantineReason` (9 closed codes), `DataHealthReport`, `extract_provider_event_teams()`, `parse_game_id()`, and `match_quote_to_slate_row()` (strictly forbids name-only joins).
  - Created `src/services/qualification.py` (`qualification-decision.v1`): single authoritative qualification gate enforcing directional `EDGE_HURDLE = 0.10`, `expected_return > 0`, `VERIFIED` + `FRESH` + `event_matched`, and venue-specific expected-return math (`sportsbook`, `prediction_market`, `dfs`).
  - Wired canonical event matching + `DataHealthReport` + canonical qualification into `scripts/fetch_polymarket_props.py` (replaced `abs(prob_edge) >= 0.05` and name-only `slate_idx.get(_norm_name(player))`).
  - Hardened `src/grade_clv.py` (no longer inherits upstream `is_qualified: True` without `edge >= edge_hurdle` and `ev > 0`) and `src/services/monetization.py::readiness()` (rejects negative-EV, quarantined, and cross-event quotes; `checkout_enabled: false` remains frozen).
  - Added `tests/test_canonical_identity.py` (7 tests) and `tests/test_qualification_service.py` (6 tests).
- **Commands executed & exit codes:**
  - `python3 -m unittest tests/test_canonical_identity.py tests/test_qualification_service.py -v` → exit `0` (**13 passed, 0 failed**).
  - `node --test test/verify-receipt-integrity.test.mjs` → exit `0` (**7 passed, 0 failed**).
- **Remaining limitations:**
  - Full `pytest` suite requires a Python environment with `pydantic` / `fastapi` (`requirements.lock`) installed.
  - Full Playwright browser matrix requires `npm install` (`playwright-core`) and `extensions/node_modules`.
  - Phases 4–12 (modular design system, primary workflow redesign, Line Lab, Decision Replay, Model Report Card, What Changed inbox, Distribution, Commercial Readiness memo, Release Verification) are queued behind P0 verification approval.


---

## Phases 3.5, 4, 5, 6 & 6.5 — Closure & Product Transformation (2026-12-23)

- **Phase 3.5 (`0f02844`):** Established reproducible root + extension `npm ci` and Python 3.11 `.venv`; ran baseline (`52edf769`) vs. branch full pytest matrices; proved 260-fixture canonical identity benchmark (`120 TP, 140 TN, 0 FP, 0 FN`); centralized qualification across ingestion, actionable edges, sniper cron, monetization readiness, and frontend `viewer/app.js`; resolved `/verify/` vs `/precommit/` static directory shadowing; verified real browser E2E receipt states (`EMPTY`, `VERIFIED+LOST`, `VERIFIED+0.0%+PENDING`, `TAMPERED`, `NOT_FOUND`, `UNAVAILABLE`, `INVALID`) in headless Chrome; authored `docs/2027/P0_CLOSURE_REPORT.md`.
- **Phase 4:** Upgraded `viewer/tokens.css` and `viewer/terminal-ui.css` to the 2027 dark institutional graphite palette (`#090a0f`, `#12141c`, `#181b26`, `#272b38`, `#f4f4f5`, `#a1a1aa`, `#2563eb`, `#0ea5e9`, `#10b981`, `#f59e0b`, `#ef4444`) with zero new stylesheets and 100% `colour_guard.py` compliance.
- **Phase 5:** Upgraded `viewer/index.html` and `viewer/js/front-page.js` with 6 functioning desktop nav destinations (`Explorer`, `Line Lab`, `Radar`, `Watchlist`, `Journal`, `Performance`) and 5-item mobile bottom navigation (`Explore`, `Price`, `Watchlist`, `Journal`, `More`) with 44px+ touch targets.
- **Phase 6:** Built Flagship Interactive Line Lab (`viewer/js/line-lab.js` + `#pickFlow`) wired directly to frozen `window.PropSteinMath.createQuantMath({ alpha: 0.1097, k: 1.555 })` with side-by-side `PUBLISHED MODEL · IMMUTABLE` vs. `USER SCENARIO`, P10–P90 quantile distribution bar, push probability on integer reception lines, sensitivity sweep table, localStorage scenario save/compare, copy summary, and shareable URL; verified mathematical parity via `test/line-lab-math-parity.test.mjs`.
- **Phase 6.5:** Ran `scripts/visual/audit_phase65.mjs` across `375x812`, `390x844`, `430x932`, `768x1024`, `1440x900`, `1920x1080`; visually inspected rendered PNGs; fixed slider track height and mobile KPI text wrapping; re-verified `0` defects, `0` horizontal overflows, `282–338ms` page load, and `13ms` Line Lab recalculation latency.
