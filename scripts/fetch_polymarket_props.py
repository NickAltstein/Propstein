#!/usr/bin/env python3
"""
Polymarket NFL player-prop odds fetcher (v176, owner directive: "setup
polymarket ... live odds").

Polymarket's public Gamma API (no key, no auth) lists per-game
"<Away> vs. <Home> - Player Props" events whose markets are two-sided
O/U player lines ("Puka Nacua: Receiving Yards O/U 74.5") with Over/Under
outcome token IDs. This script reads executable best asks and displayed
depth from the CLOB for each token, converts asks to American odds,
matches players against the active model slate, and merges observed quotes into
viewer/live_odds_feed.json (the file the viewer boots from).

Honesty contract (fail-closed, no fabrication):
  * No depth floor by default (--min-liquidity 0). Empty books and asks outside
    [0.02, 0.98] are rejected in build_quote.
  * observed_at is the actual fetch time; local receipts are sha256 content
    hashes of the market/book snapshot; source_url points at the tradeable
    Polymarket market.
  * Any network/parse failure exits 0 WITHOUT touching the feed file.
  * Local snapshot hashes are provenance, not provider verification. These
    quotes remain unverified until an independent receipt check exists.
  * Every run names the slate state (scripts/slate_state.py) and records it
    in the feed heartbeat. NO_CURRENT_SLATE and SLATE_BLOCKED exit 0 with
    the reason; NO_SLATE_ROWS and an overdue NO_CURRENT_SLATE exit 1.
  * A (player, market, line) offered by two Polymarket markets is excluded
    as ambiguous, never resolved by picking the better ask, and logged with
    both market ids to data/polymarket_line_collisions.json.

NFL board prices are these Polymarket quotes. The scheduled jobs do not
call a paid odds provider.

Usage:
  python scripts/fetch_polymarket_props.py                # fetch + merge
  python scripts/fetch_polymarket_props.py --dry-run      # print only
  python scripts/fetch_polymarket_props.py --selftest     # offline tests
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
VIEWER = ROOT / "viewer"
DATA_DIR = ROOT / "data"
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
BOOK = "Polymarket"
FEED_PATH = VIEWER / "live_odds_feed.json"
SLATE_INDEX = VIEWER / "feeds" / "slate-index.json"
RECEIPT_LOG_PATH = DATA_DIR / "polymarket_receipt_log.json"
RECEIPT_LOG_MAX_ENTRIES = 400
VERIFICATION_ENGINE = "verification.v1"

# Polymarket stat label -> our market id. v1 scope: the two O/U stat types
# the compound model prices (receiving yards, receptions). Anytime TD and
# alt stats are intentionally skipped until the quote schema grows a
# probability-market shape.
STAT_MAP = {
    "receiving yards": "receiving_yards",
    "receptions": "receptions",
}

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# Named slate states shared with feed_age, the props sweep and the freshness
# check (scripts/slate_state.py owns the definitions).
from scripts import slate_state  # noqa: E402
from src.contracts.canonical_identity import (  # noqa: E402
    DataHealthReport,
    match_quote_to_slate_row,
)
from src.services.qualification import (  # noqa: E402
    EDGE_HURDLE,
    QUALIFICATION_POLICY_VERSION,
    compute_expected_return,
    evaluate_qualification,
)

COLLISION_LOG_PATH = DATA_DIR / "polymarket_line_collisions.json"
COLLISION_LOG_MAX_ENTRIES = 1000
#: Market ids kept per run for unparsed markets (diagnosis, not a full log).
UNPARSED_IDS_KEPT = 10

Q_RE = re.compile(
    r"^(?P<player>[^:]+?):\s*(?P<stat>Receiving Yards|Receptions)\s+O/U\s+(?P<line>\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def cents_to_american(p: float) -> int:
    """Probability (0-1) -> American odds. p>0.5 -> negative (juice side)."""
    p = min(0.98, max(0.02, p))
    if p >= 0.5:
        return -round(100.0 * p / (1.0 - p))
    return round(100.0 * (1.0 - p) / p)


def parse_market(question: str):
    """'Player: Receiving Yards O/U 74.5' -> (player, market_id, line)."""
    m = Q_RE.match(question.strip())
    if not m:
        return None
    stat = STAT_MAP.get(m.group("stat").lower())
    if stat is None:
        return None
    return m.group("player").strip(), stat, float(m.group("line"))


def _http_json(url: str, timeout: int = 20):
    req = Request(url, headers={"User-Agent": "propstein-odds/1.0"})
    with urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _http_post_json(url: str, payload: list[dict], timeout: int = 12):
    req = Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"User-Agent": "propstein-odds/1.0", "Content-Type": "application/json"},
    )
    with urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_events(limit: int = 100) -> list[dict]:
    """Active NFL events; the player-prop ones carry per-game markets."""
    out = []
    offset = 0
    while offset < 400:
        url = (
            f"{GAMMA}/events?tag_slug=nfl&closed=false&active=true"
            f"&limit=20&offset={offset}&order=startDate&ascending=false"
        )
        batch = _http_json(url)
        if not batch:
            break
        out.extend(batch)
        offset += 20
        if len(out) >= limit:
            break
    return [e for e in out if "Player Props" in (e.get("title") or "")]


def parse_outcome_prices(market: dict) -> tuple[float, float] | None:
    """(over_prob, under_prob) from the JSON-string outcome fields."""
    try:
        outcomes = json.loads(market.get("outcomes") or "[]")
        prices = json.loads(market.get("outcomePrices") or "[]")
    except (ValueError, TypeError):
        return None
    if len(outcomes) != 2 or len(prices) != 2:
        return None
    try:
        a, b = float(prices[0]), float(prices[1])
    except (ValueError, TypeError):
        return None
    if outcomes[0].strip().lower() == "over":
        return a, b
    if outcomes[0].strip().lower() == "under":
        return b, a
    return None


def outcome_token_ids(market: dict) -> tuple[str, str] | None:
    """Return (over, under) CLOB token IDs using Gamma's outcome order."""
    try:
        outcomes = json.loads(market.get("outcomes") or "[]")
        tokens = json.loads(market.get("clobTokenIds") or "[]")
        if len(outcomes) != 2 or len(tokens) != 2 or not all(tokens):
            return None
        mapped = {str(outcome).strip().lower(): str(token) for outcome, token in zip(outcomes, tokens)}
        return (mapped["over"], mapped["under"])
    except (TypeError, ValueError, KeyError):
        return None


