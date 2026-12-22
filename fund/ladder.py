"""Signal format and opinion ladder, ported from YurHedgeFundAI (core/schemas.py, core/scoring.py).

Two changes. A red flag counts wherever it appears; the original read only an agent's first
signal per ticker, so a later fraud flag was lost. And no pydantic, to keep this project small.
"""
from dataclasses import dataclass, field

TIERS = (
    ("global_events",),
    ("macro_rates", "credit"),
    ("sec_filings", "earnings"),
    ("fundamentals", "sector_desk", "event_driven"),
    ("options_flow", "short_side", "alt_data"),
    ("sentiment",),
    ("technical", "stat_arb"),
)
WEIGHTS = (1.0, 0.85, 0.70, 0.55, 0.45, 0.40, 0.30)
DIRECTION = {"bullish": 1, "neutral": 0, "bearish": -1}
CAP_CONFIDENCE = 0.7
DAMPEN = 0.25


@dataclass(frozen=True)
class Signal:
    agent: str
    ticker: str | None  # None means the whole market
    signal: str
    strength: float
    confidence: float
    thesis: str
    evidence: list = field(default_factory=list)  # [{"source", "url"}]
    red_flag: bool = False

    def __post_init__(self):
        if self.signal not in DIRECTION:
            raise ValueError(f"unknown direction {self.signal!r}")
        if not (0 <= self.strength <= 1 and 0 <= self.confidence <= 1):
            raise ValueError("strength and confidence must be between 0 and 1")
        if not self.evidence or any(not str(e.get("url", "")).startswith("http") for e in self.evidence):
            raise ValueError("no evidence link, no signal")


def aggregate(signals, multipliers=None):
    """Combine signals about one ticker into {"score", "led_by", "red_flag"}."""
    multipliers = multipliers or {}
    if any(s.red_flag for s in signals):
        return {"score": -1.0, "led_by": "sec_filings (red flag)", "red_flag": True}
    by_agent = {}
    for s in signals:
        by_agent.setdefault(s.agent, s)
    total = weights = 0.0
    lead_direction = leader = None
    for agents, weight in zip(TIERS, WEIGHTS):
        votes = []
        for agent in agents:
            s = by_agent.get(agent)
            if s is None or s.signal == "neutral":
                continue
            direction = DIRECTION[s.signal]
            confidence = min(1.0, s.confidence * multipliers.get(agent, 1.0))
            vote = direction * s.strength * confidence
            if lead_direction is not None and direction != lead_direction:
                vote *= DAMPEN
            votes.append(vote)
            if lead_direction is None and confidence >= CAP_CONFIDENCE:
                lead_direction, leader = direction, agent
        if votes:
            total += sum(votes) / len(votes) * weight
            weights += weight
    score = total / weights if weights else 0.0
    if lead_direction is not None and score * lead_direction < 0:
        score = 0.0
    return {"score": round(score, 3), "led_by": leader, "red_flag": False}
