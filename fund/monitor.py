"""End-of-day paper risk, attribution, scorecards and local dashboard."""
import json
from collections import defaultdict
from html import escape
from itertools import combinations

import numpy as np
import pandas as pd
from hedge_fund.paper.ledger import Ledger

from . import config as c, data, report, scorecard
from .book import Book
from .run import load


def stress(weights, close):
    if not weights:
        return ["Cash only"] + ["0.0%"] * 6
    w = pd.Series(weights)
    prices = close.reindex(columns=w.index)
    returns = prices.pct_change(fill_method=None).tail(252)
    common = returns.dropna()
    row = [f"{w.sum():.1%}"]
    if len(common) >= 126 and common.index[-1] == close.index[-1]:
        moves = (common @ w).to_numpy()
        paths = np.random.default_rng(42).choice(moves, size=(5000, 21))
        outcomes = np.prod(1 + paths, axis=1) - 1
        row += [f"{moves.std(ddof=1)*np.sqrt(252):.1%}", f"{np.quantile(outcomes, .05):+.1%}"]
    else:
        row += ["Gap", "Gap"]
    for start, end in (("2008-09-12", "2008-11-20"), ("2020-02-19", "2020-03-23"), ("2022-01-03", "2022-10-12")):
        window = prices.reindex(pd.to_datetime([start, end]))
        row.append("Gap" if window.isna().any().any() else f"{(window.iloc[1] / window.iloc[0] - 1) @ w:+.1%}")
    shock = sum(v * {"equity": -.25, "bond": -.10, "gold": .05}[c.UNIVERSE[t]] for t, v in weights.items())
    return row + [f"{shock:+.1%}"]


def exposure(book):
    nav = book.cash + sum(p["shares"] * p["last"] for p in book.positions.values())
    held = {t: p["shares"] * p["last"] / nav for t, p in book.positions.items()}
    planned = held.copy()
    for order in book.orders:
        if order["side"] == "sell":
            planned.pop(order["ticker"], None)
        else:
            planned[order["ticker"]] = order["dollars"] / nav
    return nav, held, planned


def concentration(name, weights, close):
    if not weights:
        return [name, "Cash only", "—", "—", "—"]
    sectors = defaultdict(float)
    for ticker, weight in weights.items():
        sectors[c.SECTOR.get(ticker, c.UNIVERSE[ticker])] += weight
    largest = max(sectors, key=sectors.get)
    corr = close[list(weights)].tail(121).pct_change(fill_method=None).corr(min_periods=61)
    pairs = [(corr.at[a,b], a, b) for a,b in combinations(weights, 2) if pd.notna(corr.at[a,b])]
    pair = "—" if len(weights) < 2 else "Gap"
    if pairs:
        value, a, b = max(pairs)
        pair = f"{a} / {b}  {value:.2f}"
    flags = []
    if any(group in c.SECTORS and size > c.MAX_DIRECT_SECTOR for group, size in sectors.items()):
        flags.append("direct sector")
    if len(pairs) < len(weights)*(len(weights)-1)//2:
        flags.append("missing correlation")
    if pairs and max(pairs)[0] > c.MAX_CORRELATION:
        flags.append("correlation")
    return [name, largest, f"{sectors[largest]:.1%}", pair, ", ".join(flags) or "—"]


def attribution(book):
    totals = defaultdict(float)
    for trade in book.trades + list(book.positions.values()):
        pnl = trade.get("profit")
        if pnl is None:
            pnl = trade["shares"] * (trade["last"] - trade["entry"] * (1 + c.COST)) + trade["dividends"]
        if "investor_share" not in trade:
            totals["Earlier entries"] += pnl
        else:
            share = trade["investor_share"]
            totals["Investors"] += share * pnl
            totals["Rules"] += (1 - share) * pnl
    if abs(sum(totals.values()) - (exposure(book)[0] - c.START_CASH)) > .01:
        raise ValueError("Managed P&L does not reconcile with paper NAV")
    return totals


