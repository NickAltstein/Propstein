# PropStein 2027 — Phase 3.5 Independent Engineering Closure Report (P0)

**Branch:** `propstein-2027/p0-foundation`  
**Reference Baseline Commit:** `52edf7693e2d7cdf3f15b48f9073beb5bba45ae8`  
**Closure Date:** 2026-12-23  
**Production Deployment / Billing Status:** Untouched (`config/monetization.json` `checkout_enabled: false`, zero push/merge/deploy)

---

## 1. Reproducible Environment & Baseline vs. Implementation Matrix

### Environment Setup
- **Root JS dependencies:** `npm ci` (32 packages, lockfile-pinned, exit `0`)
- **Extension dependencies:** `cd extensions && npm ci` (36 packages, lockfile-pinned, exit `0`)
- **Isolated Python environment:** Python 3.11.18 via `uv venv --python 3.11 .venv` (72 declared dependencies including `pytest`, `pydantic`, `fastapi`, `httpx`, `pandas`, `numpy`, `scipy`, `statsmodels`, `stripe`, exit `0`)
- **Isolated Baseline Worktree:** `Propstein-baseline` checked out at `52edf7693e2d7cdf3f15b48f9073beb5bba45ae8` (detached HEAD)

### Test Matrix Comparison (Baseline `52edf769` vs. `propstein-2027/p0-foundation`)
| Suite | Baseline (`52edf769`) | Implementation Branch | Delta / Notes |
| --- | --- | --- | --- |
| `npm run test:extensions` | — | **170 passed, 0 failed** (exit `0`) | Full Chrome extension suite green |
| `.venv/bin/python -m pytest` (full suite) | `1010 passed, 5 failed, 3 skipped, 52 errors` | **`1035+ passed`, 5 pre-existing failed, 3 skipped, 52 pre-existing errors** | **0 new regressions** after fixing all 7 initial branch regressions; 52 errors are `tests/ledger/conftest.py` invoking `sudo` without `LEDGER_ADMIN_URL`; 4 failures are `research/drive-rec-v2` missing unversioned `.joblib` artifacts; 1 failure is sandbox loopback on `test_worker_startup.py` |
| Phase 1–3.5 new unit & contract suites (`test_canonical_identity.py`, `test_qualification_service.py`, `test_identity_benchmark_260.py`, `test_receipt_roundtrip_parity.py`, `verify-receipt-integrity.test.mjs`, `verify-receipt-browser-e2e.test.mjs`) | N/A | **100% PASS** (exit `0`) | All new P0 closure tests verified |
| `scripts/fetch_polymarket_props.py --selftest` | — | **`polymarket selftest: ALL PASS`** (exit `0`) | Exercises production ingestion path |
| `scripts/visual/colour_guard.py --check` | PASS | **PASS** (exit `0`) | Zero unapproved colours, brand files untouched |
| `scripts/check_public_sync.py` | PASS | **PASS** (exit `0`) | `public/` synced with `viewer/` |
| `test/viewer-page-load.test.mjs` | — | **2/2 PASS** (`1666` viewer paths loaded, exit `0`) | Verified in real headless Chrome |
| `test/verify-receipt-browser-e2e.test.mjs` | — | **1/1 PASS** (9 real browser assertions in 945ms, exit `0`) | All routes & failure states verified |

---

## 2. Canonical Sports Data Identity Benchmark (260 Labeled Fixtures)

Implemented in [`tests/test_identity_benchmark_260.py`](../../tests/test_identity_benchmark_260.py) exercising `src/contracts/canonical_identity.py` (`match_quote_to_slate_row` + `validate_market_and_book`) against real committed `viewer/slate_2026_w13.json` players alongside explicitly labeled synthetic fixtures:

