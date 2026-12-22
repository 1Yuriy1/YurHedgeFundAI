"""The arithmetic. No downloads here. Every function returns None when there isn't enough history."""
from math import sqrt
from statistics import median

import numpy as np

YEAR = 252  # trading days
WINDOWS = {"1 month": 21, "3 months": 63, "6 months": 126, "1 year": 252, "3 years": 756, "5 years": 1260}


def window_return(prices, days):
    return None if len(prices) <= days else float(prices.iloc[-1] / prices.iloc[-1 - days] - 1)


def volatility(total, days=YEAR):
    r = total.pct_change().dropna().iloc[-days:]
    return None if len(r) < days else float(r.std() * sqrt(YEAR))


def drawdown(total, days):
    """Worst fall from a high: size, the high's date, the low's date, and when the high was regained (None if not yet)."""
    if len(total) <= days:
        return None
    t = total.iloc[-days - 1:]
    fall = t / t.cummax() - 1
    low = fall.idxmin()
    high = t[:low].idxmax()
    back = t[low:][t[low:] >= t[high]]
    return {"size": float(fall.min()), "high": high.date(), "low": low.date(), "recovered": back.index[0].date() if len(back) else None}


def value_at_risk(total, days=2 * YEAR):
    """The daily loss that was exceeded on 5% of past days."""
    r = total.pct_change().dropna().iloc[-days:]
    return None if len(r) < days else float(-np.percentile(r, 5))


def ratios(total, riskfree, days):
    """Sharpe, Sortino and Calmar. riskfree: one yearly rate for the whole window."""
    r = total.pct_change().dropna().iloc[-days:]
    if len(r) < days:
        return None
    extra = r - riskfree / YEAR
    down = sqrt((np.minimum(extra, 0) ** 2).mean())
    yearly = float(total.iloc[-1] / total.iloc[-days - 1]) ** (YEAR / days) - 1
    worst = drawdown(total, days)["size"]
    return {"sharpe": float(extra.mean() / extra.std() * sqrt(YEAR)) if extra.std() else None,
            "sortino": float(extra.mean() / down * sqrt(YEAR)) if down else None,
            "calmar": yearly / -worst if worst else None, "yearly": yearly}


def beta(total, market, days=2 * YEAR):
    """Slope of daily returns on the market's, and its standard error."""
    both = np.array([total.pct_change(), market.reindex(total.index).pct_change()])
    both = both[:, ~np.isnan(both).any(axis=0)][:, -days:]
    if both.shape[1] < days:
        return None
    y, x = both
    dx = x - x.mean()
    slope = (dx * y).sum() / (dx ** 2).sum()
    left = y - y.mean() - slope * dx
    return float(slope), float(sqrt((left ** 2).sum() / (days - 2) / (dx ** 2).sum()))


def rsi(prices, days=14):
    if len(prices) < 10 * days:
        return None
    move = prices.diff().dropna()
    up = move.clip(lower=0).ewm(alpha=1 / days, adjust=False).mean().iloc[-1]
    down = (-move.clip(upper=0)).ewm(alpha=1 / days, adjust=False).mean().iloc[-1]
    return float(100 * up / (up + down)) if up + down else None


def next_twelve_months(this_year, next_year, days_left):
    """Mixes two fiscal-year estimates so companies with different year ends can be compared."""
    if this_year is None or next_year is None or days_left is None:
        return None
    share = min(max(days_left / 365, 0), 1)
    return share * this_year + (1 - share) * next_year


def multiple(price, per_share):
    return None if price is None or per_share is None or per_share <= 0 else price / per_share


def peg(forward_pe, growth):
    return None if forward_pe is None or growth is None or growth <= 0 else forward_pe / (growth * 100)


def earnings_flag(eps, history):
    """Is a trailing P/E misleading because this year's earnings are unusual for this company?"""
    if eps is None:
        return "no trailing earnings figure"
    if eps <= 0:
        return "losing money, so it has no P/E"
    usual = [h for h in history if h is not None]
    if len(usual) < 8:
        return None
    normal = median(usual)
    if normal > 0 and eps < 0.5 * normal:
        return f"trough earnings: ${eps:.2f} a share against a usual ${normal:.2f}, which inflates its trailing P/E"
    if normal > 0 and eps > 3 * normal:
        return f"earnings far above its own norm: ${eps:.2f} a share against a usual ${normal:.2f}, which shrinks its trailing P/E"
    return None


def peer_median(values):
    """values: {peer: multiple or None}. Also shows how far the median moves if any single peer is dropped."""
    have = {k: v for k, v in values.items() if v is not None}
    if not have:
        return None
    without = [median([v for k, v in have.items() if k != drop]) for drop in have] if len(have) > 1 else [median(have.values())]
    return {"median": median(have.values()), "low": min(have.values()), "high": max(have.values()), "count": len(have),
            "without_low": min(without), "without_high": max(without)}


def dcf(cash, growth, discount, forever, years=10):
    """Value per share: cash grows at `growth`, fading evenly to `forever` by the last year."""
    if cash is None or cash <= 0 or discount <= forever:
        return None
    value, rate = 0.0, growth
    for year in range(1, years + 1):
        rate = growth + (forever - growth) * (year - 1) / (years - 1)
        cash *= 1 + rate
        value += cash / (1 + discount) ** year
    return value + cash * (1 + forever) / (discount - forever) / (1 + discount) ** years


def growth_priced_in(price, cash, discount, forever):
    """The starting growth rate at which dcf() equals today's price."""
    low, high = -0.5, 2.0
    if cash is None or cash <= 0 or not dcf(cash, low, discount, forever) <= price <= dcf(cash, high, discount, forever):
        return None
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if dcf(cash, middle, discount, forever) < price else (low, middle)
    return middle
