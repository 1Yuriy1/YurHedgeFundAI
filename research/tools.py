"""The analyst's tools. Every row says where a number came from, when, and how it was worked out.

  uv run python -m research.tools <command>

  history NVDA                      past ratings, notes and what the price did afterwards
  stock NVDA                        price, company numbers, estimates, risk
  peers NVDA AMD AVGO QCOM MRVL     multiples against peers, medians, distorted peers
  dcf NVDA --growth .2 --discount .1 --forever .03
  earnings NVDA                     next date, estimates, past surprises
  filing NVDA 10-K "Item 1A"        one section of the latest filing
  portfolio NVDA=.3 SPY=.7          or: portfolio rules | portfolio investors | portfolio managed
  macro                             rates, credit, volatility, inflation, Fed odds
  rate NVDA Buy --days 126 --why "..." --wrong-if "..."
  grade                             grades finished ratings, rewrites notes/Ratings.md
  lesson NVDA "..."                 one lesson for a finished rating
  check notes/Research/NVDA.md      finds figures in a note that no tool produced
"""
import argparse
import json
import re
from datetime import date, timedelta
from statistics import median

import pandas as pd
import yfinance as yf

from . import numbers as n
from . import ratings
from .sources import NEW_YORK, ROOT, STORE, Market, Row, day, fred, show

YAHOO, SEC, FRED = "Yahoo", "SEC filing (edgartools)", "FRED"


def risk_free(gaps):
    try:
        s = fred("DGS3MO", (date.today() - timedelta(days=3 * 365)).isoformat())
        return float(s.mean()) / 100, f"average 3-month Treasury yield over 3 years, {s.mean():.2f}% ({FRED} DGS3MO to {s.index[-1].date()})"
    except Exception as error:
        gaps.append(f"FRED failed ({type(error).__name__}), so no Sharpe or Sortino")
        return None, ""


def price_rows(m, t):
    close, total, at = m.close[t], m.total[t], m.session(t)
    D = "derived"
    rows = [Row(t, "Last close", float(close.iloc[-1]), "$", YAHOO, at)]
    for name, days in n.WINDOWS.items():
        rows.append(Row(t, f"Total return, {name}", n.window_return(total, days), "%", D, at, f"{days} trading days, dividends reinvested"))
    rows.append(Row(t, "Price return, 1 year", n.window_return(close, 252), "%", D, at, "252 trading days, no dividends"))
    rows.append(Row(t, "Volatility, yearly", n.volatility(total), "%", D, at, "standard deviation of 252 daily returns x sqrt(252)"))
    for years in (1, 5):
        d = n.drawdown(total, years * 252)
        rows.append(Row(t, f"Worst fall, {years}y", d and d["size"], "%", D, at, d and
                        f"high {d['high']}, low {d['low']}, " + (f"recovered {d['recovered']}" if d["recovered"] else f"not recovered by {at}")))
    rows.append(Row(t, "1-day VaR, 95%", n.value_at_risk(total), "%", D, at, "5th percentile of the last 504 daily returns; losses beyond it can be much larger"))
    rf, why = risk_free(m.gaps)
    if rf is not None:
        r = n.ratios(total, rf, 756) or {}
        rows += [Row(t, "Sharpe, 3y", r.get("sharpe"), "", D, at, why), Row(t, "Sortino, 3y", r.get("sortino"), "", D, at, "same, counting only down days"),
                 Row(t, "Calmar, 3y", r.get("calmar"), "", D, at, "yearly total return / worst fall, 756 days")]
    if t != "SPY":
        b = n.beta(total, m.total["SPY"])
        rows.append(Row(t, "Beta to SPY", b and b[0], "", D, at, b and f"standard error {b[1]:.2f}; 504 daily returns"))
    for days in (50, 200):
        if len(close) > days:
            rows.append(Row(t, f"Price vs {days}-day average", float(close.iloc[-1] / close.iloc[-days:].mean() - 1), "%", D, at))
    rows.append(Row(t, "RSI, 14 days", n.rsi(close), "", D, at, "Wilder's method"))
    return rows


