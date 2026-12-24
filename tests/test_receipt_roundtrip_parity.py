"""Phase 3.5 §4 — Real Python-to-JavaScript Receipt Canonicalization & Verification Parity."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE_BIN = "/opt/homebrew/bin/node" if Path("/opt/homebrew/bin/node").exists() else "node"


def _jcs_normalize(value):
    """RFC 8785 (JCS) number normalization: whole-number floats serialize as ints to match JS JSON.stringify."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_jcs_normalize(v) for v in value]
    if isinstance(value, dict):
        return {k: _jcs_normalize(v) for k, v in value.items()}
    return value


def py_canonical_json(value) -> str:
    return json.dumps(_jcs_normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def py_sha256_hex(payload: dict) -> str:
    return hashlib.sha256(py_canonical_json(payload).encode("utf-8")).hexdigest()


def run_js_verifier(record: dict, options: dict | None = None) -> dict:
    script = r"""
const V = require('./viewer/lib/receipt-verifier.js');
const input = JSON.parse(process.argv[1]);
(async () => {
  const res = await V.verifyReceiptRecord(input.record, input.options || {});
  const pyCan = input.record && input.record.canonical_payload
    ? V.canonicalJson(input.record.canonical_payload)
    : null;
  console.log(JSON.stringify({ res, jsCanonical: pyCan }));
})();
"""
    proc = subprocess.run(
        [NODE_BIN, "-e", script, json.dumps({"record": record, "options": options or {}})],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout.strip())


class TestReceiptRoundTripParity(unittest.TestCase):
    def test_python_to_js_canonicalization_and_sha256_parity_lost_negative_clv(self):
        canonical = {
            "alert_id": "alrt_rt_001",
            "book": "Polymarket",
            "clv_pct": -3.2,
            "line": 64.5,
            "market": "receiving_yards",
            "player_name": "Puka Nacua",
            "result": "LOST",
            "side": "OVER",
        }
        digest = py_sha256_hex(canonical)
        out = run_js_verifier({
            **canonical,
            "receipt_hash": digest,
            "canonical_payload": canonical,
            "status": "GRADED",
        })
        self.assertEqual(out["jsCanonical"], py_canonical_json(canonical))
        self.assertEqual(out["res"]["verificationStatus"], "VERIFIED")
        self.assertEqual(out["res"]["settlementStatus"], "LOST")
        self.assertEqual(out["res"]["recomputedHash"], digest)
        self.assertEqual(out["res"]["fields"]["clvText"], "-3.2%")

    def test_zero_clv_and_pending_settlement(self):
        canonical = {
            "alert_id": "alrt_rt_zero",
            "clv_pct": 0.0,
            "line": 0.0,
            "player_name": "Zero Test Player",
            "status": "PENDING",
        }
        digest = py_sha256_hex(canonical)
        out = run_js_verifier({
            **canonical,
            "receipt_hash": digest,
            "canonical_payload": canonical,
        })
        self.assertEqual(out["res"]["verificationStatus"], "VERIFIED")
        self.assertEqual(out["res"]["settlementStatus"], "PENDING")
        self.assertEqual(out["res"]["fields"]["clvText"], "0.0%")
        self.assertEqual(out["res"]["fields"]["lineText"], "0.0")

    def test_tampered_payload_fails_closed(self):
        canonical = {"alert_id": "alrt_tamp", "player_name": "Test Player", "line": 45.5, "result": "LOST"}
        digest = py_sha256_hex(canonical)
        tampered = dict(canonical, result="WON")
        out = run_js_verifier({
            **tampered,
            "receipt_hash": digest,
            "canonical_payload": tampered,
        })
        self.assertEqual(out["res"]["verificationStatus"], "TAMPERED")
        self.assertFalse(out["res"]["digestMatched"])

    def test_missing_source_and_invalid_and_malformed(self):
        bad = run_js_verifier({"player_name": "Test", "line": 12.5, "receipt_hash": "zzzz"})
        self.assertEqual(bad["res"]["verificationStatus"], "INVALID")

        incomplete = run_js_verifier({"player_name": "Test", "line": 12.5})
        self.assertEqual(incomplete["res"]["verificationStatus"], "INCOMPLETE")
        self.assertEqual(incomplete["res"]["settlementStatus"], "UNKNOWN")

        malformed = run_js_verifier("not-an-object")
        self.assertEqual(malformed["res"]["verificationStatus"], "INVALID")


if __name__ == "__main__":
    unittest.main()
