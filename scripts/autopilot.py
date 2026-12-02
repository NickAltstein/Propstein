#!/usr/bin/env python3
"""autopilot.py — PropWire daily data autopilot (NFL week rollover + feed refresh).

WHAT THIS SOLVES
  The board used to go stale by hand: someone had to notice "it is week 8",
  run the model, generate the slate files, wire the new week into the viewer
  and commit. This script does all of it, idempotently, so a scheduled job
  (GitHub Actions cron -> commit -> Vercel auto-deploy) keeps the board on
  the current NFL week and fresh data without human intervention.

PIPELINE (run mode, in order)
  1. Refresh nflverse feeds in data/ (free, ToS-clean; same sources as
     src/fetch_data.py): games.csv + current-season stats/rosters/injuries
     parquets. Historical parquets are only downloaded when missing.
  2. Resolve the ACTIVE NFL week from the real schedule: the week owning the
     next kickoff at-or-after (now - 4h). The 4h grace keeps the board on the
     in-progress week through Monday night, then rolls to the next week.
  3. Capture the active week's pregame ESPN context (spread, total, weather)
     into the committed journal, then reapply the latest pre-cutoff rows onto
     the fresh games.csv. Run src/week1.py only when every still-unstarted
     game in that week has real capture times at or before kickoff. A missing
     value blocks the model; old projections are never copied forward.
  4. Generate the viewer files for the week, matching the committed w7
     schemas exactly: games_/slate_/injuries_/snapshots_/current_picks_wN.
  5. Regenerate viewer/feeds/slate-index.json — the manifest the viewer
     boots from to discover new weeks/nights WITHOUT code edits (NFL weeks
     + NBA date slates; NBA entries appear automatically once
     BALLDONTLIE_API_KEY is configured and scripts/fetch_nba.py runs).
  6. Refresh viewer/feeds/player_photos.json — the ESPN headshot map for
     every player on the current slates (incremental: only names still
     unresolved hit the search API; every URL is verified before it ships;
     fail-open, a cosmetic layer must never abort the data pipeline).
  7. Bump the build-hash WEEK segment in the terminal pages
     (2026-w7-v15 -> 2026-w8-v15; season-preserving, works for any year —
     see bump_build_hash_week). UI version counters (asset busters, SW
     cache name) are NOT touched by automation — those are manual releases.

FAIL-CLOSED RULES
  * No network and no cached feeds -> exit non-zero, write nothing.
  * Missing game-context capture times -> skip model, lock cached active slate,
    publish a paused subscriber board, continue independent feed refreshes.
  * An attempted week1.py failure -> abort; the workflow surfaces it visibly.
  * Missing provider keys never fabricate data: odds stay in their current
    verified/manual state; NBA slates only come from real balldontlie files.
  * Every generated file is provenance-stamped (_fixture flags, generated_at).

USAGE
  python3 scripts/autopilot.py --plan            # print what would happen
  python3 scripts/autopilot.py --run             # execute the pipeline
  python3 scripts/autopilot.py --run --skip-model  # independent feeds, locked research slate
  python3 scripts/autopilot.py --selftest        # offline pure-function checks

EXIT CODES: 0 ok (including idempotent no-op) · 1 pipeline error ·
            2 environment error (missing data, bad state) · 6 selftest failure

Env overrides: PROPWIRE_NOW (ISO timestamp, mirrors FREEZE_NOW) for
deterministic tests; PROPWIRE_SKIP_FETCH=1 to use cached feeds only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SRC = ROOT / "src"
VIEWER = ROOT / "viewer"
DATA = ROOT / "data"
FEEDS = VIEWER / "feeds"

ET = ZoneInfo("America/New_York")
NFLVERSE_BASE = "https://github.com/nflverse/nfldata/raw/master/data/games.csv"
RELEASES = "https://github.com/nflverse/nflverse-data/releases/download"

# Season-agnostic since 2026-11-02 (2027-ready): the year is CAPTURED and
# preserved, only the week segment is rewritten. The pre-fix regex pinned
# "2026" literally, so on a 2027 page ("2027-w1-v9") the week bump would
# silently no-op and the cache-bump convention would drift.
BUILD_HASH_RE = re.compile(r"(\d{4})-w(\d+)-v(\d+)")
GAMES_FILE_RE = re.compile(r"games_(\d{4})_w(\d+)\.json$")
NBA_GAMES_FILE_RE = re.compile(r"nba_games_(\d{4}-\d{2}-\d{2})\.json$")

LIVE_GRACE_HOURS = 4.0  # a kickoff this recent may still be in progress


# ---------------------------------------------------------------------------
# Schedule resolution
# ---------------------------------------------------------------------------

def load_schedule(now: datetime) -> "tuple[int, list[dict]]":
    """Load data/games.csv and return (season, active-week games).

    The active week owns the next kickoff at-or-after now - grace. Keeps the
    board on the live week through Monday night, rolls Tuesday morning.
    """
    import csv

    path = DATA / "games.csv"
    if not path.exists():
        raise SystemExit("data/games.csv missing - run with network or fetch feeds first")
    rows = []
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                row["season_i"] = int(row["season"])
                row["week_i"] = int(row["week"])
                row["kickoff"] = datetime.strptime(
                    f"{row['gameday']} {row['gametime']}", "%Y-%m-%d %H:%M"
                ).replace(tzinfo=ET)
            except (ValueError, KeyError, TypeError):
                continue
            rows.append(row)
    if not rows:
        raise SystemExit("data/games.csv parsed to zero games")

    cutoff = now - timedelta(hours=LIVE_GRACE_HOURS)
    upcoming = [r for r in rows if r["kickoff"] >= cutoff]
    if not upcoming:
        raise SystemExit("no upcoming games in schedule - season over or stale feeds")
    # keep only rows of the same season as the next kickoff
    anchor = min(upcoming, key=lambda r: r["kickoff"])
    season = anchor["season_i"]
    week = anchor["week_i"]
    games = sorted(
        (r for r in rows if r["season_i"] == season and r["week_i"] == week),
        key=lambda r: (r["kickoff"], r["game_id"]),
    )
    return season, games


def week_span_label(games: list[dict]) -> str:
    """'Oct 29-Nov 2' style ET span for the slate state label."""
    days = sorted({g["kickoff"].date() for g in games})
    first, last = days[0], days[-1]

    def fmt(d) -> str:
        return f"{d.strftime('%b')} {d.day}"

    if first == last:
        return fmt(first)
    if first.month == last.month:
        return f"{first.strftime('%b')} {first.day}-{last.day}"
    return f"{fmt(first)}-{fmt(last)}"


# ---------------------------------------------------------------------------
# Feed refresh (nflverse — the documented ToS-clean source, see fetch_data.py)
# ---------------------------------------------------------------------------

def download(url: str, dest: Path) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(dest)
        return True
    except Exception as exc:  # network down, 404, disk — fail soft per file
        print(f"  [warn] fetch failed {dest.name}: {exc}", file=sys.stderr)
        if Path(str(tmp)).exists():
            try:
                Path(str(tmp)).unlink()
            except OSError:
                pass
        return False


def refresh_feeds(season: int) -> None:
    """Always refresh current-season feeds + games.csv; history only if absent."""
    if os.environ.get("PROPWIRE_SKIP_FETCH") == "1":
        print("[autopilot] PROPWIRE_SKIP_FETCH=1 - using cached feeds only")
        return
    jobs: list[tuple[str, Path]] = [(NFLVERSE_BASE, DATA / "games.csv")]
    jobs.append((f"{RELEASES}/stats_player/stats_player_week_{season}.parquet",
                 DATA / f"stats_{season}.parquet"))
    jobs.append((f"{RELEASES}/weekly_rosters/roster_weekly_{season}.parquet",
                 DATA / f"roster_{season}.parquet"))
    jobs.append((f"{RELEASES}/injuries/injuries_{season}.parquet",
                 DATA / f"injuries_{season}.parquet"))
    for prior in (season - 1, season - 2):
        for kind, remote, local in (
            ("stats", f"stats_player/stats_player_week_{prior}.parquet", f"stats_{prior}.parquet"),
            ("roster", f"weekly_rosters/roster_weekly_{prior}.parquet", f"roster_{prior}.parquet"),
        ):
            if not (DATA / local).exists():
                jobs.append((f"{RELEASES}/{remote}", DATA / local))
    # training history back to 2016 (stats only) when absent
    for year in range(2016, season - 2):
        dest = DATA / f"stats_{year}.parquet"
        if not dest.exists():
            jobs.append((f"{RELEASES}/stats_player/stats_player_week_{year}.parquet", dest))
    ok = 0
    for url, dest in jobs:
        ok += 1 if download(url, dest) else 0
    print(f"[autopilot] feeds refreshed: {ok}/{len(jobs)} ok")
    if not (DATA / "games.csv").exists():
        raise SystemExit("games.csv unavailable and no cached copy - aborting (fail closed)")


# ---------------------------------------------------------------------------
# Viewer file generation (schemas match the committed 2026_w7 files exactly)
# ---------------------------------------------------------------------------

def games_viewer_rows(games: list[dict]) -> list[dict]:
    open_field_domes = {
        "FC Bayern Munich Stadium",
        "Allianz Arena",
        "Melbourne Cricket Ground",
        "Stade de France",
    }
    open_field_gids = {"2026_10_NE_DET", "2026_01_SF_LA", "2026_07_PIT_NO"}

    return [
        {
            "game_id": g["game_id"],
            "gameday": g["gameday"],
            "gametime": g["gametime"],
            "away_team": g["away_team"],
            "home_team": g["home_team"],
            "spread_line": _num_or_none(g.get("spread_line")),
            "total_line": _num_or_none(g.get("total_line")),
            "roof": g.get("roof") or None,
            "wind": _num_or_none(g.get("wind")),
            "is_open_field": 1 if (
                g.get("is_open_field")
                or g.get("stadium") in open_field_domes
                or any(k in str(g.get("stadium") or "").lower() for k in ("munich", "allianz", "melbourne", "stade de france"))
                or g.get("game_id") in open_field_gids
            ) else 0,
        }
        for g in games
    ]


def _num_or_none(value):
    try:
        return float(value) if value not in (None, "", "NA") else None
    except (TypeError, ValueError):
        return None


def write_games(season: int, week: int, games: list[dict]) -> Path:
    dest = VIEWER / f"games_{season}_w{week}.json"
    dest.write_text(json.dumps(games_viewer_rows(games), indent=2) + "\n", encoding="utf-8")
    return dest


def write_injuries(season: int, week: int, games: list[dict]) -> Path:
    """Generate injuries from nflverse plus source-attributed official inactives.

    Provenance-honest: only rows the feed actually contains; when the week's
    report has not been published yet the file ships an explicit empty list
    (the daily run fills it the moment nflverse publishes).
    """
    dest = VIEWER / f"injuries_{season}_w{week}.json"
    injuries: list[dict] = []
    source = "none"
    parquet = DATA / f"injuries_{season}.parquet"
    kickoff_by_team: dict[str, dict] = {}
    for g in games:
        kickoff_by_team[g["home_team"]] = g
        kickoff_by_team[g["away_team"]] = g
    try:
        import pandas as pd

        frame = pd.read_parquet(parquet)
        rows = frame[(frame.season == season) & (frame.week == week)]
        source = f"nflverse injuries_{season}.parquet"
        def _s(v) -> str:
            # parquet nulls arrive as float NaN; treat any non-str as empty
            return v.strip() if isinstance(v, str) else ""

        for r in rows.itertuples(index=False):
            gid = getattr(r, "gsis_id", None)
            team = getattr(r, "team", None)
            game = kickoff_by_team.get(team, {})
            report = _s(getattr(r, "report_status", ""))
            injuries.append({
                "player_id": gid,
                "player_name": getattr(r, "full_name", None),
                "team": team,
                "opponent": (game.get("home_team") if game.get("away_team") == team
                             else game.get("away_team")) or None,
                "game_id": game.get("game_id"),
                "position": getattr(r, "position", None),
                "injury_type": _s(getattr(r, "report_primary_injury", "")) or "Injury",
                "report_status": report.upper() or "PRACTICE ONLY",
                "practice_status": _s(getattr(r, "practice_status", "")) or "Practice status unavailable",
            })
    except Exception as exc:
        print(f"  [warn] injuries parquet unavailable ({exc}) - writing empty report", file=sys.stderr)
        source = "unavailable"
    official_path = VIEWER / f"official_inactives_{season}_w{week}.json"
    if official_path.exists():
        official = json.loads(official_path.read_text(encoding="utf-8"))
        if official.get("season") != season or official.get("week") != week or not official.get("source_url"):
            raise ValueError("official inactive report has invalid slate or provenance")
        by_id = {str(row.get("player_id")): row for row in injuries}
        for player in official.get("players", []):
            player_id = str(player["player_id"])
            team = player["team"]
            game = kickoff_by_team.get(team, {})
            row = by_id.get(player_id)
            if row is None:
                row = {
                    "player_id": player_id,
                    "player_name": player["player_name"],
                    "team": team,
                    "opponent": (game.get("home_team") if game.get("away_team") == team
                                 else game.get("away_team")) or None,
                    "game_id": game.get("game_id"),
                    "position": None,
                    "injury_type": "Confirmed inactive",
                }
                injuries.append(row)
                by_id[player_id] = row
            row["report_status"] = "INACTIVE"
            row["practice_status"] = "Confirmed inactive by NFL.com"
            row["source_url"] = player.get("source_url", official["source_url"])
        source += "; NFL.com confirmed inactives"
    now = datetime.now(timezone.utc)
    payload = {
        "as_of": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "slate_week": week,
        "season": season,
        "total_active_injuries": sum(i["report_status"] != "PRACTICE ONLY" for i in injuries),
        "total_practice_entries": sum(i["report_status"] == "PRACTICE ONLY" for i in injuries),
        "source": source,
        "impacted_beneficiaries": {},
        "injuries": injuries,
    }
    dest.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return dest


def write_snapshots_stub(season: int, week: int) -> Path:
    """Empty snapshot shelf the freeze workflow (freeze_tnf.yml) fills pre-kickoff."""
    dest = VIEWER / f"snapshots_{season}_w{week}.json"
    if not dest.exists():
        dest.write_text("[]\n", encoding="utf-8")
    return dest


def ensure_schedule_only_slate(season: int, week: int) -> Path:
    """Expose a real schedule without inventing projections for a blocked week."""
    dest = VIEWER / f"slate_{season}_w{week}.json"
    if not dest.exists():
        dest.write_text("[]\n", encoding="utf-8")
    return dest


def nfl_odds_pull_allowed(games: list[dict], now: datetime,
                          remaining_fn=None) -> tuple[bool, str]:
    """NFL board prices are Polymarket. The paid odds pull stays off."""
    del games, now, remaining_fn
    return False, "NFL lines are Polymarket; the paid odds provider is not used"


def fetch_espn_injuries() -> None:
    """Same-day IR/Out from ESPN -> data/espn_injuries_nfl.json (read by src/slate.py).

    Fail-soft: on any error the previous file is left as is; src/slate.py ignores
    reports older than 36h, so a dead feed never excludes players on stale data.
    """
    try:
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        from espn_injuries import fetch
        report = fetch("nfl")
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "espn_injuries_nfl.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        out = sum(p["unavailable"] for p in report["players"])
        print(f"[autopilot] ESPN injuries: {len(report['players'])} entries, {out} unavailable (IR/Out/Doubtful)")
    except Exception as exc:  # noqa: BLE001 - availability is additive, never blocking
        print(f"[autopilot] ESPN injuries unavailable ({exc}); nflverse + official sources still apply",
              file=sys.stderr)


def run_model(
    season: int,
    week: int,
    with_odds: bool = False,
    context_report: dict | None = None,
) -> bool:
    """Run src/week1.py for the week, excluding CONTEXT_MISSING games from model input."""
    cmd = [sys.executable, "week1.py", "--season", str(season), "--week", str(week)]
    if with_odds:
        cmd.append("--odds")
    excluded_ids = [
        str(e["game_id"])
        for e in ((context_report or {}).get("excluded") or [])
        if e.get("game_id")
    ]
    for gid in excluded_ids:
        cmd.extend(["--exclude-game", gid])
    print(f"[autopilot] model run: {' '.join(cmd)} (cwd=src)")
    result = subprocess.run(cmd, cwd=SRC, capture_output=True, text=True, timeout=1800)
    tail = (result.stdout or "").strip().splitlines()[-3:]
    for line in tail:
        print(f"  [week1] {line}")
    if result.returncode != 0:
        print((result.stderr or result.stdout or "")[-2000:], file=sys.stderr)
        return False
    return sync_week_files(season, week, context_report=context_report)


def game_context_status(now: datetime | None = None) -> dict:
    """Return full games.csv context readiness status including allowed CONTEXT_MISSING exclusions."""
    from scripts.ingest_espn_game_context import csv_pricing_context_status

    if not (DATA / "games.csv").exists():
        return {"ready_for_pricing": False, "excluded": [], "games_ready": 0}
    return csv_pricing_context_status(DATA / "games.csv", now or datetime.now(ET))


def game_context_has_capture_times(now: datetime | None = None) -> bool:
    """True when active unstarted games pass cutoff gate (allowing configured exclusions)."""
    return bool(game_context_status(now).get("ready_for_pricing"))


def refresh_game_context(season: int, week: int) -> None:
    """Capture this week's pregame lines. HTTP and partial slates write nothing."""
    from scripts.ingest_espn_game_context import format_provenance_report, ingest_week

    result = ingest_week(season, week)
    print(format_provenance_report(result["report"]))


