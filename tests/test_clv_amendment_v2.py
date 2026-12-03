"""Tests for Commit 0: AMEND-003 CLV estimand, ladder translation, shadow ledger, and qualification_policy."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from api.main import app
from src.closing_snapshot_cron import (
    closing_receipt_payload,
    closing_receipt_payload_v2,
    verify_closing_receipt_hash,
)
from src.crypto_utils import canonical_json_sha256
from src.contracts.qualification_policy import (
    build_qualification_policy,
    compute_policy_spec_hash,
    fail_closed_action_fields,
    verify_qualification_policy,
)
from src.ledger.close_match import (
    AMENDMENT_003_EFFECTIVE_AT,
    AMENDMENT_003_EFFECTIVE_AT_ISO,
    CLOSE_AFTER_CUTOFF,
    CLOSE_CAPTURE_TOO_OLD,
    CLOSE_EXACT,
    CLOSE_MISSING_CUTOFF_TIMES,
    CLOSE_MISSING_DEPTH,
    CLOSE_MISSING_SPREAD,
    CLOSE_QUOTE_AFTER_CAPTURE,
    CLOSE_STALE_QUOTE,
    CLOSE_THIN_DEPTH,
    CLOSE_TRANSLATED,
    CLOSE_UNEVALUABLE,
    CLOSE_WIDE_SPREAD,
    LINE_CHANGED,
    TRANSLATION_METHOD_HASH,
    UNKNOWN_CLOSE_VENUE,
    CloseQuote,
    _quality_reason,
    LadderRung,
    devig_two_way_american,
    evaluate_post_amendment_close,
    load_close_quality_config,
    match_close,
    sum_of_implied_probs,
)
from src.ledger.clv_decomposition import (
    clv_stratum_key,
    decompose_price_clv,
    summarize_price_clv_by_stratum,
    summarize_price_clv_cohort,
)
from src.ledger.migrate import MIGRATIONS, guard_historical_close_rows
from src.ledger.shadow_ledger import build_shadow_entry, shadow_ledger_can_unfreeze_paid_access


def test_legacy_line_changed_preserved_pre_amendment():
    expected = CloseQuote(
        event_id="evt-1",
        market="receiving_yards",
        selection="OVER",
        line=49.5,
        settlement_rules="standard",
        over_american_odds=-110,
        under_american_odds=-110,
        quote_source="polymarket",
    )
    observed = CloseQuote(
        event_id="evt-1",
        market="receiving_yards",
        selection="OVER",
        line=50.5,
        settlement_rules="standard",
        over_american_odds=-115,
        under_american_odds=-105,
        quote_source="polymarket",
        quoted_at="2026-11-17T23:00:00+00:00",
        scheduled_start="2026-11-18T01:00:00+00:00",
    )
    assert match_close(expected, observed).reason_code == LINE_CHANGED
    # Observations captured on 2026-11-18 (before 2026-12-04T05:00:00Z) stay under pre-amendment rules
    res = evaluate_post_amendment_close(
        event_id="evt-1",
        market="receiving_yards",
        selection="OVER",
        entry_line=49.5,
        entry_devig_p=0.50,
        observed=observed,
        closing_ladder=[
            LadderRung(line=48.5, over_american_odds=-125, under_american_odds=105),
            LadderRung(line=50.5, over_american_odds=-115, under_american_odds=-105),
        ],
        observed_at="2026-11-18T12:00:00+00:00",
    )
    assert res.close_state == LINE_CHANGED
    assert res.closing_snapshot_hash is None
    assert res.derived is False


START = "2026-12-04T18:00:00+00:00"
AT_CUTOFF = "2026-12-04T17:55:00+00:00"  # exactly start - 5 min
DEEP = {"over_ask_depth_usd": 80.0, "under_ask_depth_usd": 60.0}


def _obs(line=49.5, over=-110, under=-110, source="polymarket", quoted_at=AT_CUTOFF,
         captured_at=AT_CUTOFF,
         scheduled_start=START, **depth):
    kwargs = dict(DEEP)
    kwargs.update(depth)
    return CloseQuote(
        event_id="evt-q",
        market="receiving_yards",
        selection="OVER",
        line=line,
        settlement_rules="standard",
        over_american_odds=over,
        under_american_odds=under,
        quote_source=source,
        quoted_at=quoted_at,
        captured_at=captured_at,
        scheduled_start=scheduled_start,
        **kwargs,
    )


def _eval(observed, ladder=(), cfg=None, entry_line=49.5):
    return evaluate_post_amendment_close(
        event_id="evt-q",
        market="receiving_yards",
        selection="OVER",
        entry_line=entry_line,
        entry_devig_p=0.50,
        observed=observed,
        closing_ladder=ladder,
        raw_provider_payload_sha256="a" * 64,
        close_quality_config=cfg,
    )


def test_section_14_config_values():
    cfg = load_close_quality_config()
    assert cfg["version"] == "2026.12.03-2"
    assert cfg["status"] == "APPROVED"
    assert cfg["grades_nothing_until_section_14_approved"] is False
    assert cfg["close_cutoff_offset_sec"] == 300
    assert cfg["max_capture_age_sec"] == 600
    assert cfg["registered_close_source"] == {"nfl": "polymarket"}
    assert cfg["nfl_outside_reference"] is None
    assert cfg["excluded_evidence"][0]["path"] == "data/close_quality_captures_orphaned.jsonl"
    poly = cfg["venues"]["polymarket"]
    assert poly == {"max_sum_implied_prob": 1.15, "min_smaller_side_best_ask_depth_usd": 50.0,
                    "max_provider_quote_age_sec": 900}
    # Kalshi was not part of the decision: null thresholds, so its closes are unevaluable.
    assert cfg["venues"]["kalshi"] == {"max_sum_implied_prob": None, "min_smaller_side_best_ask_depth_usd": None,
                                        "max_provider_quote_age_sec": None}
    for venue_cfg in cfg["venues"].values():
        assert "max_bid_ask_spread_prob" not in venue_cfg


def test_post_amendment_close_exact_and_translated_ladder():
    exact = _eval(_obs(over=-125, under=105))
    assert exact.close_state == CLOSE_EXACT
    assert exact.derived is False
    assert exact.closing_snapshot_hash is not None
    assert exact.translated_close_devig_p > 0.50

    ladder = [
        LadderRung(line=48.5, over_american_odds=-130, under_american_odds=110, **DEEP),
        LadderRung(line=50.5, over_american_odds=-110, under_american_odds=-110, **DEEP),
    ]
    tr = _eval(_obs(line=50.5), ladder=ladder)
    assert tr.close_state == CLOSE_TRANSLATED
    assert tr.derived is True
    assert tr.translation_method_hash == TRANSLATION_METHOD_HASH
    assert tr.low_rung == ladder[0]
    assert tr.high_rung == ladder[1]
    assert tr.interpolation_weight == 0.5
    assert tr.closing_snapshot_hash is not None
    p_low, _ = devig_two_way_american(-130, 110)
    p_high, _ = devig_two_way_american(-110, -110)
    assert tr.translated_close_devig_p == pytest.approx((p_low + p_high) / 2.0, abs=1e-5)

    # Single closing number with no neighboring bracketing rung -> CLOSE_UNEVALUABLE
    uneval = _eval(_obs(line=50.5))
    assert uneval.close_state == CLOSE_UNEVALUABLE
    assert uneval.reason_code == "NO_BRACKETING_RUNGS"
    assert uneval.closing_snapshot_hash is None


def test_spread_is_sum_of_implied_probabilities_at_115():
    # -110/-110 sums to 1.0476; -150/+100 to 1.1000; -223/-300 (CeeDee's 69.5) to 1.44.
    assert sum_of_implied_probs(-110, -110) == pytest.approx(1.047619, abs=1e-6)
    assert _eval(_obs(over=-150, under=100)).close_state == CLOSE_EXACT
    # -160/+105: 0.6154 + 0.4878 = 1.1032 -> passes; -200/-120: 0.6667 + 0.5455 = 1.2121 -> wide.
    assert _eval(_obs(over=-160, under=105)).close_state == CLOSE_EXACT
    wide = _eval(_obs(over=-200, under=-120))
    assert (wide.close_state, wide.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_WIDE_SPREAD)
    ceedee = _eval(_obs(over=-223, under=-300))
    assert (ceedee.close_state, ceedee.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_WIDE_SPREAD)


def test_depth_floor_is_smaller_side_best_ask_50():
    ok = _eval(_obs(over_ask_depth_usd=50.0, under_ask_depth_usd=900.0))
    assert ok.close_state == CLOSE_EXACT
    thin = _eval(_obs(over_ask_depth_usd=900.0, under_ask_depth_usd=49.99))
    assert (thin.close_state, thin.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_THIN_DEPTH)


@pytest.mark.parametrize("depth", [
    {"over_ask_depth_usd": None},
    {"under_ask_depth_usd": None},
    {"over_ask_depth_usd": float("nan")},
    {"under_ask_depth_usd": "n/a"},
])
def test_missing_depth_fails_closed(depth):
    res = _eval(_obs(**depth))
    assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_MISSING_DEPTH)
    assert res.closing_snapshot_hash is None


def test_missing_price_fails_closed():
    res = _eval(_obs(over=None))
    assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, "INCOMPLETE_PRICE")
    # A price the spread measure cannot read fails closed as a missing spread.
    assert _quality_reason(-110, 0, 80.0, 80.0, load_close_quality_config()["venues"]["polymarket"]) == CLOSE_MISSING_SPREAD


@pytest.mark.parametrize("source", ["draftkings", "unknown", "", "fanduel"])
def test_unknown_venue_fails_closed(source):
    res = _eval(_obs(source=source))
    assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, UNKNOWN_CLOSE_VENUE)


def test_kalshi_without_approved_thresholds_fails_closed():
    res = _eval(_obs(source="kalshi"))
    assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, "UNAPPROVED_CLOSE_QUALITY_CONFIG")


def test_cutoff_is_five_minutes_before_scheduled_start():
    assert _eval(_obs(captured_at="2026-12-04T17:54:59+00:00",
                      quoted_at="2026-12-04T17:54:59+00:00")).close_state == CLOSE_EXACT
    assert _eval(_obs(captured_at=AT_CUTOFF)).close_state == CLOSE_EXACT
    for later in ("2026-12-04T17:55:01+00:00", "2026-12-04T17:59:00+00:00", START):
        res = _eval(_obs(captured_at=later))
        assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_AFTER_CUTOFF)
        assert res.translated_close_devig_p is None


@pytest.mark.parametrize("times", [
    {"captured_at": None},
    {"captured_at": "2026-12-04T17:55:00"},  # no timezone
    {"scheduled_start": None},
    {"scheduled_start": "2026-12-04T18:00:00"},  # no timezone
])
def test_missing_cutoff_times_fail_closed(times):
    res = _eval(_obs(**times))
    assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_MISSING_CUTOFF_TIMES)


def test_capture_age_is_bounded_at_fixed_cutoff():
    at_limit = _eval(_obs(captured_at="2026-12-04T17:45:00+00:00",
                          quoted_at="2026-12-04T17:44:00+00:00"))
    assert at_limit.close_state == CLOSE_EXACT
    too_old = _eval(_obs(captured_at="2026-12-04T17:44:59+00:00",
                         quoted_at="2026-12-04T17:44:00+00:00"))
    assert (too_old.close_state, too_old.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_CAPTURE_TOO_OLD)


def test_provider_time_cannot_stand_in_for_capture_time():
    # An old provider update cannot make a post-cutoff capture timely.
    late = _eval(_obs(captured_at="2026-12-04T17:55:01+00:00",
                      quoted_at="2026-12-04T17:40:00+00:00"))
    assert (late.close_state, late.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_AFTER_CUTOFF)
    missing_capture = _eval(_obs(captured_at=None, quoted_at=AT_CUTOFF))
    assert (missing_capture.close_state, missing_capture.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_MISSING_CUTOFF_TIMES)
    # A pre-amendment provider update cannot bypass the new checks when captured later.
    stale = _eval(_obs(quoted_at="2026-12-03T17:55:00+00:00"))
    assert (stale.close_state, stale.reason_code) == (CLOSE_UNEVALUABLE, CLOSE_STALE_QUOTE)


def test_provider_quote_age_and_order_are_checked():
    assert _eval(_obs(quoted_at="2026-12-04T17:40:00+00:00")).close_state == CLOSE_EXACT
    for quoted_at, reason in (
        ("2026-12-04T17:39:59+00:00", CLOSE_STALE_QUOTE),
        (None, CLOSE_STALE_QUOTE),
        ("bad timestamp", CLOSE_STALE_QUOTE),
        ("2026-12-04T17:55:01+00:00", CLOSE_QUOTE_AFTER_CAPTURE),
    ):
        result = _eval(_obs(quoted_at=quoted_at))
        assert (result.close_state, result.reason_code) == (CLOSE_UNEVALUABLE, reason)


def test_capture_time_is_bound_into_close_receipt_hash():
    at_cutoff = _eval(_obs())
    one_minute_earlier = _eval(_obs(captured_at="2026-12-04T17:54:00+00:00",
                                    quoted_at="2026-12-04T17:54:00+00:00"))
    assert at_cutoff.close_state == one_minute_earlier.close_state == CLOSE_EXACT
    assert at_cutoff.closing_snapshot_hash != one_minute_earlier.closing_snapshot_hash


def test_ladder_rungs_must_pass_the_same_gates():
    good = LadderRung(line=48.5, over_american_odds=-130, under_american_odds=110, **DEEP)
    for bad, reason in (
        (LadderRung(line=50.5, over_american_odds=-110, under_american_odds=-110), "RUNG_" + CLOSE_MISSING_DEPTH),
        (LadderRung(line=50.5, over_american_odds=-110, under_american_odds=-110,
                    over_ask_depth_usd=80.0, under_ask_depth_usd=10.0), "RUNG_" + CLOSE_THIN_DEPTH),
        (LadderRung(line=50.5, over_american_odds=-200, under_american_odds=-120, **DEEP), "RUNG_" + CLOSE_WIDE_SPREAD),
    ):
        res = _eval(_obs(line=51.5), ladder=[good, bad], entry_line=49.5)
        assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, reason)


@pytest.mark.parametrize("change", [
    {"status": "UNAPPROVED_PLACEHOLDER"},
    {"grades_nothing_until_section_14_approved": True},
    {"close_cutoff_offset_sec": None},
    {"max_capture_age_sec": None},
    {"max_capture_age_sec": -1},
    {"venues": {"polymarket": {"max_sum_implied_prob": 1.15, "min_smaller_side_best_ask_depth_usd": 50.0}}},
    {"venues": {"polymarket": {"max_sum_implied_prob": 1.15,
                                "min_smaller_side_best_ask_depth_usd": 50.0,
                                "max_provider_quote_age_sec": -1}}},
    {"venues": {"polymarket": {"max_sum_implied_prob": None, "min_smaller_side_best_ask_depth_usd": 50.0}}},
    {"venues": {"polymarket": {"max_sum_implied_prob": 1.15, "min_smaller_side_best_ask_depth_usd": None}}},
    # The old field name is not read: a config carrying only it grades nothing.
    {"venues": {"polymarket": {"max_bid_ask_spread_prob": 1.15, "min_smaller_side_best_ask_depth_usd": 50.0}}},
])
def test_unapproved_or_incomplete_config_fails_closed(change):
    cfg = {**load_close_quality_config(), **change}
    res = _eval(_obs(), cfg=cfg)
    assert (res.close_state, res.reason_code) == (CLOSE_UNEVALUABLE, "UNAPPROVED_CLOSE_QUALITY_CONFIG")


def test_v1_and_v2_closing_snapshot_hashes_verify_independently():
    v1_payload = closing_receipt_payload(
        {
            "event_id": "evt-1",
            "player_id": "p-1",
            "book": "polymarket",
            "market": "receiving_yards",
            "closing_line": 49.5,
            "closing_over_odds": -110,
            "closing_under_odds": -110,
            "closing_fair_line": 50.0,
            "provider_event_id": "pe-1",
            "provider_update_ts": 1700000000000,
            "raw_provider_payload_sha256": "c" * 64,
        },
        captured_at="2026-11-17T20:00:00Z",
        kickoff_at="2026-11-17T21:00:00Z",
    )
    v1_hash = canonical_json_sha256(v1_payload)
    assert verify_closing_receipt_hash(v1_payload, v1_hash) is True

    v2_payload = closing_receipt_payload_v2(
        event_id="evt-2",
        player_id="p-1",
        book="polymarket",
        market="receiving_yards",
        close_state=CLOSE_TRANSLATED,
        entry_line=49.5,
        closing_line=50.5,
        closing_over_odds=-110,
        closing_under_odds=-110,
        closing_devig_pair=[0.5, 0.5],
        translated_close_devig_p=0.521,
        low_rung={"line": 48.5, "over_american_odds": -130, "under_american_odds": 110},
        high_rung={"line": 50.5, "over_american_odds": -110, "under_american_odds": -110},
        interpolation_weight=0.5,
        raw_provider_payload_sha256="d" * 64,
        captured_at="2026-11-18T20:00:00Z",
        kickoff_at="2026-11-18T21:00:00Z",
    )
    v2_hash = canonical_json_sha256(v2_payload)
    assert verify_closing_receipt_hash(v2_payload, v2_hash) is True
    assert v1_payload["schema"] == "propwire.closing_snapshot.v1"
    assert v2_payload["schema"] == "propwire.closing_snapshot.v2"


def test_price_clv_decomposition_and_shadow_ledger_isolation():
    # Same yard, worse juice -> strictly negative CLV (never a push)
    worse_juice = decompose_price_clv(
        "sig-1",
        close_state=CLOSE_EXACT,
        quote_source="polymarket",
        entry_devig_p=0.54,
        translated_close_devig_p=0.50,
        is_confirmatory=True,
    )
    assert worse_juice.line_component == 0.0
    assert worse_juice.juice_component < 0.0
    assert worse_juice.total_price_clv_pp < 0.0
    assert worse_juice.book_execution_component == 0.0

    # Shadow ledger computes book_execution_component only within one quote_source class
    shadow_clv = decompose_price_clv(
        "sig-2",
        close_state=CLOSE_TRANSLATED,
        quote_source="odds_api:circa",
        entry_devig_p=0.51,
        translated_close_devig_p=0.54,
        raw_close_devig_p_at_close_line=0.50,
        is_confirmatory=False,
        best_tape_devig_p=0.525,
        best_tape_quote_source="odds_api:circa",
    )
    assert shadow_clv.line_component == pytest.approx(4.0, abs=1e-4)
    assert shadow_clv.juice_component == pytest.approx(-1.0, abs=1e-4)
    assert shadow_clv.book_execution_component == pytest.approx(1.5, abs=1e-4)

    with pytest.raises(ValueError, match="one quote_source class"):
        decompose_price_clv(
            "sig-bad",
            close_state=CLOSE_EXACT,
            quote_source="odds_api:circa",
            entry_devig_p=0.51,
            translated_close_devig_p=0.52,
            is_confirmatory=False,
            best_tape_devig_p=0.53,
            best_tape_quote_source="polymarket",
        )

    entry = build_shadow_entry(
        signal_id="sig-2",
        event_id="evt-2",
        market="receiving_yards",
        selection="OVER",
        quote_source="odds_api:circa",
        book="circa",
        source_ts="2026-11-18T12:00:00Z",
        entry_line=49.5,
        entry_american_odds=-110,
        entry_devig_p=0.51,
        best_tape_devig_p=0.525,
        decomposed=shadow_clv,
        closing_snapshot_hash="e" * 64,
    )
    assert entry.can_unfreeze_paid_access is False
    assert shadow_ledger_can_unfreeze_paid_access([entry]) is False

    with pytest.raises(ValueError, match="mixed price CLV strata"):
        summarize_price_clv_cohort([worse_juice, shadow_clv])

    conf_summary = summarize_price_clv_cohort([worse_juice])
    assert conf_summary["n_signals"] == 1
    assert conf_summary["n_derived"] == 0
    assert conf_summary["stratum"]["evidential_class"] == "confirmatory"
    assert conf_summary["ci_low"] <= conf_summary["mean_total_clv_pp"] <= conf_summary["ci_high"]

    by_stratum = summarize_price_clv_by_stratum([worse_juice, shadow_clv])
    assert set(by_stratum.keys()) == {
        clv_stratum_key(worse_juice),
        clv_stratum_key(shadow_clv),
    }
    assert by_stratum[clv_stratum_key(shadow_clv)]["n_derived"] == 1


def test_migration_004_registered_and_historical_guard_rejects_line_changed():
    assert any(name == "004_clv_amendment_v2" for name, _ in MIGRATIONS)
    sql = Path("db/migrations/004_clv_amendment_v2.sql").read_text(encoding="utf-8")
    assert "closing_references_protect_legacy_line_changed" in sql
    assert "OLD.reason_code = 'LINE_CHANGED'" in sql
    assert "OLD.close_state IS DISTINCT FROM NEW.close_state" in sql

    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value = [("row-legacy-1",)]
    with pytest.raises(RuntimeError, match="historical LINE_CHANGED"):
        guard_historical_close_rows(conn, ["row-legacy-1"])


def test_close_state_trigger_and_superseding_correction_row():
    rows: list[dict[str, object]] = [
        {
            "id": "close-row-1",
            "signal_id": "sig-1",
            "close_state": CLOSE_UNEVALUABLE,
            "reason_code": CLOSE_THIN_DEPTH,
            "supersedes_id": None,
        }
    ]

    def update_close_state(row_id: str, new_state: str) -> None:
        for row in rows:
            if row["id"] == row_id and row["close_state"] != new_state:
                raise RuntimeError("amendment guard: close_state/reason_code is immutable")

    def insert_superseding_row(prior_id: str, new_id: str, new_state: str, reason: str | None) -> None:
        assert any(r["id"] == prior_id for r in rows)
        rows.append(
            {
                "id": new_id,
                "signal_id": "sig-1",
                "close_state": new_state,
                "reason_code": reason,
                "supersedes_id": prior_id,
            }
        )

    with pytest.raises(RuntimeError, match="immutable"):
        update_close_state("close-row-1", CLOSE_EXACT)

    insert_superseding_row("close-row-1", "close-row-2", CLOSE_EXACT, None)
    assert len(rows) == 2
    assert rows[0]["close_state"] == CLOSE_UNEVALUABLE
    assert rows[1]["close_state"] == CLOSE_EXACT
    assert rows[1]["supersedes_id"] == "close-row-1"


def test_qualification_policy_hash_and_fail_closed_behavior():
    policy = build_qualification_policy()
    assert verify_qualification_policy(policy) is True
    assert policy["policy_spec_hash"] == compute_policy_spec_hash(policy)

    tampered = {**policy, "edge_bounds": {**policy["edge_bounds"], "min_edge_pp": 5.0}}
    assert verify_qualification_policy(tampered) is False

    # Self-consistent hash with tampered parameters must still fail against pinned registry
    tampered_rehashed = {**tampered, "policy_spec_hash": compute_policy_spec_hash(tampered)}
    assert verify_qualification_policy(tampered_rehashed) is False

    # Unregistered policy_version with valid self-hash must fail closed
    unregistered = build_qualification_policy(policy_version="2026.11.18-unregistered")
    assert verify_qualification_policy(unregistered) is False

    # Missing policy_version must fail closed
    missing_version = dict(policy)
    del missing_version["policy_version"]
    assert verify_qualification_policy(missing_version) is False

    sample_row = {"actionable": True, "actionable_stake": 0.02, "stake": 0.02, "qualified": True, "can_execute": True}
    assert fail_closed_action_fields(sample_row, policy)["actionable"] is True
    dead = fail_closed_action_fields(sample_row, tampered_rehashed)
    assert dead["actionable"] is False
    assert dead["actionable_stake"] == 0.0
    assert dead["stake"] == 0.0
    assert dead["qualified"] is False
    assert dead["can_execute"] is False
    assert fail_closed_action_fields(sample_row, None)["actionable"] is False

    client = TestClient(app)
    resp = client.get("/api/v1/edges?slate=2026_w7")
    assert resp.status_code == 200
    body = resp.json()
    assert verify_qualification_policy(body["qualification_policy"]) is True


def test_amendment_003_effective_timestamp_matches_doc_and_code():
    doc = Path("docs/protocol_amendments/AMEND-003-clv-estimand-and-ladder-translation.md").read_text(
        encoding="utf-8"
    )
    eff_match = re.search(r"Effective UTC Timestamp:\*\*\s*`([^`]+)`", doc)
    hist_match = re.search(r"captured before `([^`]+)`", doc)
    assert eff_match is not None
    assert hist_match is not None
    assert eff_match.group(1) == AMENDMENT_003_EFFECTIVE_AT_ISO == "2026-12-04T05:00:00Z"
    assert hist_match.group(1) == AMENDMENT_003_EFFECTIVE_AT_ISO
    assert AMENDMENT_003_EFFECTIVE_AT == datetime.fromisoformat(
        AMENDMENT_003_EFFECTIVE_AT_ISO.replace("Z", "+00:00")
    )


def test_amendment_003_unicode_allowlist():
    allowed = frozenset({"\u00a7", "\u2014"})
    paths = [
        Path("docs/protocol_amendments/AMEND-003-clv-estimand-and-ladder-translation.md"),
        Path("src/contracts/approved_qualification_policies.json"),
        Path("src/contracts/qualification_policy.py"),
        Path("src/ledger/close_match.py"),
        Path("src/ledger/clv_decomposition.py"),
        Path("src/ledger/shadow_ledger.py"),
        Path("db/migrations/004_clv_amendment_v2.sql"),
        Path("tests/test_clv_amendment_v2.py"),
    ]
    unexpected: list[str] = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for ch in text:
            if ord(ch) > 127 and ch not in allowed:
                unexpected.append(f"{path}:{ch!r}(U+{ord(ch):04X})")
    assert unexpected == []
