"""Buy-and-hold SPY on the same sessions, cash, FX and cost model."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

from systrade.backtest.engine import run_backtest
from systrade.backtest.types import BacktestConfig, BacktestResult, MarketSlice, SignalBook


def buy_and_hold_spy(
    spy: MarketSlice,
    fx_usd_per_eur: Mapping[date, float],
    config: BacktestConfig | None = None,
    *,
    sessions: Sequence[date] | None = None,
) -> BacktestResult:
    """Buy SPY at the first session open and hold through the last close.

    Like-for-like basis: same starting EUR cash, same FX series, same cost
    model, whole shares, no leverage, dividends credited, splits applied.
    The first session is treated as a signal on the prior calendar day only
    in the sense that the engine still requires a lag: the book is long from
    the first close, so the fill is the second session's open. To invest on
    the first open, pass a synthetic prior session via ``sessions`` that
    starts one day earlier with a target of 1, or use the helper below.

    This function builds a target of 1 on every session, including the first.
    The engine fills at the next open, so the first session stays in cash.
    That lag is the same rule the strategy lives under. The report states it.
    """
    settings = BacktestConfig() if config is None else config
    calendar = tuple(sessions) if sessions is not None else tuple(bar.session for bar in spy.raw)
    if not calendar:
        raise ValueError("SPY has no sessions")
    # Signal long on every close. The first fill is the second session open.
    targets = {session: 1 for session in calendar}
    # A tiny stop fraction would undersize. Buy-and-hold should deploy cash
    # up to the 100% gross cap, still whole shares, still no leverage.
    # Use a stop fraction so small that the 25% SPEC cap is not the intent:
    # override max_weight to 1.0 and use a stop fraction that cannot bind
    # before cash does. risk_fraction 0.02 is the account ceiling; with a
    # tiny stop the risk rule would buy more than cash. Cash then binds.
    hold = BacktestConfig(
        starting_cash_eur=settings.starting_cash_eur,
        risk_fraction=0.02,
        max_weight=1.0,
        max_positions=1,
        max_gross_exposure=1.0,
        fill_lag_sessions=settings.fill_lag_sessions,
        costs=settings.costs,
    )
    tiny_stop = {session: 1e-6 for session in calendar}
    signals = SignalBook(
        targets={spy.symbol: targets},
        stop_fraction={spy.symbol: tiny_stop},
        rank_score={spy.symbol: {session: 1.0 for session in calendar}},
    )
    return run_backtest((spy,), signals, fx_usd_per_eur, hold, sessions=calendar)