def value_rows(m, t, filed):
    """Multiples for one company. Returns the rows and the plain numbers the peer table needs."""
    i, price, at = m.info[t], m.price(t), m.quote_time[t]
    D, rows, latest = "derived", [Row(t, "Price", m.price(t), "$", YAHOO, m.quote_time[t])], filed[0] if filed else None
    eps, eps_from = (latest.earnings_per_share, f"{SEC}, {latest.report_period} filed {latest.filing_date}") if latest else (None, "")
    if eps is None and i.get("trailingEps") is not None:
        eps, eps_from = i["trailingEps"], f"{YAHOO}, quarter to {day(i.get('mostRecentQuarter'))}"
        m.gaps.append(f"{t}: trailing EPS is Yahoo's, not from an SEC filing")
    elif eps and i.get("trailingEps") and abs(eps / i["trailingEps"] - 1) > 0.05:
        m.gaps.append(f"{t}: SEC trailing EPS ${eps:.2f} and Yahoo's ${i['trailingEps']:.2f} disagree by more than 5%")
    if i.get("financialCurrency") and i.get("financialCurrency") != i.get("currency"):
        m.gaps.append(f"{t}: reports in {i['financialCurrency']} but trades in {i['currency']}; its EV multiples may be mixed-currency, so they are left out")
    e = m.estimates(t)
    ahead = n.next_twelve_months(e["year"], e["next"], e["days_left"]) if e else None
    growth = e["next"] / e["year"] - 1 if e and e["year"] > 0 else None
    trailing, forward = n.multiple(price, eps), n.multiple(price, ahead)
    bank = (i.get("sector") or "") == "Financial Services"
    skip = bank or (i.get("financialCurrency") != i.get("currency"))
    ebitda, sales = (None, None) if skip else (i.get("enterpriseToEbitda"), i.get("enterpriseToRevenue"))
    rows += [Row(t, "Market value", i.get("marketCap"), "$", YAHOO, at),
             Row(t, "EPS, last 12 months", eps, "$", eps_from, latest.report_period if latest else at, "net income / diluted shares, as reported (GAAP)"),
             Row(t, "EPS estimate, next 12 months", ahead, "$", D, at, e and f"{YAHOO} averages: ${e['year']:.2f} this fiscal year, ${e['next']:.2f} next ({e['analysts']} analysts), mixed by {e['days_left']} days left"),
             Row(t, "Trailing P/E", trailing, "x", D, at, "price / EPS, last 12 months"),
             Row(t, "Forward P/E", forward, "x", D, at, "price / next-12-month estimate; estimates usually leave out some costs, so it isn't like-for-like with trailing"),
             Row(t, "EPS growth expected, next fiscal year", growth, "%", D, at, "next year's estimate / this year's"),
             Row(t, "PEG", n.peg(forward, growth), "", D, at, "forward P/E / expected growth in %; one year of growth only"),
             Row(t, "EV / EBITDA", ebitda, "x", YAHOO, at, "not meaningful for banks and insurers" if bank else ""),
             Row(t, "EV / sales", sales, "x", YAHOO, at)]
    if latest:
        when = f"{latest.report_period}"
        source = f"{SEC}, filed {latest.filing_date}"
        rows += [Row(t, name, getattr(latest, key), unit, source, when, how) for name, key, unit, how in (
            ("Sales growth", "revenue_growth", "%", "12 months vs the 12 before"), ("Gross margin", "gross_margin", "%", "12 months"),
            ("Operating margin", "operating_margin", "%", "12 months"), ("Net margin", "net_margin", "%", "12 months"),
            ("Return on equity", "return_on_equity", "%", "12-month profit / closing equity"), ("Debt / equity", "debt_to_equity", "x", "excludes leases"),
            ("Free cash flow per share", "free_cash_flow_per_share", "$", "operating cash flow - capital spending, 12 months"))]
    history = [r.earnings_per_share for r in filed[1:13]] if filed else []
    return rows, {"trailing P/E": trailing, "forward P/E": forward, "EV / EBITDA": ebitda, "EV / sales": sales,
                  "base": {"trailing P/E": eps, "forward P/E": ahead}, "flag": n.earnings_flag(eps, history), "growth": growth}