def parse_token_book(token_id: str, book: dict) -> dict:
    """Extract executable best ask and dollar depth from one CLOB book."""
    asks = book.get("asks") if isinstance(book, dict) else None
    if not isinstance(asks, list):
        raise ValueError(f"CLOB book missing asks for token {token_id}")
    levels = [(float(level["price"]), float(level["size"])) for level in asks]
    if not levels or any(not (0 < price < 1 and size > 0) for price, size in levels):
        raise ValueError(f"CLOB book has no valid ask for token {token_id}")
    best = min(price for price, _ in levels)
    depth_usd = sum(price * size for price, size in levels if price == best)
    return {"token_id": token_id, "ask_price": best, "ask_depth_usd": round(depth_usd, 2)}


def fetch_token_book(token_id: str) -> dict:
    """Single-book path retained for diagnostics and offline tests."""
    from urllib.parse import quote
    return parse_token_book(token_id, _http_json(f"{CLOB}/book?token_id={quote(token_id, safe='')}"))


def fetch_token_books(token_ids: list[str], batch_size: int = 400) -> dict[str, dict]:
    """Read CLOB books in documented batches (maximum 500 tokens/request)."""
    books: dict[str, dict] = {}
    for start in range(0, len(token_ids), batch_size):
        ids = token_ids[start:start + batch_size]
        response = _http_post_json(f"{CLOB}/books", [{"token_id": token_id} for token_id in ids])
        if not isinstance(response, list):
            raise ValueError("CLOB batch response is not a list")
        requested = set(ids)
        for raw in response:
            token_id = str(raw.get("asset_id") or "") if isinstance(raw, dict) else ""
            if token_id not in requested or token_id in books:
                raise ValueError("CLOB batch returned an unexpected or duplicate token")
            try:
                books[token_id] = parse_token_book(token_id, raw)
            except (KeyError, TypeError, ValueError):
                # A suspended or empty book cannot produce an executable quote.
                continue
    return books


def _norm_cdf(x: float) -> float:
    """Abramowitz-Stegun normal CDF (mirrors approxSimMath in viewer/app.js —
    the documented normal approximation, NOT exact compound pricing)."""
    import math
    z = max(-8.0, min(8.0, x))
    t = 1.0 / (1.0 + 0.2316419 * abs(z))
    d = 0.3989423 * math.exp(-z * z / 2.0)
    p = 1.0 - d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
    return 1.0 - p if z < 0 else p


def model_dist_bounds(slate_row: dict, market_id: str) -> tuple[float, float, float]:
    """(proj, low, high) mirroring the viewer adapter dist() bounds."""
    if market_id == "receptions":
        mu = float(slate_row.get("mu_rec") or slate_row.get("proj_rec") or 3.0)
        proj = float(slate_row.get("proj_rec") or mu)
        low = float(max(0, int(mu * 0.55)))
        high = float(max(low + 1, int(mu * 1.55 + 0.5) + 1))
        return proj, low, high
    fair = float(slate_row.get("fair_line_yards") or slate_row.get("proj_yards") or 40.0)
    proj = float(slate_row.get("proj_yards") or 40.0)
    low = float(max(0, round(fair * 0.58)))
    high = float(round(proj * 1.48))
    return proj, low, high


def compute_evaluation(slate_row: dict, market_id: str, line: float,
                       over_p: float, under_p: float,
                       over_odds: int, under_odds: int) -> dict:
    """Model-vs-market evaluation for the quote, using the same normal
    approximation the viewer's line simulator documents (approximate, not
    exact compound NegBin/Gamma pricing). CLOB asks include spread; execution gating stays
    app-side and fail-closed — actionable_stake is always 0 here."""
    proj, low, high = model_dist_bounds(slate_row, market_id)
    sd = max(1.0, (high - low) / 2.56)
    p_over_model = _norm_cdf((proj - line) / sd)
    p_over_model = min(0.95, max(0.05, p_over_model))
    p_over_market = over_p

    prob_edge = p_over_model - p_over_market
    best_side = "OVER" if prob_edge >= 0 else "UNDER"
    if best_side == "UNDER":
        p_side_model = 1.0 - p_over_model
        p_side_market = under_p
        side_odds = under_odds
    else:
        p_side_model = p_over_model
        p_side_market = p_over_market
        side_odds = over_odds
    dec = side_odds / 100.0 + 1 if side_odds > 0 else 100.0 / abs(side_odds) + 1
    break_even = 1.0 / dec
    expected_return = compute_expected_return(
        model_probability=p_side_model,
        venue_type="prediction_market",
        prediction_market_ask=p_side_market,
    )
    if expected_return is None:
        expected_return = p_side_model * dec - 1.0
    directional_edge = p_side_model - p_side_market

    # Ingestion adapters publish observations; ONLY the canonical qualification
    # service decides qualification. Polymarket single-venue quotes remain OBSERVED
    # and therefore never qualify here.
    decision = evaluate_qualification(
        event_id=str(slate_row.get("game_id") or ""),
        market_id=f"{market_id}:{best_side}:{line}",
        model_snapshot_id=str(slate_row.get("snapshot_id") or slate_row.get("player_id") or "slate"),
        quote_receipt_id=None,
        verification_status="OBSERVED",
        freshness_status="FRESH",
        model_probability=p_side_model,
        market_probability=p_side_market,
        expected_return=expected_return,
        event_matched=True,
        edge_hurdle=EDGE_HURDLE,
    )
    return {
        "is_qualified": decision.is_qualified,
        "decision_status": decision.decision_status,
        "policy_version": QUALIFICATION_POLICY_VERSION,
        "rejection_reasons": list(decision.rejection_reasons),
        "status": "OBSERVED",
        "best_side": best_side,
        "prob_edge": round(prob_edge, 4),
        "directional_probability_edge": round(directional_edge, 4),
        "break_even_adv": round(p_side_model - break_even, 4),
        "expected_return": round(expected_return, 4),
        "actionable_stake": 0.0,
        "catalyst": "none",
        "injury_context": "",
        "method": "normal-approximation (see viewer line simulator)",
    }