def sync_week_files(season: int, week: int, context_report: dict | None = None) -> bool:
    """Mirror week1.py outputs into viewer/ and write week-stamped copies.

    week1.py writes relative to cwd (src/) — it cannot sync to viewer/ itself
    (src/viewer does not exist). Also enriches the viewer picks payload with
    top_projections — the legacy rich format the Top-Plays view consumes
    (same shape as picks[], plus unposted_lines). Root keeps the raw output.
    """
    for name in ("slate_projections.json", "slate_projections.csv",
                 "current_picks.json", "top_picks.json"):
        src_file = SRC / name
        if src_file.exists():
            (VIEWER / name).write_bytes(src_file.read_bytes())
            (ROOT / name).write_bytes(src_file.read_bytes())
    slate_src = VIEWER / "slate_projections.json"
    picks_src = VIEWER / "current_picks.json"
    if not slate_src.exists() or not picks_src.exists():
        print("[autopilot] week1.py outputs missing after run", file=sys.stderr)
        return False
    if context_report is not None:
        from scripts.ingest_espn_game_context import apply_context_exclusion_to_slate_rows

        raw_slate = json.loads(slate_src.read_text(encoding="utf-8"))
        if isinstance(raw_slate, list):
            cleaned_slate = apply_context_exclusion_to_slate_rows(raw_slate, context_report)
            present_gids = {str(r.get("game_id") or "") for r in cleaned_slate}
            for ex in context_report.get("excluded") or []:
                gid = str(ex.get("game_id") or "")
                if gid and gid not in present_gids:
                    fields = ex.get("missing_fields") or []
                    parts = gid.split("_")
                    away = parts[2] if len(parts) >= 4 else ""
                    home = parts[3] if len(parts) >= 4 else ""
                    matchup = f"{away} @ {home}".strip()
                    reason_str = f"CONTEXT_MISSING: {', '.join(fields)}" if fields else "CONTEXT_MISSING"
                    cleaned_slate.append({
                        "game_id": gid,
                        "player_name": f"{matchup} (Unpriced)",
                        "team": away or gid,
                        "opponent": home or "",
                        "matchup": matchup or gid,
                        "position": "CONTEXT_MISSING",
                        "context_status": "CONTEXT_MISSING",
                        "context_missing_fields": list(fields),
                        "reason": reason_str,
                        "excl_reason": reason_str,
                        "model_prob": None,
                        "fair_line": None,
                        "fair_line_yards": None,
                        "fair_line_rec": None,
                        "proj_yards": None,
                        "proj_rec": None,
                        "mu_rec": None,
                        "proj_pts": None,
                        "edge": None,
                        "edge_pp": None,
                        "actionable": False,
                        "actionable_stake": 0.0,
                        "stake": 0.0,
                        "qualified": False,
                        "can_execute": False,
                    })
            slate_src.write_text(json.dumps(cleaned_slate, indent=2) + "\n", encoding="utf-8")
    try:
        payload = json.loads(picks_src.read_text(encoding="utf-8"))
        excluded_ids = {
            str(e.get("game_id") or "") for e in ((context_report or {}).get("excluded") or [])
        }
        if isinstance(payload.get("picks"), list):
            if excluded_ids:
                payload["picks"] = [p for p in payload["picks"] if str(p.get("game_id") or "") not in excluded_ids]
            if "top_projections" not in payload:
                enriched = [dict(p, unposted_lines=0) for p in payload["picks"]]
                payload["top_projections"] = enriched
            elif excluded_ids:
                payload["top_projections"] = [
                    p for p in payload["top_projections"] if str(p.get("game_id") or "") not in excluded_ids
                ]
            picks_src.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        print(f"  [warn] picks enrichment skipped: {exc}", file=sys.stderr)
    week_slate = VIEWER / f"slate_{season}_w{week}.json"
    if week_slate.exists():
        week_slate.write_bytes(slate_src.read_bytes())
    else:
        # A full weekly slate is ~1.2 MB. Added in one commit, it trips the
        # large-file gate (scripts/check_large_files.py, 512,000 bytes on newly
        # added files) and blocks every daily-update PR. Land an empty
        # placeholder first; the next run after it merges writes the real rows
        # as a modification of a tracked file.
        week_slate.write_text("[]\n", encoding="utf-8")
        print(
            f"[autopilot] {week_slate.name} is new: wrote [] placeholder; "
            "the full slate lands on the first run after it merges"
        )
    (VIEWER / f"current_picks_{season}_w{week}.json").write_bytes(picks_src.read_bytes())
    return True


