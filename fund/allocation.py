"""Optimize the two paper sleeves using prior matched returns only."""
import numpy as np
import pandas as pd

from . import config as c


def allocate(curve, records, close, previous, drawdown):
    nav = pd.DataFrame({"rules": dict(curve), "investors": {r.session: r.nav for r in records}})
    nav = nav.reindex(close.index.strftime("%Y-%m-%d"))
    # Use consecutive sessions only. A missing account day restarts the comparison.
    nav = nav.loc[:records[-1].session]
    gaps = nav.isna().any(axis=1)
    if gaps.any():
        nav = nav.loc[gaps[gaps].index[-1]:].iloc[1:]
    returns = nav.pct_change(fill_method=None).iloc[1:]
    candidate = select(returns.tail(c.ALLOCATION_WINDOW).values, previous)
    weight, reason = .5, "Collecting matched sessions"
    needed = 2 * c.ALLOCATION_WINDOW + 2
    if len(nav) >= needed and nav.index[-1] >= str(close.index[-2].date()):
        adaptive = walk_forward(nav.tail(needed), True)
        fixed = walk_forward(nav.tail(needed), False)
        if adaptive.iloc[-1] > fixed.iloc[-1] and (adaptive / adaptive.cummax()).min() >= (fixed / fixed.cummax()).min():
            weight, reason = candidate, "Adaptive passed trailing return and drawdown checks"
        else:
            reason = "Fixed blend retained after trailing comparison"
    spy = close[c.BENCHMARK].dropna()
    if len(spy) < 200:
        raise ValueError("Need 200 SPY closes for regime detection")
    falling = spy.iloc[-1] < spy.tail(200).mean()
    volatile = spy.pct_change().tail(21).std() * np.sqrt(252) > .25
    regime = ("Downtrend" if falling else "Uptrend") + (" / high volatility" if volatile else " / normal volatility")
    scale = .5 if (falling and volatile) or drawdown >= .10 else 1.
    return {"rules": weight, "investors": 1 - weight, "candidate": candidate, "reason": reason,
            "sessions": len(returns), "regime": regime, "scale": scale}


def select(returns, previous):
    if len(returns) != c.ALLOCATION_WINDOW or not np.isfinite(returns).all():
        return .5
    candidates = np.linspace(.5 - c.MAX_TILT, .5 + c.MAX_TILT, 7)
    paths = returns @ np.array([candidates, 1 - candidates])
    utility = paths.mean(axis=0) - 3 * paths.var(axis=0, ddof=1)
    best = min(candidates[np.isclose(utility, utility.max(), atol=1e-10)], key=lambda w: abs(w - .5))
    return float(np.clip(best, previous - c.MAX_SHIFT, previous + c.MAX_SHIFT))


def walk_forward(nav, adaptive):
    """Select at close, shift capital at the following close and charge both legs."""
    moves = nav.pct_change(fill_method=None).iloc[1:].to_numpy()
    weight = held = .5
    values = [1.]
    for i in range(c.ALLOCATION_WINDOW + 1, len(moves)):
        if adaptive:
            weight = select(moves[i-1-c.ALLOCATION_WINDOW:i-1], weight)
        fee = 2 * abs(weight - held) * c.COST
        left = weight * (1 + moves[i, 0])
        gross = left + (1 - weight) * (1 + moves[i, 1])
        values.append(values[-1] * (1 - fee) * gross)
        held = left / gross
    return pd.Series(values, index=nav.index[c.ALLOCATION_WINDOW + 1:])
