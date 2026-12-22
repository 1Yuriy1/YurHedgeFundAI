"""Rule and accounting checks on made-up data, no network. Run: uv run tests/check_fund.py"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from fund import config as c, desks, grade, news  # noqa: E402
from fund.backtest import simulate  # noqa: E402
from fund.book import Book  # noqa: E402
from fund.ladder import Signal, aggregate  # noqa: E402

LINK = [{"source": "x", "url": "https://x.test"}]


def sig(agent, side, strength=0.8, confidence=0.9, flag=False, ticker="AAA"):
    return Signal(agent, ticker, side, strength, confidence, "t", LINK, flag)


# Ladder
assert aggregate([])["score"] == 0
assert aggregate([sig("sec_filings", "bullish"), sig("sec_filings", "bearish", flag=True)])["score"] == -1, "late red flag lost"
led = aggregate([sig("macro_rates", "bearish", 0.7, 0.7), sig("technical", "bullish", 1, 0.6)])
assert led["score"] < 0 and led["led_by"] == "macro_rates"
assert aggregate([sig("macro_rates", "bearish", 0.01, 0.7), sig("technical", "bullish", 1, 0.6)])["score"] == 0, "flipped its leader"
try:
    Signal("technical", "AAA", "bullish", 0.5, 0.5, "t", [])
    raise SystemExit("accepted a signal with no evidence")
except ValueError:
    pass

# Account: fill at the open, stop, gap through the stop, split, dividend
b = Book()
b.orders = [{"side": "buy", "ticker": "AAA", "dollars": 9_000, "stop_pct": 0.10, "after": "d0", "why": "w"}]
b.step("d0", {"AAA": (100, 101, 99, 100)})
assert not b.positions, "filled in a session that had already opened"
b.step("d1", {"AAA": (100, 101, 99, 100)})
assert abs(b.cash - (100_000 - 9_000 * (1 + c.COST))) < 1e-6 and b.positions["AAA"]["stop"] == 90
before = b.equity({"AAA": 100})
b.split("AAA", 2)
assert abs(b.equity({"AAA": 50}) - before) < 1e-6 and b.positions["AAA"]["stop"] == 45
b.dividend("AAA", 1)
b.step("d2", {"AAA": (40, 41, 39, 40)})
t = b.trades[0]
assert not b.positions and t["exit"] == 40 and abs(b.cash - 100_000 - t["profit"]) < 1e-6, "gap or profit is wrong"

# Risk limits
b = Book()
scores = {f"T{i}": {"score": 0.5, "led_by": None} for i in range(12)}
refused = b.plan(scores, dict.fromkeys(scores, 0.0125), {}, lambda x, y: 0, set(scores), "d0")
assert len(b.orders) == 5 and all(o["dollars"] <= 20_000 + 1e-6 for o in b.orders) and len(refused) == 7
b = Book()
b.plan(scores, dict.fromkeys(scores, 0.05), {}, lambda x, y: 0, set(scores), "d0")
assert len(b.orders) == 6 and abs(sum(o["dollars"] * o["stop_pct"] for o in b.orders) - 6_000) < 1e-6, "open risk limit"
b = Book()
b.plan(scores, dict.fromkeys(scores, 0.0125), {}, lambda x, y: 0.95, set(scores), "d0")
assert len(b.orders) == 1, "bought lookalikes"
b = Book()
assert set(b.plan(scores, dict.fromkeys(scores, 0.0125), {}, lambda x, y: 0, set(), "d0").values()) == {"price trend is down"} and not b.orders
b = Book(halted=True)
b.plan(scores, dict.fromkeys(scores, 0.0125), {}, lambda x, y: 0, set(scores), "d0")
assert not b.orders, "bought while halted"

# A missing sell price cannot release risk for a replacement.
b = Book(cash=40_000, positions={t: dict(shares=100, entry=100, last=100, stop=90, dividends=0) for t in "ABCDEF"})
b.plan({"A": {"score": -1}, "G": {"score": 1, "led_by": None}}, {"G": .025}, {}, lambda a, b: 0, {"G"}, "d0")
assert len(b.orders) == 2
b.step("d1", {t: (100, 101, 99, 100) for t in "BCDEFG"})
assert "G" not in b.positions and [o["ticker"] for o in b.orders] == ["A"]
b = Book()
b.plan(scores, dict.fromkeys(scores, .05), {}, lambda a, b: 0, set(scores), "d0")
value = b.step("d1", {t: (100, 101, 99, 100) for t in scores})
assert len(b.positions) == 6
assert sum(p["shares"] * (100 - p["stop"]) for p in b.positions.values()) <= c.MAX_OPEN_RISK * value + 1e-6

# Backtest can't see the future, and its cash adds up
rng = np.random.default_rng(3)
names, days = ["SPY", "TLT", "GLD"], pd.bdate_range("2015-01-01", periods=700)
close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, (700, 3)), axis=0)), days, names)
adjusted = {"Open": close.shift(1).fillna(100), "Close": close}
adjusted["High"] = np.maximum(adjusted["Open"], close) * 1.004
adjusted["Low"] = np.minimum(adjusted["Open"], close) * 0.996
macro = desks.macro_table(pd.DataFrame({"vix": 15 + rng.normal(0, 6, 1000), "credit": 2 + rng.normal(0, 0.3, 1000),
                                        "curve": rng.normal(0.3, 0.5, 1000)}, pd.bdate_range("2014-01-01", periods=1000)))
whole = simulate(adjusted, macro, names)
dual = simulate(adjusted, macro, names, dual_trend=True)
assert dual.trades
for trade in dual.trades + [dict(p, ticker=t) for t, p in dual.positions.items()]:
    prior = close.loc[:trade["opened"]].iloc[:-1]
    t = trade["ticker"]
    assert prior[t].iloc[-1] > prior[t].tail(200).mean()
    assert prior[t].iloc[-1] / prior[t].iloc[-127] > prior.SPY.iloc[-1] / prior.SPY.iloc[-127]
changed = {k: v.copy() for k, v in adjusted.items()}
for v in changed.values():
    v.iloc[550:] *= 2
late = macro.copy()
late.loc[days[550]:, "points"] = -3
other = simulate(changed, late, names)
cut = str(days[549].date())
assert [x for x in whole.curve if x[0] <= cut] == [x for x in other.curve if x[0] <= cut], "backtest sees the future"
assert whole.trades and abs(whole.cash + sum(p["shares"] * p["last"] for p in whole.positions.values()) - whole.curve[-1][1]) < 1e-6
held = sum(p["shares"] * p["last"] + p["dividends"] - p["shares"] * p["entry"] * (1 + c.COST) for p in whole.positions.values())
assert abs(c.START_CASH + sum(t["profit"] for t in whole.trades) + held - whole.curve[-1][1]) < 1e-4, "money appeared or vanished"
raw = pd.DataFrame({"vix": [10.0] * 299 + [90.0], "credit": 2.0, "curve": 1.0}, pd.bdate_range("2020-01-01", periods=300))
assert desks.macro_table(raw)["vix"].iloc[-1] == 10, "macro uses same-day data"

# Grading
log = []
grade.record(log, "2015-01-05", [sig("technical", "bullish", ticker="QQQ")])
grade.record(log, "2015-01-06", [sig("technical", "bullish", ticker="QQQ")])
assert len(log) == 1
prices = pd.DataFrame({"SPY": np.linspace(100, 110, 60), "QQQ": np.linspace(100, 105, 60)}, pd.bdate_range("2015-01-01", periods=60))
grade.grade(log, prices)
assert log[0]["hit"] is False and log[0]["move"] < 0, "must be judged against SPY"
assert grade.multipliers(log) == {} and grade.multipliers(log * 40)["technical"] == 0.5

# News may only cite what it was given
items = [{"title": "h", "url": "https://n.test"}]
view = {"signal": "bullish", "strength": 5, "reason": "r"}
got = news.parse({"market": {**view, "headlines": [7]}, "tickers": [
    {**view, "ticker": "AAPL", "headlines": [0]}, {**view, "ticker": "FAKE", "headlines": [0]}]}, items, {"AAPL"})
assert [(s.ticker, s.strength, s.confidence) for s in got] == [("AAPL", 1.0, 0.5)]
print("all fund checks passed")