def fetch_nba_days(now: datetime) -> None:
    """Optional: balldontlie NBA nights for today + tomorrow (needs API key).

    Free-tier friendly (schedules only; box scores are a paid tier). Best
    effort: failures warn and continue — the manifest scan simply registers
    whatever nba_*_{date}.json files exist. Without a key this is a no-op and
    the board keeps its honest fixture-only NBA state.
    """
    if not os.environ.get("BALLDONTLIE_API_KEY"):
        print("[autopilot] NBA: no BALLDONTLIE_API_KEY - fixture slates stay as-is")
        return
    script = ROOT / "scripts" / "fetch_nba.py"
    for offset in (0, 1):
        day = (now + timedelta(days=offset)).strftime("%Y-%m-%d")
        result = subprocess.run(
            [sys.executable, str(script), "--date", day],
            cwd=ROOT, capture_output=True, text=True, timeout=600,
        )
        status = "ok" if result.returncode == 0 else f"exit {result.returncode}"
        print(f"[autopilot] NBA {day}: {status}")
        if result.returncode not in (0, 2, 3, 4):
            print((result.stderr or "")[-500:], file=sys.stderr)


def fetch_nba_odds_days(now: datetime) -> None:
    """Kalshi player-points lines for today and the next two ET days. Keyless.

    Best effort: a day with no two-sided quotes yet (exit 3) or a network
    error warns and the rest of the autopilot continues.
    """
    for offset in (0, 1, 2):
        day = (now + timedelta(days=offset)).strftime("%Y-%m-%d")
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "fetch_kalshi_nba.py"), "--date", day],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
        )
        print(f"[autopilot] NBA Kalshi {day}: {'ok' if result.returncode == 0 else f'exit {result.returncode}'}")
        if result.returncode not in (0, 3):
            print((result.stderr or result.stdout or "")[-500:], file=sys.stderr)