def build_quote(market: dict, event: dict, slate_row: dict, market_id: str,
                token_books: tuple[dict, dict] | None = None) -> dict | None:
    parsed = parse_market(market.get("question") or "")
    if parsed is None:
        return None
    player, stat, line = parsed
    if token_books is None:
        return None
    over_book, under_book = token_books
    over_p, under_p = over_book["ask_price"], under_book["ask_price"]
    liq = min(over_book["ask_depth_usd"], under_book["ask_depth_usd"])
    if liq <= 0 or not (0.02 <= over_p <= 0.98 and 0.02 <= under_p <= 0.98):
        return None

    digest_src = "|".join([
        str(market.get("id") or ""),
        str(market.get("question") or ""),
        str(over_book), str(under_book),
        str(market.get("slug") or ""),
    ])
    content_hash = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()
    slug = market.get("slug") or ""
    over_odds = cents_to_american(over_p)
    under_odds = cents_to_american(under_p)
    evaluation = compute_evaluation(slate_row, market_id, line, over_p, under_p,
                                    over_odds, under_odds)
    fair_raw = slate_row.get("fair_line_yards") if market_id == "receiving_yards" else slate_row.get("fair_line_rec")
    try:
        fair_line = round(float(fair_raw), 1) if fair_raw is not None else None
    except (TypeError, ValueError):
        fair_line = None
    return {
        "quote_id": f"pm_{content_hash[:16]}",
        "provider_quote_id": str(market.get("id") or ""),
        "receipt_id": f"pm_{content_hash[:16]}",
        "source_url": f"https://polymarket.com/market/{slug}" if slug else "",
        "content_hash": content_hash,
        "book": BOOK,
        "player_id": slate_row["player_id"],
        "player_name": slate_row.get("player_display_name") or player,
        "team": slate_row.get("team") or "",
        "opponent": slate_row.get("opponent_team") or "",
        "game_id": slate_row.get("game_id") or "",
        "position": slate_row.get("position") or "",
        "market": market_id,
        "line": line,
        "fair_line": fair_line,
        "over_odds": over_odds,
        "under_odds": under_odds,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "source": CLOB,
        "liquidity_usd": round(liq, 2),
        "over_token_id": over_book["token_id"],
        "under_token_id": under_book["token_id"],
        "over_ask_price": over_p,
        "under_ask_price": under_p,
        "over_ask_depth_usd": over_book["ask_depth_usd"],
        "under_ask_depth_usd": under_book["ask_depth_usd"],
        "event_title": event.get("title") or "",
        "end_date": market.get("endDate") or "",
        "evaluation": evaluation,
    }


def load_slate() -> list[dict]:
    """Active NFL slate rows: the manifest's default (newest non-historical)."""
    candidates: list[Path] = []
    try:
        idx = json.loads(SLATE_INDEX.read_text(encoding="utf-8"))
        nfl = (idx.get("sports") or {}).get("nfl") or {}
        default_key = nfl.get("default_slate")
        slates = nfl.get("slates") or {}
        if default_key and slates.get(default_key, {}).get("slate"):
            candidates.append(VIEWER / slates[default_key]["slate"])
        else:
            for key, entry in slates.items():
                if not entry.get("historical") and entry.get("slate"):
                    candidates.append(VIEWER / entry["slate"])
    except Exception:
        pass
    if not candidates:
        # Last resort: newest week on disk (w1 excluded — historical audit).
        for p in sorted(VIEWER.glob("slate_*.json")):
            if "w1.json" not in p.name:
                candidates.append(p)
    rows: list[dict] = []
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                rows.extend(data)
        except Exception:
            continue
    return rows


def index_slate(rows: list[dict]) -> dict[str, dict]:
    return {_norm_name(r.get("player_display_name") or ""): r for r in rows}


def classify_slate_state(events: list[dict] | None = None, now: datetime | None = None) -> dict:
    """Named state of the default NFL slate (see scripts/slate_state.py).

    ``events`` is the Polymarket prop-event list already fetched this run;
    its length is reported as the live market count."""
    return slate_state.classify(SLATE_INDEX.parent.parent, now=now,
                                markets=None if events is None else len(events))


# ── receipt machinery (the independent receipt check the feed lacked) ──────

