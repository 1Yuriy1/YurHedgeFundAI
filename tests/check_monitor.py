"""Synthetic evaluation, allocation, risk and scheduler checks."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from fund import allocation, committee, config as c, daily, monitor, scorecard  # noqa: E402
from fund.risk import entry_room, approved_amount
from fund.book import Book  # noqa: E402

days = pd.bdate_range("2024-01-01", periods=300)
dates = days.strftime("%Y-%m-%d")
close = pd.DataFrame({"SPY": np.arange(300) + 100., "AAPL": np.arange(300) + 10.}, index=days)
curve = list(zip(dates, np.arange(300) + 500))
records = [SimpleNamespace(session=d, nav=1000, decision=None) for d in dates]
assert allocation.allocate(curve[-63:], records, close, .5, 0)["rules"] == .5
mix = allocation.allocate(curve, records, close, .5, .12)
assert mix["rules"] == .55 and mix["scale"] == .5
assert allocation.allocate(curve[-100:], records, close, .5, 0)["rules"] == .5
same = [SimpleNamespace(session=d, nav=v) for d,v in curve]
assert allocation.allocate(curve, same, close, .5, 0)["rules"] == .5
nav = pd.DataFrame({"a": close.SPY, "b": close.AAPL})
original = allocation.walk_forward(nav, True)
nav.iloc[210:,1] *= 1.5
assert original.loc[:days[209]].equals(allocation.walk_forward(nav, True).loc[:days[209]])
assert allocation.allocate(curve, records, close, .65, 0)["rules"] == .65
assert allocation.allocate(curve[:-4], records, close, .65, 0)["rules"] == .5
assert monitor.stress({}, close)[0] == "Cash only"
row = monitor.stress({"AAPL": .4}, close)
assert row[0] == "40.0%" and row[-1] == "-10.0%" and row[-2] == "Gap" and row == monitor.stress({"AAPL": .4}, close)
assert "&lt;script&gt;" in monitor.dashboard("day", [("A", "B", ["C"], [["<script>"]])])

book = Book(cash=70000, positions={"MSFT": dict(shares=300, last=100, stop=99)})
assert entry_room(book, "AAPL", 100000, {"AAPL": 1e8}) == 0
assert entry_room(book, "XLE", 100000, {"XLE": 100000}) == .01
assert entry_room(book, "XLE", 100000, {}) == 0
assert approved_amount(book, {"MSFT": (100,)}, dict(ticker="AAPL", stop_pct=.05, dollars=5000, investor_share=.3)) == 0
assert "direct sector" in monitor.concentration("Test", {"AAPL": .31}, close)[-1]

b = Book(orders=[dict(ticker="AAPL", side="buy", dollars=5000, stop_pct=.10, after="0", why="test", investor_share=.4)])
b.step("1", {"AAPL": (100, 110, 99, 110)})
assert abs(monitor.attribution(b)["Investors"] - (500 - 5000*c.COST)*.4) < 1e-6
b.step("2", {"AAPL": (80, 90, 70, 85)})
assert abs(sum(monitor.attribution(b).values()) - b.trades[0]["profit"]) < .01 and len(b.events) == 2

with TemporaryDirectory() as tmp:
    c.ROOT = Path(tmp)
    c.STATE = c.ROOT / "data/fund/state.json"
    c.BRIEFS = c.ROOT / "notes"
    c.STATE.parent.mkdir(parents=True)
    c.BRIEFS.mkdir()
    assert scorecard.forecast("CALL FAKE bullish") is None
    assert scorecard.forecast("CALL SPY bearish\nextra") is None
    friday = "2026-12-18"
    reports = {"Managed paper orders": {"session": friday}}
    with patch.object(committee, "evidence", return_value=(friday, reports)), patch.object(sys, "argv", ["run","--scheduled"]), \
            patch.object(committee, "review", return_value=({"quant": "CALL AAPL bullish"}, [])) as review, \
            patch.object(scorecard, "today", return_value=dates[0]):
        committee.main()
        committee.main()
        assert review.call_count == 1
    assert not scorecard.track(records, close.iloc[:2])[0].get("hit")
    calls = scorecard.track(records, close)
    assert len(calls) == 1 and calls[0]["hit"]
    assert scorecard.track(records, close) == calls
    with patch.object(daily.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
        daily.main()
        assert [x.args[0][2] for x in run.call_args_list] == ["fund.run","investors.run","fund.discovery","fund.managed","fund.monitor","fund.committee"]
        (c.STATE.parent / "PAUSED").touch()
        try:
            daily.main()
            raise AssertionError("ran despite global pause")
        except SystemExit:
            assert run.call_count == 6
print("all monitoring checks passed")
