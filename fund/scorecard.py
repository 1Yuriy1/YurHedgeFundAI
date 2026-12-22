"""Score observed forecasts without inferring recommendations from analyst prose."""
import json
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config as c, grade
from .ladder import DIRECTION


def today():
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def forecast(text):
    parts = text.strip().splitlines()[-1].split() if text.strip() else []
    if len(parts) == 3 and parts[0] == "CALL" and parts[1] in c.UNIVERSE and parts[2] in ("bullish", "bearish"):
        return parts[1], parts[2]
    return None


def track(records, close):
    file = c.STATE.with_name("forecasts.json")
    state = json.loads(file.read_text()) if file.exists() else {"calls": [], "seen": []}
    calls = state["calls"]
    grade.grade(calls, close)
    active = {(r["agent"], r["ticker"]) for r in calls if "hit" not in r}

    def add(agent, ticker, signal, day, source):
        if (agent, ticker) not in active:
            calls.append(dict(agent=agent, ticker=ticker, signal=signal, date=day, source=source))
            active.add((agent, ticker))

    decision = next((r for r in reversed(records) if r.decision and any(s.signals for s in r.decision.strategies)), None)
    if decision and decision.session not in state["seen"]:
        for strategy in decision.decision.strategies:
            for s in strategy.signals:
                if s.value and not s.metadata.get("abstained") and s.ticker in c.UNIVERSE:
                    add("Investor / " + s.model_name, s.ticker, "bullish" if s.value > 0 else "bearish",
                        today(), decision.session)
        state["seen"].append(decision.session)
    for file_review in sorted(c.STATE.parent.glob("review-*.json")):
        if file_review.name in state["seen"]:
            continue
        review = json.loads(file_review.read_text())
        for key, opinion in review["opinions"].items():
            if call := forecast(opinion):
                add("Committee / " + key, *call, review["observed"], file_review.name)
        state["seen"].append(file_review.name)
    temp = file.with_suffix(".new")
    temp.write_text(json.dumps(state, allow_nan=False))
    temp.replace(file)
    return calls


def leaderboard(calls):
    grouped = defaultdict(list)
    for row in calls:
        grouped[row["agent"]].append(row)
    for agent, rows in sorted(grouped.items()):
        scored = [r for r in rows if "hit" in r]
        n = len(scored)
        hits = sum(r["hit"] for r in scored)
        edge = sum(DIRECTION[r["signal"]] * r["move"] for r in scored)
        yield [agent, len(rows) - n, n, f"{hits/n:.1%}" if n else "—", f"{edge/n:+.2%}" if n else "—",
               "early" if n < c.MIN_GRADES else "review"]
