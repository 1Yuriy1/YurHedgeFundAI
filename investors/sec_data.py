"""Company numbers from SEC filings (edgartools) and prices from Yahoo, in the shape ai-hedge-fund expects.

Every row uses only what had been filed by that row's filing date.
"""
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
import yfinance as yf
from hedge_fund.data.models import CompanyFacts, FinancialMetrics, Price

REVENUE = ("RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
           "Revenues", "RevenuesNetOfInterestExpense", "SalesRevenueNet")
INCOME = ("NetIncomeLoss", "ProfitLoss")
COST = ("CostOfRevenue", "CostOfGoodsAndServicesSold")
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsToAcquireOtherPropertyPlantAndEquipment")
EQUITY = ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")
LONG_DEBT = ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations")
SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic")
SHARES_ON_DATE = ("CommonStockSharesOutstanding",)
NEEDED = {*REVENUE, *INCOME, *COST, *CAPEX, *EQUITY, *LONG_DEBT, *SHARES, *SHARES_ON_DATE, "GrossProfit", "OperatingIncomeLoss",
          "NetCashProvidedByUsedInOperatingActivities", "AssetsCurrent", "LiabilitiesCurrent", "LongTermDebt",
          "LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings", "CommercialPaper"}


@dataclass(frozen=True)
class Fact:
    concept: str
    start: date | None
    end: date
    value: float
    filed: date
    form: str
    accession: str


class Known:
    """What the filings said as of one date. Later filings overwrite earlier ones, so corrections count once filed."""

    def __init__(self, facts, as_of):
        self.values = {}
        for f in sorted((f for f in facts if f.filed <= as_of), key=lambda f: f.filed):
            self.values.setdefault(f.concept, {})[(f.start, f.end)] = f.value

    def at(self, concepts, end):
        """A balance-sheet number on one date."""
        for concept in concepts:
            for (_, stop), value in self.values.get(concept, {}).items():
                if stop == end:
                    return value
        return None

    def year(self, concepts, end, largest=False):
        """The 12 months ending on `end`: a full year if filed, else year-to-date + last year - last year's same months.

        `concepts` are tags for the same number; companies switch between them. The first listed wins, or the largest.
        """
        spans = {}
        for concept in concepts:
            for span, value in self.values.get(concept, {}).items():
                if span[0]:
                    spans[span] = max(value, spans.get(span, value)) if largest else spans.get(span, value)
        for (start, stop), value in spans.items():
            if stop == end and 350 <= (stop - start).days <= 380:
                return value
        so_far = max((k for k in spans if k[1] == end and (k[1] - k[0]).days < 350), key=lambda k: k[1] - k[0], default=None)
        if so_far is None:
            return None
        length = (end - so_far[0]).days
        for full in spans:
            if 350 <= (full[1] - full[0]).days <= 380 and 0 <= (so_far[0] - full[1]).days <= 4:
                for before in spans:
                    if abs((before[0] - full[0]).days) <= 4 and abs((before[1] - before[0]).days - length) <= 10 and before[1] < full[1]:
                        return spans[so_far] + spans[full] - spans[before]
        return None

    def revenue(self, end):
        # Companies tag total revenue differently; the total is never smaller than one of its parts.
        return self.year(REVENUE, end, largest=True)

    def shares(self, end):
        for concept in SHARES:
            spans = [(k, v) for k, v in self.values.get(concept, {}).items() if k[1] == end and k[0]]
            if spans:
                return min(spans, key=lambda s: s[0][1] - s[0][0])[1]  # the shortest span is the most recent average
        return self.at(SHARES_ON_DATE, end)

    def debt(self, end):
        long = self.at(LONG_DEBT, end)
        short = self.at(("DebtCurrent",), end)
        if short is None:
            parts = [self.at((k,), end) for k in ("LongTermDebtCurrent", "CommercialPaper", "ShortTermBorrowings")]
            short = sum(p for p in parts if p is not None) if any(p is not None for p in parts) else None
        if long is None:
            return self.at(("LongTermDebt",), end)  # already includes the part due within a year
        return long + (short or 0)


def divide(a, b):
    return None if a is None or b is None or b <= 0 else a / b