def stock(a):
    m = Market([a.ticker])
    m.load_info()
    t = m.tickers[0]
    filed = m.filings().get(t, [])
    i, at = m.info[t], m.quote_time[t]
    rows, plain = value_rows(m, t, filed)
    rows += price_rows(m, t)
    rows += [Row(t, "Owned by institutions", i.get("heldPercentInstitutions"), "%", YAHOO, at), Row(t, "Owned by insiders", i.get("heldPercentInsiders"), "%", YAHOO, at),
             Row(t, "Shares sold short", i.get("sharesPercentSharesOut"), "%", YAHOO, str(day(i.get("dateShortInterest")) or at), "of all shares"),
             Row(t, "Analysts' median price target", i.get("targetMedianPrice"), "$", YAHOO, at, f"{i.get('numberOfAnalystOpinions')} analysts; an opinion, not a fact")]
    actions = yf.Ticker(t).actions.tail(3)
    for when, r in actions.iterrows():
        rows.append(Row(t, "Split" if r["Stock Splits"] else "Dividend per share", float(r["Stock Splits"] or r["Dividends"]), "x" if r["Stock Splits"] else "$", YAHOO, str(when.date())))
    if plain["flag"]:
        m.gaps.append(f"{t}: {plain['flag']}")
    show(rows, m.gaps)
    print(f"\nBusiness: {i.get('sector')} / {i.get('industry')} (Yahoo)")
    from fund.data import headlines
    try:
        for h in headlines(yf.Ticker(t), t):
            print(f"- {h['date']} {h['title']} {h['url']}")
    except Exception as error:
        print(f"- news not available ({type(error).__name__})")


def peers(a):
    m = Market([a.ticker, *a.peers])
    m.load_info()
    filed = m.filings()
    target, others = m.tickers[0], m.tickers[1:]
    rows, plain = [], {}
    for t in m.tickers:
        r, plain[t] = value_rows(m, t, filed.get(t, []))
        rows += r
    price, at = m.price(target), m.quote_time[target]
    if len(others) < 4:
        m.gaps.append(f"only {len(others)} peers; a median of fewer than 4 is fragile")
    distorted = {}
    for t in others:
        notes = [plain[t]["flag"]] if plain[t]["flag"] else []
        if m.info[t].get("industry") != m.info[target].get("industry"):
            notes.append(f"different industry on Yahoo ({m.info[t].get('industry')})")
        for name in ("trailing P/E", "forward P/E"):
            rest = [plain[o][name] for o in others if o != t and plain[o][name]]
            if rest and plain[t][name] and not median(rest) / 2.5 <= plain[t][name] <= median(rest) * 2.5:
                notes.append(f"{name} of {plain[t][name]:.1f}x is far from the other peers' {median(rest):.1f}x")
        if notes:
            distorted[t] = notes
    for name in ("trailing P/E", "forward P/E", "EV / EBITDA", "EV / sales"):
        s = n.peer_median({t: plain[t][name] for t in others})
        if not s:
            m.gaps.append(f"no peer has a usable {name}")
            continue
        used = f"{s['count']} of {len(others)} peers, range {s['low']:.1f}x to {s['high']:.1f}x; dropping any one moves it {s['without_low']:.1f}x to {s['without_high']:.1f}x"
        rows.append(Row(target, f"Peer median {name}", s["median"], "x", "derived", at, used))
        if plain[target][name]:
            rows.append(Row(target, f"{name} vs peer median", plain[target][name] / s["median"] - 1, "%", "derived", at, "above zero means a higher multiple than peers"))
        base = plain[target]["base"].get(name)
        if base and base > 0:
            rows.append(Row(target, f"Value at peer median {name}", s["median"] * base, "$", "derived", at,
                            f"median x its own EPS of ${base:.2f}; ${s['without_low'] * base:,.0f} to ${s['without_high'] * base:,.0f} if one peer is dropped. Assumes it deserves the peers' multiple, so the same growth and risk"))
            rows.append(Row(target, f"That value vs price ({name})", s["median"] * base / price - 1, "%", "derived", at))
    if plain[target]["flag"]:
        m.gaps.append(f"{target}: {plain[target]['flag']}")
    show(rows, m.gaps)
    print("\nPeers that distort the median (name them in the answer):" if distorted else "\nNo peer was flagged as distorting the median.")
    for t, notes in distorted.items():
        print(f"- {t}: {'; '.join(notes)}")