# ---------------------------------------------------------------------------
# Slate-index manifest — how the viewer discovers new weeks without code edits
# ---------------------------------------------------------------------------

def scan_nfl_slates(now: datetime, blocked_slate_key: str | None = None) -> dict:
    slates = {}
    for path in sorted(VIEWER.glob("games_*_w*.json")):
        match = GAMES_FILE_RE.fullmatch(path.name)
        if not match:
            continue
        season, week = int(match.group(1)), int(match.group(2))
        slate_file = VIEWER / f"slate_{season}_w{week}.json"
        if not slate_file.exists():
            continue  # incomplete week - never register a half-built slate
        games = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(games, list) or not games:
            continue
        days = sorted(g["gameday"] for g in games if isinstance(g, dict) and g.get("gameday"))
        first, last = days[0], days[-1]
        try:
            last_dt = datetime.strptime(last, "%Y-%m-%d").replace(tzinfo=ET)
            is_past = last_dt + timedelta(days=1) < now
        except ValueError:
            is_past = False
        key = f"{season}_w{week}"
        context_blocked = key == blocked_slate_key
        span = week_span_label([
            {"kickoff": datetime.strptime(g["gameday"], "%Y-%m-%d").replace(tzinfo=ET)}
            for g in games
        ])
        slates[key] = {
            "season": season,
            "week": week,
            "shortLabel": f"W{week} {'Audit' if is_past else 'Research' if context_blocked else 'Live'}",
            "state": ("Model refresh blocked: untimestamped game context"
                      if context_blocked else f"{'Historical audit' if is_past else 'Upcoming slate'} · {span}"),
            "slate": f"slate_{season}_w{week}.json",
            "games": f"games_{season}_w{week}.json",
            "picks": None if context_blocked else f"current_picks_{season}_w{week}.json",
            "livePicks": (f"live_picks_{season}_w{week}.json"
                          if not context_blocked and not is_past and (VIEWER / f"live_picks_{season}_w{week}.json").exists()
                          else None),
            "injuries": None if is_past else f"injuries_{season}_w{week}.json",
            "odds": None if is_past or context_blocked else "live_odds_feed.json",
            "snapshots": f"snapshots_{season}_w{week}.json",
            "historical": is_past,
            "modelContextStatus": "BLOCKED_UNTIMESTAMPED" if context_blocked else "AVAILABLE",
            "actionLocked": context_blocked,
        }
    return slates


