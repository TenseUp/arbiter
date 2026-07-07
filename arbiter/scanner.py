"""Scan orchestration + persistent finding store."""
import asyncio
import json
import logging
import os
import time
from typing import Dict, List

import aiohttp

from . import detectors
from .venues import kalshi, polymarket

log = logging.getLogger("arbiter.scanner")

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
STATE_PATH = os.path.join(DATA_DIR, "state.json")

EXPIRE_AFTER = 3 * 3600      # drop findings not re-confirmed within 3h
MAX_LOG = 200


def _empty_state() -> Dict:
    return {"findings": {}, "scans": [], "log": [], "started": time.time()}


def load_state() -> Dict:
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return _empty_state()


def save_state(state: Dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_PATH)


def _log(state: Dict, msg: str) -> None:
    state["log"].append({"ts": time.time(), "msg": msg})
    state["log"] = state["log"][-MAX_LOG:]
    log.info(msg)


async def run_scan(state: Dict) -> Dict:
    """One full scan cycle; mutates and returns state."""
    t0 = time.time()
    _log(state, "scan started")
    async with aiohttp.ClientSession() as session:
        pm_task = polymarket.fetch_markets(session)
        ks_task = kalshi.fetch_markets(session)
        results = await asyncio.gather(pm_task, ks_task, return_exceptions=True)
    pm = results[0] if not isinstance(results[0], Exception) else []
    ks = results[1] if not isinstance(results[1], Exception) else []
    for name, r in (("polymarket", results[0]), ("kalshi", results[1])):
        if isinstance(r, Exception):
            _log(state, "ERROR fetching %s: %s" % (name, r))

    findings: List[Dict] = []
    n_pairs = 0
    if pm or ks:
        xv, n_pairs = detectors.cross_venue(pm, ks)
        findings += xv
        findings += detectors.dutch_book(pm + ks)
        findings += detectors.wide_books(pm + ks)

    # Merge into the persistent store: keep first_seen, refresh last_seen.
    now = time.time()
    store = state["findings"]
    live_ids = set()
    for f in findings:
        live_ids.add(f["id"])
        prev = store.get(f["id"])
        f["first_seen"] = prev["first_seen"] if prev else now
        f["last_seen"] = now
        f["hits"] = (prev.get("hits", 0) + 1) if prev else 1
        store[f["id"]] = f
    # Expire stale findings.
    expired = [k for k, v in store.items()
               if k not in live_ids and now - v["last_seen"] > EXPIRE_AFTER]
    for k in expired:
        del store[k]
    gone = [k for k, v in store.items() if k not in live_ids]

    scan = {
        "ts": now, "duration": round(time.time() - t0, 1),
        "pm_markets": len(pm), "ks_markets": len(ks),
        "pairs_matched": n_pairs, "findings": len(findings),
        "active_total": len(store),
    }
    state["scans"] = (state["scans"] + [scan])[-500:]
    _log(state, "scan done in %.1fs: %d PM + %d KS markets, %d matched pairs, "
                "%d live findings (%d faded, %d expired)" % (
                    scan["duration"], len(pm), len(ks), n_pairs,
                    len(findings), len(gone), len(expired)))
    save_state(state)
    return state
