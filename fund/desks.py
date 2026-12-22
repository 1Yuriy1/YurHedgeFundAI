"""The analysts. Each one turns data into signals with fixed rules and no guessing."""
import math

import pandas as pd

from .ladder import Signal

FRED_PAGE = "https://fred.stlouisfed.org/series/"
YAHOO = "https://finance.yahoo.com/quote/"


def features(close, high, low):
    """Price measures for every day and ticker. Each row uses that day and earlier only."""
    previous = close.shift(1)
    span = pd.concat([high - low, (high - previous).abs(), (low - previous).abs()]).groupby(level=0).max()
    half_year = close / close.shift(126) - 1
    return {
        "trend": close / close.rolling(200).mean() - 1,
        "year": close.shift(21) / close.shift(252) - 1,  # skips the latest month, the usual definition
        "half": half_year,
        "relative": half_year.sub(half_year["SPY"], axis=0),
        "atr": span.rolling(20).mean() / close,
    }


def technical(ticker, trend, year, relative):
    if any(math.isnan(x) for x in (trend, year, relative)):
        return None
    points = (1 if trend > 0 else -1) + (1 if year > 0 else -1) + (0.5 if relative >= 0 else -0.5)
    side = "bullish" if points > 0 else "bearish"
    thesis = f"{trend:+.1%} vs its 200-day average, {year:+.1%} over the past year (excluding the last month), {relative:+.1%} vs SPY over 6 months"
    return Signal("technical", ticker, side, abs(points) / 2.5, 0.6, thesis,
                  [{"source": "Yahoo prices", "url": f"{YAHOO}{ticker}/history"}])


def macro_table(fred):
    """Daily macro points from -3 to +3. FRED prints a day late, so each row uses the prior day."""
    data = fred.ffill(limit=10)
    credit_gap = data["credit"] - data["credit"].rolling(252, min_periods=200).mean()
    out = pd.DataFrame({
        "vix": data["vix"], "credit_gap": credit_gap, "curve": data["curve"],
        "vix_pt": (data["vix"] < 20).astype(int) - (data["vix"] > 28).astype(int),
        "credit_pt": (credit_gap < 0).astype(int) - (credit_gap > 0.4).astype(int),
        "curve_pt": (data["curve"] > 0).astype(int) - (data["curve"] < 0).astype(int),
    })
    out["points"] = out[["vix_pt", "credit_pt", "curve_pt"]].sum(axis=1)
    return out[credit_gap.notna() & data.notna().all(axis=1)].shift(1).dropna()


def macro(row):
    points = int(row["points"])
    side = "bullish" if points > 0 else "bearish" if points < 0 else "neutral"
    thesis = (f"VIX {row['vix']:.1f}, corporate credit spread {row['credit_gap']:+.2f} pts vs its 1-year average, "
              f"10y minus 2y yield {row['curve']:+.2f}")
    # Only a clear majority may lead the ladder (confidence 0.7).
    return Signal("macro_rates", None, side, abs(points) / 3, 0.7 if abs(points) >= 2 else 0.5, thesis,
                  [{"source": f"FRED {s}", "url": FRED_PAGE + s} for s in ("VIXCLS", "BAA10Y", "T10Y2Y")])


def fundamentals(ticker, info):
    """Growth, profit, cash and price. Needs at least 3 of the 4 numbers, otherwise no view."""
    def number(key):
        value = info.get(key)
        return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None

    growth, margin, cash, pe = (number(k) for k in ("revenueGrowth", "profitMargins", "freeCashflow", "forwardPE"))
    checks = [
        None if growth is None else 1 if growth > 0.08 else -1 if growth < 0 else 0,
        None if margin is None else 1 if margin > 0.15 else -1 if margin < 0 else 0,
        None if cash is None else 1 if cash > 0 else -1,
        None if pe is None else -1 if pe <= 0 or pe > 45 else 1 if pe < 25 else 0,
    ]
    known = [c for c in checks if c is not None]
    if len(known) < 3:
        return None
    points = sum(known)
    side = "bullish" if points > 0 else "bearish" if points < 0 else "neutral"
    show = lambda v, f: "n/a" if v is None else format(v, f)  # noqa: E731
    thesis = (f"Revenue growth {show(growth, '+.0%')}, profit margin {show(margin, '.0%')}, "
              f"free cash flow {'n/a' if cash is None else f'${cash / 1e9:.1f}B'}, forward P/E {show(pe, '.0f')}")
    return Signal("fundamentals", ticker, side, abs(points) / len(known), 0.55, thesis,
                  [{"source": "Yahoo statistics", "url": f"{YAHOO}{ticker}/key-statistics"}])


# 8-K item numbers that mean serious trouble.
FATAL_ITEMS = {"4.02": "past financial statements can no longer be relied on", "1.03": "bankruptcy", "3.01": "delisting notice"}


def filings(ticker, recent):
    """recent: [{"form", "date", "items", "url"}] from the last 120 days."""
    for f in recent:
        why = next((text for item, text in FATAL_ITEMS.items() if item in f["items"]), None)
        if f["form"].startswith("NT 10"):
            why = "told the SEC its report will be late"
        if why:
            return Signal("sec_filings", ticker, "bearish", 1.0, 0.9, f"{f['form']} on {f['date']}: {why}",
                          [{"source": f["form"], "url": f["url"]}], red_flag=True)
    return None