def history(day):
    path = c.STATE.with_name("prices.csv")
    if path.exists():
        close = pd.read_csv(path, index_col=0, parse_dates=True)
        if str(close.index[-1].date()) == day and set(c.UNIVERSE) <= set(close) and close.iloc[-1].notna().all():
            return close
    _, adj, _, _ = data.prices(list(c.UNIVERSE), "2007-01-01")
    close = adj["Close"].loc[:day]
    if close.empty or str(close.index[-1].date()) != day or close.iloc[-1].isna().any():
        raise ValueError("Missing closing prices for risk review")
    temp = path.with_suffix(".tmp")
    close.to_csv(temp)
    temp.replace(path)
    return close


def dashboard(day, tables):
    page = ['''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Maus · Paper funds</title>
<style>
body{margin:0;background:#f4f6f3;color:#172d29;font:16px/1.5 system-ui}
main{max-width:1100px;margin:auto;padding:4vw}header{background:#123e38;color:white;padding:2rem;border-radius:15px}
header small{color:#a5e2c4;letter-spacing:.15em}h1{font-size:clamp(26px,4vw,44px);margin:.35em 0}
nav{display:flex;gap:1rem;flex-wrap:wrap;margin:1.5rem 0}a{color:#075e53}
section{margin:1rem 0;padding:1.4rem;background:white;border-radius:14px}
h2{margin:0;font-size:1.3rem}p{color:#53635f;font-size:.92rem}
div{overflow:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:.9rem}
th,td{padding:10px;text-align:right;border-bottom:1px solid #e7ecea;white-space:nowrap}
th{color:#526760;background:#eff6f2}td:first-child,th:first-child{text-align:left;font-weight:600}
tr:hover{background:#eef8f5}td:last-child{white-space:normal;min-width:6rem}small{font-weight:600}
</style><main><header><small>MAUS &nbsp; / &nbsp; PAPER ONLY</small><h1>Portfolio review</h1>''',
            f'Rules session {escape(day)} · End of day</header><nav>']
    page.extend(f'<a href="#s{i}">{escape(title)}</a>' for i, (title, *_) in enumerate(tables))
    page.append("</nav>")
    for i, (title, detail, head, rows) in enumerate(tables):
        page.append(f'<section id="s{i}"><h2>{escape(title)}</h2><p>{escape(detail)}</p><div tabindex="0"><table>')
        for tag, values in [("th", head)] + [("td", r) for r in rows]:
            page.append("<tr>" + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in values) + "</tr>")
        page.append("</table></div></section>")
    return "".join(page) + "</main></html>"


