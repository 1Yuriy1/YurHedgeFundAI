"""Runs the investor-agents fund (ai-hedge-fund's engine) on SEC numbers. Paper only.

  uv run python -m investors.run

Each run records every finished trading day it hasn't seen. The agents are asked once a week, and only
about companies with a new filing since they last looked.
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from hedge_fund.fund import Fund, load_spec
from hedge_fund.llm import PromptCache
from hedge_fund.paper.deployed import deploy, load_deployed
from hedge_fund.paper.ledger import Ledger
from hedge_fund.paper.tick import NothingDue, assessment_dates, next_session, tick
from hedge_fund.signals import ALPHA_MODEL_REGISTRY

from fund.config import require_running
from . import report
from .claude import MODEL, ClaudeLogin
from .sec_data import SecData

ROOT = Path(__file__).parent.parent
HOME = ROOT / "data" / "investors"
UNIVERSE = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "JPM", "LLY", "XOM", "COST", "INTC"]


class Postponed(RuntimeError):
    """Something outside was unavailable. Nothing was recorded, so the next run simply tries again."""


def staff(spec, llm, cache):
    return Fund(spec, models={s.name: [ALPHA_MODEL_REGISTRY[m.name](llm=llm, cache=cache, **m.params) for m in s.models]
                              for s in spec.strategies})


def ask_first(fund, universe, days, data):
    """Get every opinion before the engine runs. It reads a failed call as 'no view', which would sell the holding."""
    jobs = [(agent, t, day) for day in days for _, agents in fund.strategies for agent in agents for t in universe]
    for _ in range(2):
        with ThreadPoolExecutor(4) as pool:
            views = list(pool.map(lambda j: j[0].predict(j[1], j[2], data), jobs))
        failed = [(j, v) for j, v in zip(jobs, views)
                  if v.metadata.get("abstained") and not v.metadata["abstain_reason"].startswith("insufficient data")]
        if not failed:
            return
        jobs = [j for j, _ in failed]
    raise Postponed(f"{len(failed)} opinions failed, for example {failed[0][0][1]}: {failed[0][1].metadata['abstain_reason']}")


def advance(folder, data, llm, cache, now=None):
    """Record every session that is due. Returns how many."""
    deployed, ledger, count = load_deployed(folder), Ledger(folder), 0
    fund = staff(deployed.spec, llm, cache)
    names = [*deployed.universe, deployed.spec.benchmark]
    while True:
        state = ledger.replay(deployed.spec.capital)
        if state.halted:
            raise SystemExit(f"The investors fund is halted: {state.halted}")
        due = next_session(data, deployed.spec, state.last_session, now=now)
        if due is None:
            return count
        if missing := [t for t in names if not data.get_prices(t, due, due)]:
            raise Postponed(f"no price on {due} for {', '.join(missing)}")
        if days := assessment_dates(state, due, deployed.spec):
            data.load_facts(deployed.universe)
            ask_first(fund, deployed.universe, days, data)
        try:
            require_running()
            tick(folder, data, build_fund=lambda spec: staff(spec, llm, cache), now=now)
        except NothingDue:
            return count
        count += 1


def main():
    require_running()
    load_dotenv(ROOT / ".env")
    if "@" not in os.getenv("EDGAR_IDENTITY", "") or "example.com" in os.environ["EDGAR_IDENTITY"]:
        sys.exit("Investors fund not run: put your name and email in .env first (see .env.example). The SEC requires this.")
    os.environ["HEDGE_FUND_LLM_MODEL"] = MODEL  # the engine writes this into its records
    folder = HOME / "investors"
    if not folder.exists():
        deploy("investors", load_spec(Path(__file__).parent / "mandate.yaml"), UNIVERSE, root=HOME)
    deployed = load_deployed(folder)
    data = SecData(date.fromisoformat(deployed.created))
    try:
        data.load_prices([*deployed.universe, deployed.spec.benchmark])
        count = advance(folder, data, ClaudeLogin(), PromptCache(HOME / "opinions"))
    except (Postponed, OSError, RuntimeError) as error:
        report.write(ROOT, folder, data)
        sys.exit(f"Investors fund postponed, nothing lost: {error}")
    report.write(ROOT, folder, data)
    print(f"Investors fund: {count} new trading days recorded.")


if __name__ == "__main__":
    main()
