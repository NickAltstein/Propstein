"""/api/v1/settle refuses every request and writes nothing (AMEND-003 fail closed)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api.main import app

ROOT = Path(__file__).resolve().parents[1]
REPORTS = [ROOT / "public" / "clv_audit_report.json", ROOT / "viewer" / "clv_audit_report.json"]


def _digests():
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in REPORTS if p.exists()}


@pytest.mark.parametrize("headers", [
    {},
    {"X-Admin-Token": "wrong"},
    {"X-Admin-Token": "correct-secret"},
])
def test_settle_refuses_every_request(monkeypatch, headers):
    monkeypatch.setenv("ADMIN_SETTLEMENT_KEY", "correct-secret")
    monkeypatch.setenv("AUDIT_REPORT", str(ROOT / "public" / "clv_audit_report.json"))
    before = _digests()
    response = TestClient(app).post("/api/v1/settle?slate=2026_w7", headers=headers, json={})
    assert response.status_code == 503
    assert "not AMEND-003 compliant" in response.json()["detail"]
    assert _digests() == before


def test_settle_route_never_calls_the_writer(monkeypatch):
    import settle_ledger

    def boom(**_kwargs):
        raise AssertionError("settle_slate must not run")

    monkeypatch.setattr(settle_ledger, "settle_slate", boom)
    monkeypatch.setenv("ADMIN_SETTLEMENT_KEY", "correct-secret")
    response = TestClient(app).post("/api/v1/settle", headers={"X-Admin-Token": "correct-secret"})
    assert response.status_code == 503