def main():
    rules, calls, day = load()
    state = json.loads(c.STATE.with_name("managed.json").read_text())
    managed = Book(**state["book"])
    ledger = Ledger(c.ROOT / "data/investors/investors")
    records = ledger.records()
    last = records[-1]
    if state["day"] != day or last.session > day:
        raise ValueError("Account dates disagree")
    close = history(day)
    scores = list(scorecard.leaderboard(calls + scorecard.track(records, close)))
    mix = state.get("allocation", {"rules": .5, "investors": .5, "scale": 1, "regime": "Initial allocation"})
    reason = mix.get("reason", "Collecting matched sessions")
    proposal = mix.get("candidate", .5)
    summary, scenarios, holdings, orders, journal = [], [], [], [], []
    groups = []
    accounts = {"Rules": rules, "Managed": managed}
    for name, book in accounts.items():
        nav, held, planned = exposure(book)
        summary.append([name, day, f"${nav:,.2f}", f"${book.cash:,.2f}", f"{nav/c.START_CASH-1:+.2%}",
                        f"{nav/book.peak-1:.2%}", "Halted" if book.halted else "Active"])
        scenarios += [[name + " held", *stress(held, close)], [name + " proposed", *stress(planned, close)]]
        groups.extend([concentration(name + " held", held, close), concentration(name + " proposed", planned, close)])
        for t in sorted(held.keys() | planned.keys()):
            holdings.append([name, t, c.UNIVERSE[t], f"{held.get(t,0):.2%}", f"{planned.get(t,0):.2%}"])
        for o in book.orders:
            amount = f"${o['dollars']:,.2f}" if o["side"] == "buy" else "All"
            orders.append([name, o["ticker"], o["side"], amount, o["after"], o["why"]])
        journal.extend([[d, name, t, event, f"${amount:,.2f}", why] for d, t, event, amount, why in book.events])
    invested = {t: qty * last.marks[t] / last.nav for t, qty in last.positions.items() if qty}
    summary.append(["Investors", last.session, f"${last.nav:,.2f}", f"${last.cash:,.2f}", f"{last.nav/c.START_CASH-1:+.2%}",
                    f"{last.nav/max(r.nav for r in records)-1:.2%}", "Halted" if ledger.halted() else "Active"])
    scenarios.append(["Investors held", *stress(invested, close)])
    groups.append(concentration("Investors held", invested, close))
    decision = next((r for r in reversed(records) if r.decision and any(s.signals for s in r.decision.strategies)), None)
    targets = {}
    if decision:
        targets = {t: w for t, w in decision.decision.final_weights.items() if w}
        label = f"Investors target {decision.session}"
        scenarios.append([label, *stress(targets, close)])
        groups.append(concentration(label, targets, close))
    for t in sorted(invested.keys() | targets.keys()):
        holdings.append(["Investors", t, c.UNIVERSE[t], f"{invested.get(t,0):.2%}", f"{targets.get(t,0):.2%}"])
    for t, refusal in state["refused"].items():
        orders.append(["Managed", t, "blocked", "—", day, refusal])
    pnl = attribution(managed)
    allocation = [[title, f"{mix[key]:.1%}", f"${pnl.get(title,0):+,.2f}"] for key, title in (("rules","Rules"),("investors","Investors"))]
    if "Earlier entries" in pnl:
        allocation.append(["Earlier entries", "—", f"${pnl['Earlier entries']:+,.2f}"])
    tables = [
        ("Accounts", "Independent paper accounts. Returns use each account’s own start date.", ["Account","Session","NAV","Cash","Return","From peak","Status"],summary),
        ("Allocation", f"{reason}. Rules candidate {proposal:.0%}. {mix['regime']} · New entries scaled to {mix['scale']:.0%}. Managed net P&L split by entry contribution, including open marks.",
         ["Strategy","Entry weight","Net P&L"],allocation),
        ("Stress tests","Yahoo adjusted closes. Proposed assumes all queued orders fill. 5th percentile from 5,000 resampled 21-session paths. Historical windows use fixed starting holdings. Shock applies −25% equities, −10% bonds and +5% gold. Gap means insufficient history.",
         ["Portfolio","Invested","Annual vol","5th pct","2008","2020","2022","Shock"],scenarios),
        ("Concentration","Direct sector tags only. Broad funds are grouped by asset class. Highest pair uses 120 daily returns. Alerts are review flags across accounts.",
         ["Portfolio","Largest group","Weight","Highest pair","Review"],groups),
        ("Exposure","Proposed weights use current NAV before fees or opening gaps. Investors shows the latest decision target, which may already have filled.",["Account","Symbol","Class","Held","Proposed"],holdings),
        ("Orders","Pending next-open orders and Managed refusals. Investors uses its separate close ledger.",["Account","Symbol","Side","Size","After","Reason"],orders),
        ("Analysts","21-session calls from first eligible close. Equities relative to SPY except SPY itself. Other assets absolute. Signed move measures directional accuracy, not trading profit.",
         ["Analyst","Open","Graded","Hit rate","Mean signed move","Sample"],scores),
        ("Journal","Recent Rules and Managed execution events, newest first.",["Session","Account","Symbol","Event","Amount","Reason"],sorted(journal, reverse=True)[:50])]
    for name, sections in (("Risk", tables[:6]), ("Scorecard", tables[6:])):
        text = [f"# {name} · {day}"]
        for title, detail, head, rows in sections:
            text.extend([f"## {title}", detail, report.table(head, rows) if rows else "No records yet."])
        (c.BRIEFS / f"{name}.md").write_text("\n\n".join(text) + "\n")
    (c.BRIEFS / "Portfolio.html").write_text(dashboard(day, tables))
    folder = c.STATE.parent / "reviews"
    folder.mkdir(exist_ok=True)
    snapshot = folder / f"{day}.json"
    if not snapshot.exists():
        temp = snapshot.with_suffix(".new")
        temp.write_text(json.dumps(tables, allow_nan=False))
        temp.replace(snapshot)
    print(f"Paper review {day} · {c.BRIEFS / 'Portfolio.html'}")


if __name__ == "__main__":
    main()