def dcf(a):
    m = Market([a.ticker])
    m.load_info()
    t = m.tickers[0]
    filed = m.filings().get(t, [])
    cash, price, at = filed[0].free_cash_flow_per_share if filed else None, m.price(t), m.quote_time[t]
    if m.info[t].get("sector") == "Financial Services":
        raise SystemExit(f"{t} is a financial company. Free cash flow means little there, so a DCF is the wrong method.")
    if cash is None or cash <= 0:
        raise SystemExit(f"{t}: free cash flow per share is {cash}. This DCF needs a positive starting figure.")
    source = f"{SEC}, {filed[0].report_period} filed {filed[0].filing_date}"
    rows = [Row(t, "Price", price, "$", YAHOO, at), Row(t, "Free cash flow per share", cash, "$", source, filed[0].report_period, "12 months; stock pay is not deducted")]
    for g in (a.growth - 0.05, a.growth, a.growth + 0.05):
        for d in (a.discount - 0.01, a.discount, a.discount + 0.01):
            rows.append(Row(t, f"DCF value: growth {g:.0%}, discount {d:.0%}", n.dcf(cash, g, d, a.forever), "$", "derived", at, f"10 years, growth fading to {a.forever:.1%} forever; ignores net cash or debt"))
    rows.append(Row(t, "Growth the price implies", n.growth_priced_in(price, cash, a.discount, a.forever), "%", "derived", at, f"first-year growth at which the DCF equals the price, discount {a.discount:.0%}"))
    show(rows, m.gaps)


def earnings(a):
    m = Market([a.ticker])
    m.load_info()
    t, y = m.tickers[0], yf.Ticker(a.ticker)
    rows, at = [], m.quote_time[m.tickers[0]]
    calendar = y.calendar or {}
    dates = calendar.get("Earnings Date") or []
    note = "Yahoo's estimate, not confirmed by the company" if calendar.get("Is Earnings Date Estimate") is not False else "confirmed, per Yahoo"
    rows.append(Row(t, "Next earnings date", str(dates[0]) if dates else None, "", YAHOO, at, note))
    if not dates:
        m.gaps.append("next earnings date: not available yet")
    for name, unit in (("Earnings", "$"), ("Revenue", "$")):
        for kind in ("Average", "Low", "High"):
            rows.append(Row(t, f"{name} estimate, {kind.lower()}", calendar.get(f"{name} {kind}"), unit, YAHOO, at))
    try:
        past = y.get_earnings_dates(limit=12).dropna(subset=["Reported EPS"]).head(8)
        for when, r in past.iterrows():
            local = when.tz_convert(NEW_YORK)
            after = m.close[t][m.close[t].index.date > local.date()] if local.hour >= 16 else m.close[t][m.close[t].index.date >= local.date()]
            before = m.close[t][m.close[t].index < after.index[0]] if len(after) else []
            rows.append(Row(t, "EPS reported", float(r["Reported EPS"]), "$", YAHOO, str(local.date()), f"estimate ${r['EPS Estimate']:.2f}"))
            if len(before):
                rows.append(Row(t, "Move after that report", float(after.iloc[0] / before.iloc[-1] - 1), "%", "derived", str(after.index[0].date()), "close to close"))
    except Exception as error:
        m.gaps.append(f"past earnings surprises failed ({type(error).__name__})")
    show(rows, m.gaps)


