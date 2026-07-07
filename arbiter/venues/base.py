"""Common market model shared by all venue adapters."""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Market:
    """A binary YES/NO market normalized across venues.

    Prices are probabilities in [0, 1] for the YES outcome.
    """
    venue: str                 # "polymarket" | "kalshi"
    market_id: str             # venue-native id/ticker
    title: str                 # the specific question, e.g. "Will USA win the 2026 World Cup?"
    event_id: str              # groups mutually-related markets (event ticker / event slug)
    event_title: str
    yes_bid: Optional[float]   # best bid for YES (None if no book)
    yes_ask: Optional[float]   # best ask for YES
    mid: Optional[float]       # mid / last traded probability
    volume: float              # lifetime volume in USD (approx)
    liquidity: float           # venue-reported liquidity in USD
    end_date: str              # ISO close/expiry time ("" if unknown)
    url: str
    outcome_label: str = ""    # e.g. "USA" inside a "World Cup Winner" event
    mutually_exclusive: bool = False  # event group is one-of-N (safe for dutch-book math)
    tags: List[str] = field(default_factory=list)

    @property
    def spread(self) -> Optional[float]:
        if self.yes_bid is None or self.yes_ask is None:
            return None
        return max(0.0, self.yes_ask - self.yes_bid)

    @property
    def price(self) -> Optional[float]:
        """Best single probability estimate: bid/ask midpoint, else reported mid."""
        if self.yes_bid is not None and self.yes_ask is not None and self.yes_ask > 0:
            return (self.yes_bid + self.yes_ask) / 2.0
        return self.mid
