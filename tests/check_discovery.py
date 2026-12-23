"""Offline coverage and source integrity checks."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from fund.discovery import screen  # noqa: E402

directory = """Symbol|Security Name|Listing Exchange|ETF|Test Issue
NEW|New listing|Q|N|N
BRK.B|Class B|N|N|N
ABR$D|Preferred|N|N|N
NA|Missing volume|Q|N|N
SPY|ETF|P|Y|N
TEST|Test|Q|N|Y
File Creation Time: 1223202612:13|||||
"""
trades = """Date|Symbol|TotalVolume
20261222|NEW|300
20261222|BRK/B|250
20261222|ABRpD|200
20261222|SPY|500
4"""
day = date(2026, 12, 22)
_, table = screen(directory, trades, day)
assert list(table.dropna(subset=["Rank"]).index) == ["NEW", "BRK.B", "ABR$D"]
assert table.loc["NA", "Status"] == "No volume match"
assert table.loc["SPY", "Rules universe"] and "TEST" not in table.index
for bad in (trades[:-1] + "5", trades.replace("1222", "1221"), trades.replace("300", "-1")):
    try:
        screen(directory, bad, day)
    except ValueError:
        continue
    raise AssertionError("Accepted incomplete, stale or invalid volume data")
print("discovery checks passed")