def filing(a):
    from edgar import Company
    latest = Company(a.ticker).get_filings(form=a.form).latest()
    if latest is None:
        raise SystemExit(f"{a.ticker} has no {a.form} on file.")
    print(f"{a.form} filed {latest.filing_date}, {latest.homepage_url} (SEC, edgartools)\n")
    try:
        text = latest.obj()[a.section]
    except Exception:
        text = None
    print(str(text)[:a.limit] if text else f"GAP: section {a.section!r} could not be read from this filing. Say so in the answer.")
    if text and len(str(text)) > a.limit:
        print(f"\n[cut at {a.limit:,} of {len(str(text)):,} characters]")


def holdings(what):
    if what in (["rules"], ["managed"]):
        file = "managed.json" if what == ["managed"] else "state.json"
        book = json.loads((ROOT / "data/fund" / file).read_text())["book"]
        shares = {t: p["shares"] for t, p in book["positions"].items()}
    elif what == ["investors"]:
        book = json.loads((ROOT / "data/investors/investors/broker.json").read_text())
        shares = book["shares"]
    else:
        weights = {k.upper(): float(v) for k, v in (w.split("=") for w in what)}
        if not 0 < sum(weights.values()) <= 1.0001:
            raise SystemExit("Weights must add up to 1 or less. The rest counts as cash.")
        return weights, None
    return shares, book["cash"]


def portfolio(a):
    held, cash = holdings(a.holdings)
    if not held:
        raise SystemExit("That account holds only cash.")
    m = Market(held)
    if cash is None:
        weights = held
    else:
        value = {t: s * float(m.close[t].iloc[-1]) for t, s in held.items()}
        weights = {t: v / (sum(value.values()) + cash) for t, v in value.items()}
    moves = pd.DataFrame({t: m.total[t].pct_change() for t in weights}).dropna().iloc[-504:]
    at, D = m.session("SPY"), "derived"
    w = pd.Series(weights)
    whole = (moves * w).sum(axis=1)
    curve = pd.concat([pd.Series([1.0], [moves.index[0] - pd.Timedelta(days=1)]), (1 + whole).cumprod()])
    how = f"{len(moves)} past days at today's weights"
    rows = [Row(t, "Weight", x, "%", D, at) for t, x in w.sort_values(ascending=False).items()]
    rows.append(Row("ALL", "Cash", 1 - w.sum(), "%", D, at))
    share = moves.cov().dot(w) * w / whole.var()
    rows += [Row(t, "Share of the ups and downs", float(x), "%", D, at, how) for t, x in share.sort_values(ascending=False).items()]
    worst = n.drawdown(curve, len(curve) - 1)
    rows += [Row("ALL", "Volatility, yearly", float(whole.std() * 252 ** 0.5), "%", D, at, how), Row("ALL", "1-day VaR, 95%", float(-whole.quantile(0.05)), "%", D, at, how),
             Row("ALL", "Worst fall", worst["size"], "%", D, at, f"{how}; low {worst['low']}")]
    b = n.beta(curve, m.total["SPY"], len(moves) - 1)
    rows.append(Row("ALL", "Beta to SPY", b and b[0], "", D, at, b and f"standard error {b[1]:.2f}"))
    pairs = moves.corr().stack()
    for (x, y), c in pairs[[x < y for x, y in pairs.index]].sort_values(ascending=False).head(3).items():
        rows.append(Row(f"{x}+{y}", "Correlation", float(c), "", D, at, how))
    if len(moves) < 504:
        m.gaps.append(f"only {len(moves)} shared days of history")
    show(rows, m.gaps)


