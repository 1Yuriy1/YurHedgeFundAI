<p align="center">
  <img src="docs/pisano-capital.png" width="235" alt="Pisano Capital spiral logo">
</p>

# Pisano Capital

**What will a growing industry need next, who supplies it, and how much growth does the share price already assume?**

Pisano Capital is a paper investing project for MausBot. Three simulated accounts compare systematic signals, AI investor research and a blend of the two. The next research project will look for suppliers and emerging businesses that could benefit from long-term changes.

[Explore the paper funds](https://github.com/1Yuriy1/YurHedgeFundAI/tree/maus-paper-fund#run-locally) · [Investment team](#investment-team) · [Roadmap](#roadmap) · [Original research pipeline](https://github.com/1Yuriy1/YurHedgeFundAI/tree/main#original-research-pipeline)

## Three paper funds

Each account starts with **$100,000 in simulated cash**. The accounts run separately so the same market period can show where their decisions differ. None connects to a broker.

| Fund | What it tests | How it works |
| --- | --- | --- |
| [Rules](https://github.com/1Yuriy1/YurHedgeFundAI/blob/maus-paper-fund/fund/run.py) | Can consistent rules identify attractive entries? | Checks 16 ETFs and 12 stocks daily. Combines trend, macro, company filings, financials and news. Simulates eligible orders at a later open. |
| [Investors](https://github.com/1Yuriy1/YurHedgeFundAI/blob/maus-paper-fund/investors/mandate.yaml) | Where do value and growth investors agree? | Reviews 12 stocks weekly. Graham, Buffett and Munger personas share a 60% value allocation. Lynch and Druckenmiller personas share 40% for growth. Simulated whole-share orders fill at the next session’s close. |
| [Managed](https://github.com/1Yuriy1/YurHedgeFundAI/blob/maus-paper-fund/fund/managed.py) | Does combining the two approaches improve decisions? | Starts with a 50/50 blend of planned positions. Checks trend, filing concerns, sector exposure, liquidity and risk before entry. Unused capital stays in cash. |

**Example.** If Investors targets 8% in a stock and Rules targets zero, the default Managed blend starts at 4%. A failed trend check can reduce a new entry to zero. The dashboard distinguishes proposed weights, pending orders and holdings.

## Investment team

[![Pisano team diagram showing 12 proposed specialists, nine working research roles and four committee roles with separate paper execution](docs/investment-team.svg)](docs/investment-team.svg)

The [committee](https://github.com/1Yuriy1/YurHedgeFundAI/blob/maus-paper-fund/fund/committee.py) runs **13 advisory roles** on demand and on Friday market sessions. Nine analysts review evidence independently. The portfolio manager proposes a plan, risk and compliance challenge it separately, and the CIO can advise or abstain. A missing required review blocks the CIO conclusion. These roles share a model workflow. The five Investors personas belong to a separate strategy.

The **12 proposed roles** in gold would trace changes in technology, policy and spending to suppliers, test competing explanations and revisit predictions as evidence arrives.

## What works today

- **Market discovery.** The [daily scan](https://github.com/1Yuriy1/YurHedgeFundAI/blob/maus-paper-fund/fund/discovery.py) matches Nasdaq Trader listings with FINRA off-exchange share volume. The committee sees up to 25 active non-ETF securities outside Rules. The CSV flags unmatched listings. Discovery alone cannot add a stock to a fund.
- **Company research.** Local tools gather filings through EDGAR, compare peers, model discounted cash flow and record dated research calls. The market-wide scan still ranks by volume alone.
- **Risk and review.** A local dashboard shows holdings, orders, blocked entries, historical shocks and Monte Carlo scenarios. The scorecard follows explicit 21-session forecasts. Managed attributes gains and losses to the two strategies at entry.
- **Validation.** ETF walk-forward tests compare strategy variants after modeled costs. They do not establish returns for the AI portfolios. The operator can pause paper processing across accounts.

## Roadmap

### Pisano Future Fund · proposed fourth paper account

The goal is to investigate opportunities over **one to ten years**. A theme needs a plausible path to profit, a valuation check and evidence that could disprove it. No fourth account is running.

| Example hypothesis | What to measure | What would weaken the case |
| --- | --- | --- |
| Data center expansion could benefit grid equipment suppliers. | Orders, delivery times, production capacity and segment margins. | New supply clears backlogs or higher costs absorb the extra revenue. |
| Demand for offline recovery could benefit records storage or secure printing. | Paid contracts, renewal rates and incremental spending on physical records. | Customers meet continuity needs entirely with digital backups. |

1. **Save and challenge ideas.** Record the original observation, date, sources, investment horizon, counterargument and next review. Retain failed predictions.
2. **Broaden company research.** Add market capitalization, financial and technical screens, short-history IPO checks and growth detection for small business segments in SEC filings.
3. **Identify indirect beneficiaries.** Follow procurement, patents and adoption trends. Map suppliers and alternatives, then verify which companies could earn higher margins.
4. **Test the price.** Use reverse discounted cash flow to estimate implied growth. Compare it with plausible scenarios and test a proposed opportunity score on historical data available at the time.
5. **Evaluate a fourth portfolio.** Run a separate paper ledger, compare it with SPY after costs and publish weekly evidence updates. Verify candidate eligibility and risk limits before expanding the existing mandates.

## Original research pipeline

This default branch contains the original YurHedgeFundAI pipeline. The instructions below run its daily brief. For the three accounts and MausBot integrations, switch to [maus-paper-fund](https://github.com/1Yuriy1/YurHedgeFundAI/tree/maus-paper-fund#run-locally).

A research-first, multi-agent hedge fund intelligence platform. Specialist analyst agents (Macro & Rates, SEC Filings, Fundamentals) research a fixed universe of tickers, an 'opinion ladder' of tiered expertise aggregates their views into a score, and a Portfolio Manager agent publishes a daily, evidence-backed markdown brief.

**Paper-trading only. This system produces research, never trades.**

### Principles
- **Evidence or it doesn't exist.** Every signal must cite at least one URL-backed source; the schema rejects signals without evidence.
- **The opinion ladder decides.** Tiers 1–7 weight agents by expertise; a Tier 3 red flag (restatement, fraud language, going concern) overrides the score to maximum bearish.
- **Free data first.** FRED, SEC EDGAR, and GDELT work with no paid keys. Financial Modeling Prep (250 req/day free) is optional, behind a config flag.

### Original build status
Under construction — Phases 1–2. See docs/build-spec-summary.md for the approved scope. Roadmap: scaffold/CI (in progress) → Signal schema + ladder scorer → FRED/EDGAR/GDELT/FMP connectors → three analyst agents → PM daily brief.

### Architecture
universe (config) -> Macro·T2 (FRED), SEC Filings·T3 (EDGAR), Fundamentals·T4 (FMP) in parallel -> validate (Pydantic) -> opinion-ladder score (core/scoring.py) -> PM brief .md (Opus).

Orchestration: LangGraph (deterministic daily pipeline). Models: Opus 5 (PM), Sonnet 5 (analysts) — model IDs in config, never hardcoded. Storage: Postgres + pgvector (signals, scores, raw payloads), Redis (cache, rate limiting).

### Quickstart

```bash
cp .env.example .env   # add ANTHROPIC_API_KEY, FRED_API_KEY (optional: FMP_API_KEY)
docker compose up -d   # Postgres+pgvector, Redis
pip install -e '.[dev]'
pytest                 # full suite runs offline — fixtures + stub LLM, no keys needed
python -m pipelines.premarket   # run one daily cycle (requires API keys)
```

### Docs
- docs/research-notes.md — cited external facts: model pricing, EDGAR/FRED/GDELT endpoints and rate limits, provider free tiers
- docs/build-spec-summary.md — Phases 1–2 scope, acceptance criteria, CI design

### Source of truth
'YurHedgeFundAI — Master Plan.pdf' (27 agents, opinion ladder, gates, roadmap) plus the Build Spec Blueprint. The scoring rules in core/scoring.py implement the plan's code exactly: TIERS, WEIGHTS, CAP_CONFIDENCE=0.7, DAMPEN=0.25, red-flag override, no-flip past the leader.

---
*Built with [Obvious](https://app.obvious.ai). Human author: Yuriy Deyneka.*
