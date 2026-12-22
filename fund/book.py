"""The paper account and the risk rules. The live run and the backtest both use this file."""
import math
from dataclasses import asdict, dataclass, field

from . import config as c
from .risk import approved_amount, entry_room


@dataclass
class Book:
    cash: float = c.START_CASH
    positions: dict = field(default_factory=dict)  # ticker -> shares, entry, stop, opened, why, dividends
    orders: list = field(default_factory=list)     # filled at the next session's open
    trades: list = field(default_factory=list)     # finished trades
    curve: list = field(default_factory=list)      # [date, equity]
    peak: float = c.START_CASH
    halted: bool = False
    red_flags: list = field(default_factory=list)
    events: list = field(default_factory=list)

    def equity(self, closes):
        return self.cash + sum(p["shares"] * closes[t] for t, p in self.positions.items())

    def split(self, ticker, ratio):
        if p := self.positions.get(ticker):
            p["shares"] *= ratio
            p["entry"] /= ratio
            p["stop"] /= ratio
            p["last"] /= ratio

    def dividend(self, ticker, amount):
        if p := self.positions.get(ticker):
            self.cash += p["shares"] * amount
            p["dividends"] += p["shares"] * amount

    def _close(self, ticker, price, date, reason):
        p = self.positions.pop(ticker)
        proceeds = p["shares"] * price * (1 - c.COST)
        self.cash += proceeds
        self.events.append([date, ticker, "sold", proceeds, reason])
        paid = p["shares"] * p["entry"] * (1 + c.COST)
        self.trades.append({**p, "ticker": ticker, "exit": price, "closed": date, "reason": reason,
                            "profit": proceeds + p["dividends"] - paid, "return": (proceeds + p["dividends"]) / paid - 1})

    def step(self, date, bars):
        """One trading day. bars: ticker -> (open, high, low, close)."""
        waiting = []
        for order in sorted(self.orders, key=lambda o: o["side"] == "buy"):  # sells free up cash first
            ticker = order["ticker"]
            if date <= order["after"]:
                waiting.append(order)  # decided after this session had already opened
                continue
            if ticker not in bars or not math.isfinite(bars[ticker][0]) or bars[ticker][0] <= 0:
                if order["side"] == "sell":
                    waiting.append(order)  # still want out; try again tomorrow
                self.events.append([date, ticker, "waiting" if order["side"] == "sell" else "expired", 0, "missing open"])
                continue
            price = bars[ticker][0]
            if order["side"] == "sell":
                if ticker in self.positions:
                    self._close(ticker, price, date, order["why"])
            elif ticker not in self.positions:
                money = approved_amount(self, bars, order)
                if money > 1:
                    self.events.append([date, ticker, "bought", money, order["why"]])
                    self.cash -= money * (1 + c.COST)
                    self.positions[ticker] = {
                        "shares": money / price, "entry": price, "stop": price * (1 - order["stop_pct"]),
                        "opened": date, "why": order["why"], "dividends": 0.0, "last": price}
                    if "investor_share" in order:
                        self.positions[ticker]["investor_share"] = order["investor_share"]
                else:
                    self.events.append([date, ticker, "blocked", 0, "opening risk, missing mark or cash"])
        self.orders = waiting
        for ticker in list(self.positions):
            if ticker in bars and bars[ticker][2] <= self.positions[ticker]["stop"]:
                # A gap below the stop fills at the open, not at the stop.
                self._close(ticker, min(bars[ticker][0], self.positions[ticker]["stop"]), date, "stop hit")
        for ticker, p in self.positions.items():
            if ticker in bars:
                p["last"] = bars[ticker][3]
        value = self.cash + sum(p["shares"] * p["last"] for p in self.positions.values())
        self.curve.append([date, value])
        self.peak = max(self.peak, value)
        if value <= self.peak * (1 - c.HALT_DRAWDOWN):
            self.halted = True
        return value

    def plan(self, scores, atr, tiebreak, correlation, rising, after, *, targets=None, volume=None):
        """Queue orders for the first session after `after`. Returns why any wanted buy was refused.

        rising: tickers whose price trend is up. The technical desk decides timing, so nothing else is bought.
        """
        refused = {}
        self.red_flags = [t for t, r in scores.items() if r.get("red_flag")]
        self.orders = [o for o in self.orders if o["side"] == "sell"]  # unfilled buys are decided afresh
        value = self.cash + sum(p["shares"] * p["last"] for p in self.positions.values())
        leaving = {o["ticker"] for o in self.orders if o["side"] == "sell"}
        for ticker in self.positions:
            result = scores.get(ticker)
            if ticker not in leaving and result and result["score"] <= c.EXIT:
                self.orders.append({"side": "sell", "ticker": ticker, "after": after, "why": f"score fell to {result['score']:+.2f}"})
                leaving.add(ticker)
        kept = {t: p for t, p in self.positions.items() if t not in leaving}
        risk = sum(p["shares"] * max(0.0, p["last"] - p["stop"]) for p in kept.values()) / value
        room = value - sum(p["shares"] * p["last"] for p in kept.values())
        names = list(kept)
        wanted = [t for t, r in scores.items() if t not in self.positions and
                  (targets.get(t, 0) > 0 if targets is not None else r["score"] >= c.ENTER)]
        for ticker in sorted(wanted, key=lambda t: (-scores[t]["score"], -tiebreak.get(t, 0.0), t)):
            stop_pct = c.STOP_ATR * atr.get(ticker, float("nan"))
            twin = next((h for h in names if not correlation(ticker, h) <= c.MAX_CORRELATION), None)
            if self.halted:
                refused[ticker] = f"account is {c.HALT_DRAWDOWN:.0%} below its peak, new buys are off"
            elif ticker not in rising:
                refused[ticker] = "price trend is down"
            elif not 0 < stop_pct < 0.5:
                refused[ticker] = "price swings are missing or too large for a sane stop"
            elif twin:
                refused[ticker] = f"high or unknown correlation with {twin}"
            else:
                size = min(c.MAX_POSITION, c.RISK_PER_TRADE / stop_pct)
                if targets is not None:
                    size = min(size, targets[ticker], entry_room(self, ticker, value, volume))
                    if size * value <= 1:
                        refused[ticker] = "sector limit or insufficient dollar volume"
                        continue
                if risk + size * stop_pct > c.MAX_OPEN_RISK + 1e-9:
                    refused[ticker] = f"total open risk would pass {c.MAX_OPEN_RISK:.0%}"
                elif size * value > room + 1e-6:
                    refused[ticker] = "no cash left"
                else:
                    led = scores[ticker]["led_by"] or "no single desk"
                    why = f"score {scores[ticker]['score']:+.2f}, led by {led}"
                    if targets is not None:
                        why = f"blend {targets[ticker]:.2%}, approved {size:.2%}"
                    self.orders.append({"side": "buy", "ticker": ticker, "dollars": size * value, "stop_pct": stop_pct, "after": after,
                                        "why": why})
                    risk += size * stop_pct
                    room -= size * value
                    names.append(ticker)
        return refused

    def to_dict(self):
        return asdict(self)
