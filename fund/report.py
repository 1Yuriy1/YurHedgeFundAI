"""Writes the results into the Obsidian vault: a note per day, a dashboard, and rows in the Trade Log."""
import pandas as pd

from . import config as c
from .grade import record_by_desk

NAMES = {"global_events": "World news", "macro_rates": "Macro", "sec_filings": "SEC filings",
         "fundamentals": "Company numbers", "sentiment": "Company news", "technical": "Price trend"}


def plain(why):
    for code, name in NAMES.items():
        why = why.replace(code, name)
    return why


def table(head, rows):
    clean = [[str(x).replace("|", "/").replace("\n", " ") for x in row] for row in rows]
    return "\n".join("| " + " | ".join(r) + " |" for r in [head, ["---"] * len(head), *clean])


def account(book, spy):
    if not book.curve:
        return f"Paper account: ${book.cash:,.0f}. The first orders fill at the next open."
    first, value = book.curve[0][0], book.curve[-1][1]
    since = spy[spy.index.searchsorted(pd.Timestamp(first)) - 1:]  # from the close before the first trade
    return (f"Paper account: **${value:,.0f}** ({value / c.START_CASH - 1:+.1%} since {first}; "
            f"holding SPY: {since.iloc[-1] / since.iloc[0] - 1:+.1%}). Cash ${book.cash:,.0f}. "
            f"Down {1 - value / book.peak:.1%} from the peak." + (" **New buys are halted.**" if book.halted else ""))


def holdings(book):
    if not book.positions:
        return "None yet."
    return table(["Ticker", "Value", "Entry", "Now", "Stop", "Gain", "Since", "Why"],
                 [[t, f"${p['shares'] * p['last']:,.0f}", f"{p['entry']:.2f}", f"{p['last']:.2f}", f"{p['stop']:.2f}",
                   f"{p['last'] / p['entry'] - 1:+.1%}", p["opened"], plain(p["why"])] for t, p in book.positions.items()])


def write(day, book, scores, signals, refused, odds, gaps, calls, weights, spy, closed):
    c.BRIEFS.mkdir(parents=True, exist_ok=True)
    orders = table(["Side", "Ticker", "Amount", "Stop", "Why"],
                   [[o["side"], o["ticker"], f"${o['dollars']:,.0f}" if o["side"] == "buy" else "all",
                     f"{o['stop_pct']:.1%} below entry" if o["side"] == "buy" else "", plain(o["why"])] for o in book.orders]) if book.orders else "None."
    market = [s for s in signals if s.ticker is None]
    link = lambda s: ", ".join(f"[{e['source'].replace('[', '(').replace(']', ')')}]({e['url']})" for e in s.evidence)  # noqa: E731
    lines = [f"# Fund brief {day}", "", account(book, spy), "", "## Orders for the next open (paper)", orders, "", "## Market", ""]
    lines += [f"- **{NAMES[s.agent]}: {s.signal}.** {s.thesis} ({link(s)})" for s in market] or ["- No market view today."]
    if odds:
        lines.append(f"- **Next Fed decision ({odds['date']}), Kalshi prices:** " + ", ".join(f"{n} {p:.0%}" for n, p in odds["odds"] if p >= 0.02)
                     + ". For context only, it doesn't affect scores.")
    lines += ["", "## Scores", "From -1 to +1. Buy at +0.15 or more, sell at 0 or less.", ""]
    ranked = sorted(scores.items(), key=lambda x: -x[1]["score"])
    lines.append(table(["Ticker", "Score", "Led by", "Price trend", "Not bought because"],
                       [[t, f"{r['score']:+.2f}", plain(r["led_by"] or "none"),
                         next((s.signal for s in signals if s.ticker == t and s.agent == "technical"), "none"), refused.get(t, "")] for t, r in ranked]))
    lines += ["", "## Reasons", ""]
    lines += [f"- **{s.ticker}, {NAMES[s.agent]}: {s.signal}.** {s.thesis} ({link(s)})" for s in signals if s.ticker]
    lines += ["", "## Missing data", "", *([f"- {g}" for g in gaps] or ["- Nothing missing."])]
    path = c.BRIEFS / f"{day}.md"
    path.write_text("\n".join(lines) + "\n")

    record = record_by_desk(calls)
    waiting = {a: sum(e["agent"] == a and "hit" not in e for e in calls) for a in NAMES}
    desks = table(["Desk", "Right", "Graded", "Waiting", "Weight"],
                  [[NAMES[a], f"{record[a][0] / record[a][1]:.0%}" if a in record else "n/a", record.get(a, (0, 0))[1],
                    waiting[a], f"{weights.get(a, 1):.2f}"] for a in NAMES])
    (c.BRIEFS / "Dashboard.md").write_text("\n".join([
        "# Fund dashboard", "", f"Updated for {day}. Latest brief: [[{day}]]", "", account(book, spy), "", "## Holdings", holdings(book), "",
        "## Orders for the next open (paper)", orders, "", "## Are the desks any good?",
        f"Each call is graded after {c.GRADE_AFTER} trading days. Under {c.MIN_GRADES} grades it's too early to say.", "", desks]) + "\n")
    if closed:
        with open(c.ROOT / "notes" / "Trade Log.md", "a") as log:
            for t in closed:
                log.write(f"| {t['opened']} | {t['ticker']} | long (fund bot) | ${t['shares'] * t['entry']:,.0f} | {t['entry']:.2f} | {t['stop']:.2f} "
                          f"| none | {plain(t['why'])} | {t['closed']} at {t['exit']:.2f}: {t['reason']} | {t['return']:+.1%} |  |\n")
    return path
