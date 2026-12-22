"""Tests the rules on 16 funds, using the same account and scoring code as the daily run.

Usage: uv run -m fund.backtest
Only the price and macro desks are tested. Company numbers and news can't be tested honestly on the
past, so those desks are judged by paper trading alone.
"""
import math

import numpy as np
import pandas as pd

from . import config as c
from . import data, desks
from .book import Book
from .allocation import walk_forward
from .ladder import aggregate

START = "2004-01-01"


def simulate(adjusted, macro_rows, tickers, use_macro=True, timing=True, dual_trend=False):
    f = desks.features(adjusted["Close"], adjusted["High"], adjusted["Low"])
    days = adjusted["Close"].index
    macro_rows = macro_rows.reindex(days, method="ffill", limit=5)
    returns = adjusted["Close"].pct_change(fill_method=None)
    bars = np.stack([adjusted[k][tickers].to_numpy() for k in data.FIELDS], axis=2)
    columns = {k: v[tickers].to_numpy() for k, v in f.items()}
    book, position = Book(), {t: j for j, t in enumerate(tickers)}
    values = returns[tickers].to_numpy()
    first = next(i for i in range(len(days)) if not math.isnan(columns["year"][i][position["SPY"]]) and macro_rows["points"].notna().iloc[i])
    for i in range(first, len(days)):
        book.step(str(days[i].date()), {t: tuple(bars[i, j]) for j, t in enumerate(tickers) if not np.isnan(bars[i, j]).any()})
        row = macro_rows.iloc[i]
        market = desks.macro(row) if use_macro and not math.isnan(row["points"]) else None
        scores, rising = {}, set()
        for t, j in position.items():
            s = desks.technical(t, columns["trend"][i][j], columns["year"][i][j], columns["relative"][i][j])
            if s:
                eligible = not dual_trend or (columns["trend"][i][j] > 0 and columns["relative"][i][j] > 0)
                if eligible and (s.signal == "bullish" or not timing):
                    rising.add(t)
                scores[t] = aggregate([s] + ([market] if market and c.UNIVERSE[t] == "equity" else []))

        def correlation(a, b):
            x, y = values[max(0, i - 119):i + 1, position[a]], values[max(0, i - 119):i + 1, position[b]]
            ok = ~(np.isnan(x) | np.isnan(y))
            return np.corrcoef(x[ok], y[ok])[0, 1] if ok.sum() > 60 else 0.0

        book.plan(scores, {t: columns["atr"][i][j] for t, j in position.items()},
                  {t: columns["half"][i][j] for t, j in position.items()}, correlation, rising, str(days[i].date()))
    return book


def summary(value):
    daily = value.pct_change().dropna()
    years = len(daily) / 252
    return ((value.iloc[-1] / value.iloc[0]) ** (1 / years) - 1, (value / value.cummax() - 1).min(),
            daily.mean() / daily.std() * math.sqrt(252))


def main():
    tickers = list(c.FUNDS)
    _, adjusted, _, _ = data.prices(tickers, START)
    macro_rows = desks.macro_table(data.fred("2002-01-01"))
    print(f"ETF simulation with next-open fills and {c.COST:.3%} cost per side. SPY uses adjusted closes.")
    sleeves = {}
    for label, options in (
        ("Full rules", {}),
        ("Without the price-trend timing rule", {"timing": False}),
        ("Without the macro desk", {"use_macro": False}),
        ("Daily dual-trend entry filter (above 200-day average and ahead of SPY over 126 sessions)", {"dual_trend": True}),
    ):
        book = simulate(adjusted, macro_rows, tickers, **options)
        curve = pd.Series(dict(book.curve))
        curve.index = pd.to_datetime(curve.index)
        spy = adjusted["Close"]["SPY"].reindex(curve.index)
        if not options or options.get("dual_trend"):
            sleeves[label] = curve
        half = len(curve) // 2
        print(f"\n{label}: {curve.index[0].date()} to {curve.index[-1].date()}, {len(book.trades)} finished trades, "
              f"{sum(t['profit'] > 0 for t in book.trades)} winners, new buys halted at the end: {book.halted}")
        for name, part in (("Whole period", slice(None)), ("First half", slice(None, half)), ("Second half", slice(half, None))):
            for who, v in (("Fund", curve.iloc[part]), ("Hold SPY", spy.iloc[part])):
                year, drop, sharpe = summary(v)
                print(f"  {name:<13}{who:<9} per year {year:>+6.1%}   worst drop {drop:>6.1%}   return per unit of risk {sharpe:.2f}")

    nav = pd.DataFrame(sleeves).dropna()
    fixed, adaptive = walk_forward(nav, False), walk_forward(nav, True)
    print(f"\nWalk-forward allocation proxy {fixed.index[0].date()} to {fixed.index[-1].date()}. "
          "Full vs dual-trend ETF sleeves, daily rebalancing with costs. Excludes AI and Managed entry controls.")
    for label, series in (("Adaptive", adaptive), ("Fixed 50/50", fixed), ("Hold SPY", spy.loc[fixed.index])):
        year, drop, ratio = summary(series)
        print(f"{label}: annualized {year:+.3%}, drawdown {drop:.2%}, return per unit of risk {ratio:.2f}")


if __name__ == "__main__":
    main()