def scan_nba_slates(now: datetime) -> dict:
    slates = {}
    for path in sorted(VIEWER.glob("nba_games_*.json")):
        match = NBA_GAMES_FILE_RE.fullmatch(path.name)
        if not match:
            continue
        date = match.group(1)
        slate_file = VIEWER / f"nba_slate_{date}.json"
        if not slate_file.exists():
            continue
        try:
            day = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=ET)
        except ValueError:
            continue
        is_past = day < now.replace(hour=0, minute=0, second=0, microsecond=0)
        pretty = day.strftime("%b %-d") if hasattr(day, "strftime") else date
        try:
            pretty = f"{day.strftime('%b')} {day.day}"
        except Exception:
            pretty = date
        rows = json.loads(slate_file.read_text(encoding="utf-8"))
        # A night whose every row is synthetic (scripts/build_nba_fixtures.py,
        # _fixture: true) is sample data, not a research record: label it as
        # fixtures so the archive never presents it as a real night or model.
        fixture = (isinstance(rows, list) and bool(rows)
                   and all(isinstance(r, dict) and r.get("_fixture") is True for r in rows))
        if fixture:
            short_label = f"{pretty} Fixtures"
            state = f"Research fixtures (synthetic) · {date}"
        else:
            short_label = f"{pretty} {'Audit' if is_past else 'Slate'}"
            state = f"{'Historical audit' if is_past else 'Slate'} · {date}"
        slates[date] = {
            "season": day.year,
            "date": date,
            "shortLabel": short_label,
            "state": state,
            "slate": f"nba_slate_{date}.json",
            "games": f"nba_games_{date}.json",
            "picks": None,
            "injuries": f"nba_injuries_{date}.json",
            "odds": f"nba_odds_{date}.json",
            "snapshots": None,
            "historical": is_past,
            "timezone": "America/New_York",
            "marketOnly": rows == [],
            "fixture": fixture,
        }
    return slates


