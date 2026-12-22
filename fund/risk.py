"""Check actual opening exposure after sells, before each paper purchase."""
import math

from . import config as c


def approved_amount(book, bars, order):
    stop = order["stop_pct"]
    if book.halted or not 0 < stop < 0.5 or not math.isfinite(order["dollars"]):
        return 0
    equity, risk = book.cash, 0.0
    for ticker, p in book.positions.items():
        if ticker not in bars:
            return 0
        price = bars[ticker][0]
        if not math.isfinite(price) or price <= 0:
            return 0
        equity += p["shares"] * price
        risk += p["shares"] * max(0, price - p["stop"])
    if equity <= book.peak * (1 - c.HALT_DRAWDOWN):
        return 0
    # Entry fees reduce the equity denominator for every limit.
    limit = min(c.MAX_POSITION, c.RISK_PER_TRADE / stop)
    return min(order["dollars"], book.cash / (1 + c.COST),
               equity * limit / (1 + c.COST * limit),
               (equity * c.MAX_OPEN_RISK - risk) / (stop + c.COST * c.MAX_OPEN_RISK))
