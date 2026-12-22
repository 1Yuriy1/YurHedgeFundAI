"""Downloads. Each result carries its source and date, and anything that fails is listed as a gap."""
import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf
from dotenv import load_dotenv

ROOT = Path(__file__).parent.parent
STORE = ROOT / "data" / "research"
NEW_YORK = ZoneInfo("America/New_York")
load_dotenv(ROOT / ".env")


@dataclass
class Row:
    ticker: str
    name: str
    value: object      # None means the data does not exist or could not be fetched
    unit: str          # "$", "%", "x" or ""
    source: str        # the feed for sourced rows, "derived" for calculated ones
    as_of: str
    how: str = ""      # formula and assumption, for derived rows

    def show(self):
        v = self.value
        if v is None:
            return "not available"
        if not isinstance(v, (int, float)):
            return str(v)
        if self.unit == "%":
            return f"{v * 100:.1f}%"
        if self.unit == "$":
            return f"${v / 1e9:,.1f}B" if abs(v) >= 1e9 else f"${v:,.2f}"
        return f"{v:,.2f}{self.unit}"


def show(rows, gaps):
    """Prints the table and keeps a copy, so a note's figures can be checked against what was really fetched."""
    print("| Ticker | Number | Value | Source | As of | How |\n|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(str(x).replace("|", "/") for x in (r.ticker, r.name, r.show(), r.source, r.as_of, r.how)) + " |")
    print("\nGaps (say these in the answer):" if gaps else "\nGaps: none")
    for g in gaps:
        print(f"- {g}")
    STORE.mkdir(parents=True, exist_ok=True)
    with open(STORE / f"evidence-{date.today()}.jsonl", "a") as f:
        for r in rows:
            f.write(json.dumps({**asdict(r), "shown": r.show()}, default=str) + "\n")


def day(stamp):
    return datetime.fromtimestamp(stamp, NEW_YORK).date() if stamp else None


class Market:
    def __init__(self, tickers):
        self.gaps, self.info, self.quote_time = [], {}, {}
        self.tickers = list(dict.fromkeys(t.upper() for t in tickers))
        d = yf.download([*self.tickers, "SPY"], start=(date.today() - timedelta(days=2400)).isoformat(),
                        auto_adjust=False, actions=True, progress=False)
        now = datetime.now(NEW_YORK)
        if len(d) and d.index[-1].date() == now.date() and (now.hour, now.minute) < (16, 20):
            d = d.iloc[:-1]  # today's session is not finished
        self.close = {t: d["Close"][t].dropna() for t in [*self.tickers, "SPY"]}
        self.total = {t: d["Adj Close"][t].dropna() for t in [*self.tickers, "SPY"]}
        self.splits = {t: {i.date(): float(v) for i, v in d["Stock Splits"][t].items() if v and v == v} for t in self.tickers}
        if missing := [t for t in self.tickers if self.close[t].empty]:
            raise SystemExit(f"Yahoo has no prices for {', '.join(missing)}. Check the ticker.")

    def session(self, t):
        return self.close[t].index[-1].date().isoformat()

    def load_info(self):
        def one(t):
            try:
                return t, yf.Ticker(t).info
            except Exception as error:
                self.gaps.append(f"{t}: Yahoo company data failed ({type(error).__name__})")
                return t, {}
        with ThreadPoolExecutor(4) as pool:
            self.info = dict(pool.map(one, self.tickers))
        for t, i in self.info.items():
            stamp = i.get("regularMarketTime")
            self.quote_time[t] = datetime.fromtimestamp(stamp, NEW_YORK).strftime("%Y-%m-%d %H:%M ET") if stamp else self.session(t)

    def price(self, t):
        return self.info.get(t, {}).get("regularMarketPrice") or float(self.close[t].iloc[-1])

    def filings(self):
        """12-month figures per 10-Q and 10-K, newest first, from the SEC."""
        from investors.sec_data import SecData, metrics
        if "@" not in os.getenv("EDGAR_IDENTITY", ""):
            self.gaps.append("SEC numbers: EDGAR_IDENTITY is not set in .env")
            return {}
        def one(t):
            data = SecData(date.today())
            try:
                data.load_facts([t])
                rows, _ = metrics(t, data.facts[t], date.today(), 20, self.close[t], self.splits[t])
                if not rows:
                    raise ValueError("no 10-Q or 10-K; probably a foreign company or a fund")
                return t, rows
            except Exception as error:
                self.gaps.append(f"{t}: no SEC figures ({str(error)[:90]})")
                return t, []
        with ThreadPoolExecutor(3) as pool:
            return dict(pool.map(one, self.tickers))

    def estimates(self, t):
        """Average analyst EPS for this fiscal year and next, and days left in this one."""
        try:
            e = yf.Ticker(t).earnings_estimate
            year, following = float(e.loc["0y", "avg"]), float(e.loc["+1y", "avg"])
            if year != year or following != following:
                raise ValueError
        except Exception:
            self.gaps.append(f"{t}: analyst earnings estimates are not available")
            return None
        ends = day(self.info.get(t, {}).get("nextFiscalYearEnd"))
        if ends is None:
            self.gaps.append(f"{t}: fiscal year end unknown, so no next-12-months estimate")
        return {"year": year, "next": following, "analysts": int(e.loc["0y", "numberOfAnalysts"]),
                "days_left": (ends - date.today()).days if ends else None}


def fred(series, start):
    r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series, "cosd": start}, timeout=30)
    r.raise_for_status()
    return pd.read_csv(io.StringIO(r.text), index_col=0, parse_dates=True, na_values=".").iloc[:, 0].dropna()
