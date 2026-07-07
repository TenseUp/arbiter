"""Cross-venue market matching.

Conservative by design: a false match produces a fake "arbitrage", which is the
worst failure mode for this tool. We require strong token overlap AND agreement
on every number/date mentioned (strikes, years, thresholds).
"""
import re
from typing import List, Optional, Set, Tuple

from .venues.base import Market

STOP = {
    "will", "the", "a", "an", "of", "in", "on", "by", "to", "be", "is", "at",
    "for", "before", "after", "or", "and", "vs", "win", "wins", "winner",
    "2025", "2026", "market", "this", "who", "what", "yes", "no", "above",
    "below", "over", "under", "more", "than", "least", "reach", "hit", "up",
    "down", "end", "close", "between", "next", "new", "how", "many", "much",
}

ALIASES = {
    "us": "usa", "united": "usa", "states": "usa", "america": "usa",
    "btc": "bitcoin", "eth": "ethereum", "president": "presidential",
    "fed": "federal", "election": "elections",
}

_num_re = re.compile(r"\d+(?:\.\d+)?")
_tok_re = re.compile(r"[a-z]+")


def tokens(text: str) -> Set[str]:
    toks = set()
    for t in _tok_re.findall(text.lower()):
        t = ALIASES.get(t, t)
        if len(t) > 1 and t not in STOP:
            toks.add(t)
    return toks


def numbers(text: str) -> Set[str]:
    # Normalize "1,500" and trailing ".0"
    clean = text.replace(",", "")
    out = set()
    for n in _num_re.findall(clean):
        f = float(n)
        out.add(("%g" % f))
    return out


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    jacc = inter / union
    contain = inter / min(len(ta), len(tb))
    # Numbers must agree exactly (both directions) or the match is void:
    # "above 3.5%" vs "above 4%" is a different contract, not a mispricing.
    na, nb = numbers(a), numbers(b)
    if na != nb:
        return 0.0
    return 0.5 * jacc + 0.5 * contain


def full_text(m: Market) -> str:
    return "%s %s %s" % (m.event_title, m.title, m.outcome_label)


def match_markets(pm: List[Market], ks: List[Market],
                  threshold: float = 0.72) -> List[Tuple[Market, Market, float]]:
    """Greedy best-match pairing above threshold, one-to-one."""
    scored = []
    # Cheap blocking: bucket kalshi markets by their rarest tokens.
    k_tokens = [(k, tokens(full_text(k))) for k in ks]
    for p in pm:
        pt = tokens(full_text(p))
        if not pt:
            continue
        best: Optional[Tuple[Market, float]] = None
        for k, kt in k_tokens:
            if len(pt & kt) < 2:
                continue
            s = similarity(full_text(p), full_text(k))
            if s >= threshold and (best is None or s > best[1]):
                best = (k, s)
        if best:
            scored.append((p, best[0], best[1]))
    # Enforce one-to-one on the kalshi side, keeping the strongest pair.
    scored.sort(key=lambda x: -x[2])
    used_k, used_p, out = set(), set(), []
    for p, k, s in scored:
        if k.market_id in used_k or p.market_id in used_p:
            continue
        used_k.add(k.market_id)
        used_p.add(p.market_id)
        out.append((p, k, s))
    return out