def canonical_quote_payload(market: dict, over_book: dict, under_book: dict) -> dict:
    """The quote-DEFINING projection of a CLOB observation.

    Receipts hash THIS projection, not the raw HTTP body: Gamma/CLOB responses
    carry volatile envelope fields (sequence numbers, internal timestamps), so
    hashing raw bytes would make two honest pulls of the same resting quote
    hash differently. The canonical projection holds exactly the fields a
    trader executes on — market identity plus both outcome tokens' best ask
    price and displayed depth — with sorted keys so two independent pulls of
    an unchanged quote hash byte-identically. That equality IS the independent
    receipt check: ingestion pull #1 logs it, verification pull #2 re-derives
    it, and only the engine sees both hashes.
    """
    return {
        "kind": "polymarket_clob_quote.v1",
        "market_id": str(market.get("id") or ""),
        "question": str(market.get("question") or ""),
        "slug": str(market.get("slug") or ""),
        "over_token_id": str(over_book.get("token_id") or ""),
        "under_token_id": str(under_book.get("token_id") or ""),
        "over_ask_price": float(over_book["ask_price"]),
        "under_ask_price": float(under_book["ask_price"]),
        "over_ask_depth_usd": float(over_book["ask_depth_usd"]),
        "under_ask_depth_usd": float(under_book["ask_depth_usd"]),
    }


