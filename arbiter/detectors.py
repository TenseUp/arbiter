"""Mispricing detectors. Each returns a list of Finding dicts.

Edges are reported net of a conservative fee/slippage haircut so a listed
edge is an actual crossable number, not a mid-price fantasy.
"""
import hashlib
import time
from typing import Dict, List, Optional, Tuple

from .matching import match_markets
from .venues.base import Market

# Haircuts (fractions of notional). Kalshi taker fee ≈ 0.07*p*(1-p) maxing
# ~1.75c; Polymarket has no trading fee but on/off-ramp + slippage isn't free.
KALSHI_FEE = 0.02
POLYMARKET_FEE = 0.01
CROSS_VENUE_HAIRCUT = KALSHI_FEE + POLYMARKET_FEE


def _fid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]


def _finding(ftype: str, fid: str, title: str, detail: str, edge: float,
             legs: List[Dict], confidence: str = "high") -> Dict:
    return {
        "id": fid, "type": ftype, "title": title, "detail": detail,
        "edge": round(edge, 4), "legs": legs, "confidence": confidence,
        "ts": time.time(),
    }


def _leg(m: Market, side: str, price: Optional[float]) -> Dict:
    return {
        "venue": m.venue, "market_id": m.market_id, "title": m.title,
        "side": side, "price": None if price is None else round(price, 4),
        "url": m.url, "liquidity": round(m.liquidity, 2), "volume": round(m.volume, 2),
        "end_date": m.end_date,
    }


def cross_venue(pm: List[Market], ks: List[Market],
                min_edge: float = 0.02) -> Tuple[List[Dict], int]:
    """True cross-venue arb: buy YES where it's cheap, buy NO where YES is rich.

    Executable check uses asks on both legs: YES@ask on venue A + NO@ask on
    venue B (= 1 - yes_bid) < 1 - haircut  →  guaranteed payoff of 1.
    """
    pairs = match_markets(pm, ks)
    out: List[Dict] = []
    for p, k, score in pairs:
        conf = "high" if score >= 0.85 else "medium"
        for cheap, rich in ((p, k), (k, p)):
            if cheap.yes_ask is None or rich.yes_bid is None:
                continue
            # Buy YES on `cheap` at ask, buy NO on `rich` at (1 - yes_bid).
            cost = cheap.yes_ask + (1.0 - rich.yes_bid)
            edge = 1.0 - cost - CROSS_VENUE_HAIRCUT
            if edge >= min_edge:
                fid = _fid("xv", cheap.market_id, rich.market_id)
                out.append(_finding(
                    "cross_venue", fid,
                    "Cross-venue arb: %s" % (p.title[:90]),
                    "Buy YES on %s @ %.3f, buy NO on %s @ %.3f — locks %.1fc/contract "
                    "after ~%.0fc fees (title match %.2f)." % (
                        cheap.venue, cheap.yes_ask, rich.venue, 1.0 - rich.yes_bid,
                        edge * 100, CROSS_VENUE_HAIRCUT * 100, score),
                    edge,
                    [_leg(cheap, "buy YES", cheap.yes_ask),
                     _leg(rich, "buy NO", 1.0 - rich.yes_bid)],
                    confidence=conf,
                ))
                break
        else:
            # No executable arb — report large mid divergences as "signal" info.
            pp, kp = p.price, k.price
            if pp is not None and kp is not None:
                div = abs(pp - kp)
                if div >= 0.05 and score >= 0.8:
                    fid = _fid("dv", p.market_id, k.market_id)
                    out.append(_finding(
                        "divergence", fid,
                        "Price divergence: %s" % p.title[:90],
                        "Polymarket mid %.3f vs Kalshi mid %.3f (Δ %.1fc, match %.2f). "
                        "Not crossable at current book, but one venue is likely wrong." % (
                            pp, kp, div * 100, score),
                        div, [_leg(p, "mid", pp), _leg(k, "mid", kp)],
                        confidence="medium" if score >= 0.85 else "low",
                    ))
    return out, len(pairs)


