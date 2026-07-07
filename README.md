# ◈ arbiter

Prediction-market mispricing scanner — **Polymarket × Kalshi** — with a live
mission-control dashboard.

Every ~2 minutes it pulls the active books on both venues (public APIs, no keys),
normalizes them to a common binary-market model, and runs four detectors:

| Detector | What it finds |
|---|---|
| **cross-venue arb** | The same contract priced apart on both venues such that buying YES on one and NO on the other locks a profit *after fees* (executable at the ask, not mid-price fantasy). |
| **dutch book** | A mutually-exclusive event whose outcomes sum below 1 at the ask (buy the set) or above 1 at the bid (sell the set). Underrounds carry an exhaustiveness caveat — the venue doesn't promise the listed outcomes cover all cases. |
| **divergence** | Matched markets whose mids disagree by ≥5c but aren't crossable at the current book — a "one of these venues is wrong" signal. |
| **wide book** | Liquid markets with a ≥10c spread — maker opportunity / stale quote. |

All edges are net of conservative fee haircuts. Findings persist across scans
with first-seen / hit-count tracking, and fade out 3h after they stop confirming.

## Honesty guards (the interesting part)

False positives are the failure mode of every arb scanner, so arbiter is
deliberately paranoid:

- **Cross-venue matching requires exact number/date agreement** — "above 3.5%"
  never matches "above 4%"; a fuzzy title match alone is not enough, and pairing
  is one-to-one greedy on match strength.
- **Dutch books require a real two-sided quote on every leg** — a pile of 1c
  asks on dead markets is a phantom edge, not a trade.
- **Confidence tiers** (high / medium / low) demote thin volume, weaker title
  matches, and exhaustiveness-dependent structures instead of hiding the caveat.

## Run it

```bash
python3 -m arbiter scan            # one-shot scan, findings to stdout
python3 -m arbiter serve           # mission control at http://127.0.0.1:8321
ARBITER_SCAN_INTERVAL=60 python3 -m arbiter serve --port 8321
```

Requires Python ≥3.8 and `aiohttp`. The dashboard auto-rescans on an interval,
shows live findings with drill-down legs + venue deep links, scan history, and
a log feed. `data/state.json` is the persistent store.

## Tests

```bash
python3 -m pytest tests/ -q
```

## Not investment advice

This is a research scanner. Verify contract terms, resolution criteria, and
book depth on the venue before trading anything it surfaces.