def macro(a):
    rows, gaps, start = [], [], (date.today() - timedelta(days=500)).isoformat()
    for name, series in (("3-month Treasury", "DGS3MO"), ("10-year Treasury", "DGS10"), ("10-year minus 2-year", "T10Y2Y"), ("Corporate bond spread (Baa)", "BAA10Y"),
                         ("Unemployment", "UNRATE"), ("VIX", "VIXCLS"), ("Consumer prices", "CPIAUCSL")):
        try:
            s = fred(series, start)
            if series == "CPIAUCSL":
                year_ago = s[s.index == s.index[-1] - pd.DateOffset(years=1)]
                rows.append(Row("US", "Inflation, 1 year", float(s.iloc[-1] / year_ago.iloc[0] - 1) if len(year_ago) else None, "%", "derived", str(s.index[-1].date()), f"{FRED} CPIAUCSL"))
            else:
                past = s[s.index <= s.index[-1] - pd.Timedelta(days=90)]
                rows.append(Row("US", name, float(s.iloc[-1]) / (1 if series == "VIXCLS" else 100), "" if series == "VIXCLS" else "%", f"{FRED} {series}", str(s.index[-1].date()),
                                f"was {past.iloc[-1]:.2f} on {past.index[-1].date()}" if len(past) else ""))
        except Exception as error:
            gaps.append(f"{name}: FRED failed ({type(error).__name__})")
    try:
        from fund.data import fed_odds
        odds = fed_odds()
        for outcome, p in (odds["odds"][:3] if odds else []):
            rows.append(Row("US", f"Fed meeting {odds['date']}: {outcome}", p, "%", "Kalshi", str(date.today()), "middle of bid and ask; a market's odds, not a forecast"))
        if not odds:
            gaps.append("Kalshi has no open Fed market")
    except Exception as error:
        gaps.append(f"Fed odds: Kalshi failed ({type(error).__name__})")
    show(rows, gaps)


def history(a):
    t = a.ticker.upper()
    calls = [c for c in ratings.load() if c["ticker"] == t] + ratings.old_calls(t)
    rows, m = [], Market([t])
    for c in calls:
        f = ratings.follow(c, m.total[t], m.total["SPY"])
        if f:
            rows.append(Row(t, f"Since {c['rating']} on {c['date']}, vs SPY", f["excess"], "%", "derived", f["to"], f"from {f['from']}; price itself {f['move']:+.1%}; worst point against the call {f['against']:+.1%}"))
    show(rows, m.gaps)
    for c in calls:
        print(f"\n{c['date']} {c['rating']}: {c['thesis']}" + (f"\nWrong if: {c['wrong_if']}" if c.get("wrong_if") else "\n(From TradingAgents, no fixed horizon)") + (f"\nLesson: {c['lesson']}" if c.get("lesson") else ""))
    state = ROOT / "data/fund/state.json"
    for e in json.loads(state.read_text()).get("log", []) if state.exists() else []:
        if e["ticker"] == t:
            print(f"\n{e['date']} rules fund, {e['agent']}: {e['signal']}. {e['thesis']}" + (f" Result {e['move']:+.1%}." if "move" in e else ""))
    for f in sorted((ROOT / "notes/Research").rglob("*.md")):
        if re.search(rf"\b{re.escape(t)}\b", f.stem + f.read_text()):
            print(f"\nEarlier note: {f.relative_to(ROOT)}")
    others = [c for c in ratings.load() if c.get("lesson") and c["ticker"] != t][-5:]
    print("\nLessons from other calls:" if others else "\nNo lessons from other calls yet.")
    for c in others:
        print(f"- {c['ticker']} {c['date']}: {c['lesson']}")
    if not calls:
        print(f"No earlier rating of {t}.")


