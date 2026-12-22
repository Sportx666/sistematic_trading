"""SPEC-001 trend following: a long or flat target after each adjusted close.

The rules are ``strategies/SPEC-001-trend-following.md``. Entry is a 200-session
average filter plus a 20-session high. The only exit is an ATR trailing stop
on adjusted high, low and close. This module computes that target. It does
not size a position, simulate a fill, read the cache, or place an order.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import pandas as pd

TARGET_COLUMN = "target"
ADJUSTED_HIGH_COLUMN = "high_adj"
ADJUSTED_LOW_COLUMN = "low_adj"
ADJUSTED_CLOSE_COLUMN = "close_adj"


@dataclass(frozen=True)
class TrendFollowingParams:
    """The four free parameters of SPEC-001, inside the ranges the spec allows.

    ``trend_window`` is the slow average. ``breakout_window`` is how many
    prior adjusted closes set the entry high. ``atr_window`` is the true-range
    length. ``atr_multiple`` is how many of those ranges sit under the peak.
    Windows are session counts. The multiple is a number, not a session count.
    """

    trend_window: int = 200
    breakout_window: int = 20
    atr_window: int = 14
    atr_multiple: float = 3.0

    def __post_init__(self) -> None:
        _require_int("trend_window", self.trend_window)
        _require_int("breakout_window", self.breakout_window)
        _require_int("atr_window", self.atr_window)
        multiple = _as_multiple(self.atr_multiple)
        if not 100 <= self.trend_window <= 250:
            raise ValueError("trend_window must be an integer from 100 to 250")
        if not 10 <= self.breakout_window <= 60:
            raise ValueError("breakout_window must be an integer from 10 to 60")
        if self.breakout_window >= self.trend_window:
            raise ValueError("breakout_window must be shorter than trend_window")
        if not 14 <= self.atr_window <= 20:
            raise ValueError("atr_window must be an integer from 14 to 20")
        if not 2.0 <= multiple <= 4.0:
            raise ValueError("atr_multiple must be from 2 to 4")
        object.__setattr__(self, "atr_multiple", multiple)


def signals_from_ohlc(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    *,
    trend_window: int,
    breakout_window: int,
    atr_window: int,
    atr_multiple: float,
) -> tuple[int, ...]:
    """Return the target after each bar: ``1`` long, ``0`` flat.

    Bar ``t`` reads high, low and close through ``t`` only. The trailing peak
    is the highest adjusted close from the entry bar through ``t``, not after
    it. The result is not shifted: a ``1`` on bar ``t`` means "be long from
    the next session's open".

    Window lengths here are the rule's lengths, so a test can use a short
    series. Research runs go through :func:`target_signals`, which only
    accepts :class:`TrendFollowingParams`.
    """
    _check_windows(trend_window, breakout_window)
    _require_int("atr_window", atr_window)
    if atr_window < 1:
        raise ValueError("atr_window must be at least 1")
    multiple = _as_multiple(atr_multiple)
    if multiple <= 0.0:
        raise ValueError("atr_multiple must be positive")

    n = len(closes)
    if len(highs) != n or len(lows) != n:
        raise ValueError("high, low and close must have the same length")
    high_values = [_as_price(high, index, "high") for index, high in enumerate(highs)]
    low_values = [_as_price(low, index, "low") for index, low in enumerate(lows)]
    close_values = [_as_price(close, index, "close") for index, close in enumerate(closes)]
    bars = zip(high_values, low_values, close_values, strict=True)
    for index, (high, low, close) in enumerate(bars):
        if high < low:
            raise ValueError(f"high at position {index} must be >= low")
        if not low <= close <= high:
            raise ValueError(f"close at position {index} must lie between low and high")

    targets: list[int] = []
    position = 0
    peak = 0.0
    stop = 0.0
    close_sum = 0.0
    range_sum = 0.0
    true_ranges: list[float] = []
    previous_close = 0.0
    for t, (high, low, close) in enumerate(zip(high_values, low_values, close_values, strict=True)):
        if t == 0:
            true_range = high - low
        else:
            true_range = max(high - low, abs(high - previous_close), abs(low - previous_close))
        true_ranges.append(true_range)
        close_sum += close
        range_sum += true_range
        if t >= trend_window:
            close_sum -= close_values[t - trend_window]
        if t >= atr_window:
            range_sum -= true_ranges[t - atr_window]
        previous_close = close

        ready = t >= trend_window - 1 and t >= atr_window - 1 and t >= breakout_window
        if not ready:
            targets.append(0)
            continue
        average = close_sum / trend_window
        atr = range_sum / atr_window
        prior_high = max(close_values[t - breakout_window : t])
        if position == 0:
            if close > average and close > prior_high:
                position = 1
                peak = close
                stop = peak - multiple * atr
        else:
            # Already long. The average is not an exit. The stop only rises.
            peak = max(peak, close)
            stop = max(stop, peak - multiple * atr)
            if close < stop:
                position = 0
        targets.append(position)
    return tuple(targets)


def target_signals(
    prices: pd.DataFrame,
    params: TrendFollowingParams | None = None,
) -> pd.Series[int]:
    """Target position for one symbol, aligned with ``prices``.

    ``prices`` must be one symbol in session order and must include
    ``high_adj``, ``low_adj`` and ``close_adj``. Signals use those columns
    only. Raw prices are ignored. The frame is not modified.

    The value on row ``t`` is the position desired at the close of that row.
    A later fill, at the raw open of the next session, is not this function's
    job. Rows before the trend window and the ATR window are both full are
    ``0``.
    """
    settings = TrendFollowingParams() if params is None else params
    if not isinstance(settings, TrendFollowingParams):
        raise TypeError("params must be TrendFollowingParams")
    highs, lows, closes = _adjusted_ohlc(prices)
    signals = signals_from_ohlc(
        highs,
        lows,
        closes,
        trend_window=settings.trend_window,
        breakout_window=settings.breakout_window,
        atr_window=settings.atr_window,
        atr_multiple=settings.atr_multiple,
    )
    return pd.Series(signals, index=prices.index, name=TARGET_COLUMN, dtype="int64")


def simple_atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    window: int,
) -> tuple[float | None, ...]:
    """Simple-mean ATR from SPEC-001 section 4. ``None`` until the window is full.

    True range on bar 0 is high minus low. Later bars use the previous close.
    The average is the arithmetic mean of the last ``window`` true ranges,
    not Wilder smoothing. This is the same ATR ``signals_from_ohlc`` uses.
    """
    _require_int("window", window)
    if window < 1:
        raise ValueError("window must be at least 1")
    n = len(closes)
    if len(highs) != n or len(lows) != n:
        raise ValueError("high, low and close must have the same length")
    high_values = [_as_price(high, index, "high") for index, high in enumerate(highs)]
    low_values = [_as_price(low, index, "low") for index, low in enumerate(lows)]
    close_values = [_as_price(close, index, "close") for index, close in enumerate(closes)]
    true_ranges: list[float] = []
    previous_close = 0.0
    values: list[float | None] = []
    range_sum = 0.0
    for t, (high, low, close) in enumerate(zip(high_values, low_values, close_values, strict=True)):
        if high < low:
            raise ValueError(f"high at position {t} must be >= low")
        if not low <= close <= high:
            raise ValueError(f"close at position {t} must lie between low and high")
        if t == 0:
            true_range = high - low
        else:
            true_range = max(high - low, abs(high - previous_close), abs(low - previous_close))
        true_ranges.append(true_range)
        range_sum += true_range
        if t >= window:
            range_sum -= true_ranges[t - window]
        previous_close = close
        if t >= window - 1:
            values.append(range_sum / window)
        else:
            values.append(None)
    return tuple(values)


def simple_sma(closes: Sequence[float], window: int) -> tuple[float | None, ...]:
    """Arithmetic mean of the last ``window`` closes, including today."""
    _require_int("window", window)
    if window < 1:
        raise ValueError("window must be at least 1")
    close_values = [_as_price(close, index, "close") for index, close in enumerate(closes)]
    values: list[float | None] = []
    close_sum = 0.0
    for t, close in enumerate(close_values):
        close_sum += close
        if t >= window:
            close_sum -= close_values[t - window]
        if t >= window - 1:
            values.append(close_sum / window)
        else:
            values.append(None)
    return tuple(values)


def _require_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")


def _as_multiple(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("atr_multiple must be a real number")
    multiple = float(value)
    if not math.isfinite(multiple):
        raise ValueError("atr_multiple must be finite")
    return multiple


def _check_windows(trend_window: int, breakout_window: int) -> None:
    _require_int("trend_window", trend_window)
    _require_int("breakout_window", breakout_window)
    if trend_window < 2:
        raise ValueError("trend_window must be at least 2")
    if breakout_window < 1:
        raise ValueError("breakout_window must be at least 1")
    if breakout_window >= trend_window:
        raise ValueError("breakout_window must be shorter than trend_window")


def _as_price(value: object, index: int, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} at position {index} must be a positive finite number")
    price = float(value)
    if not math.isfinite(price) or price <= 0.0:
        raise ValueError(f"{name} at position {index} must be a positive finite number")
    return price


def _adjusted_ohlc(prices: pd.DataFrame) -> tuple[list[float], list[float], list[float]]:
    if not isinstance(prices, pd.DataFrame):
        raise TypeError("prices must be a DataFrame")
    if prices.index.nlevels != 1 or not prices.index.is_unique:
        raise ValueError("prices must be one symbol with a unique index")
    _reject_multiple_symbols(prices)
    _require_session_order(prices)
    return (
        _numeric_column(prices, ADJUSTED_HIGH_COLUMN),
        _numeric_column(prices, ADJUSTED_LOW_COLUMN),
        _numeric_column(prices, ADJUSTED_CLOSE_COLUMN),
    )


def _numeric_column(prices: pd.DataFrame, name: str) -> list[float]:
    if prices.columns.tolist().count(name) != 1:
        raise ValueError(f"prices must include a single {name} column")
    column = prices[name]
    if not isinstance(column, pd.Series):
        raise ValueError(f"prices must include a single {name} column")
    if pd.api.types.is_bool_dtype(column) or not pd.api.types.is_numeric_dtype(column):
        raise ValueError(f"{name} must be numeric")
    values: list[float] = []
    for index, item in enumerate(column.tolist()):
        values.append(_as_price(item, index, name))
    return values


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
