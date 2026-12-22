"""Grades every call after a month and lowers the weight of desks that keep getting it wrong."""
from . import config as c
from .ladder import DIRECTION


def record(log, day, signals):
    """One open call per desk and ticker at a time, so the same view isn't counted every day."""
    active = {(e["agent"], e["ticker"]) for e in log if "hit" not in e}
    for s in signals:
        if s.signal != "neutral" and (s.agent, s.ticker) not in active:
            log.append({"date": day, "agent": s.agent, "ticker": s.ticker, "signal": s.signal, "thesis": s.thesis})


def grade(log, close):
    """close: dividend-adjusted. Stocks and stock funds are judged against SPY, everything else on its own move."""
    days = [d.date().isoformat() for d in close.index]
    for e in log:
        if "hit" in e:
            continue
        start = next((i for i, d in enumerate(days) if d > e["date"]), None)  # the first day you could have acted
        if start is None or start + c.GRADE_AFTER >= len(days):
            continue
        ticker = e["ticker"] or c.BENCHMARK
        if ticker not in close:
            continue
        move = close[ticker].iloc[start + c.GRADE_AFTER] / close[ticker].iloc[start] - 1
        if c.UNIVERSE.get(ticker) == "equity" and ticker != c.BENCHMARK:
            spy = close[c.BENCHMARK]
            move -= spy.iloc[start + c.GRADE_AFTER] / spy.iloc[start] - 1
        if move == move:  # skip missing prices
            e["move"], e["hit"] = float(move), bool(DIRECTION[e["signal"]] * move > 0)


def record_by_desk(log):
    out = {}
    for e in log:
        if "hit" in e:
            hits, total = out.get(e["agent"], (0, 0))
            out[e["agent"]] = (hits + e["hit"], total + 1)
    return out


def multipliers(log):
    """1.0 until there are enough grades. After that a poor record lowers a desk's weight; a good one never raises it."""
    return {agent: max(0.5, min(1.0, 2 * (hits + 15) / (total + 30)))
            for agent, (hits, total) in record_by_desk(log).items() if total >= c.MIN_GRADES}
