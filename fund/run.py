"""The daily run. Paper only: this project has no code that can reach a broker.

  uv run -m fund.run            one full cycle (safe to repeat; a finished day is not run twice)
  uv run -m fund.run --no-news  skip the Claude news desk
  uv run -m fund.run resume     allow new buys again after the drawdown halt
"""
import json
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from . import config as c
from . import data, desks, grade, news, report
from .book import Book
from .ladder import aggregate


def load():
    if not c.STATE.exists():
        return Book(), [], None
    s = json.loads(c.STATE.read_text())
    return Book(**s["book"]), s["calls"], s["last_day"]


def save(book, calls, last_day):
    c.STATE.parent.mkdir(parents=True, exist_ok=True)
    fresh = c.STATE.with_suffix(".new")
    fresh.write_text(json.dumps({"book": book.to_dict(), "calls": calls, "last_day": last_day}, indent=1))
    if c.STATE.exists():
        os.replace(c.STATE, c.STATE.with_suffix(".previous.json"))
    os.replace(fresh, c.STATE)


def decided_on():
    """The last session that had already opened when this ran. Nothing decided now may trade in it."""
    now = datetime.now(ZoneInfo("America/New_York"))
    return (now.date() - timedelta(days=(now.hour, now.minute) < (9, 30))).isoformat()


def catch_up(book, raw, dividends, splits, last_day):
    """Replay every session since the last run, so days the Mac was asleep are not skipped."""
    days = [d for d in raw["Close"].index if d.date().isoformat() > last_day]
    # Yahoo restates old prices after a split, so apply splits before replaying.
    for d in days:
        for t in list(book.positions):
            if splits.at[d, t]:
                book.split(t, float(splits.at[d, t]))
    for d in days:
        for t in list(book.positions):
            if dividends.at[d, t]:
                book.dividend(t, float(dividends.at[d, t]))
        bars = {t: tuple(float(raw[f].at[d, t]) for f in data.FIELDS) for t in raw["Close"].columns}
        book.step(d.date().isoformat(), {t: b for t, b in bars.items() if all(x == x for x in b)})
    return len(days)


def main():
    c.require_running()
    args, decided = sys.argv[1:], decided_on()
    book, calls, last_day = load()
    if "resume" in args:
        book.halted, book.peak = False, book.curve[-1][1] if book.curve else book.cash
        save(book, calls, last_day)
        return print("New buys are allowed again. The peak was reset to today's value.")

    tickers = list(c.UNIVERSE)
    raw, adjusted, dividends, splits = data.prices(tickers, (date.today() - timedelta(days=800)).isoformat())
    today = raw["Close"].index[-1].date().isoformat()
    if last_day and today <= last_day:
        return print(f"Already done for {last_day}. Nothing new to do.")
    gaps = [f"{t}: no price for {today}" for t in tickers if raw["Close"][t].isna().iloc[-1]]
    finished = len(book.trades)
    if last_day:
        catch_up(book, raw, dividends, splits, last_day)
    grade.grade(calls, adjusted["Close"])
    weights = grade.multipliers(calls)

    signals = []
    try:
        rows = desks.macro_table(data.fred((date.today() - timedelta(days=800)).isoformat()))
        if (pd.Timestamp(today) - rows.index[-1]).days > 7:
            raise ValueError(f"newest reading is {rows.index[-1].date()}")
        signals.append(desks.macro(rows.iloc[-1]))
    except Exception as error:
        gaps.append(f"Macro desk: {error}")
    f = desks.features(adjusted["Close"], adjusted["High"], adjusted["Low"])
    live = [t for t in tickers if raw["Close"][t].notna().iloc[-1]]
    for t in live:
        signals.append(desks.technical(t, *(float(f[k][t].iloc[-1]) for k in ("trend", "year", "relative"))))
    found, missing = data.companies([c.BENCHMARK, *c.STOCKS])
    gaps += missing
    for t in c.STOCKS:
        signals += [desks.fundamentals(t, found[t]["info"]), desks.filings(t, found[t]["filings"])]
    if "--no-news" in args:
        gaps.append("News desk: skipped")
    else:
        try:
            signals += news.read([h for t in found for h in found[t]["news"]], set(c.STOCKS))
        except Exception as error:
            gaps.append(f"News desk: {type(error).__name__}: {str(error)[:150]}")
    try:
        odds = data.fed_odds()
    except Exception as error:
        odds = None
        gaps.append(f"Kalshi: {type(error).__name__}")
    signals = [s for s in signals if s]

    scores = {t: aggregate([s for s in signals if s.ticker == t or (s.ticker is None and c.UNIVERSE[t] == "equity")], weights)
              for t in live}
    recent = adjusted["Close"].pct_change(fill_method=None).tail(120).corr()
    refused = book.plan(scores, {t: float(f["atr"][t].iloc[-1]) for t in live},
                        {t: float(f["half"][t].iloc[-1]) for t in live}, lambda a, b: recent.at[a, b],
                        {s.ticker for s in signals if s.agent == "technical" and s.signal == "bullish"}, decided)
    grade.record(calls, decided, signals)
    c.require_running()
    save(book, calls, today)
    path = report.write(today, book, scores, signals, refused, odds, gaps, calls, weights, adjusted["Close"]["SPY"], book.trades[finished:])
    print(f"Done for {today}. Account ${book.curve[-1][1] if book.curve else book.cash:,.0f}, "
          f"{len(book.positions)} holdings, {len(book.orders)} orders for the next open, {len(gaps)} gaps.\n{path}")


if __name__ == "__main__":
    main()
