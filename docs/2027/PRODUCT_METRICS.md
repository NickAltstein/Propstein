# PropStein 2027 — Product Metrics

## North-Star Metric
Weekly returning users who complete a meaningful research workflow (pricing a line, running a scenario, inspecting a replay, or verifying a receipt) on **at least two distinct days**.

## Tracked Event Taxonomy (Privacy-Respecting, Zero PII)
- `research_opened`
- `player_searched`
- `line_priced`
- `scenario_changed`
- `scenario_saved`
- `watchlist_added`
- `research_revisited`
- `receipt_opened`
- `receipt_verified`
- `receipt_failed`
- `audit_downloaded`
- `widget_loaded`
- `share_created`
- `share_opened`
- `alert_eligible`
- `alert_dispatched`
- `alert_opened`
- `entitlement_encountered`
- `checkout_blocked`

## Rules
- No PII in URLs or analytics payloads.
- No private research notes in analytics payloads.
- Never fabricate metrics or display placeholder subscriber/usage counts.