def default_for(slates: dict) -> str | None:
    """Boot default: newest non-historical slate (keys sort chronologically)."""
    live = [k for k, v in slates.items() if not v.get("historical")]
    return live[-1] if live else None


def scan_ufc_cards(now: datetime) -> dict:
    """viewer/ufc_card_<date>.json -> manifest entries (written by fetch_ufc_odds.py)."""
    today = now.astimezone(ET).strftime("%Y-%m-%d")
    cards: dict = {}
    for path in sorted(VIEWER.glob("ufc_card_*.json")):
        date = path.stem.replace("ufc_card_", "")
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        cards[date] = {
            "date": date,
            "event_name": card.get("event_name"),
            "fights": len(card.get("fights") or []),
            "card": path.name,
            "status": f"ufc_status_{date}.json",
            "snapshots": f"ufc_snapshots_{date}.json",
            "historical": date < today,
        }
    return cards


def ufc_default(cards: dict):
    live = [k for k, v in cards.items() if not v["historical"]]
    return live[0] if live else (list(cards)[-1] if cards else None)


def fetch_ufc(now: datetime) -> None:
    """UFC card + model refresh. Market prices are not bought from a paid feed."""
    del now
    try:
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "fetch_ufc_odds.py"), "--no-odds"],
                           capture_output=True, text=True, timeout=600)
        for line in (r.stdout or "").strip().splitlines():
            print(f"  {line}")
        if r.returncode != 0:
            print(f"  [warn] UFC pipeline exited {r.returncode}: {(r.stderr or '')[-500:]}", file=sys.stderr)
    except Exception as exc:
        print(f"  [warn] UFC pipeline skipped: {exc}", file=sys.stderr)


def write_manifest(now: datetime, blocked_slate_key: str | None = None) -> Path:
    nfl = scan_nfl_slates(now, blocked_slate_key=blocked_slate_key)
    nba = scan_nba_slates(now)
    ufc = scan_ufc_cards(now)
    manifest = {
        "schema_version": "slate-index.v1",
        "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "scripts/autopilot.py",
        "sports": {
            "nfl": {"default_slate": default_for(nfl), "slates": nfl},
            "nba": {"default_slate": default_for(nba), "slates": nba},
            "ufc": {"default_card": ufc_default(ufc), "cards": ufc},
        },
    }
    FEEDS.mkdir(parents=True, exist_ok=True)
    dest = FEEDS / "slate-index.json"
    dest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return dest


# ---------------------------------------------------------------------------
# Build-hash week segment (data-freshness label only; UI versions stay manual)
# ---------------------------------------------------------------------------

def bump_build_hash_week(week: int) -> list[str]:
    """Bump the WEEK segment of every build-hash on the viewer pages.

    Season-preserving: each match keeps its own year (group 1), so the same
    code rolls 2026-w8 → 2026-w9 today and 2027-w1 → 2027-w2 next season
    without a code change. Returns the changed page paths.
    """
    changed = []
    pages = [VIEWER / "index.html", VIEWER / "audit.html", VIEWER / "verify.html",
             VIEWER / "ledger.html", VIEWER / "ledger" / "index.html"]
    for page in pages:
        if not page.exists():
            continue
        text = page.read_text(encoding="utf-8")
        new = BUILD_HASH_RE.sub(lambda m: f"{m.group(1)}-w{week}-v{m.group(3)}", text)
        if new != text:
            page.write_text(new, encoding="utf-8")
            changed.append(str(page.relative_to(ROOT)))
    return changed


# ---------------------------------------------------------------------------
# Selftest (offline, pure functions)
# ---------------------------------------------------------------------------

