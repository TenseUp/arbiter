"""Kalshi adapter (public trade API v2, no key required for market data)."""
import logging
from typing import Any, Dict, List, Optional

from .base import Market
from ..http import get_json

log = logging.getLogger("arbiter.kalshi")

BASE = "https://api.elections.kalshi.com/trade-api/v2"


def _dollars(raw: Dict[str, Any], dollar_key: str, cent_key: str) -> Optional[float]:
    """Kalshi exposes prices as either '*_dollars' strings or legacy integer cents."""
    v = raw.get(dollar_key)
    if v not in (None, ""):
        try:
            x = float(v)
            return x if 0.0 <= x <= 1.0 else None
        except (TypeError, ValueError):
            pass
    c = raw.get(cent_key)
    if isinstance(c, (int, float)):
        x = c / 100.0
        return x if 0.0 <= x <= 1.0 else None
    return None


def _f(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def parse_market(raw: Dict[str, Any], event: Dict[str, Any]) -> Optional[Market]:
    if raw.get("market_type") != "binary" or raw.get("status") not in ("active", "open"):
        return None
    if raw.get("is_provisional"):
        return None
    yes_bid = _dollars(raw, "yes_bid_dollars", "yes_bid")
    yes_ask = _dollars(raw, "yes_ask_dollars", "yes_ask")
    # An untraded book shows ask 0 / bid 0 — treat as no book.
    if yes_ask is not None and yes_ask <= 0.0:
        yes_ask = None
    last = _dollars(raw, "last_price_dollars", "last_price")
    ticker = raw.get("ticker", "")
    ev_title = (event.get("title") or "").strip()
    sub = (raw.get("yes_sub_title") or raw.get("subtitle") or "").strip()
    title = ev_title if not sub else "%s — %s" % (ev_title, sub)
    return Market(
        venue="kalshi",
        market_id=ticker,
        title=title or ticker,
        event_id=raw.get("event_ticker", ""),
        event_title=ev_title,
        yes_bid=yes_bid,
        yes_ask=yes_ask,
        mid=last,
        volume=_f(raw.get("volume_fp") or raw.get("volume")),
        liquidity=_f(raw.get("liquidity_dollars")) or _f(raw.get("liquidity")) / 100.0,
        end_date=raw.get("expected_expiration_time") or raw.get("close_time") or "",
        url="https://kalshi.com/markets/%s" % raw.get("event_ticker", ""),
        outcome_label=sub,
        mutually_exclusive=bool(event.get("mutually_exclusive")),
    )


async def fetch_markets(session, max_events: int = 250, min_volume: float = 100.0) -> List[Market]:
    """Walk /events (with nested markets) so we get mutual-exclusivity metadata."""
    out: List[Market] = []
    cursor = None
    seen_events = 0
    while seen_events < max_events:
        params = {"limit": 200, "status": "open", "with_nested_markets": "true"}
        if cursor:
            params["cursor"] = cursor
        data = await get_json(session, BASE + "/events", params=params)
        events = data.get("events") or []
        if not events:
            break
        for ev in events:
            seen_events += 1
            for raw in ev.get("markets") or []:
                m = parse_market(raw, ev)
                if m is not None and (m.volume >= min_volume or m.liquidity >= 500.0):
                    out.append(m)
        cursor = data.get("cursor")
        if not cursor:
            break
    log.info("kalshi: %d markets from %d events", len(out), seen_events)
    return out
