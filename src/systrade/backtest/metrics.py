"""Performance metrics from a daily EUR equity curve and a trade list.

Sharpe and Sortino use a zero risk-free rate and ``sqrt(252)``, matching
SPEC-001. Drawdown duration is the longest peak-to-recovery stretch in
sessions, or the unrecovered stretch if the curve ends underwater.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from systrade.backtest.types import EquityPoint, Trade

_SESSIONS_PER_YEAR = 252.0


@dataclass(frozen=True)
class Metrics:
    """Net or gross figures for one equity curve."""

    cagr: float
    annualised_volatility: float
    sharpe: float
    sortino: float
    max_drawdown: float
    drawdown_duration: int
    win_rate: float
    profit_factor: float
    average_win: float
    average_loss: float
    exposure_adjusted_return: float
    total_return: float
    n_trades: int
    average_exposure: float


def metrics_from_equity(
    equity: Sequence[EquityPoint],
    trades: Sequence[Trade],
) -> Metrics:
    """Compute the issue #4 metric set. Empty or single-point curves return zeros."""
    if len(equity) < 2:
        return _empty_metrics(len(trades))
    values = [point.equity_eur for point in equity]
    if any(value <= 0.0 or not math.isfinite(value) for value in values):
        raise ValueError("equity must stay positive and finite")
    returns = [values[i] / values[i - 1] - 1.0 for i in range(1, len(values))]
    total_return = values[-1] / values[0] - 1.0
    years = (len(values) - 1) / _SESSIONS_PER_YEAR
    cagr = (values[-1] / values[0]) ** (1.0 / years) - 1.0 if years > 0.0 else 0.0
    vol = _stdev(returns) * math.sqrt(_SESSIONS_PER_YEAR)
    mean = sum(returns) / len(returns)
    sigma = _stdev(returns)
    sharpe = (mean / sigma * math.sqrt(_SESSIONS_PER_YEAR)) if sigma > 0 else 0.0
    downside = _downside_stdev(returns)
    sortino = (mean / downside * math.sqrt(_SESSIONS_PER_YEAR)) if downside > 0 else 0.0
    max_dd, dd_duration = _drawdown(values)
    wins = [trade.pnl_eur for trade in trades if trade.pnl_eur > 0.0]
    losses = [trade.pnl_eur for trade in trades if trade.pnl_eur < 0.0]
    n_trades = len(trades)
    win_rate = (len(wins) / n_trades) if n_trades else 0.0
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    if gross_loss > 0.0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0.0:
        profit_factor = math.inf
    else:
        profit_factor = 0.0
    average_win = (sum(wins) / len(wins)) if wins else 0.0
    average_loss = (sum(losses) / len(losses)) if losses else 0.0
    average_exposure = sum(point.exposure for point in equity) / len(equity)
    exposure_adjusted = total_return / average_exposure if average_exposure > 0.0 else 0.0
    return Metrics(
        cagr=cagr,
        annualised_volatility=vol,
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=max_dd,
        drawdown_duration=dd_duration,
        win_rate=win_rate,
        profit_factor=profit_factor,
        average_win=average_win,
        average_loss=average_loss,
        exposure_adjusted_return=exposure_adjusted,
        total_return=total_return,
        n_trades=n_trades,
        average_exposure=average_exposure,
    )


def _empty_metrics(n_trades: int) -> Metrics:
    return Metrics(
        cagr=0.0,
        annualised_volatility=0.0,
        sharpe=0.0,
        sortino=0.0,
        max_drawdown=0.0,
        drawdown_duration=0,
        win_rate=0.0,
        profit_factor=0.0,
        average_win=0.0,
        average_loss=0.0,
        exposure_adjusted_return=0.0,
        total_return=0.0,
        n_trades=n_trades,
        average_exposure=0.0,
    )


def _stdev(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


def _downside_stdev(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    downside = [min(value, 0.0) ** 2 for value in values]
    return math.sqrt(sum(downside) / len(values))


def _drawdown(values: Sequence[float]) -> tuple[float, int]:
    peak = values[0]
    max_dd = 0.0
    duration = 0
    current = 0
    longest = 0
    for value in values:
        if value >= peak:
            peak = value
            longest = max(longest, current)
            current = 0
        else:
            current += 1
            longest = max(longest, current)
            drawdown = 1.0 - value / peak
            if drawdown > max_dd:
                max_dd = drawdown
        duration = longest
    return max_dd, duration