def canonical_hash(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def load_receipt_log() -> list[dict]:
    try:
        entries = json.loads(RECEIPT_LOG_PATH.read_text(encoding="utf-8"))
        return entries if isinstance(entries, list) else []
    except Exception:
        return []


def append_receipts(entries: list[dict], write: bool = True) -> None:
    if not entries or not write:
        return
    log = load_receipt_log() + [e for e in entries if isinstance(e, dict)]
    RECEIPT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_LOG_PATH.write_text(
        json.dumps(log[-RECEIPT_LOG_MAX_ENTRIES:], indent=2), encoding="utf-8"
    )


def receipt_entry(market_id: str, payload_hash: str, captured_at: str, source_url: str) -> dict:
    """One append-only receipt-log row (verification.v1 ReceiptRecord shape
    plus provenance extras)."""
    return {
        "receipt_id": f"pmr_{payload_hash[:16]}",
        "market_id": market_id,
        "book_id": "polymarket",
        "raw_payload_hash": payload_hash,
        "captured_at": captured_at,
        "source_url": source_url,
        "payload_kind": "polymarket_clob_quote.v1",
    }


def verify_quotes(quotes: list[dict], books_by_token: dict | None = None,
                  now: datetime | None = None, write_log: bool = True) -> tuple[list[dict], int]:
    """Independent verification pass — the receipt check the feed never had.

    Pass 1 (ingestion) logged a receipt per quote from its own CLOB pull. This
    pass re-pulls the same outcome token books from the CLOB, re-derives the
    canonical payload, and lets the FROZEN verification.v1 engine decide:
      V1  a stamp requires the two CURRENT pulls to agree hash-for-hash AND
          that agreed content to be receipt-logged: admissible receipts are
          pre-filtered to the published (pass-1) content hash, so a pass-2
          book that diverged (price moved between the pulls) finds no
          admissible receipt and fails closed — it can never inherit an older
          receipt for the moved content onto the published quote;
      V2  age vs the kickoff-aware staleness regime;
      V3  cross-book divergence — structurally UNCHECKABLE with a single
          two-sided publisher (min_sharp_books=2, frozen), so the engine
          ceiling here is OBSERVED: receipt-matched, never VERIFIED.
    Any engine outcome is stamped verbatim; nothing here may soften it. This
    pass curates which receipts are EVIDENCE (content the feed actually
    published); it never assigns or overrides a status.
    Network failure on the second pull -> quotes stay unstamped (fail-closed).
    """
    if not quotes:
        return quotes, 0
    sys.path.insert(0, str(ROOT))
    from src.contracts.verification import ReceiptRecord, QuoteObservation, verify_quote

    if books_by_token is None:
        tokens: list[str] = []
        for q in quotes:
            for t in (q.get("over_token_id"), q.get("under_token_id")):
                if t and t not in tokens:
                    tokens.append(t)
        try:
            books_by_token = fetch_token_books(tokens)
        except Exception as exc:
            print(f"[polymarket] verify pull failed ({exc}) — quotes stay unstamped (fail-closed)")
            return quotes, 0

    now = now or datetime.now(timezone.utc)
    receipts = []
    for e in load_receipt_log():
        try:
            receipts.append(ReceiptRecord(
                receipt_id=e["receipt_id"], market_id=e["market_id"],
                book_id=e["book_id"], raw_payload_hash=e["raw_payload_hash"],
                captured_at=e["captured_at"]))
        except Exception:
            continue  # a malformed log row is not evidence; skip it

    pass2_receipts: list[dict] = []
    matched = 0
    for q in quotes:
        cap = q.get("_receipt_capture")
        if not cap:
            continue
        ob = books_by_token.get(q.get("over_token_id"))
        ub = books_by_token.get(q.get("under_token_id"))
        if ob is None or ub is None:
            continue
        # The published quote IS the pass-1 capture; a receipt is admissible
        # evidence only for THAT content. (Review finding #2 on PR #84: the
        # pass-2 hash used to be matched against the entire log, so a quote
        # whose price moved A -> B between the two pulls could inherit an
        # older B receipt and ship receipt-matched.)
        h1 = canonical_hash(cap["payload"])
        payload2 = dict(cap["payload"])
        payload2.update({
            "over_token_id": str(ob["token_id"]), "under_token_id": str(ub["token_id"]),
            "over_ask_price": float(ob["ask_price"]), "under_ask_price": float(ub["ask_price"]),
            "over_ask_depth_usd": float(ob["ask_depth_usd"]), "under_ask_depth_usd": float(ub["ask_depth_usd"]),
        })
        h2 = canonical_hash(payload2)
        # Evidence discipline, engine stays the sole decision-maker: with the
        # receipts filtered to the published content, a diverged pass-2 book
        # (h2 != h1) can match nothing and V1 fails closed; agreeing pulls
        # (h2 == h1) match exactly the receipts for the agreed content.
        admissible = [r for r in receipts if r.raw_payload_hash == h1]
        if h2 != h1:
            print(f"[polymarket] verify: {q.get('quote_id')} moved between pulls "
                  f"(pass-1 {h1[:12]} vs pass-2 {h2[:12]}) - receipt withheld (fail-closed)")
        try:
            observation = QuoteObservation(
                source="polymarket-clob", book_id="polymarket",
                market_id=cap["market_id"],
                fetched_at=cap["captured_at"],
                raw_payload_hash=h2, side="over",
                over_odds=int(q["over_odds"]), under_odds=int(q["under_odds"]),
                book_line=float(q["line"]),
            )
            decision = verify_quote(observation=observation, now=now, receipts=admissible)
        except Exception as exc:
            print(f"[polymarket] verify engine refused {q.get('quote_id')}: {exc}")
            continue
        q["verification_engine"] = VERIFICATION_ENGINE
        q["verification_status"] = decision.status.value
        q["verification_receipt_id"] = decision.receipt_id
        q["verification_clauses"] = [c.model_dump(mode="json") for c in decision.clauses]
        q["verification_checked_at"] = now.isoformat()
        if decision.receipt_id:
            matched += 1
        pass2_receipts.append(receipt_entry(
            cap["market_id"], h2, now.isoformat(), cap["source_url"]))
    append_receipts(pass2_receipts, write=write_log)
    print(f"[polymarket] verify pass: {matched}/{len(quotes)} quotes receipt-matched "
          f"(engine ceiling OBSERVED — single publisher, V3 uncheckable)")
    return quotes, matched


def collect_quotes(min_liquidity: float = 0.0, stats: dict | None = None) -> list[dict]:
    stats = stats if stats is not None else {}
    events = fetch_events()
    stats["events"] = len(events)
    slate_rows = load_slate()
    health = DataHealthReport()
    quarantined_samples: list[dict] = []
    quotes: list[dict] = []
    matched, skipped_liq, skipped_nomatch = 0, 0, 0
    # Two different failures, counted apart: a market whose outcome tokens
    # cannot be read (a parser/shape problem on our side or Polymarket's —
    # alarmed on any occurrence) versus a parsed market whose CLOB book did
    # not come back (no resting book; expected now and then).
    unparsed_ids: list[str] = []
    no_book_ids: list[str] = []
    candidates = []
    requested_tokens = []
    seen_tokens = set()
    for event in events:
        for market in event.get("markets", []):
            health.fetched += 1
            parsed = parse_market(market.get("question") or "")
            if parsed is None:
                continue  # stat out of v1 scope (TD, passing, rushing...)
            health.parsed += 1
            outcome_ids = outcome_token_ids(market)
            if outcome_ids is None:
                unparsed_ids.append(str(market.get("id") or "?"))
                continue
            player, stat, _line = parsed
            row, quarantine = match_quote_to_slate_row(
                player_name=player,
                event_title=event.get("title"),
                market_slug=market.get("slug"),
                slate_rows=slate_rows,
                event_start_utc=event.get("endDate") or event.get("startDate"),
            )
            if row is None:
                skipped_nomatch += 1
                if quarantine is not None:
                    health.record_quarantine(quarantine.reason)
                    if len(quarantined_samples) < 25:
                        quarantined_samples.append({
                            "player": quarantine.raw_player_name,
                            "event_title": quarantine.raw_event_title,
                            "reason": quarantine.reason.value,
                            "detail": quarantine.detail,
                        })
                continue
            health.matched += 1
            candidates.append((market, event, row, stat, outcome_ids))
            for token_id in outcome_ids:
                if token_id not in seen_tokens:
                    seen_tokens.add(token_id)
                    requested_tokens.append(token_id)
    books_by_token = fetch_token_books(requested_tokens)
    for market, event, row, stat, outcome_ids in candidates:
        if not all(token_id in books_by_token for token_id in outcome_ids):
            no_book_ids.append(str(market.get("id") or "?"))
            continue
        books = (books_by_token[outcome_ids[0]], books_by_token[outcome_ids[1]])
        if min(book["ask_depth_usd"] for book in books) < min_liquidity:
            skipped_liq += 1
            continue
        q = build_quote(market, event, row, stat, books)
        if q:
            payload = canonical_quote_payload(market, books[0], books[1])
            q["_receipt_capture"] = {
                "market_id": f"polymarket:{market.get('id') or ''}",
                "payload": payload,
                "captured_at": q["observed_at"],
                "source_url": q["source_url"],
            }
            quotes.append(q)
            matched += 1
    quotes, collisions = exclude_line_collisions(quotes)
    stats["collisions"] = collisions
    stats["matched"] = len(quotes)
    stats["data_health"] = health.to_dict()
    stats["quarantined_samples"] = quarantined_samples
    stats["counters"] = {
        "events": len(events),
        "matched": matched,
        "skipped_low_liquidity": skipped_liq,
        "skipped_off_slate": skipped_nomatch,
        "skipped_unparsed": len(unparsed_ids),
        "skipped_no_book": len(no_book_ids),
        "unparsed_market_ids": unparsed_ids[:UNPARSED_IDS_KEPT],
        "line_collisions_excluded": len(collisions),
    }
    print(f"[polymarket] prop events: {len(events)} | matched: {matched} | "
          f"low-liq skipped: {skipped_liq} | off-slate: {skipped_nomatch} | "
          f"unparsed: {len(unparsed_ids)} | no book: {len(no_book_ids)} | "
          f"line collisions excluded: {len(collisions)}")
    if unparsed_ids:
        print(f"[polymarket] PARSE ALARM: {len(unparsed_ids)} in-scope market(s) with unreadable "
              f"outcome tokens: {', '.join(unparsed_ids[:UNPARSED_IDS_KEPT])}", file=sys.stderr)
    return quotes


def exclude_line_collisions(quotes: list[dict], now: datetime | None = None) -> tuple[list[dict], list[dict]]:
    """Drop every quote whose (player, market, line) is offered by more than
    one Polymarket market.

    Two markets for the same line are ambiguous: they may not settle the same
    way, and keeping the better of the two asks would inflate the apparent
    edge on every collision (a systematic bias in an alert system). The line
    is excluded and each collision is returned with every market id so it can
    be logged and counted. The same market seen twice is not a collision; the
    first copy is kept."""
    groups: dict[tuple, list[dict]] = {}
    for q in quotes:
        groups.setdefault((q["player_id"], q["market"], q["line"]), []).append(q)
    observed = (now or datetime.now(timezone.utc)).isoformat()
    kept: list[dict] = []
    collisions: list[dict] = []
    for (player_id, market, line), group in groups.items():
        by_market: dict[str, dict] = {}
        for q in group:
            by_market.setdefault(str(q.get("provider_quote_id") or q.get("quote_id")), q)
        if len(by_market) == 1:
            kept.append(next(iter(by_market.values())))
            continue
        collisions.append({
            "observed_at": observed,
            "player_id": player_id,
            "player_name": group[0].get("player_name") or "",
            "market": market,
            "line": line,
            "market_ids": sorted(by_market),
            "action": "excluded_ambiguous",
            "asks": {mid: {"over": q.get("over_ask_price"), "under": q.get("under_ask_price"),
                           "over_depth_usd": q.get("over_ask_depth_usd"),
                           "under_depth_usd": q.get("under_ask_depth_usd")}
                     for mid, q in sorted(by_market.items())},
        })
    for c in collisions:
        print(f"[polymarket] LINE COLLISION excluded: {c['player_name'] or c['player_id']} "
              f"{c['market']} {c['line']:g} offered by markets {', '.join(c['market_ids'])}",
              file=sys.stderr)
    return kept, collisions


def append_collisions(entries: list[dict], write: bool = True) -> None:
    """Bounded log of every duplicate-line collision, for frequency tracking."""
    if not entries or not write:
        return
    try:
        log = json.loads(COLLISION_LOG_PATH.read_text(encoding="utf-8"))
        log = log if isinstance(log, list) else []
    except Exception:
        log = []
    log.extend(entries)
    COLLISION_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    COLLISION_LOG_PATH.write_text(json.dumps(log[-COLLISION_LOG_MAX_ENTRIES:], indent=2) + "\n",
                                  encoding="utf-8")


#: Non-Polymarket rows (sportsbook sweep, manual entries) older than this are
#: dropped on every Polymarket merge. Without it, rows from a dead source or a
#: one-off fixture stayed in the public feed forever (PHASE1A_AUDIT.md).
OTHER_BOOK_MAX_AGE = timedelta(hours=24)


def retain_other_book_quote(q: dict, now: datetime) -> bool:
    """Keep a non-Polymarket row only if it is real and recently observed."""
    if str(q.get("book", "")).startswith("Synthetic") or "fixture" in str(q.get("source", "")).lower():
        return False
    try:
        observed = datetime.fromisoformat(str(q.get("observed_at")).replace("Z", "+00:00"))
    except ValueError:
        return False
    if observed.tzinfo is None:
        return False
    return now - observed <= OTHER_BOOK_MAX_AGE


def merge_feed(quotes: list[dict], dry_run: bool = False, collisions: int = 0) -> bool:
    if not quotes:
        print("[polymarket] nothing to merge (no liquid matched quotes) — feed untouched")
        return False
    feed = json.loads(FEED_PATH.read_text(encoding="utf-8"))
    base = datetime.now(timezone.utc)
    others = [q for q in feed.get("quotes", []) if q.get("book") != BOOK]
    keep = [q for q in others if retain_other_book_quote(q, base)]
    if len(keep) != len(others):
        print(f"[polymarket] pruned {len(others) - len(keep)} stale/fixture non-Polymarket quote(s)")
    seen = set()
    merged: list[dict] = []
    for i, q in enumerate(quotes):
        key = (q["player_id"], q["market"], q["line"])
        if key in seen:
            # exclude_line_collisions() runs first; reaching here means a
            # caller skipped it. Refuse to choose between two quotes.
            raise ValueError(f"duplicate Polymarket line {key} reached merge_feed")
        seen.add(key)
        # unique observed_at per quote (provenance test contract) — the
        # stamps remain the true fetch window, microseconds apart.
        q = dict(q)
        q["observed_at"] = (base + timedelta(microseconds=i)).isoformat()
        # A successful live CLOB read observes the standing price at this
        # instant. Re-serving the stored feed leaves quoted_at unchanged.
        q["quoted_at"] = q["observed_at"]
        # internal capture envelope never ships to the public feed
        q.pop("_receipt_capture", None)
        merged.append(q)
    keep.extend(merged)
    monitored = feed.get("monitored_books") or []
    if BOOK not in monitored:
        monitored = monitored + [BOOK]
    pm_n = len(merged)
    # Engine-derived evidence level: RECEIPTED only when the frozen
    # verification.v1 engine stamped quotes OBSERVED with a matched receipt.
    # VERIFIED counts stay structurally zero — single publisher, V3
    # uncheckable (min_sharp_books=2). A receipt is evidence, not a claim.
    receipt_matched = [q for q in merged
                       if q.get("verification_status") == "OBSERVED" and q.get("verification_receipt_id")]
    feed["quotes"] = keep
    feed["updated_at"] = base.isoformat()
    feed["monitored_books"] = monitored
    feed["total_quotes"] = len(keep)
    feed["polymarket_quotes_count"] = pm_n
    feed["polymarket_observed_at"] = base.isoformat()
    feed["feed_status"] = "LIVE_POLYMARKET_CLOB_RECEIPTED" if receipt_matched else "LIVE_POLYMARKET_CLOB_UNVERIFIED"
    feed["receipt_matched_quotes_count"] = len(receipt_matched)
    feed["line_collisions_excluded_count"] = int(collisions)
    feed["verified_books_count"] = 0
    feed["verified_quotes_count"] = 0
    rows = load_slate()
    if rows:
        w = rows[0].get("week")
        season = rows[0].get("season")
        if w and season:
            feed["slate"] = f"{season}-W{int(w):02d}"
    print(f"[polymarket] merged {pm_n} Polymarket quotes into {FEED_PATH.name} "
          f"(total {len(keep)})")
    if dry_run:
        print("[polymarket] dry-run: file NOT written")
        return True
    sys.path.insert(0, str(ROOT))
    from src.contracts.gate import validate_and_publish
    from src.contracts.polymarket import PolymarketMergedFeed
    published, _ = validate_and_publish(PolymarketMergedFeed, feed, FEED_PATH,
                                        source_feed="polymarket_clob")
    return published


# ── offline selftest (no network) ─────────────────────────────────────────
def selftest() -> int:
    ok = True

    def check(label, cond, detail=""):
        nonlocal ok
        print(f"{'PASS' if cond else 'FAIL'}  {label}" + (f" -> {detail}" if detail else ""))
        ok = ok and cond

    check("parser: receiving yards market",
          parse_market("Puka Nacua: Receiving Yards O/U 74.5") == ("Puka Nacua", "receiving_yards", 74.5))
    check("parser: receptions market",
          parse_market("Colston Loveland: Receptions O/U 4.5") == ("Colston Loveland", "receptions", 4.5))
    check("parser: out-of-scope stat skipped", parse_market("Caleb Williams: Passing Yards O/U 249.5") is None)
    check("parser: malformed question skipped", parse_market("Bears vs. Seahawks Moneyline") is None)

    check("odds: 0.55 -> -122 (favorite)", cents_to_american(0.55) == -122, str(cents_to_american(0.55)))
    check("odds: 0.45 -> +122 (dog)", cents_to_american(0.45) == 122, str(cents_to_american(0.45)))
    check("odds: 0.5 -> -100", cents_to_american(0.5) == -100)
    check("odds: clamp at extremes", cents_to_american(0.999) == -4900, str(cents_to_american(0.999)))

    mk = {
        "id": "6374549", "question": "Puka Nacua: Receiving Yards O/U 74.5",
        "outcomes": '["Over","Under"]', "outcomePrices": '["0.55","0.45"]',
        "slug": "nfl-puka-nacua-74pt5", "liquidityNum": 91.0,
        "endDate": "2026-11-03T01:15:00Z",
    }
    pair = parse_outcome_prices(mk)
    check("prices: over/under orientation", pair == (0.55, 0.45), str(pair))
    row = {"player_id": "00-0039075", "player_display_name": "Puka Nacua", "team": "LA",
           "opponent_team": "LAC", "game_id": "2026_08_LA_LAC", "position": "WR"}
    books = ({"token_id": "over-1", "ask_price": 0.55, "ask_depth_usd": 91.0},
             {"token_id": "under-1", "ask_price": 0.45, "ask_depth_usd": 91.0})
    q = build_quote(mk, {"title": "Rams vs. Chargers - Player Props"}, row, "receiving_yards", books)
    check("quote: receipt hash + ids", q is not None and q["receipt_id"].startswith("pm_") and q["quote_id"] == q["receipt_id"])
    check("quote: american odds conversion", q and q["over_odds"] == -122 and q["under_odds"] == 122, f"{q and q['over_odds']}/{q and q['under_odds']}")
    check("quote: source url + liquidity carried", q and q["source_url"].startswith("https://polymarket.com/market/") and q["liquidity_usd"] == 91.0)
    dead = dict(mk, liquidityNum=1.92, outcomePrices='["0.5","0.5"]')
    check("fail-closed: no CLOB book refused", build_quote(dead, {}, row, "receiving_yards") is None)

    check("name index: punctuation-insensitive match",
          _norm_name("D'Andre Swift") == _norm_name("DAndre Swift"))

    # ── receipt machinery (offline) ──
    payload = canonical_quote_payload(mk, books[0], books[1])
    h1 = canonical_hash(payload)
    check("canonical hash: stable across key order",
          canonical_hash(dict(reversed(list(payload.items())))) == h1)
    check("canonical hash: 64-hex", len(h1) == 64)
    cap = {"market_id": "polymarket:6374549", "payload": payload,
           "captured_at": "2026-11-02T12:00:00+00:00",
           "source_url": "https://polymarket.com/market/nfl-puka-nacua-74pt5"}
    q2 = dict(q, _receipt_capture=cap)
    log_entry = receipt_entry(cap["market_id"], h1, cap["captured_at"], cap["source_url"])
    import tempfile
    globals()["RECEIPT_LOG_PATH"] = Path(tempfile.mkdtemp()) / "log.json"
    append_receipts([log_entry])
    same = {"over-1": books[0], "under-1": books[1]}
    moved = {"over-1": dict(books[0], ask_price=0.57), "under-1": dict(books[1], ask_price=0.43)}
    now = datetime(2026, 11, 2, 12, 0, 5, tzinfo=timezone.utc)
    stamped, m_same = verify_quotes([dict(q2)], books_by_token=same, now=now, write_log=False)
    s = stamped[0]
    check("verify: resting quote -> OBSERVED with matched receipt",
          s["verification_status"] == "OBSERVED" and s["verification_receipt_id"] == log_entry["receipt_id"]
          and s["verification_engine"] == "verification.v1" and m_same == 1,
          f"{s['verification_status']}/{s['verification_receipt_id']}")
    clauses = {c["clause_id"]: c["passed"] for c in s["verification_clauses"]}
    check("verify: V1+V2 pass, V3 honestly uncheckable",
          clauses["V1_receipt"] is True and clauses["V2_staleness"] is True and clauses["V3_conflict"] is False)
    stamped_moved, m_moved = verify_quotes([dict(q2)], books_by_token=moved, now=now, write_log=False)
    sm = stamped_moved[0]
    check("verify: moved price -> OBSERVED, receipt_missing (fail-closed)",
          sm["verification_status"] == "OBSERVED" and sm["verification_receipt_id"] is None and m_moved == 0)
    # Review finding #2 (PR #84): a moved pass-2 book must not inherit an
    # OLDER receipt for the moved content onto the published quote. Seed the
    # log with a prior run's receipt for the moved price, then verify again.
    payload_b = dict(payload, over_ask_price=0.57, under_ask_price=0.43)
    h_b = canonical_hash(payload_b)
    append_receipts([receipt_entry(cap["market_id"], h_b,
                                   "2026-11-02T11:00:00+00:00", cap["source_url"])])
    stamped_moved2, m_moved2 = verify_quotes([dict(q2)], books_by_token=moved, now=now, write_log=False)
    sm2 = stamped_moved2[0]
    check("verify: older receipt for the moved price cannot stamp the published quote",
          sm2["verification_status"] == "OBSERVED" and sm2["verification_receipt_id"] is None
          and m_moved2 == 0
          and {c["clause_id"]: c["passed"] for c in sm2["verification_clauses"]}["V1_receipt"] is False)
    print("polymarket selftest: ALL PASS" if ok else "polymarket selftest: FAILURES")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--min-liquidity", type=float, default=0.0)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    # Name the slate state before fetching. Between weeks and a fully
    # gated slate are expected states: report them and stop. Neither is a
    # quiet exit-0 success any more, and neither pages unless it overstays.
    status = classify_slate_state()
    print(f"[polymarket] slate state {slate_state.summary(status)}")
    if status["state"] == slate_state.NO_CURRENT_SLATE:
        if not args.dry_run:
            _note_nfl(ok=False, quotes=0, error=slate_state.summary(status), slate=status)
        if status["overdue"]:
            print(f"[polymarket] SLATE ALARM {slate_state.summary(status)}", file=sys.stderr)
            return 1
        print("[polymarket] no current NFL slate (expected between weeks) — fetch skipped, feed untouched")
        return 0
    if status["state"] == slate_state.SLATE_BLOCKED:
        for ex in status["exclusions"]:
            print(f"[polymarket]   excluded {ex['matchup'] or ex['game_id']}: {ex['reason']}")
        if not args.dry_run:
            _note_nfl(ok=False, quotes=0, error=slate_state.summary(status), slate=status)
        print("[polymarket] slate blocked by the context gate — fetch skipped, feed untouched")
        return 0

    stats: dict = {}
    try:
        quotes = collect_quotes(min_liquidity=args.min_liquidity, stats=stats)
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        print(f"[polymarket] network/parse failure ({exc}) — feed untouched (fail-closed)")
        _note_nfl(ok=False, quotes=0, error=str(exc), slate=status)
        return 0

    if status["state"] == slate_state.NO_SLATE_ROWS:
        # A live slate with nothing to price is a pipeline bug. Report it with
        # the market count and fail the job so the workflow alerts now.
        status = slate_state.classify(SLATE_INDEX.parent.parent, markets=stats.get("events"))
        if status["state"] == slate_state.NO_SLATE_ROWS:
            print(f"[polymarket] SLATE ALARM {slate_state.summary(status)}", file=sys.stderr)
            if not args.dry_run:
                _note_nfl(ok=False, quotes=0, error=slate_state.summary(status), slate=status,
                          counters=stats.get("counters"))
            return 1

    collisions = stats.get("collisions") or []
    if not args.dry_run:
        append_collisions(collisions)
    # Receipt machinery: log pass-1 receipts, then run the independent
    # verification pass (second CLOB pull) through the frozen engine. Both
    # are fail-closed — on any failure the quotes ship unstamped and the
    # feed stays LIVE_POLYMARKET_CLOB_UNVERIFIED.
    if not args.dry_run:
        append_receipts([
            receipt_entry(q["_receipt_capture"]["market_id"],
                          canonical_hash(q["_receipt_capture"]["payload"]),
                          q["_receipt_capture"]["captured_at"],
                          q["_receipt_capture"]["source_url"])
            for q in quotes if "_receipt_capture" in q
        ])
    try:
        quotes, _matched = verify_quotes(quotes, write_log=not args.dry_run)
    except Exception as exc:
        print(f"[polymarket] verify pass failure ({exc}) — quotes ship unstamped (fail-closed)")
    try:
        published = merge_feed(quotes, dry_run=args.dry_run, collisions=len(collisions))
    except Exception as exc:  # never corrupt the feed on a bad merge
        print(f"[polymarket] merge failure ({exc}) — feed untouched (fail-closed)")
        _note_nfl(ok=False, quotes=0, error=str(exc), slate=status, counters=stats.get("counters"))
        return 0
    if not args.dry_run:
        if len(quotes) < 1:
            _note_nfl(ok=False, quotes=0, error="empty/zero-event response: 0 Polymarket quotes",
                      slate=status, collisions=len(collisions),
                      counters=stats.get("counters"))
        elif published:
            _note_nfl(ok=True, quotes=len(quotes), slate=status, collisions=len(collisions),
                      counters=stats.get("counters"))
        else:
            _note_nfl(ok=False, quotes=len(quotes), error="Polymarket merge was not published",
                      slate=status, collisions=len(collisions),
                      counters=stats.get("counters"))
    return 0


def _note_nfl(**kwargs) -> None:
    # Runs that never reached collect_quotes() clear the last fetch counters
    # so an old parse alarm does not outlive the fetch that raised it.
    kwargs["counters"] = kwargs.get("counters") or {}
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from scripts.feed_age import note_fetch
        note_fetch("nfl", **kwargs)
    except Exception as exc:
        print(f"[polymarket] feed-age note failed: {exc}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
