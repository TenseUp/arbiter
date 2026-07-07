import asyncio
import json

import pytest

from arbiter import detectors, matching
from arbiter.venues import kalshi, polymarket
from arbiter.venues.base import Market


def mk(venue="polymarket", mid=0.5, bid=None, ask=None, title="Will X happen in 2026?",
       event="ev1", ev_title="X event", liq=10000, excl=False, oid="m1", label=""):
    return Market(venue=venue, market_id=oid, title=title, event_id=event,
                  event_title=ev_title, yes_bid=bid, yes_ask=ask, mid=mid,
                  volume=1000, liquidity=liq, end_date="2026-12-31T00:00:00Z",
                  url="http://x", outcome_label=label, mutually_exclusive=excl)


# ---------- venue parsers ----------

def test_polymarket_parse_binary():
    raw = {"id": 1, "question": "Will BTC hit $150k in 2026?", "slug": "btc-150k",
           "outcomes": json.dumps(["Yes", "No"]),
           "outcomePrices": json.dumps(["0.35", "0.65"]),
           "bestBid": 0.34, "bestAsk": 0.36, "volumeNum": 5e6, "liquidityNum": 2e5,
           "endDate": "2026-12-31T00:00:00Z", "negRisk": False,
           "events": [{"id": "e9", "title": "BTC 2026"}]}
    m = polymarket.parse_market(raw)
    assert m.price == pytest.approx(0.35)
    assert m.spread == pytest.approx(0.02)
    assert m.event_id == "e9" and m.venue == "polymarket"


def test_polymarket_rejects_non_binary():
    raw = {"id": 1, "question": "q", "outcomes": json.dumps(["A", "B"]),
           "outcomePrices": "[]"}
    assert polymarket.parse_market(raw) is None


def test_kalshi_parse_dollars_and_cents():
    ev = {"title": "Fed decision", "mutually_exclusive": True}
    raw = {"market_type": "binary", "status": "active", "ticker": "FED-26",
           "event_ticker": "FED", "yes_bid_dollars": "0.4100",
           "yes_ask_dollars": "0.4300", "last_price_dollars": "0.4200",
           "volume_fp": "1000.00", "liquidity_dollars": "5000",
           "yes_sub_title": "Hike", "close_time": "2026-09-01T00:00:00Z"}
    m = kalshi.parse_market(raw, ev)
    assert m.yes_bid == pytest.approx(0.41) and m.yes_ask == pytest.approx(0.43)
    assert m.mutually_exclusive and "Hike" in m.title
    # legacy integer-cents fallback
    raw2 = dict(raw, yes_bid_dollars=None, yes_bid=41)
    assert kalshi.parse_market(raw2, ev).yes_bid == pytest.approx(0.41)


def test_kalshi_zero_ask_is_no_book():
    ev = {"title": "t"}
    raw = {"market_type": "binary", "status": "active", "ticker": "T",
           "event_ticker": "T", "yes_ask_dollars": "0.0000",
           "yes_bid_dollars": "0.0000", "volume_fp": "0"}
    assert kalshi.parse_market(raw, ev).yes_ask is None


# ---------- matching ----------

def test_matching_requires_number_agreement():
    assert matching.similarity("Will BTC hit $150000 by 2026?",
                               "Bitcoin above $150,000 in 2026") > 0
    assert matching.similarity("Will BTC hit $150000?",
                               "Bitcoin above $200000?") == 0.0


def test_match_markets_one_to_one():
    p1 = mk(oid="p1", title="Will the USA win the 2026 FIFA World Cup?")
    k1 = mk(venue="kalshi", oid="k1", title="2026 FIFA World Cup winner — USA")
    k2 = mk(venue="kalshi", oid="k2", title="Inflation above 3 percent")
    pairs = matching.match_markets([p1], [k1, k2])
    assert len(pairs) == 1 and pairs[0][1].market_id == "k1"


def test_no_match_on_weak_overlap():
    p = mk(oid="p1", title="Will it rain in NYC tomorrow?")
    k = mk(venue="kalshi", oid="k1", title="Will the Lakers win the title?")
    assert matching.match_markets([p], [k]) == []


# ---------- detectors ----------

