"""Check actual opening exposure after sells, before each paper purchase."""
import math

from . import config as c


def approved_amount(book, bars, order):
    stop = order["stop_pct"]
    if book.halted or not 0 < stop < 0.5 or not math.isfinite(order["dollars"]):
        return 0
    equity, risk, sector_value = book.cash, 0.0, 0.0
    group = c.SECTOR.get(order["ticker"]) if "investor_share" in order else None
    for ticker, p in book.positions.items():
        if ticker not in bars:
            return 0
        price = bars[ticker][0]
        if not math.isfinite(price) or price <= 0:
            return 0
        equity += p["shares"] * price
        if group and c.SECTOR.get(ticker) == group:
            sector_value += p["shares"] * price
        risk += p["shares"] * max(0, price - p["stop"])
    if equity <= book.peak * (1 - c.HALT_DRAWDOWN):
        return 0
    # Entry fees reduce the equity denominator for every limit.
    limit = min(c.MAX_POSITION, c.RISK_PER_TRADE / stop)
    sector_room = (equity * c.MAX_DIRECT_SECTOR - sector_value) / (1 + c.COST * c.MAX_DIRECT_SECTOR)
    return min(order["dollars"], sector_room if group else equity, book.cash / (1 + c.COST),
               equity * limit / (1 + c.COST * limit),
               (equity * c.MAX_OPEN_RISK - risk) / (stop + c.COST * c.MAX_OPEN_RISK))


def entry_room(book, ticker, nav, volume):
    """Reserve direct sector exposure until a pending sale actually fills."""
    adv = volume.get(ticker, 0)
    if not math.isfinite(adv) or adv <= 0:
        return 0
    cap = adv * c.MAX_VOLUME_SHARE / nav
    if group := c.SECTOR.get(ticker):
        held = sum(p["shares"] * p["last"] for t, p in book.positions.items() if c.SECTOR.get(t) == group)
        queued = sum(o["dollars"] for o in book.orders if o["side"] == "buy" and c.SECTOR.get(o["ticker"]) == group)
        cap = min(cap, c.MAX_DIRECT_SECTOR - (held + queued) / nav)
    return max(0, cap)