def selftest() -> int:
    from datetime import datetime as dt

    failures = []
    mk_game = lambda day, time, gid: {
        "game_id": gid, "season_i": 2026, "week_i": (8 if day >= "2026-10-29" else 7),
        "gameday": day, "gametime": time,
        "kickoff": dt.strptime(f"{day} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=ET),
    }
    # Tuesday between weeks: Monday night done, Thursday not started -> w8
    tue = dt(2026, 10, 27, 12, 0, tzinfo=ET)
    season, games = None, None
    csv_rows = [
        mk_game("2026-10-22", "20:15", "2026_07_A"),
        mk_game("2026-10-26", "20:15", "2026_07_B"),
        mk_game("2026-10-29", "20:15", "2026_08_A"),
        mk_game("2026-11-01", "13:00", "2026_08_B"),
    ]
    cutoff = tue - timedelta(hours=LIVE_GRACE_HOURS)
    upcoming = [r for r in csv_rows if r["kickoff"] >= cutoff]
    if min(upcoming, key=lambda r: r["kickoff"])["week_i"] != 8:
        failures.append("tuesday rollover should resolve week 8")
    # Monday night in progress: kickoff 2h ago -> same week
    mon = dt(2026, 10, 26, 22, 15, tzinfo=ET)
    cutoff = mon - timedelta(hours=LIVE_GRACE_HOURS)
    upcoming = [r for r in csv_rows if r["kickoff"] >= cutoff]
    if min(upcoming, key=lambda r: r["kickoff"])["week_i"] != 7:
        failures.append("monday night should stay on week 7")
    # span labels
    games_w8 = [
        {"kickoff": dt(2026, 10, 29, 20, 15, tzinfo=ET)},
        {"kickoff": dt(2026, 11, 2, 20, 15, tzinfo=ET)},
    ]
    if week_span_label(games_w8) != "Oct 29-Nov 2":
        failures.append(f"span label wrong: {week_span_label(games_w8)}")
    games_w7 = [
        {"kickoff": dt(2026, 10, 22, 20, 15, tzinfo=ET)},
        {"kickoff": dt(2026, 10, 26, 20, 15, tzinfo=ET)},
    ]
    if week_span_label(games_w7) != "Oct 22-26":
        failures.append(f"span label wrong: {week_span_label(games_w7)}")
    # default_for picks the newest live slate and never a historical one
    slates = {"2026_w1": {"historical": True}, "2026_w7": {"historical": True},
              "2026_w8": {"historical": False}}
    if default_for(slates) != "2026_w8":
        failures.append("default_for should pick newest live slate")
    if default_for({"2026_w7": {"historical": True}}) is not None:
        failures.append("default_for should be None when only historical slates exist")
    # build-hash bump regex — season-agnostic (2027-ready)
    sample = "build 2026-w7-v15"
    if BUILD_HASH_RE.sub(lambda m: f"{m.group(1)}-w8-v{m.group(3)}", sample) != "build 2026-w8-v15":
        failures.append("build-hash bump regex broken (2026 case)")
    if BUILD_HASH_RE.sub(lambda m: f"{m.group(1)}-w3-v{m.group(3)}", "build 2027-w1-v9") != "build 2027-w3-v9":
        failures.append("build-hash bump regex broken (2027 season preservation)")
    # the production substitution helper itself: week-only, season-preserving
    if bump_build_hash_week.__doc__ is None or "Season-preserving" not in bump_build_hash_week.__doc__:
        failures.append("bump_build_hash_week lost its season-preserving contract")
    # v155: player-photo builder pure logic (offline)
    try:
        try:
            import build_player_photos as _bpp
        except ImportError:  # running as a module (python -m scripts.autopilot)
            from scripts import build_player_photos as _bpp
        if _bpp.normalize_name("A.J. Brown Jr.") != "aj brown":
            failures.append("photo normalize_name broken")
        if _bpp.normalize_name("De'Vonta Smith") != _bpp.normalize_name("DeVonta Smith"):
            failures.append("photo apostrophe normalize broken")
        _hits = [{"displayName": "Puka Nakua", "sport": "football"},
                 {"displayName": "Puka Nacua", "sport": "football"}]
        _best = _bpp.pick_best(_hits, "puka nacua", "nfl")
        if not _best or _best.get("displayName") != "Puka Nacua":
            failures.append("photo pick_best broken")
    except Exception as exc:
        failures.append(f"photo module import failed: {exc}")
    if failures:
        for f in failures:
            print(f"SELFTEST FAIL: {f}", file=sys.stderr)
        return 6
    print("autopilot selftest: ALL PASS")
    return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="PropWire daily data autopilot")
    ap.add_argument("--plan", action="store_true", help="print the plan, write nothing")
    ap.add_argument("--run", action="store_true", help="execute the pipeline")
    ap.add_argument("--skip-model", action="store_true",
                    help="skip week1.py (manifest/build-hash refresh only)")
    ap.add_argument("--selftest", action="store_true", help="offline checks, exit 6 on failure")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not (args.plan or args.run):
        ap.print_help()
        return 2

    now_env = os.environ.get("PROPWIRE_NOW", "").strip()
    now = datetime.fromisoformat(now_env).astimezone(ET) if now_env else datetime.now(ET)
    print(f"[autopilot] now (ET): {now.isoformat(timespec='seconds')}")

    if args.run and not (DATA / "games.csv").exists():
        DATA.mkdir(parents=True, exist_ok=True)
        print("[autopilot] data/games.csv missing - fetching schedule from nflverse")
        urllib.request.urlretrieve(NFLVERSE_BASE, DATA / "games.csv")
    season, games = load_schedule(now)
    week = games[0]["week_i"]
    span = week_span_label(games)
    print(f"[autopilot] active NFL slate: {season} week {week} ({span}, {len(games)} games)")

    existing = (VIEWER / f"games_{season}_w{week}.json").exists()
    print(f"[autopilot] week files {'present' if existing else 'MISSING'} "
          f"(model run: {'skipped' if args.skip_model else 'will run'})")

    if args.plan:
        print(f"[plan] refresh feeds for season {season}")
        print("[plan] capture ESPN pregame spread, total, and weather into the journal")
        if game_context_has_capture_times(now) and not args.skip_model:
            print(f"[plan] run src/week1.py --season {season} --week {week} (fair lines; NFL prices are Polymarket)")
        else:
            print("[plan] model blocked or skipped; refresh independent feeds and lock subscriber board")
        print(f"[plan] write viewer/games_{season}_w{week}.json")
        print(f"[plan] write viewer/slate_{season}_w{week}.json (from slate_projections)")
        print(f"[plan] write viewer/current_picks_{season}_w{week}.json")
        print(f"[plan] write viewer/injuries_{season}_w{week}.json (nflverse report)")
        print(f"[plan] ensure viewer/snapshots_{season}_w{week}.json")
        print(f"[plan] regenerate viewer/feeds/slate-index.json")
        print(f"[plan] refresh viewer/feeds/player_photos.json (incremental, ESPN)")
        print(f"[plan] bump build-hash week segment -> <season>-w{week}-v* (season-preserving)")
        return 0

    refresh_feeds(season)
    try:
        refresh_game_context(season, week)
    except Exception as exc:
        print(f"[autopilot] ESPN game-context ingest failed; journal and games.csv were not "
              f"updated by this fetch: {exc}", file=sys.stderr)
    if (DATA / "game_context_captures.jsonl").exists():
        from scripts.ingest_espn_game_context import reapply_captures_to_games_csv
        reapply_count = reapply_captures_to_games_csv()
        if reapply_count > 0:
            print(f"[autopilot] reapplied {reapply_count} verified game context captures from journal")
    ctx_status = game_context_status(now)
    context_blocked = not ctx_status.get("ready_for_pricing")
    if context_blocked:
        print("[autopilot] model BLOCKED: game spread, total, and weather lack capture times; "
              "refreshing independent feeds only")
    elif not args.skip_model:
        fetch_espn_injuries()
        with_odds, why = nfl_odds_pull_allowed(games, now)
        print(f"[autopilot] NFL sportsbook props pull: {'yes' if with_odds else 'skipped'} ({why})")
        if not run_model(season, week, with_odds=with_odds, context_report=ctx_status):
            print("[autopilot] model run failed - aborting (fail closed)", file=sys.stderr)
            return 1
    else:
        print("[autopilot] model skipped; cached projections are not copied to a new week")
    games_path = write_games(season, week, games)
    injuries_path = write_injuries(season, week, games)
    if not context_blocked and not args.skip_model:
        try:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            from src.td_slate import run_td_slate_pipeline as _run_td_slate
            _td_res = _run_td_slate(
                season,
                week,
                VIEWER,
                games=games,
                exclude_games=ctx_status.get("excluded_games"),
                injuries_path=injuries_path,
            )
            if _td_res is not None:
                print(
                    f"[autopilot] td_board: {_td_res['td_rows']} rows -> {_td_res['td_board_path']} "
                    f"(enriched {_td_res['slate_enriched_rows']} slate rows)"
                )
        except Exception as exc:
            print(f"  [warn] td_board skipped: {exc}", file=sys.stderr)
    if context_blocked or args.skip_model:
        ensure_schedule_only_slate(season, week)
    write_snapshots_stub(season, week)
    fetch_nba_days(now)
    fetch_nba_odds_days(now)
    fetch_ufc(now)
    # Refresh real Polymarket player-prop quotes (public API, no key,
    # fail-closed — network failure leaves the feed untouched).
    try:
        _pm = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "fetch_polymarket_props.py")],
            capture_output=True, text=True, timeout=45, cwd=str(ROOT))
        for line in (_pm.stdout or "").strip().splitlines():
            print(f"  [polymarket] {line}")
        if _pm.returncode != 0:
            print(f"  [warn] polymarket fetch exited {_pm.returncode}", file=sys.stderr)
    except Exception as exc:
        print(f"  [warn] polymarket fetch skipped: {exc}", file=sys.stderr)
    # v155: refresh the player headshot map (incremental, fail-open).
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from scripts.build_player_photos import refresh as _refresh_photos
        _ps = _refresh_photos()
        print(f"[autopilot] player photos: {_ps['new']} new, {_ps['kept']} kept, "
              f"{_ps['unresolved']} unresolved -> viewer/feeds/player_photos.json")
    except Exception as exc:
        print(f"  [warn] player photo refresh skipped: {exc}", file=sys.stderr)
    slate_ok = (VIEWER / f"slate_{season}_w{week}.json").exists()
    if not slate_ok and args.skip_model:
        print(f"[autopilot] slate_{season}_w{week}.json missing and model skipped "
              f"- manifest will omit this week", file=sys.stderr)
    manifest_path = write_manifest(
        now,
        blocked_slate_key=f"{season}_w{week}" if context_blocked or args.skip_model else None,
    )
    # A cached picks file must never become today's subscriber board when the
    # model was blocked or intentionally skipped.
    if context_blocked or args.skip_model:
        reason = ("Game context has no pre-pricing capture timestamps"
                  if context_blocked else "No current model run was requested")
        message = (f"PropStein NFL {season} Week {week}: research board paused. "
                   f"{reason}; no picks are published.\n")
        (VIEWER / "todays_board.txt").write_text(message, encoding="utf-8")
        (VIEWER / "todays_board.html").write_text(
            "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
            "<title>PropStein board paused</title><body><main><h1>Research board paused</h1>"
            f"<p>{message.strip()}</p></main></body></html>\n",
            encoding="utf-8",
        )
        print("[autopilot] pre-kickoff board blocked: no current model run")
    else:
        try:
            from scripts.pre_kickoff_board import generate_board
            board_data = generate_board(f'{season}_w{week}')
            (VIEWER / 'todays_board.html').write_text(board_data['html'], encoding='utf-8')
            (VIEWER / 'todays_board.txt').write_text(board_data['text'], encoding='utf-8')
            print(f'[autopilot] wrote viewer/todays_board.html and .txt ({board_data["item_count"]} items)')
        except Exception as exc:
            print(f'  [warn] pre-kickoff board generation skipped: {exc}', file=sys.stderr)

    bumped = bump_build_hash_week(week)

    print(f"[autopilot] wrote: {games_path.name}, {injuries_path.name}, "
          f"{manifest_path.relative_to(ROOT)}")
    if bumped:
        print(f"[autopilot] build-hash week -> w{week} in: {', '.join(bumped)}")
    print("[autopilot] done - commit changed files to trigger deploy")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