def test_cross_venue_arb_detected():
    p = mk(oid="p1", title="Will the USA win the 2026 FIFA World Cup?",
           bid=0.30, ask=0.32, mid=0.31)
    k = mk(venue="kalshi", oid="k1", bid=0.44, ask=0.46, mid=0.45,
           title="2026 FIFA World Cup winner — USA")
    findings, pairs = detectors.cross_venue([p], [k])
    assert pairs == 1
    f = [x for x in findings if x["type"] == "cross_venue"]
    assert len(f) == 1
    # buy YES @ .32 + buy NO @ (1-.44)=.56 → cost .88, edge = .12 - haircut
    assert f[0]["edge"] == pytest.approx(0.12 - detectors.CROSS_VENUE_HAIRCUT, abs=1e-6)


def test_cross_venue_divergence_when_not_crossable():
    p = mk(oid="p1", title="Will the USA win the 2026 FIFA World Cup?",
           bid=0.30, ask=0.40, mid=0.35)
    k = mk(venue="kalshi", oid="k1", bid=0.42, ask=0.52, mid=0.47,
           title="Will the USA win the 2026 FIFA World Cup?")
    findings, _ = detectors.cross_venue([p], [k])
    assert findings and findings[0]["type"] == "divergence"


def test_dutch_book_underround():
    ms = [mk(oid=str(i), event="race", excl=True, ask=a, bid=a - 0.02,
             venue="kalshi", title="cand %d" % i)
          for i, a in enumerate([0.40, 0.30, 0.20])]
    out = detectors.dutch_book(ms)
    assert len(out) == 1 and out[0]["type"] == "dutch_book"
    assert out[0]["confidence"] == "medium"  # exhaustiveness caveat
    assert out[0]["edge"] > 0.05


def test_dutch_book_skips_missing_asks():
    ms = [mk(oid="1", event="race", excl=True, ask=0.4, bid=0.38, venue="kalshi"),
          mk(oid="2", event="race", excl=True, ask=None, bid=0.3, venue="kalshi"),
          mk(oid="3", event="race", excl=True, ask=0.2, bid=0.18, venue="kalshi")]
    assert all(f["title"].startswith("Overround") is False for f in detectors.dutch_book(ms))
    assert not [f for f in detectors.dutch_book(ms) if "Underround" in f["title"]]


def test_dutch_book_overround():
    ms = [mk(oid=str(i), event="race", excl=True, bid=b, ask=b + 0.02, venue="kalshi")
          for i, b in enumerate([0.60, 0.40, 0.15])]
    out = [f for f in detectors.dutch_book(ms) if "Overround" in f["title"]]
    assert len(out) == 1 and out[0]["edge"] > 0.05


def test_wide_book():
    m = mk(bid=0.30, ask=0.50, mid=0.4, liq=20000)
    out = detectors.wide_books([m])
    assert len(out) == 1 and out[0]["type"] == "wide_book"
    # near-certain markets skipped
    m2 = mk(bid=0.01, ask=0.15, mid=0.03, liq=20000)
    assert detectors.wide_books([m2]) == []


# ---------- scanner store ----------

def test_scan_state_merge(tmp_path, monkeypatch):
    from arbiter import scanner
    monkeypatch.setattr(scanner, "STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(scanner, "DATA_DIR", str(tmp_path))

    async def fake_pm(session, **kw):
        return [mk(oid="p1", title="Will the USA win the 2026 FIFA World Cup?",
                   bid=0.30, ask=0.32, mid=0.31)]

    async def fake_ks(session, **kw):
        return [mk(venue="kalshi", oid="k1", bid=0.44, ask=0.46, mid=0.45,
                   title="2026 FIFA World Cup winner — USA")]

    monkeypatch.setattr(scanner.polymarket, "fetch_markets", fake_pm)
    monkeypatch.setattr(scanner.kalshi, "fetch_markets", fake_ks)

    state = scanner.load_state()
    state = asyncio.get_event_loop().run_until_complete(scanner.run_scan(state))
    assert len(state["findings"]) == 1
    fid = list(state["findings"])[0]
    assert state["findings"][fid]["hits"] == 1
    # second scan increments hits, keeps first_seen
    first = state["findings"][fid]["first_seen"]
    state = asyncio.get_event_loop().run_until_complete(scanner.run_scan(state))
    assert state["findings"][fid]["hits"] == 2
    assert state["findings"][fid]["first_seen"] == first
    # persisted
    assert scanner.load_state()["findings"][fid]["hits"] == 2
