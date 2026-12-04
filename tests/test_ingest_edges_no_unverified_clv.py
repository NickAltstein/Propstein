"""ingest_edges never uses the hand-entered clv_audit_report rows (unverified, not AMEND-003 graded)."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import ingest_edges

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "viewer" / "archive" / "clv_audit_report_2026-10-22.json"


def _snapshot(tmp_path: Path) -> Path:
    archived = json.loads(ARCHIVE.read_text(encoding="utf-8"))
    rows = []
    for rec in archived["records"]:
        rows.append(json.dumps({
            "player_id": rec["player"].lower().replace(" ", "_"),
            "player_name": rec["player"],
            "market": rec.get("market", "receiving_yards"),
            "quote": {"line": rec["line"], "over_odds": -110, "evaluation": {"prob_edge": 0.01}},
            "projection": {"fair_line": rec["line"] + 1.0},
        }))
    path = tmp_path / "snapshots_test.jsonl"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_archived_clv_never_raises_edge_or_sets_fair_line(tmp_path):
    archived = json.loads(ARCHIVE.read_text(encoding="utf-8"))
    assert any((r.get("clv_prob_pct") or 0) > 1.0 for r in archived["records"])
    edges = ingest_edges.extract_edges_from_sources(slate_id="test", snapshot_path=_snapshot(tmp_path))
    assert len(edges) == len(archived["records"])
    by_player = {e[2]: e for e in edges}
    for rec in archived["records"]:
        _, _, _, _, book_line, _, fair_line, edge_pct = by_player[rec["player"]]
        assert edge_pct == 1.0  # the snapshot's own 1% edge, not the archived CLV
        assert fair_line == rec["line"] + 1.0  # the projection, not the archived close line


def test_no_clv_inputs_remain():
    assert "clv_path" not in inspect.signature(ingest_edges.extract_edges_from_sources).parameters
    assert "clv_file" not in inspect.signature(ingest_edges.ingest_data).parameters
    source = Path(ingest_edges.__file__).read_text(encoding="utf-8")
    assert "clv_prob_pct" not in source
    assert "close_line" not in source


def test_full_ingest_stores_snapshot_edges_not_archived_clv(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.delenv("DATABASE_URL", raising=False)
    db = tmp_path / "edges.db"
    count = ingest_edges.ingest_data(
        slate_id="test",
        snapshot_file=str(_snapshot(tmp_path)),
        database_url=None,
        sqlite_fallback_path=db,
    )
    assert count >= 8
    archived = json.loads(ARCHIVE.read_text(encoding="utf-8"))
    names = [r["player"] for r in archived["records"]]
    with sqlite3.connect(db) as conn:
        rows = dict(conn.execute(
            f"SELECT playerName, edgePct FROM MarketEdge WHERE playerName IN ({','.join('?' * len(names))})",
            names,
        ).fetchall())
    assert rows and all(v == 1.0 for v in rows.values()), rows
