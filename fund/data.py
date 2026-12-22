"""Fetches everything. A source that fails becomes a named gap in the brief, never a made-up number."""
import io
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf
from dotenv import load_dotenv

from . import config as c

FIELDS = ("Open", "High", "Low", "Close")


def prices(tickers, start):
    """Returns raw prices (for fills), dividend-adjusted prices (for signals), dividends and splits."""
    d = yf.download(list(tickers), start=start, auto_adjust=False, actions=True, progress=False, threads=True)
    d = d[d["Close"][c.BENCHMARK].notna()]
    now = datetime.now(ZoneInfo("America/New_York"))
    if len(d) and d.index[-1].date() == now.date() and (now.hour, now.minute) < (16, 20):
        d = d.iloc[:-1]  # today's session is not finished
    raw = {f: d[f] for f in FIELDS}
    ratio = d["Adj Close"] / d["Close"]
    adjusted = {f: d[f] * ratio for f in FIELDS}
    raw["DollarVolume"] = d["Close"] * d["Volume"]
    return raw, adjusted, d["Dividends"].fillna(0), d["Stock Splits"].fillna(0)


def fred(start):
    def one(series):
        r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series, "cosd": start}, timeout=30)
        r.raise_for_status()
        frame = pd.read_csv(io.StringIO(r.text), index_col=0, parse_dates=True, na_values=".")
        return frame.iloc[:, 0]

    with ThreadPoolExecutor(3) as pool:
        return pd.DataFrame(dict(zip(c.FRED, pool.map(one, c.FRED.values()))))


def fed_odds():
    """Kalshi prices for the next Fed meeting: [(outcome, probability)]. Context only, it does not vote."""
    r = requests.get("https://api.elections.kalshi.com/trade-api/v2/markets",
                     params={"series_ticker": "KXFEDDECISION", "status": "open", "limit": 200}, timeout=20)
    r.raise_for_status()
    now = datetime.now(timezone.utc).isoformat()
    markets = [m for m in r.json()["markets"] if m["close_time"] > now]
    if not markets:
        return None
    event = min(markets, key=lambda m: m["close_time"])["event_ticker"]
    chosen = [m for m in markets if m["event_ticker"] == event]
    odds = [(m["yes_sub_title"], (float(m["yes_bid_dollars"]) + float(m["yes_ask_dollars"])) / 2) for m in chosen]
    return {"date": chosen[0]["close_time"][:10], "odds": sorted(odds, key=lambda o: -o[1])}


def sec_filings(ticker, ciks, identity):
    """Filings straight from the SEC, including 8-K item numbers. Needs EDGAR_IDENTITY in .env."""
    cik = ciks[ticker]
    r = requests.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers={"User-Agent": identity}, timeout=20)
    r.raise_for_status()
    f = r.json()["filings"]["recent"]
    since = (date.today() - timedelta(days=120)).isoformat()
    return [{"form": form, "date": day, "items": items.split(","),
             "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{number.replace('-', '')}/"}
            for form, day, items, number in zip(f["form"], f["filingDate"], f["items"], f["accessionNumber"]) if day >= since]


def yahoo_filings(stock):
    since = date.today() - timedelta(days=120)
    return [{"form": f["type"], "date": str(f["date"]), "items": [], "url": f["edgarUrl"]}
            for f in stock.sec_filings or [] if f["date"] >= since]


def headlines(stock, ticker):
    out = []
    for item in stock.news or []:
        body = item.get("content", item)
        url = (body.get("canonicalUrl") or {}).get("url") or ""
        if body.get("title") and url.startswith("http"):
            out.append({"ticker": ticker, "title": body["title"], "url": url, "date": (body.get("pubDate") or "")[:10]})
    return out[:6]


def companies(tickers):
    """Per-company numbers, filings and headlines, plus a list of gaps."""
    load_dotenv(c.ROOT / ".env")
    identity = os.getenv("EDGAR_IDENTITY", "")
    gaps, ciks = [], {}
    if "@" in identity and "example.com" not in identity:
        try:
            r = requests.get("https://www.sec.gov/files/company_tickers.json", headers={"User-Agent": identity}, timeout=20)
            r.raise_for_status()
            ciks = {row["ticker"]: row["cik_str"] for row in r.json().values()}
        except Exception as error:
            gaps.append(f"SEC: {error}")
    if not ciks:
        gaps.append("SEC filings come from Yahoo, which shows late-report notices but not restatements, bankruptcy or "
                    "delisting notices. Fill in EDGAR_IDENTITY in .env to add those.")

    def one(ticker):
        stock, found, missing = yf.Ticker(ticker), {"info": {}, "filings": [], "news": []}, []
        jobs = {"news": lambda: headlines(stock, ticker)}
        if ticker in c.STOCKS:
            jobs["info"] = lambda: stock.info
            jobs["filings"] = lambda: sec_filings(ticker, ciks, identity) if ciks else yahoo_filings(stock)
        for name, job in jobs.items():
            try:
                found[name] = job()
            except Exception as error:
                missing.append(f"{ticker} {name}: {type(error).__name__}")
        return ticker, found, missing

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(one, tickers))
    for _, _, missing in results:
        gaps.extend(missing)
    return {ticker: found for ticker, found, _ in results}, gaps