def dutch_book(markets: List[Market], min_edge: float = 0.02,
               min_outcomes: int = 3) -> List[Dict]:
    """Within a mutually-exclusive event: sum of YES asks < 1 (buy all outcomes)
    or sum of YES bids > 1 (sell all outcomes) is a structural free lunch."""
    groups: Dict[str, List[Market]] = {}
    for m in markets:
        if m.mutually_exclusive and m.event_id:
            groups.setdefault(m.venue + ":" + m.event_id, []).append(m)
    fee = {"kalshi": KALSHI_FEE, "polymarket": POLYMARKET_FEE}
    out: List[Dict] = []
    for key, ms in groups.items():
        if len(ms) < min_outcomes:
            continue
        venue = ms[0].venue
        haircut = fee[venue]
        asks = [m.yes_ask for m in ms]
        bids = [m.yes_bid for m in ms]
        # Underround: only valid if EVERY outcome is buyable (else the "missing"
        # probability may sit in an outcome without an ask). Even then the venue
        # doesn't guarantee the listed outcomes are EXHAUSTIVE, so this is only
        # a true lock if some listed outcome must occur — flag as medium.
        # Every leg must have a real two-sided book: an "underround" made of
        # 1c asks on dead markets is a phantom edge, not a trade.
        two_sided = all(a is not None and b is not None and 0 < b <= a
                        for a, b in zip(asks, bids))
        # Thinly-traded legs make big "edges" that vanish on contact — keep
        # them visible but ranked honestly.
        conf = "medium" if all(m.volume >= 10 for m in ms) else "low"
        if two_sided:
            total = sum(asks)  # type: ignore[arg-type]
            edge = 1.0 - total - haircut * len(ms) * 0.5
            if edge >= min_edge and total >= 0.5:
                fid = _fid("db-u", key)
                out.append(_finding(
                    "dutch_book", fid,
                    "Underround book: %s" % ms[0].event_title[:90],
                    "%d mutually-exclusive outcomes on %s sum to %.3f at the ask. "
                    "Buying every YES locks ~%.1fc/set after fees — IF the listed "
                    "outcomes are exhaustive (verify before trading)." % (
                        len(ms), venue, total, edge * 100),
                    edge, [_leg(m, "buy YES", m.yes_ask) for m in
                           sorted(ms, key=lambda x: -(x.yes_ask or 0))[:8]],
                    confidence=conf,
                ))
        if two_sided:
            total_b = sum(bids)  # type: ignore[arg-type]
            edge = total_b - 1.0 - haircut * len(ms) * 0.5
            if edge >= min_edge:
                fid = _fid("db-o", key)
                out.append(_finding(
                    "dutch_book", fid,
                    "Overround book: %s" % ms[0].event_title[:90],
                    "%d mutually-exclusive outcomes on %s sum to %.3f at the bid. "
                    "Selling every YES (buying all NOs) locks ~%.1fc/set after fees." % (
                        len(ms), venue, total_b, edge * 100),
                    edge, [_leg(m, "sell YES", m.yes_bid) for m in
                           sorted(ms, key=lambda x: -(x.yes_bid or 0))[:8]],
                    confidence=conf,
                ))
    return out


def wide_books(markets: List[Market], min_spread: float = 0.10,
               min_liquidity: float = 5000.0) -> List[Dict]:
    """Liquid markets with an unusually wide bid/ask — maker opportunity or a
    stale/abandoned book worth a look."""
    out: List[Dict] = []
    for m in markets:
        sp = m.spread
        if sp is None or m.liquidity < min_liquidity:
            continue
        # Skip near-resolved markets where wide books are natural: the whole
        # quote must sit inside [0.05, 0.95], not just the (unreliable) midpoint.
        if sp >= min_spread and m.yes_bid >= 0.05 and m.yes_ask <= 0.95:
            fid = _fid("wb", m.venue, m.market_id)
            out.append(_finding(
                "wide_book", fid,
                "Wide book: %s" % m.title[:90],
                "%.0fc spread (%.2f/%.2f) on %s with $%s liquidity — quote inside "
                "the spread and get paid for it." % (
                    sp * 100, m.yes_bid, m.yes_ask, m.venue, format(int(m.liquidity), ",")),
                sp / 2.0, [_leg(m, "make", m.price)], confidence="medium",
            ))
    return out
