"""Ratings: one open call per ticker, never edited, graded when its time is up."""
import json
import os
import re
from datetime import date
from pathlib import Path

from .sources import ROOT, STORE

FILE = STORE / "ratings.json"
SIDE = {"Buy": 1, "Overweight": 1, "Hold": 0, "Underweight": -1, "Sell": -1}
HOLD_BAND = 0.05
OLD_LOG = Path.home() / ".tradingagents" / "memory" / "trading_memory.md"


def load():
    return json.loads(FILE.read_text()) if FILE.exists() else []


def save(calls):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    new = FILE.with_suffix(".tmp")
    new.write_text(json.dumps(calls, indent=2))
    os.replace(new, FILE)


def add(ticker, rating, days, thesis, wrong_if, today=None):
    calls = load()
    if any(c["ticker"] == ticker and "excess" not in c for c in calls):
        raise SystemExit(f"{ticker} already has an open rating. It stays as written until its horizon ends.")
    calls.append({"ticker": ticker, "date": str(today or date.today()), "rating": rating, "days": days, "thesis": thesis, "wrong_if": wrong_if})
    save(calls)


def old_calls(ticker):
    """Calls TradingAgents made before this log existed. Read only; they had no fixed horizon."""
    if not OLD_LOG.exists():
        return []
    out = []
    for block in OLD_LOG.read_text().split("<!-- ENTRY_END -->"):
        head = re.search(r"^\[(\S+) \| (\S+) \| ([^|]+?) \|", block, re.M)
        if head and head[2] == ticker:
            thesis = re.search(r"\*\*Executive Summary\*\*: (.+)", block)
            out.append({"ticker": ticker, "date": head[1], "rating": head[3], "thesis": thesis[1] if thesis else ""})
    return out


def follow(call, total, market):
    """What happened since: measured from the first close after the call, against SPY, dividends included."""
    after = total[total.index.date > date.fromisoformat(call["date"])]
    if len(after) < 2:
        return None
    days = call.get("days") or len(after) - 1
    after = after.iloc[:days + 1]
    spy = market.reindex(after.index).ffill()
    excess = (after / after.iloc[0]) - (spy / spy.iloc[0])
    side = SIDE.get(call["rating"], 0)
    return {"from": str(after.index[0].date()), "to": str(after.index[-1].date()), "move": float(after.iloc[-1] / after.iloc[0] - 1),
            "excess": float(excess.iloc[-1]), "against": float(min((excess * side).min(), 0)) if side else float(-excess.abs().max()),
            "done": len(after) == days + 1 and bool(call.get("days"))}


def grade(totals, market):
    """Fills in calls whose horizon has ended. A Buy is right if it beat SPY, a Sell if it trailed, a Hold if within 5%."""
    calls = load()
    for c in calls:
        if "excess" in c or c["ticker"] not in totals:
            continue
        f = follow(c, totals[c["ticker"]], market)
        if f and f["done"]:
            side = SIDE[c["rating"]]
            c.update(f, right=bool(side * f["excess"] > 0 if side else abs(f["excess"]) <= HOLD_BAND))
    save(calls)
    return calls


def lesson(ticker, text):
    calls = load()
    done = [c for c in calls if c["ticker"] == ticker and "excess" in c and "lesson" not in c]
    if not done:
        raise SystemExit(f"{ticker} has no finished rating waiting for a lesson.")
    done[-1]["lesson"] = text
    save(calls)


def write_note(calls):
    lines = ["# Ratings", "", "Written once and never changed. Graded against SPY when the horizon ends.", "",
             "| Date | Ticker | Rating | Trading days | Why | Wrong if | Result vs SPY | Lesson |", "|---|---|---|---|---|---|---|---|"]
    for c in calls:
        result = f"{c['excess']:+.1%}, {'right' if c['right'] else 'wrong'}" if "excess" in c else "open"
        lines.append("| " + " | ".join(str(x).replace("|", "/").replace("\n", " ") for x in
                     (c["date"], c["ticker"], c["rating"], c["days"], c["thesis"], c["wrong_if"], result, c.get("lesson", ""))) + " |")
    done = [c for c in calls if "excess" in c]
    lines += ["", f"Right: {sum(c['right'] for c in done)} of {len(done)}." + (" Too few to mean anything yet; 30 is a sensible minimum." if len(done) < 30 else "")]
    (ROOT / "notes" / "Ratings.md").write_text("\n".join(lines) + "\n")
