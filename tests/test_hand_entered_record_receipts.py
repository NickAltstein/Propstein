"""The hand-entered October 2026 record keeps its root and receipts verifiable.

The public clv_audit_report.json now carries outcomes only; the original file is
archived byte-identical at viewer/ and public/archive/clv_audit_report_2026-10-22.json.
POST /api/v1/verify-receipt must still find the root and every row receipt there,
and still refuse a verified verdict (422), exactly as before the change.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app

ARCHIVE = Path("viewer/archive/clv_audit_report_2026-10-22.json")
ORIGINAL_SHA256 = "17e26f333c7bb582f9dcf16b878b77eb5a4f739c7c1eddf8d6c94e1616c83e52"


def test_archive_is_the_original_file() -> None:
    for path in (ARCHIVE, Path("public/archive/clv_audit_report_2026-10-22.json")):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == ORIGINAL_SHA256


def test_root_and_row_receipts_still_resolve_to_the_original_report() -> None:
    original = json.loads(ARCHIVE.read_text(encoding="utf-8"))
    client = TestClient(app)
    hashes = [original["ledger_root_hash"]] + [row["settlement_receipt"] for row in original["records"]]
    assert len(hashes) == 9
    for value in hashes:
        response = client.post("/api/v1/verify-receipt", json={"receipt_hash": value})
        assert response.status_code == 422, (value, response.status_code)
        assert "lacks original lifecycle commitments" in response.json()["detail"]
    missing = client.post("/api/v1/verify-receipt", json={"receipt_hash": "0000000000000000"})
    assert missing.status_code == 404


def test_public_report_no_longer_carries_the_root_key_the_route_reads() -> None:
    public = json.loads(Path("public/clv_audit_report.json").read_text(encoding="utf-8"))
    assert "ledger_root_hash" not in public
    assert public["original_ledger_root_hash"] == "178e29974bf8748c"
