"""Exercise the daily blend, next-session fills and replay with isolated accounts."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from fund import config as c, managed  # noqa: E402
from fund.book import Book  # noqa: E402

rules = Book(red_flags=["MSFT"], orders=[{"side": "buy", "ticker": "AAPL", "dollars": 10_000}])
decision = SimpleNamespace(final_weights={"AAPL": .06, "MSFT": .2}, strategies=[SimpleNamespace(signals=[1])])
assert managed.targets(rules, decision.final_weights) == {"AAPL": .08, "MSFT": 0}
for weights in ({"FAKE": .1}, {"MSFT": -.1}, {"MSFT": float("nan")}, {"SPY": 1.1}):
    try:
        managed.targets(rules, weights)
    except ValueError:
        continue
    raise AssertionError("Accepted bad weights")

with TemporaryDirectory() as directory, patch.object(managed, "Ledger") as ledger:
    c.ROOT = Path(directory)
    c.BRIEFS = c.ROOT / "notes/Fund"
    managed.STATE = c.ROOT / "data/fund/managed.json"
    managed.STATE.parent.mkdir(parents=True)
    ledger.return_value.halted.return_value = False
    for n in (300, 301):
        days = pd.bdate_range("2025-01-01", periods=n)
        day = str(days[-1].date())
        frame = pd.DataFrame({"AAPL": np.linspace(90, 100, n), "SPY": np.linspace(95, 100, n)}, index=days)
        bars = {"Open": frame, "High": frame * 1.01, "Low": frame * .99, "Close": frame}
        record = SimpleNamespace(decision=decision, session=day, nav=100000, benchmark_close=100)
        ledger.return_value.records.return_value = [record]
        with patch.object(managed, "load", return_value=(rules, [], day)), patch.object(managed, "decided_on", return_value=day), \
                patch.object(managed.data, "prices", return_value=({**bars, "DollarVolume": frame * 1e6}, bars, frame * 0, frame * 0)):
            managed.main()
            saved = managed.STATE.read_bytes()
            managed.main()
            assert managed.STATE.read_bytes() == saved
            book = json.loads(saved)["book"]
            if n == 300:
                assert not book["positions"] and [o["dollars"] for o in book["orders"]] == [8000]
            else:
                assert list(book["positions"]) == ["AAPL"] and not book["orders"]
                assert "Managed fund" in (c.BRIEFS / "Compare.md").read_text()
print("all managed checks passed")
