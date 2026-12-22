"""Checks on made-up filings and prices, no network or Claude. Run: uv run python tests/check_investors.py"""
import json
import sys
import tempfile
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from hedge_fund.data.models import CompanyFacts, Price  # noqa: E402
from hedge_fund.data.protocol import DataClient  # noqa: E402
from hedge_fund.data.sessions import NEW_YORK  # noqa: E402
from hedge_fund.fund import load_spec  # noqa: E402
from hedge_fund.llm import PromptCache  # noqa: E402
from hedge_fund.paper.deployed import deploy  # noqa: E402
from hedge_fund.paper.ledger import Ledger  # noqa: E402

from investors import report  # noqa: E402
from investors.run import Postponed, advance  # noqa: E402
from investors.sec_data import SHARES, Fact, SecData, metrics, total_return  # noqa: E402

ENDS = [(3, 31), (6, 30), (9, 30), (12, 31)]


def filings(quarter=lambda year, q: 10.0 * (year - 2020) + q):
    """Each report files year-to-date numbers, as real ones do. Q4 only appears inside the 10-K's full year."""
    out = []
    for year in range(2021, 2027):
        for q in range(1, 5):
            end, filed = date(year, *ENDS[q - 1]), date(year, *ENDS[q - 1]) + timedelta(days=30)
            form, accession = "10-K" if q == 4 else "10-Q", f"0-{year}-{q}"
            total = sum(quarter(year, i) for i in range(1, q + 1))
            for concept, value in (("Revenues", total), ("NetIncomeLoss", total / 5), ("GrossProfit", total / 2),
                                   ("NetCashProvidedByUsedInOperatingActivities", total / 4), ("PaymentsToAcquirePropertyPlantAndEquipment", total / 20)):
                out.append(Fact(concept, date(year, 1, 1), end, value, filed, form, accession))
            out.append(Fact(SHARES[0], end - timedelta(days=90), end, 10.0, filed, form, accession))
            for concept, value in (("StockholdersEquity", 100.0), ("LongTermDebtNoncurrent", 40.0), ("LongTermDebtCurrent", 10.0),
                                   ("AssetsCurrent", 30.0), ("LiabilitiesCurrent", 20.0)):
                out.append(Fact(concept, None, end, value, filed, form, accession))
    return out


facts = filings()
days = pd.bdate_range("2021-01-01", "2026-12-21")
flat = pd.Series(50.0, days)
rows, links = metrics("AAA", facts, date(2026, 12, 21), 20, flat, {})
top = rows[0]
assert len(rows) == 20 and top.report_period == "2026-09-30" and links["2026-09-30"] == "0-2026-3"
revenue = 61 + 62 + 63 + 54  # three quarters of 2026 plus the last one of 2025
assert abs(top.net_margin - 0.2) < 1e-9 and abs(top.earnings_per_share - revenue / 50) < 1e-9, "12-month total is wrong"
assert abs(top.revenue_growth - (revenue / (51 + 52 + 53 + 44) - 1)) < 1e-9
assert top.debt_to_equity == 0.5 and top.current_ratio == 1.5 and top.market_cap == 500 and top.gross_margin == 0.5
assert abs(top.free_cash_flow_per_share - revenue / 5 / 10) < 1e-9
assert metrics("AAA", facts, date(2026, 10, 29), 1, flat, {})[0][0].report_period == "2026-06-30", "used a report before it was filed"
fixed = Fact("Revenues", date(2026, 1, 1), date(2026, 6, 30), 999.0, date(2026, 12, 1), "10-Q/A", "0-fix")
assert metrics("AAA", [*facts, fixed], date(2026, 12, 21), 20, flat, {})[0] == rows, "a later correction changed an older row"
assert abs(metrics("AAA", facts, date(2026, 12, 21), 1, flat, {date(2026, 11, 20): 2.0})[0][0].earnings_per_share - revenue / 100) < 1e-9, "split"

# A company that switches tags between years, or only reports a share count on the balance sheet, still gets full numbers
switched = [replace(f, concept="SalesRevenueNet") if f.concept == "Revenues" and f.end.year < 2026 else
            replace(f, concept="CommonStockSharesOutstanding", start=None) if f.concept == SHARES[0] else f for f in facts]
assert metrics("AAA", switched, date(2026, 12, 21), 1, flat, {})[0][0] == top
only_short = [f for f in facts if f.concept != "LongTermDebtNoncurrent"]
assert metrics("AAA", only_short, date(2026, 12, 21), 1, flat, {})[0][0].debt_to_equity is None, "partial debt shown as total"

# A 2-for-1 split and a 10% dividend after the start: no false crash, and the start price is the real one
week = pd.bdate_range("2026-01-05", periods=4)
close, adjusted = pd.Series([50.0, 50.0, 45.0, 45.0], week), pd.Series([45.0, 45.0, 45.0, 45.0], week)
assert total_return(close, adjusted, {week[1].date(): 2.0}, week[0].date()).round(6).tolist() == [100.0] * 4


class Fake(SecData):
    def load_facts(self, tickers):
        self.facts = {t: facts for t in tickers}
        self.company = {t: CompanyFacts(ticker=t, cik="1", sector="Tech") for t in tickers}


class Analyst:
    model, broken, calls = "fake", False, 0

    def complete(self, system, user):
        self.calls += 1
        if self.broken:
            raise RuntimeError("offline")
        side = "bearish" if "Company: CCC" in user else "bullish"
        return json.dumps({"signal": side, "confidence": 80, "reasoning": "r"})


with tempfile.TemporaryDirectory() as place:
    root = Path(place)
    data, llm, cache = Fake(date(2026, 12, 1)), Analyst(), PromptCache(root / "opinions")
    assert isinstance(data, DataClient)
    names = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    for i, t in enumerate([*names, "SPY"]):
        data.closes[t], data.splits[t] = flat, {}
        data.prices[t] = [Price(open=50, high=50, low=50, close=50 + 0.01 * j * (i % 3), volume=10**7, time=str(d.date())) for j, d in enumerate(days)]
    spec = load_spec(Path(__file__).parent.parent / "investors" / "mandate.yaml")
    folder = deploy("investors", spec, names, root=root)
    now = lambda day: lambda: datetime(2026, 12, day, 18, 30, tzinfo=NEW_YORK)  # noqa: E731

    llm.broken = True
    try:
        advance(folder, data, llm, cache, now(4))
        raise SystemExit("ran without opinions")
    except Postponed:
        assert not Ledger(folder).records() and not Ledger(folder).halted(), "an outage left a mark"
    llm.broken, llm.calls = False, 0
    assert advance(folder, data, llm, cache, now(4)) == 1 and llm.calls == 30
    assert advance(folder, data, llm, cache, now(4)) == 0, "the same day ran twice"
    assert advance(folder, data, llm, cache, now(12)) == 6 and llm.calls == 30, "paid again for unchanged filings"
    records = Ledger(folder).records()
    assert [r.session for r in records][:3] == ["2026-12-03", "2026-12-04", "2026-12-07"]
    held = records[-1].positions
    assert "CCC" not in held and len(held) == 5 and all(s > 0 for s in held.values())
    assert all(s * records[-1].marks[t] <= 0.21 * records[-1].nav for t, s in held.items())
    report.write(root, folder, data)
    text = (root / "notes/Fund/Investors.md").read_text() + (root / "notes/Fund/Compare.md").read_text() + (root / "notes/Fund/SEC findings.md").read_text()
    assert "Investors fund | $" in text and "Archives/edgar/data/1/" in text and "+80" in text and "-80" in text
print("all investors checks passed")
