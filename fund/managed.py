"""Third paper account. Blend next-session intentions and apply shared entry limits."""
import json
from datetime import date, timedelta

from hedge_fund.paper.ledger import Ledger

from investors.report import write_comparison

from . import config as c, data, desks, report
from .book import Book
from .allocation import allocate
from .run import catch_up, decided_on, load

STATE = c.STATE.with_name("managed.json")


def targets(rules, weights, rules_share=.5):
    if not 0 <= rules_share <= 1:
        raise ValueError("Invalid strategy allocation")
    nav = rules.cash + sum(p["shares"] * p["last"] for p in rules.positions.values())
    planned = {t: p["shares"] * p["last"] / nav for t, p in rules.positions.items()}
    for order in rules.orders:
        t = order["ticker"]
        if order["side"] == "sell":
            planned.pop(t, None)
        else:
            planned[t] = order["dollars"] / nav
    for sleeve in (planned, weights):
        if sum(sleeve.values()) > 1.000001 or any(t not in c.UNIVERSE or not 0 <= w <= 1 for t, w in sleeve.items()):
            raise ValueError("Invalid long-only strategy weights")
    blend = {t: rules_share * planned.get(t, 0) + (1 - rules_share) * weights.get(t, 0) for t in sorted(planned.keys() | weights.keys())}
    for t in rules.red_flags:
        blend[t] = 0
    return blend


def main():
    c.require_running()
    rules, _, day = load()
    if not day:
        raise SystemExit("Waiting for the rules account")
    previous = json.loads(STATE.read_text()) if STATE.exists() else None
    if previous and previous["day"] >= day:
        return print(f"Managed account already recorded through {previous['day']}")
    ledger = Ledger(c.ROOT / "data/investors/investors")
    records = ledger.records()
    decision = next((r for r in reversed(records) if r.decision and any(s.signals for s in r.decision.strategies)), None)
    if not decision or ledger.halted() or rules.halted:
        raise SystemExit("Managed account paused. Check strategy decisions and halts.")
    start = date.fromisoformat(previous["book"]["curve"][0][0] if previous and previous["book"]["curve"] else day) - timedelta(days=500)
    raw, adj, dividends, splits = data.prices(list(c.UNIVERSE), start.isoformat())
    days = raw["Close"].index
    if str(days[-1].date()) != day or records[-1].session not in {str(d.date()) for d in days[-2:]}:
        raise SystemExit("Managed account paused. Price and account dates disagree.")
    book = Book(**previous["book"]) if previous else Book()
    if previous:
        catch_up(book, raw, dividends, splits, previous["day"])
    last_share = (previous or {}).get("allocation", {}).get("rules", .5)
    drawdown = 1 - book.curve[-1][1] / book.peak if book.curve else 0
    mix = allocate(rules.curve, records, adj["Close"], last_share, drawdown)
    investor = decision.decision.final_weights
    weights = targets(rules, investor, mix["rules"])
    entry = {t: w * mix["scale"] for t, w in weights.items()}
    volume = raw["DollarVolume"].tail(20).mean(skipna=False)
    features = desks.features(adj["Close"], adj["High"], adj["Low"])
    corr = adj["Close"].pct_change(fill_method=None).tail(120).corr(min_periods=61)
    scores = {t: {"score": w, "led_by": "strategy blend"} for t, w in weights.items()}
    for t in book.positions:
        scores.setdefault(t, {"score": 0})
    rising = {t for t, trend in features["trend"].iloc[-1].items() if trend > 0}
    refused = book.plan(scores, features["atr"].iloc[-1], {}, lambda a, b: corr.at[a, b],
                        rising, decided_on(), targets=entry, volume=volume)
    for order in book.orders:
        if order["side"] == "buy":
            t = order["ticker"]
            order["investor_share"] = mix["investors"] * investor.get(t, 0) / weights[t]
    rows = [[t, "0%", "SEC red flag"] for t in rules.red_flags]
    rows += [[t, f"{w:.2%}", refused.get(t, "")] for t, w in weights.items() if w]
    lines = ["# Managed paper account", "", f"Rules {day} · Investor decision {decision.session}",
             f"Rules {mix['rules']:.0%} · Investors {mix['investors']:.0%} · {mix['sessions']} matched returns",
             f"{mix['reason']} · Rules candidate {mix['candidate']:.0%}",
             f"{mix['regime']} · new entry multiplier {mix['scale']:.0%}",
             report.account(book, adj["Close"]["SPY"]), "", "## Holdings", report.holdings(book),
             "", "## Proposed weights at entry", report.table(["Ticker", "Blend", "Entry blocked"], rows),
             "", "## Pending paper orders", *[f"- {o['side']} {o['ticker']} after {o['after']} · {o['why']}" for o in book.orders]]
    c.BRIEFS.mkdir(parents=True, exist_ok=True)
    (c.BRIEFS / "Managed.md").write_text("\n".join(lines) + "\n")
    fresh = STATE.with_suffix(".new")
    fresh.write_text(json.dumps({"day": day, "book": book.to_dict(), "weights": weights,
                                 "decision": decision.session, "refused": refused, "allocation": mix}, allow_nan=False))
    c.require_running()
    fresh.replace(STATE)
    write_comparison(c.ROOT, records, {str(d.date()): v for d, v in adj["Close"]["SPY"].items()})
    print(f"Managed account {day}, {len(book.positions)} holdings, {len(book.orders)} pending orders")


if __name__ == "__main__":
    main()
