"""A new week's slate lands as [] first so the large-file gate never sees a
full ~1.2 MB slate as a newly added file (Week 13 blocked every daily-update
PR on 2026-12-01 until #1121)."""

from __future__ import annotations

import json

from scripts import autopilot


def _model_outputs(tmp_path, monkeypatch, rows):
    src, viewer, root = tmp_path / "src", tmp_path / "viewer", tmp_path / "root"
    for d in (src, viewer, root):
        d.mkdir()
    (src / "slate_projections.json").write_text(json.dumps(rows))
    (src / "current_picks.json").write_text(json.dumps({"picks": []}))
    monkeypatch.setattr(autopilot, "SRC", src)
    monkeypatch.setattr(autopilot, "VIEWER", viewer)
    monkeypatch.setattr(autopilot, "ROOT", root)
    return viewer


def test_new_week_slate_is_written_as_empty_placeholder(tmp_path, monkeypatch) -> None:
    viewer = _model_outputs(tmp_path, monkeypatch, [{"player": "A"}] * 3)
    assert autopilot.sync_week_files(2026, 14) is True
    assert (viewer / "slate_2026_w14.json").read_text() == "[]\n"
    # Picks are small and still land on the first run.
    assert (viewer / "current_picks_2026_w14.json").exists()


def test_existing_week_slate_gets_full_rows(tmp_path, monkeypatch) -> None:
    rows = [{"player": "A"}, {"player": "B"}]
    viewer = _model_outputs(tmp_path, monkeypatch, rows)
    (viewer / "slate_2026_w14.json").write_text("[]\n")
    assert autopilot.sync_week_files(2026, 14) is True
    assert json.loads((viewer / "slate_2026_w14.json").read_text()) == rows
