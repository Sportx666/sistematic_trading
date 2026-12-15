"""SPEC-001 trend following: a long or flat target after each adjusted close.

The rules are ``strategies/SPEC-001-trend-following.md``. This module only
computes that target. It does not size a position, simulate a fill, read the
cache, or place an order. The spec is a draft until the owner approves it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import pandas as pd

TARGET_COLUMN = "target"
ADJUSTED_CLOSE_COLUMN = "close_adj"


@dataclass(frozen=True)
class TrendFollowingParams:
    """The two free parameters of SPEC-001, inside the ranges the spec allows.

    ``trend_window`` is the slow average. ``breakout_window`` is how many
    prior adjusted closes set the entry high. Both are session counts.
    """

    trend_window: int = 200
    breakout_window: int = 20

    def __post_init__(self) -> None:
        _require_int("trend_window", self.trend_window)
        _require_int("breakout_window", self.breakout_window)
        if not 100 <= self.trend_window <= 250:
            raise ValueError("trend_window must be an integer from 100 to 250")
        if not 10 <= self.breakout_window <= 60:
            raise ValueError("breakout_window must be an integer from 10 to 60")
        if self.breakout_window >= self.trend_window:
            raise ValueError("breakout_window must be shorter than trend_window")


def signals_from_closes(
    closes: Sequence[float],
    trend_window: int,
    breakout_window: int,
) -> tuple[int, ...]:
    """Return the target after each close: ``1`` long, ``0`` flat.

    Bar ``t`` reads ``closes[: t + 1]`` only. The result is not shifted: a
    ``1`` on bar ``t`` means "be long from the next session's open". Windows
    here are the rule's lengths, so a test can use a short series. Research
    runs go through :func:`target_signals`, which only accepts
    :class:`TrendFollowingParams`.
    """
    _check_windows(trend_window, breakout_window)
    prices = [_as_price(close, index) for index, close in enumerate(closes)]
    targets: list[int] = []
    position = 0
    running = 0.0
    for t, close in enumerate(prices):
        running += close
        if t >= trend_window:
            running -= prices[t - trend_window]
        if t < trend_window - 1:
            targets.append(0)
            continue
        average = running / trend_window
        prior_high = max(prices[t - breakout_window : t])
        if position == 0:
            if close > average and close > prior_high:
                position = 1
        elif close < average:
            position = 0
        targets.append(position)
    return tuple(targets)


def target_signals(
    prices: pd.DataFrame,
    params: TrendFollowingParams | None = None,
) -> pd.Series[int]:
    """Target position for one symbol, aligned with ``prices``.

    ``prices`` must be one symbol in session order and must include
    ``close_adj``. Signals use that column only. Other columns, including raw
    prices, are ignored. The frame is not modified.

    The value on row ``t`` is the position desired at the close of that row.
    A later fill, at the raw open of the next session, is not this function's
    job. Rows before ``trend_window`` closes exist are ``0``.
    """
    settings = TrendFollowingParams() if params is None else params
    if not isinstance(settings, TrendFollowingParams):
        raise TypeError("params must be TrendFollowingParams")
    closes = _adjusted_closes(prices)
    signals = signals_from_closes(
        closes,
        trend_window=settings.trend_window,
        breakout_window=settings.breakout_window,
    )
    return pd.Series(signals, index=prices.index, name=TARGET_COLUMN, dtype="int64")


def _require_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")


def _check_windows(trend_window: int, breakout_window: int) -> None:
    _require_int("trend_window", trend_window)
    _require_int("breakout_window", breakout_window)
    if trend_window < 2:
        raise ValueError("trend_window must be at least 2")
    if breakout_window < 1:
        raise ValueError("breakout_window must be at least 1")
    if breakout_window >= trend_window:
        raise ValueError("breakout_window must be shorter than trend_window")


def _as_price(close: object, index: int) -> float:
    if isinstance(close, bool) or not isinstance(close, int | float):
        raise ValueError(f"close at position {index} must be a positive finite number")
    price = float(close)
    if not math.isfinite(price) or price <= 0.0:
        raise ValueError(f"close at position {index} must be a positive finite number")
    return price


def _adjusted_closes(prices: pd.DataFrame) -> list[float]:
    if not isinstance(prices, pd.DataFrame):
        raise TypeError("prices must be a DataFrame")
    if prices.index.nlevels != 1 or not prices.index.is_unique:
        raise ValueError("prices must be one symbol with a unique index")
    _reject_multiple_symbols(prices)
    if prices.columns.tolist().count(ADJUSTED_CLOSE_COLUMN) != 1:
        raise ValueError("prices must include a single close_adj column")
    column = prices[ADJUSTED_CLOSE_COLUMN]
    if not isinstance(column, pd.Series):
        raise ValueError("prices must include a single close_adj column")
    if pd.api.types.is_bool_dtype(column) or not pd.api.types.is_numeric_dtype(column):
        raise ValueError("close_adj must be numeric")
    _require_session_order(prices)
    closes: list[float] = []
    for index, item in enumerate(column.tolist()):
        closes.append(_as_price(item, index))
    return closes


def _reject_multiple_symbols(prices: pd.DataFrame) -> None:
    if prices.columns.tolist().count("symbol") == 0:
        return
    if prices.columns.tolist().count("symbol") != 1:
        raise ValueError("symbol must be a single column")
    symbols = prices["symbol"]
    if not isinstance(symbols, pd.Series):
        raise ValueError("symbol must be a single column")
    if int(symbols.nunique(dropna=False)) > 1:
        raise ValueError("target_signals takes one symbol; split the frame first")


def _require_session_order(prices: pd.DataFrame) -> None:
    if "session" in prices.columns:
        if prices.columns.tolist().count("session") != 1:
            raise ValueError("session must be a single column")
        sessions = prices["session"]
        if not isinstance(sessions, pd.Series):
            raise ValueError("session must be a single column")
    else:
        sessions = prices.index.to_series()
    if len(sessions) == 0:
        return
    if bool(sessions.isna().any()):
        raise ValueError("sessions must not contain missing values")
    if not sessions.is_unique or not bool(sessions.is_monotonic_increasing):
        raise ValueError("sessions must be unique and sorted ascending")
