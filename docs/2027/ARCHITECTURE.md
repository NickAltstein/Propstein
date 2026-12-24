# PropStein 2027 — Architecture

## Active Production Topology (Verified at `52edf769`)
- **Frontend (Vercel):** Static site deployed from `viewer/` (`vercel.json` `outputDirectory: "viewer"`).
  - Primary app: `viewer/index.html`, `viewer/app.js`, `viewer/style.css`, `viewer/tokens.css`, `viewer/sw.js`.
  - Public receipt verification: `viewer/verify.html` + `viewer/verify-landing.js` (`/verify`, `/verify/:id*`), `viewer/r/index.html` + `viewer/r/receipt.js` (`/r/:hash`), `viewer/verify/index.html` + `viewer/verify/precommit.js` (`/precommit`, `/precommit/`).
  - Embeddable Line Pricer widget: `viewer/widget/line-pricer/`.
  - Static data feeds: `viewer/live_odds_feed.json`, `viewer/feeds/slate-index.json`, `viewer/slate_*.json`, `viewer/snapshots_*.json`.
- **Backend API (Railway):** FastAPI service (`api/main.py`, `railway.json`, `Dockerfile`).
  - Public receipt lookup: `GET /api/sniper/receipt/{alert_id}`, `GET /api/ledger`.
  - Billing & readiness (frozen by default): `GET /api/billing/readiness`, `POST /api/billing/create-checkout-session`, Stripe webhooks.
- **Data Ingestion & CI (GitHub Actions + Vercel Schedules):**
  - `.github/workflows/deploy_gate.yml` gates production deployment (`vercel.json` disables auto git deploy).
  - Scheduled scripts (`scripts/fetch_polymarket_props.py`, `scripts/autopilot.py`, `scripts/dispatch_edge_alerts.py`) write JSON snapshots to `viewer/` and `data/`.

## Target Incremental Architecture (2027)
1. **Truth & Verification Spine (Phase 1):** Pure deterministic verifier (`viewer/lib/receipt-verifier.js`) shared across `/verify` and `/r/:hash`, separating verification status from settlement status and recomputing canonical SHA-256 digests.
2. **Canonical Sports Data Identity (Phase 2):** Versioned contracts (`src/contracts/canonical_identity.py`) requiring canonical event identity + team-pair + kickoff matching before any quote joins a model row; explicit quarantine reason codes (`EVENT_MISMATCH`, `SLATE_MISMATCH`, `PLAYER_AMBIGUOUS`, `MARKET_MISMATCH`, `OUTCOME_AMBIGUOUS`, `MISSING_PROVIDER_TIMESTAMP`, `CONTEXT_UNTIMESTAMPED`, `STALE_QUOTE`, `INSUFFICIENT_EVIDENCE`) and read-only data-health reports.
3. **Single Qualification Service (Phase 3):** Authoritative policy (`src/services/qualification.py`) enforcing the preregistered 10pp directional hurdle (`EDGE_HURDLE = 0.10`), `expected_return > 0`, canonical event match, freshness, and verification status across all adapters, API, alerts, and readiness checks.
4. **Modular Frontend & Quantitative Research Terminal (Phases 4–11):** Incremental extraction under `viewer/` (design tokens, Line Lab, Decision Replay, Model Report Card, What Changed inbox, embeddable widget parity, server-enforced entitlements).
