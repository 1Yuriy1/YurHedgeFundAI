# Maus paper fund

Run three local paper accounts and ask MausBot to explain the decisions. There is no brokerage execution path.

| Account | Decision | Simulated fill |
| --- | --- | --- |
| Rules | Daily technical, macro, financial, SEC and news signals using the [YurHedgeFundAI scoring ladder](https://github.com/1Yuriy1/YurHedgeFundAI/blob/25767b5/core/scoring.py) | Next eligible open |
| Investors | Five Claude investor personas across value and growth using the aiHF ledger | Next session's close after a decision |
| Managed | Evidence-gated blend of Rules planned holdings and the latest Investors target weights | Next eligible open |

Managed is a separate experiment. It combines duplicate names, leaves unused allocations in cash, vetoes SEC red flags identified by Rules, requires an upward trend for entry and applies position, correlation and stop-risk limits. The blend sizes new entries. Existing positions drift until a stop or a zero target. It does not continuously rebalance. Both sources must run successfully for the daily script to advance Managed. A paused run can catch up skipped sessions later.

## Run locally

Use Python 3.12, uv and the Claude CLI with an active login. The CLI receives news and financial data for analysis. The investor engine can make many model calls on first use.

1. Run `uv sync --locked` and `scripts/check.sh`. Checks use synthetic data, including deliberate model outages.
2. If missing, copy `.env.example` to `.env` and set your EDGAR identity. Never share this file.
3. Run `scripts/fund_daily.sh` from this checkout. Inspect `notes/Fund/Compare.md` and each account's report. Investors records completed sessions on a delay. On a fresh install Managed waits for the first investor decision.
4. On macOS use `scripts/fund_schedule.sh status` to check the weekday 6:30 pm local job. Use `on` once to install it or `off` to remove it. Keep the checkout in place. Logs go to `data/fund/run.log`. Use one scheduler and avoid concurrent runs.

## Use with OpenMausBot

Import and enable [paper-fund](skills/paper-fund/SKILL.md) for a local bot with access to the checkout. The skill expects `~/Developer/StockTrading` by default. Tell the bot if you use another path.

Try “Give me the paper fund brief. Where do the strategies disagree and what would invalidate the largest idea?” or “Refresh the paper accounts and show me blocked entries.”

The bot synthesizes the reports. Python owns sizing, accounting and execution. Keep `data/`, `notes/` and `.env` private and backed up separately. The deployed investor mandate lives in the local ledger folder. Editing the template does not change an existing account.

## Research

- `uv run --locked -m research.tools stock MSFT` gathers evidence.
- `uv run --locked -m research.tools portfolio managed` estimates historical exposure at current weights once invested.
- `uv run --locked -m fund.backtest` compares ETF technical and macro variants with SPY. It excludes stock picking, news and the AI investors.

Opening risk checks use available opening prices and modeled entry costs. Gaps, missing data and changes after entry can exceed planned losses. Returns from different windows are not comparable. There is no live feed, institutional reconciliation or evidence of profitability here.

## Investment committee

Enable [fund-committee](skills/fund-committee/SKILL.md) in OpenMausBot alongside paper-fund. Ask “Convene the investment committee” or “Have the risk analyst challenge the managed account.” Run the daily paper accounts first.

- `uv run --locked -m fund.committee` requests 13 separate tool-free Claude reviews. It sends account summaries, proposed paper orders, limits and relevant research to the configured Claude login. A successful review writes `notes/Fund/Committee-YYYY-MM-DD.md` for the Rules session. Repeating the full review replaces that session's report.
- `uv run --locked -m fund.committee events` runs one role without peer input and prints the result. Use `--help` for all keys.

The quant, fundamental, technical, macro, sentiment, event-driven, short-selling, performance and research science roles review evidence independently. The portfolio manager sees their work. Risk and compliance separately challenge the proposal before the CIO responds. A failed review withholds the committee conclusion.

Reviews run on demand and on Friday market sessions, consuming Claude usage. The macro analyst fetches economic readings. Events scans the configured stocks for earnings dates, headlines and corporate filings. The scientist runs the implemented ETF variants, including a daily dual-trend entry filter. New hypotheses require a separate test before any claim of performance. The workflow never executes model-generated code or trades, takes short positions, changes account rules or certifies compliance.

## End-of-day operations

`scripts/fund_daily.sh` runs both sources, Managed, monitoring and the scheduled committee check under one local process lock. A failed source blocks downstream steps. The committee runs after a Friday session, once per successful archived session. A Friday market holiday has no separate meeting. The existing macOS schedule runs at 6:30 pm local time. No additional scheduler is needed. Friday meetings make up to 13 separate Claude reviews plus data requests and an ETF backtest. The Mac needs to be available.

Open `notes/Fund/Portfolio.html` locally. `Risk.md` and `Scorecard.md` provide the same review to MausBot. Run `uv run --locked -m fund.monitor` to refresh them from saved accounts. This may download history, update the analyst log and save a daily snapshot. The first review snapshot per session is retained under `data/fund/reviews/`.

To freeze paper processing, create `data/fund/PAUSED` with `mkdir -p data/fund && touch data/fund/PAUSED`. The daily runner and individual engines check the file at processing boundaries. A step already in progress can finish. Pending orders remain on file. Only the operator should remove it after reviewing the outstanding orders. Resuming can replay skipped sessions. The separate drawdown halts stay in force.

### Allocation and risk

Managed defaults to 50/50. After 63 consecutive matched daily returns the candidate maximizes mean daily return minus three times daily variance across 35% to 65% Rules weights in five-point increments. Candidate movements are capped at five points from the prior allocation. A rolling comparison needs 128 consecutive matched NAV observations. It uses 63 forward returns, next-close changes and both legs of switching costs. Adaptive weights can affect new entries only if simulated terminal value beats fixed and worst drawdown is no deeper. Otherwise the default applies. This comparison rebalances hypothetical strategy portfolios. Managed itself only sizes entries. The committee cannot override the gate.

Managed halves new sizes at 10% drawdown or when SPY is below its 200-session average with annualized 21-session volatility above 25%. It limits directly tagged sectors to 30% at entry and new orders to 1% of trailing 20-session average dollar volume. Broad ETF holdings are not decomposed. Opening prices, stops, cash and entry fees can reduce fills further. Limits are simulation assumptions, not calibrated execution forecasts.

The dashboard separates holdings from proposed positions. Historical stress uses adjusted closes on September 12 to November 20, 2008, February 19 to March 23, 2020 and January 3 to October 12, 2022. Gaps indicate missing history. The 21-session Monte Carlo resamples 5,000 paths from up to 252 recent daily portfolio returns, requiring 126 shared days. It holds weights fixed, assumes independent days and excludes stops and trading costs. These scenarios cannot bound actual losses.

### Evaluation

The investor scorecard starts with the latest observed decision. A full committee meeting can submit one optional directional forecast per role. Only the first successful full review is archived for scoring. The next monitor pass reads those calls. No opinion is inferred from prose. Each agent can have one outstanding call per ticker. Grading begins at the first close after observation, over 21 trading sessions. Equity results use excess returns over SPY, except SPY itself. Other assets use absolute returns. Fewer than 30 grades are marked early. These measures do not control orders.

Managed P&L uses the strategy shares saved at entry, sums open marks and realized trades including dividends and fees, and checks the total against account NAV. Positions and orders predating tracking are reported separately. The ETF walk-forward output from `uv run --locked -m fund.backtest` tests allocation between full and dual-trend rules. It cannot establish performance for the AI accounts.