def rate(a):
    ratings.add(a.ticker.upper(), a.rating, a.days, a.why, a.wrong_if)
    ratings.write_note(ratings.load())
    print("Recorded. It can't be changed; it is graded when the horizon ends.")


def grade(a):
    tickers = {c["ticker"] for c in ratings.load() if "excess" not in c}
    calls = ratings.load()
    if tickers:
        m = Market(tickers)
        calls = ratings.grade(m.total, m.total["SPY"])
    ratings.write_note(calls)
    waiting = [c["ticker"] for c in calls if "excess" in c and "lesson" not in c]
    print(f"{len(calls)} ratings, {sum('excess' in c for c in calls)} graded." + (f" Waiting for a lesson: {', '.join(waiting)}." if waiting else ""))


def lesson(a):
    ratings.lesson(a.ticker.upper(), a.text)
    ratings.write_note(ratings.load())


def unsupported(text, shown):
    """Figures in `text` ($, % or x) that match nothing a tool printed, allowing for rounding."""
    figure = re.compile(r"(\$)?([+-]?\d[\d,]*(?:\.\d+)?)\s?(%|x\b|[BT]\b)?")
    def read(s):
        for m in figure.finditer(s):
            if m[1] or m[3]:
                number = m[2].replace(",", "").lstrip("+-")
                yield m[0].strip(), "$" if m[1] else m[3], float(number) * {"T": 1000}.get(m[3], 1), len(number.partition(".")[2]) - (3 if m[3] == "T" else 0)
    known = [(unit, value) for s in shown for _, unit, value, _ in read(s)]
    return [raw for raw, unit, value, places in read(text)
            if not any(u == unit and abs(v - value) <= 0.5 * 10 ** -places + 0.051 * (places < 1) + 1e-9 for u, v in known)]


def check(a):
    path = ROOT / a.note
    shown = []
    for f in sorted(STORE.glob("evidence-*.jsonl"))[-5:]:
        shown += [f"{r['shown']} {r['how']}" for r in map(json.loads, f.read_text().splitlines())]
    bad = [(i, u) for i, line in enumerate(path.read_text().splitlines(), 1) if (u := unsupported(line, shown))]
    for i, u in bad:
        print(f"line {i}: {', '.join(u)}")
    print(f"{sum(len(u) for _, u in bad)} figures match nothing the tools printed. Source them, show the arithmetic, or remove them." if bad
          else "Every figure matches something a tool printed. This can't tell whether it is attached to the right name or date.")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="command", required=True)
    for name in ("history", "stock", "earnings"):
        s.add_parser(name).add_argument("ticker")
    x = s.add_parser("peers"); x.add_argument("ticker"); x.add_argument("peers", nargs="+")
    x = s.add_parser("dcf"); x.add_argument("ticker")
    x.add_argument("--growth", type=float, required=True); x.add_argument("--discount", type=float, required=True); x.add_argument("--forever", type=float, default=0.03)
    x = s.add_parser("filing"); x.add_argument("ticker"); x.add_argument("form"); x.add_argument("section"); x.add_argument("--limit", type=int, default=15000)
    s.add_parser("portfolio").add_argument("holdings", nargs="+")
    s.add_parser("macro"); s.add_parser("grade")
    x = s.add_parser("rate"); x.add_argument("ticker"); x.add_argument("rating", choices=list(ratings.SIDE))
    x.add_argument("--days", type=int, required=True, choices=range(5, 757), metavar="5-756"); x.add_argument("--why", required=True); x.add_argument("--wrong-if", required=True)
    x = s.add_parser("lesson"); x.add_argument("ticker"); x.add_argument("text")
    s.add_parser("check").add_argument("note")
    a = p.parse_args()
    globals()[a.command](a)


if __name__ == "__main__":
    main()
