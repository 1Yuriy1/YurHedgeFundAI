"""Every setting the paper fund uses. Change values here, nowhere else."""
from pathlib import Path

ROOT = Path(__file__).parent.parent
STATE = ROOT / "data" / "fund" / "state.json"
BRIEFS = ROOT / "notes" / "Fund"

# Asset class decides who may vote: the macro desk only speaks about "equity".
FUNDS = {
    "SPY": "equity", "QQQ": "equity", "IWM": "equity", "EFA": "equity", "EEM": "equity",
    "XLK": "equity", "XLF": "equity", "XLE": "equity", "XLV": "equity", "XLI": "equity",
    "XLP": "equity", "XLU": "equity", "XLY": "equity",
    "TLT": "bond", "IEF": "bond", "GLD": "gold",
}
# Never backtested: today's winners would make any past test look good.
STOCKS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "JPM", "LLY", "XOM", "COST", "INTC"]
UNIVERSE = {**FUNDS, **{t: "equity" for t in STOCKS}}
BENCHMARK = "SPY"

START_CASH = 100_000.0
COST = 0.0005            # per trade, same as the other backtests here
ENTER, EXIT = 0.15, 0.0  # buy at or above ENTER, sell at or below EXIT, else hold
RISK_PER_TRADE = 0.01    # notes/Rules.md
STOP_ATR = 4.0           # stop distance in average daily ranges
MAX_POSITION = 0.20
MAX_OPEN_RISK = 0.06     # sum of what every stop would lose
MAX_CORRELATION = 0.90   # skip a buy that moves like something already held
HALT_DRAWDOWN = 0.20     # stop new buys after this fall from the peak, until `resume`

GRADE_AFTER = 21         # trading days before a call is graded
MIN_GRADES = 30          # calls needed before a desk's track record changes its weight

FRED = {"vix": "VIXCLS", "credit": "BAA10Y", "curve": "T10Y2Y"}
NEWS_MODEL = "claude-sonnet-5-6"

ALLOCATION_WINDOW = 63
MAX_TILT = 0.15
MAX_SHIFT = 0.05
REVIEW_WEEKDAY = 4  # Friday


def require_running():
    if (ROOT / "data/fund/PAUSED").exists():
        raise SystemExit("Paper processing paused. Review data/fund/PAUSED before restarting.")


SECTORS = {
    "Technology": ("AAPL", "MSFT", "NVDA", "AVGO", "INTC", "XLK"),
    "Communication": ("GOOGL", "META"),
    "Discretionary": ("AMZN", "XLY"),
    "Financials": ("JPM", "XLF"),
    "Health": ("LLY", "XLV"),
    "Energy": ("XOM", "XLE"),
    "Staples": ("COST", "XLP"),
    "Industrials": ("XLI",),
    "Utilities": ("XLU",),
}
SECTOR = {ticker: sector for sector, tickers in SECTORS.items() for ticker in tickers}
MAX_DIRECT_SECTOR = .30
MAX_VOLUME_SHARE = .01
