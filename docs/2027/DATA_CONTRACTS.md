# PropStein 2027 — Data Contracts

## Phase 1: Public Verification Contract (`receipt-verification.v1`)
- **Verification states (closed):** `EMPTY`, `LOADING`, `VERIFIED`, `UNVERIFIED`, `NOT_FOUND`, `INVALID`, `TAMPERED`, `INCOMPLETE`, `UNAVAILABLE`.
- **Settlement states (closed, independent of verification):** `PENDING`, `WON`, `LOST`, `PUSH`, `VOID`, `UNKNOWN`.
- **Numeric rules:**
  - `0` is a valid numeric value (`0.0%`, `0.0`).
  - `null` / `undefined` / `NaN` render as `—` (`UNKNOWN`), never substituted with default numbers.
  - Positive signed values render with `+`; zero renders without `+`/`-`; negative values render with `-` (never `+-`).
- **Digest verification:** Canonical JSON (sorted keys, compact separators) SHA-256 recomputed client-side when canonical payload fields are present; digest consistency is distinguished from authenticated provenance and independent publication-time proof.

## Phase 2: Canonical Sports Data Identity (`canonical-identity.v1`)
Entities (to be implemented in `src/contracts/canonical_identity.py`):
- `EventIdentity`: `canonical_event_id`, `sport`, `season`, `week_or_date`, `home_team`, `away_team`, `scheduled_start_utc`, `raw_provider_event_id`, `raw_event_title`.
- `PlayerIdentity`: `canonical_player_id`, `normalized_name`, `display_name`, `team`, `position`, `aliases`, `raw_provider_player_name`.
- `MarketIdentity`: `canonical_market_id`, `sport`, `canonical_event_id`, `canonical_player_id`, `stat_type`, `period`, `line`, `side`, `provider_outcomes`.
- `QuoteObservation`: `quote_id`, `market_id`, `provider`, `over_odds`, `under_odds`, `provider_timestamp_utc` (never manufactured from ingestion time), `ingested_at_utc`, `validated_at_utc`, `published_at_utc`, `raw_payload_hash`.
- `ModelSnapshot`, `DecisionRecord`, `SettlementRecord`, `EvidenceReceipt`.
- **Quarantine reason codes:** `EVENT_MISMATCH`, `SLATE_MISMATCH`, `PLAYER_AMBIGUOUS`, `MARKET_MISMATCH`, `OUTCOME_AMBIGUOUS`, `MISSING_PROVIDER_TIMESTAMP`, `CONTEXT_UNTIMESTAMPED`, `STALE_QUOTE`, `INSUFFICIENT_EVIDENCE`.

## Phase 3: Canonical Qualification Decision (`qualification-decision.v1`)
Required output fields from `src/services/qualification.py`:
- `decision_id`, `policy_version`, `event_id`, `market_id`, `model_snapshot_id`, `quote_receipt_id`, `verification_status`, `freshness_status`, `model_probability`, `market_probability`, `directional_probability_edge`, `expected_return`, `decision_status`, `rejection_reasons`, `evaluated_at`.