def metrics(ticker, facts, as_of, limit, close=None, splits=None):
    """One row per 10-Q or 10-K, newest first. close: split-adjusted. splits: ex-date -> ratio."""
    reports = {}
    for f in facts:
        if f.concept in INCOME and f.form in ("10-Q", "10-K") and f.filed <= as_of:
            _, end = reports.get(f.accession, (f.filed, date.min))
            reports[f.accession] = (f.filed, max(end, f.end))
    first = {}  # the original report for each period, not later re-filings
    for accession, (filed, end) in sorted(reports.items(), key=lambda r: r[1]):
        first.setdefault(end, (filed, accession))
    rows = []
    for end, (filed, accession) in sorted(first.items(), reverse=True)[:limit]:
        k = Known(facts, filed)
        income, revenue, equity = k.year(INCOME, end), k.revenue(end), k.at(EQUITY, end)
        gross = k.year(("GrossProfit",), end)
        if gross is None and revenue is not None and (cost := k.year(COST, end, largest=True)) is not None:
            gross = revenue - cost
        operations, spending = k.year(("NetCashProvidedByUsedInOperatingActivities",), end), k.year(CAPEX, end)
        shares = k.shares(end)
        if shares is not None:
            for day, ratio in (splits or {}).items():
                if filed < day:
                    shares *= ratio  # count in today's shares, the same units as the price
        price = None
        if close is not None and len(past := close[close.index.date <= filed]):
            price = float(past.iloc[-1])
        year_ago = min((e for e in {x.end for x in facts if x.concept in REVENUE} if abs((end - e).days - 365) <= 10),
                       key=lambda e: abs((end - e).days - 365), default=None)
        before = k.revenue(year_ago) if year_ago else None
        earnings = income / shares if income is not None and shares else None
        rows.append(FinancialMetrics(
            ticker=ticker, report_period=end.isoformat(), period="ttm", currency="USD", filing_date=filed.isoformat(),
            market_cap=price * shares if price and shares else None,
            price_to_earnings_ratio=divide(price, earnings),
            return_on_equity=divide(income, equity), gross_margin=divide(gross, revenue),
            operating_margin=divide(k.year(("OperatingIncomeLoss",), end), revenue), net_margin=divide(income, revenue),
            debt_to_equity=divide(k.debt(end), equity),
            current_ratio=divide(k.at(("AssetsCurrent",), end), k.at(("LiabilitiesCurrent",), end)),
            revenue_growth=None if divide(revenue, before) is None else revenue / before - 1,
            earnings_per_share=earnings, book_value_per_share=divide(equity, shares),
            free_cash_flow_per_share=(operations - spending) / shares if None not in (operations, spending) and shares else None))
    return rows, {end.isoformat(): accession for end, (_, accession) in first.items()}


def total_return(close, adjusted, splits, start):
    """Prices as if dividends were reinvested, equal to the real price on the day the fund started.

    ai-hedge-fund ignores splits and dividends, so with plain prices a split would look like a crash.
    """
    anchor = close[close.index.date <= start].index[-1]
    traded = float(close[anchor])
    for day, ratio in splits.items():
        if day > anchor.date():
            traded *= ratio
    return adjusted / float(adjusted[anchor]) * traded


class SecData:
    """Implements hedge_fund.data.protocol.DataClient. Anything it can't provide raises, never returns empty."""

    def __init__(self, started):
        self.started, self.prices, self.closes, self.splits, self.facts, self.company, self.links = started, {}, {}, {}, {}, {}, {}

    def load_prices(self, tickers):
        d = yf.download(tickers, start=(date.today() - timedelta(days=2400)).isoformat(), auto_adjust=False, actions=True, progress=False)
        for t in tickers:
            bars = pd.DataFrame({k: d[k][t] for k in ("Open", "High", "Low", "Close", "Adj Close", "Volume", "Stock Splits")})
            bars = bars[bars["Close"].notna()]
            if bars.empty:
                raise RuntimeError(f"Yahoo has no prices for {t}")
            self.closes[t] = bars["Close"]
            self.splits[t] = {day.date(): float(r) for day, r in bars["Stock Splits"].items() if r and r == r}
            unit = total_return(bars["Close"], bars["Adj Close"], self.splits[t], self.started) / bars["Close"]
            self.prices[t] = [Price(open=r.Open * u, high=r.High * u, low=r.Low * u, close=r.Close * u,
                                    volume=int(r.Volume / u) if r.Volume == r.Volume else 0, time=day.date().isoformat())
                              for (day, r), u in zip(bars.iterrows(), unit)]

    def load_facts(self, tickers):
        from edgar import Company
        for t in tickers:
            if t in self.facts:
                continue
            company = Company(t)
            found = company.get_facts()
            if found is None:
                raise RuntimeError(f"the SEC returned no numbers for {t}")
            self.facts[t] = [Fact(name, f.period_start, f.period_end, float(f.numeric_value), f.filing_date, f.form_type, f.accession)
                             for f in found.get_all_facts()
                             if (name := f.concept.split(":")[-1]) in NEEDED and f.concept.split(":")[0] in ("us-gaap", name)
                             and f.numeric_value is not None and f.filing_date and f.period_end and not f.dimensions]
            info = yf.Ticker(t).info
            self.company[t] = CompanyFacts(ticker=t, name=company.name, cik=str(company.cik),
                                           sector=info.get("sector"), industry=info.get("industry"))

    def get_prices(self, ticker, start_date, end_date, **_):
        return [p for p in self.prices[ticker] if start_date <= p.time <= end_date]

    def get_financial_metrics(self, ticker, end_date, period="ttm", limit=10):
        rows, self.links[ticker] = metrics(ticker, self.facts[ticker], date.fromisoformat(end_date[:10]), limit,
                                           self.closes[ticker], self.splits[ticker])
        return rows

    def get_company_facts(self, ticker):
        return self.company[ticker]

    def filing_url(self, ticker, period):
        return f"https://www.sec.gov/Archives/edgar/data/{self.company[ticker].cik}/{self.links[ticker][period].replace('-', '')}/"

    def _missing(self, *_, **__):
        raise NotImplementedError("not provided by the SEC data source")

    get_snapshot = get_news = get_insider_trades = get_earnings = _missing
    get_earnings_history = get_market_cap = screen = screener_fields = _missing
