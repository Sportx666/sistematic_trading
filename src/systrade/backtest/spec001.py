"""Run frozen SPEC-001 through the daily backtester.

Default parameters only. This module does not search, sweep or change the
spec. Reserved validation and hold-out dates are refused.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

import pandas as pd

from systrade.backtest.benchmark import buy_and_hold_spy
from systrade.backtest.costs import SPEC001_COSTS, CostModel
from systrade.backtest.engine import run_backtest
from systrade.backtest.report import format_report
from systrade.backtest.types import BacktestConfig, BacktestResult, MarketSlice, SignalBook
from systrade.data.calendar import nyse_sessions
from systrade.data.model import SymbolHistory, UniverseData
from systrade.safety import assert_paper_only
from systrade.strategies.trend_following import (
    TrendFollowingParams,
    simple_atr,
    simple_sma,
    target_signals,
)

IN_SAMPLE_START = date(2005, 1, 1)
IN_SAMPLE_END = date(2016, 12, 31)
VALIDATION_START = date(2017, 1, 1)
HOLDOUT_START = date(2020, 1, 1)
HOLDOUT_END = date(2025, 12, 31)


def refuse_reserved_period(start: date, end: date) -> None:
    """M4 may describe in-sample only. Validation and hold-out belong to M5."""
    if end >= VALIDATION_START or start >= VALIDATION_START:
        raise ValueError(
            "SPEC-001 validation (2017-2019) and locked hold-out (2020-2025) "
            "are reserved for M5 and are not run here"
        )
    if start < IN_SAMPLE_START:
        raise ValueError("SPEC-001 evaluation starts on 2005-01-01")


def history_to_slice(history: SymbolHistory) -> MarketSlice:
    return MarketSlice(
        symbol=history.symbol,
        raw=history.bars,
        adjusted=history.adjusted,
        actions=history.actions,
    )


def spec001_signals(
    histories: Sequence[SymbolHistory],
    params: TrendFollowingParams | None = None,
) -> SignalBook:
    """Targets, stop fractions and rank scores from adjusted prices only."""
    settings = TrendFollowingParams() if params is None else params
    targets: dict[str, dict[date, int]] = {}
    stops: dict[str, dict[date, float]] = {}
    scores: dict[str, dict[date, float]] = {}
    for history in histories:
        frame = _adjusted_frame(history)
        target = target_signals(frame, settings)
        highs = [bar.high for bar in history.adjusted]
        lows = [bar.low for bar in history.adjusted]
        closes = [bar.close for bar in history.adjusted]
        atr = simple_atr(highs, lows, closes, settings.atr_window)
        sma = simple_sma(closes, settings.trend_window)
        symbol_targets: dict[date, int] = {}
        symbol_stops: dict[date, float] = {}
        symbol_scores: dict[date, float] = {}
        previous = 0
        for index, bar in enumerate(history.adjusted):
            value = int(target.iloc[index])
            symbol_targets[bar.session] = value
            atr_value = atr[index]
            sma_value = sma[index]
            if previous == 0 and value == 1 and atr_value is not None and atr_value > 0.0:
                symbol_stops[bar.session] = (settings.atr_multiple * atr_value) / bar.close
            if sma_value is not None and bar.close > 0.0:
                symbol_scores[bar.session] = (bar.close - sma_value) / bar.close
            previous = value
        targets[history.symbol] = symbol_targets
        stops[history.symbol] = symbol_stops
        scores[history.symbol] = symbol_scores
    return SignalBook(targets=targets, stop_fraction=stops, rank_score=scores)


def run_spec001(
    universe: UniverseData,
    fx_usd_per_eur: Mapping[date, float],
    *,
    start: date = IN_SAMPLE_START,
    end: date = IN_SAMPLE_END,
    costs: CostModel | None = None,
    params: TrendFollowingParams | None = None,
) -> tuple[BacktestResult, BacktestResult, str]:
    """One default-parameter run. Returns strategy, SPY benchmark, and a report."""
    assert_paper_only()
    refuse_reserved_period(start, end)
    settings = TrendFollowingParams() if params is None else params
    if settings != TrendFollowingParams():
        raise ValueError("M4 runs SPEC-001 defaults only; other parameters belong to M5")
    model = SPEC001_COSTS if costs is None else costs
    config = BacktestConfig(costs=model)
    warmed = tuple(drop_zero_volume(_through(history, end)) for history in universe.histories)
    sliced = tuple(
        item
        for item in (_trim(history_to_slice(history), start, end) for history in warmed)
        if item.raw
    )
    sessions = nyse_sessions(start, end)
    signals = spec001_signals(warmed, settings)
    strategy = run_backtest(sliced, signals, fx_usd_per_eur, config, sessions=sessions)
    spy_history = universe["SPY"]
    spy = _trim(history_to_slice(spy_history), start, end)
    benchmark = buy_and_hold_spy(spy, fx_usd_per_eur, config, sessions=sessions)
    report = format_report(
        strategy,
        benchmark,
        title=(
            f"SPEC-001 in-sample backtest {start.isoformat()} to {end.isoformat()} "
            f"(snapshot {universe.snapshot_id})"
        ),
        basis=(
            "Like-for-like vs buy-and-hold SPY: same sessions, same €2,000 start, "
            "same FX series, same cost model, whole shares, dividends credited, "
            "splits applied. SPY is signalled long from the first close and fills "
            "at the next open, the same lag the strategy uses. Equity is marked "
            "at the last close; SPY is not sold at the end. This is an in-sample "
            "description, not evidence of a live edge. Validation and hold-out "
            "were not run."
        ),
    )
    return strategy, benchmark, report


def _adjusted_frame(history: SymbolHistory) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "session": [bar.session for bar in history.adjusted],
            "high_adj": [bar.high for bar in history.adjusted],
            "low_adj": [bar.low for bar in history.adjusted],
            "close_adj": [bar.close for bar in history.adjusted],
        }
    )


def _trim(market: MarketSlice, start: date, end: date) -> MarketSlice:
    raw = tuple(bar for bar in market.raw if start <= bar.session <= end)
    adjusted = tuple(bar for bar in market.adjusted if start <= bar.session <= end)
    actions = tuple(action for action in market.actions if start <= action.session <= end)
    return MarketSlice(symbol=market.symbol, raw=raw, adjusted=adjusted, actions=actions)


def _through(history: SymbolHistory, end: date) -> SymbolHistory:
    """Keep bars through ``end`` so the 200-session average can warm up."""
    raw = tuple(bar for bar in history.bars if bar.session <= end)
    adjusted = tuple(bar for bar in history.adjusted if bar.session <= end)
    actions = tuple(action for action in history.actions if action.session <= end)
    return SymbolHistory(
        symbol=history.symbol,
        bars=raw,
        adjusted=adjusted,
        actions=actions,
    )


def drop_zero_volume(history: SymbolHistory) -> SymbolHistory:
    """Drop sessions validation would flag as zero volume. They are not fills."""
    keep = [index for index, bar in enumerate(history.bars) if bar.volume > 0.0]
    raw = tuple(history.bars[index] for index in keep)
    adjusted = tuple(history.adjusted[index] for index in keep)
    sessions = {bar.session for bar in raw}
    actions = tuple(action for action in history.actions if action.session in sessions)
    return SymbolHistory(history.symbol, raw, adjusted, actions)
