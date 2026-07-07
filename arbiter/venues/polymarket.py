"""Polymarket adapter (public Gamma API, no key required)."""
import json
import logging
from typing import Any, Dict, List

from .base import Market
from ..http import get_json

log = logging.getLogger("arbiter.polymarket")

GAMMA = "https://gamma-api.polymarket.com/markets"


def _f(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _opt(v: Any):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if 0.0 <= x <= 1.0 else None


def parse_market(raw: Dict[str, Any]) -> "Market or None":
    outcomes = raw.get("outcomes") or "[]"
    if isinstance(outcomes, str):
        try:
            outcomes = json.loads(outcomes)
        except ValueError:
            outcomes = []
    # Only normalized binary Yes/No markets; multi-outcome events arrive as
    # one binary market per outcome (negRisk groups), which is what we want.
    if [o.strip().lower() for o in outcomes[:2]] != ["yes", "no"]:
        return None

    prices = raw.get("outcomePrices") or "[]"
    if isinstance(prices, str):
        try:
            prices = json.loads(prices)
        except ValueError:
            prices = []
    mid = _opt(prices[0]) if prices else None

    events = raw.get("events") or []
    ev = events[0] if events else {}
    slug = raw.get("slug", "")
    return Market(
        venue="polymarket",
        market_id=str(raw.get("id", "")),
        title=(raw.get("question") or "").strip(),
        event_id=str(ev.get("id") or slug),
        event_title=(ev.get("title") or raw.get("question") or "").strip(),
        yes_bid=_opt(raw.get("bestBid")),
        yes_ask=_opt(raw.get("bestAsk")),
        mid=mid,
        volume=_f(raw.get("volumeNum") or raw.get("volume")),
        liquidity=_f(raw.get("liquidityNum") or raw.get("liquidity")),
        end_date=raw.get("endDate") or "",
        url="https://polymarket.com/market/" + slug if slug else "https://polymarket.com",
        outcome_label=(raw.get("groupItemTitle") or "").strip(),
        mutually_exclusive=bool(raw.get("negRisk")),
    )


async def fetch_markets(session, max_markets: int = 600, min_liquidity: float = 1000.0) -> List[Market]:
    """Fetch active markets ordered by 24h volume, normalized to Market."""
    out: List[Market] = []
    offset = 0
    page = 100
    while len(out) < max_markets and offset < max_markets * 3:
        params = {
            "limit": page, "offset": offset, "active": "true", "closed": "false",
            "order": "volume24hr", "ascending": "false",
        }
        rows = await get_json(session, GAMMA, params=params)
        if not isinstance(rows, list) or not rows:
            break
        for raw in rows:
            m = parse_market(raw)
            if m is not None and m.liquidity >= min_liquidity and m.price is not None:
                out.append(m)
        offset += page
    log.info("polymarket: %d markets", len(out))
    return out
