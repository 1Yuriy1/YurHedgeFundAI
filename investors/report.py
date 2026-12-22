"""Obsidian notes: the investors fund, what the SEC filings say, and how the funds compare with SPY."""
import json

from hedge_fund.paper.deployed import load_deployed
from hedge_fund.paper.ledger import Ledger

START_CASH = 100_000


def table(head, rows):
    clean = [[str(x).replace("|", "/").replace("\n", " ") for x in row] for row in rows]
    return "\n".join("| " + " | ".join(r) + " |" for r in [head, ["---"] * len(head), *clean])


def percent(value, sign=False):
    return "n/a" if value is None else f"{value:{'+' if sign else ''}.0%}"


def drop(values):
    peak = worst = values[0]
    worst = 0.0
    for v in values:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return worst


def compare(root, records, spy):
    """Paper accounts, each against SPY from the close before its own first trade could fill."""
    rows = []
    for name, file in (("Rules fund", "state.json"), ("Managed fund", "managed.json")):
        state = root / "data" / "fund" / file
        if not state.exists():
            continue
        book = json.loads(state.read_text())["book"]
        curve = book["curve"]
        if not curve:
            rows.append([name, f"${book['cash']:,.0f}", "pending", "n/a", "n/a", "—", "—"])
            continue
        before = max((d for d in spy if d < curve[0][0]), default=None)
        last = curve[-1][0]
        benchmark = f"{spy[last] / spy[before] - 1:+.1%}" if before and last in spy else "n/a"
        rows.append([name, f"${curve[-1][1]:,.0f}", f"{curve[-1][1] / START_CASH - 1:+.1%}",
                     benchmark, f"{drop([START_CASH, *(v for _, v in curve)]):.1%}", curve[0][0], last])
    if records:
        rows.append(["Investors fund", f"${records[-1].nav:,.0f}", f"{records[-1].nav / START_CASH - 1:+.1%}",
                     f"{records[-1].benchmark_close / records[0].benchmark_close - 1:+.1%}", f"{drop([r.nav for r in records]):.1%}",
                     records[0].session, records[-1].session])
    return table(["Account", "Value", "Return", "SPY, same days", "Worst drop", "From", "To"], rows) if rows else "No finished trading days yet."


def write(root, folder, data):
    notes = root / "notes" / "Fund"
    notes.mkdir(parents=True, exist_ok=True)
    ledger, deployed = Ledger(folder), load_deployed(folder)
    records = ledger.records()
    spy = {p.time: p.close for p in data.prices.get("SPY", [])}
    write_comparison(root, records, spy)
    if not records:
        return
    last = records[-1]
    lines = ["# Investors fund", "", f"Paper account after {last.session}: **${last.nav:,.0f}** ({last.nav / START_CASH - 1:+.1%}), cash ${last.cash:,.0f}. "
             "Built on [ai-hedge-fund](https://github.com/virattt/ai-hedge-fund). The agents imitate public writing; the real people have no part in it.", ""]
    if halted := ledger.halted():
        lines += [f"**Halted:** {halted}", ""]
    lines += ["## Holdings", table(["Ticker", "Shares", "Value", "Share of account"], [
        [t, s, f"${s * last.marks[t]:,.0f}", percent(s * last.marks[t] / last.nav)] for t, s in last.positions.items()]) if last.positions else "None yet.", ""]
    decided = next((r for r in reversed(records) if r.decision and any(s.signals for s in r.decision.strategies)), None)
    if decided:
        d = decided.decision
        views = {}
        for strategy in d.strategies:
            for s in strategy.signals:
                views.setdefault(s.ticker, {})[s.model_name] = s
        order = sorted(views, key=lambda t: -d.final_weights.get(t, 0))
        agents = list(dict.fromkeys(m.name for s in deployed.spec.strategies for m in s.models))
        lines += [f"## Latest weekly decision ({decided.session})", "From -100 (sell) to +100 (buy). It trades at the next session's close.", "",
                  table(["Ticker", "Target", *(a.title() for a in agents)],
                        [[t, percent(d.final_weights.get(t, 0)), *("no view" if views[t][a].metadata.get("abstained") else f"{views[t][a].value * 100:+.0f}" for a in agents)]
                         for t in order]), "", "## Why", ""]
        for t in order:
            lines += [f"### {t}", *(f"- **{a.title()}:** {views[t][a].reasoning}" for a in agents), ""]
    (notes / "Investors.md").write_text("\n".join(lines) + "\n")
    if data.facts:
        rows = []
        for t in deployed.universe:
            if m := data.get_financial_metrics(t, last.session, limit=1):
                m = m[0]
                rows.append([t, m.report_period, f"[filed {m.filing_date}]({data.filing_url(t, m.report_period)})", percent(m.revenue_growth, True),
                             percent(m.gross_margin), percent(m.net_margin), percent(m.return_on_equity),
                             "n/a" if m.debt_to_equity is None else f"{m.debt_to_equity:.2f}",
                             "n/a" if m.price_to_earnings_ratio is None else f"{m.price_to_earnings_ratio:.0f}"])
        (notes / "SEC findings.md").write_text("\n".join([
            "# SEC findings", "", f"The newest 10-Q or 10-K for each company as of {last.session}, read with edgartools. Money figures cover the last 12 months. "
            "P/E uses the share price on the filing date.", "",
            table(["Ticker", "Period end", "Source", "Sales growth", "Gross margin", "Net margin", "Return on equity", "Debt / equity", "P/E"], rows)]) + "\n")


def write_comparison(root, records, spy):
    notes = root / "notes" / "Fund"
    (notes / "Compare.md").write_text("\n".join([
        "# Which fund is better?", "", compare(root, records, spy), "",
        "- [[Dashboard|Rules fund]]: price trend, economy, company numbers and news, combined by fixed rules. 28 funds and stocks.",
        "- [[Investors]]: AI agents in the style of Graham, Buffett, Munger, Lynch and Druckenmiller, reading SEC filings. 12 stocks.", "",
        "- [[Managed]] blends the two strategies at entry using matched performance, subject to risk limits.", "",
        "All are paper only and count dividends. The investors fund records each day on the following evening.",
        "Give it at least 6 months before trusting the difference."]) + "\n")