| Category | Fixtures | Expected Outcome | Result |
| --- | ---: | --- | --- |
| Valid same-event (real W13 slate players) | 50 | Accepted | **50/50 TP** |
| Wrong-week / different-date event | 50 | Quarantined (`EVENT_MISMATCH`) | **50/50 TN** |
| Duplicate player name (disambiguated by team vs. ambiguous) | 20 | 10 Accepted, 10 Quarantined (`AMBIGUOUS_PLAYER`) | **10/10 TP, 10/10 TN** |
| Timezone boundary (UTC rollover vs. wrong day) | 20 | 20 Accepted (valid UTC midnight rollover) | **20/20 TP** |
| Rescheduled event (within ±24h tolerance) | 20 | 20 Accepted | **20/20 TP** |
| Alternate line (valid market & line) | 20 | 20 Accepted | **20/20 TP** |
| Ambiguous player (same name, no disambiguating team) | 20 | Quarantined (`AMBIGUOUS_PLAYER`) | **20/20 TN** |
| Missing event context (no title / teams / date) | 20 | Quarantined (`MISSING_EVENT_CONTEXT`) | **20/20 TN** |
| Incorrect / unsupported market | 20 | Quarantined (`MARKET_MISMATCH`) | **20/20 TN** |
| Suspended / closed / zero-liquidity market | 20 | Quarantined (`SUSPENDED_MARKET`) | **20/20 TN** |
| **Total** | **260** | **120 positive / 140 negative** | **120 TP, 140 TN, 0 FP, 0 FN (100.0% precision, 100.0% recall, 100.0% reason accuracy)** |

---

## 3. Authoritative Qualification Centralization Matrix

All consumers verified to enforce `src/services/qualification.py` (`qualification-decision.v1`: `VERIFIED` status, directional probability edge `>= 0.10`, `expected_return > 0`, event matched, fresh quote, non-quarantined):

| Consumer | File | Enforcement Status |
| --- | --- | --- |
| Canonical Qualification Service | `src/services/qualification.py` | Authoritative source (`evaluate_qualification`, `QUALIFICATION_POLICY_VERSION`) |
| Polymarket Ingestion Adapter | `scripts/fetch_polymarket_props.py` | Delegates to `evaluate_qualification`; single-venue `OBSERVED` quotes never qualify |
| Actionable Edges Service | `src/services/actionable_edges.py` | Enforces `quarantine_reason` + `EVENT_MISMATCH` guard + canonical qualification |
| Alert Dispatcher (`sniper_cron`) | `scripts/sniper_cron.py` | Requires `VERIFIED`, `edge >= 0.10`, `expected_return > 0`, non-quarantined |
| Commercial Readiness Gate | `src/services/monetization.py` | Enforces canonical identity match + `VERIFIED` + `is_qualified`; `checkout_enabled: false` |
| Frontend Sniper Alert Gate | `viewer/app.js` (`checkSniperAlerts`) | Requires `ev.is_qualified && isVerified && edge >= 0.10 && expectedReturn > 0` |

---

## 4. End-to-End Real Receipt Verification & Route Resolution

- **Python ↔ JavaScript Canonicalization Parity (`tests/test_receipt_roundtrip_parity.py`):** Verified SHA-256 parity between Python (`_jcs_normalize` RFC 8785 whole-number float normalization) and `viewer/lib/receipt-verifier.js` (`canonicalJson` + `sha256Hex`) across `0.0` CLV, negative CLV (`-2.4%`), `LOST`, `PENDING`, and `TAMPERED` payloads.
- **Route Collision Resolved:** Moved precommit log from `viewer/verify/index.html` → `viewer/precommit/index.html` and updated `vercel.json` so `/verify/`, `/verify/{id}`, `/verify/?id={id}`, `/r/{hash}`, and `/precommit/` all resolve cleanly without static-directory shadowing.
- **Live Browser Verification (`test/verify-receipt-browser-e2e.test.mjs`):** Confirmed in headless Chrome that `/verify/` renders `EMPTY` (zero hardcoded Giannis winners), valid receipts verify as `VERIFIED` while preserving `LOST` / `PENDING` / `0.0%` / `-2.4%`, altered payloads fail as `TAMPERED`, 404s render `NOT_FOUND`, 503s render `UNAVAILABLE`, and malformed IDs fail closed as `INVALID`.

---

## 5. Known Pre-Existing Baseline Limitations (Unchanged)
1. `tests/ledger/*` (52 tests) require `LEDGER_ADMIN_URL` pointing to a running Postgres instance; without it, `tests/ledger/conftest.py` attempts `sudo` and errors in sandboxed/unprivileged environments (identical on baseline `52edf769`).
2. `research/drive-rec-v2/tests/test_decision_2d.py` (4 tests) require unversioned `.joblib` model artifacts absent from git (identical on baseline `52edf769`).
3. `test/offline-slate-browser.test.mjs` occasionally times out under headless Chrome service-worker activation when run concurrently with other Playwright suites; tracked separately.
