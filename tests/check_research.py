"""Checks on made-up numbers, no network. Run: uv run python tests/check_research.py"""
import sys
import tempfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from research import numbers as n  # noqa: E402
from research import ratings  # noqa: E402
from research.tools import unsupported  # noqa: E402

days = pd.bdate_range("2023-01-02", periods=800)
rng = np.random.default_rng(7)
spy = pd.Series(100 * np.cumprod(1 + rng.normal(0.0004, 0.01, 800)), days)
twice = pd.Series(100 * np.cumprod(1 + 2 * spy.pct_change().fillna(0)), days)

b, error = n.beta(twice, spy)
assert abs(b - 2) < 1e-9 and error < 1e-9
noisy = pd.Series(100 * np.cumprod(1 + spy.pct_change().fillna(0) + rng.normal(0, 0.01, 800)), days)
b, error = n.beta(noisy, spy)
x, y = spy.pct_change().iloc[-504:], noisy.pct_change().iloc[-504:]
fit, cov = np.polyfit(x, y, 1, cov="unscaled")
assert abs(b - fit[0]) < 1e-9 and abs(error - np.sqrt(cov[0, 0] * ((y - np.polyval(fit, x)) ** 2).sum() / 502)) < 1e-9
assert n.beta(spy.iloc[:300], spy) is None and n.window_return(spy, 800) is None and n.volatility(spy.iloc[:100]) is None

path = pd.Series([100, 120, 60, 90, 125.0], days[:5])
d = n.drawdown(path, 4)
assert d["size"] == -0.5 and d["high"] == days[1].date() and d["low"] == days[2].date() and d["recovered"] == days[4].date()
assert n.drawdown(path.iloc[:4], 3)["recovered"] is None
r = spy.pct_change().dropna().iloc[-756:]
assert abs(n.ratios(spy, 0.0, 756)["sharpe"] - r.mean() / r.std() * 252 ** 0.5) < 1e-9
assert n.ratios(spy, 0.05, 756)["sharpe"] < n.ratios(spy, 0.0, 756)["sharpe"]
assert abs((r.iloc[-504:] < -n.value_at_risk(spy)).mean() - 0.05) < 0.005
assert n.rsi(pd.Series(np.arange(1.0, 200))) == 100

assert n.next_twelve_months(10, 20, 365) == 10 and n.next_twelve_months(10, 20, 73) == 18 and n.next_twelve_months(10, 20, -30) == 20
assert n.multiple(100, -2) is None and n.peg(20, 0.1) == 2 and n.peg(20, -0.1) is None
s = n.peer_median({"A": 10, "B": 20, "C": 30, "D": 200, "E": None})
assert s["median"] == 25 and s["count"] == 4 and s["without_low"] == 20 and s["without_high"] == 30
assert "trough" in n.earnings_flag(1, [4] * 12) and "above" in n.earnings_flag(9, [2] * 12) and "losing" in n.earnings_flag(-1, [2] * 12)
assert n.earnings_flag(4, [4] * 12) is None

# Cash growing 3% forever, discounted at 10%, is the textbook perpetuity
assert abs(n.dcf(5, 0.03, 0.10, 0.03) - 5 * 1.03 / 0.07) < 1e-9
assert abs(n.dcf(5, n.growth_priced_in(300, 5, 0.1, 0.03), 0.1, 0.03) - 300) < 1e-6
assert n.dcf(-1, 0.1, 0.1, 0.03) is None and n.dcf(5, 0.1, 0.03, 0.03) is None

shown = ["$134.93", "15.6x", "-12.4%", "$3,240.1B"]
assert unsupported("At $134.93 it trades on 15.6x, down 12.4%, worth $3.24T.", shown) == []
assert unsupported("At $135 it is on 16x.", shown) == []
assert unsupported("Peers trade on 22.1x and it could reach $180.", shown) == ["22.1x", "$180"]

with tempfile.TemporaryDirectory() as folder:
    ratings.FILE = Path(folder) / "ratings.json"
    ratings.ROOT = Path(folder)
    (Path(folder) / "notes").mkdir()
    start = days[100].date()
    ratings.add("UP", "Buy", 21, "why", "wrong if", start)
    try:
        ratings.add("UP", "Sell", 21, "changed my mind", "x", start)
        raise AssertionError("a second open rating was accepted")
    except SystemExit:
        pass
    prices = {"UP": spy * np.linspace(1, 2, 800)}
    f = ratings.follow(ratings.load()[0], prices["UP"], spy)
    assert f["from"] == str(days[101].date()) and f["to"] == str(days[122].date()), "must start at the first close after the call"
    early = prices["UP"].iloc[:110]
    assert "excess" not in ratings.grade({"UP": early}, spy)[0], "graded before its horizon"
    done = ratings.grade(prices, spy)[0]
    assert done["right"] and done["excess"] > 0
    ratings.lesson("UP", "learned")
    ratings.add("UP", "Sell", 21, "why", "wrong if", days[200].date())
    assert not ratings.grade(prices, spy)[1]["right"]
    ratings.write_note(ratings.load())
    assert "Right: 1 of 2" in (Path(folder) / "notes/Ratings.md").read_text()
print("all research checks passed")
