"""Daily backtesting engine: costs, sizing, no look-ahead (M4, #4)."""

from systrade.backtest.benchmark import buy_and_hold_spy
from systrade.backtest.costs import SPEC001_COSTS, ZERO_COSTS, CostModel
from systrade.backtest.engine import run_backtest, vectorised_zero_cost_equity
from systrade.backtest.lookahead import UnlaggedSignalError, assert_fills_are_lagged, unlagged_fills
from systrade.backtest.metrics import Metrics, metrics_from_equity
from systrade.backtest.report import format_report, minimum_commission_impact
from systrade.backtest.sizing import size_long_entry, stop_fraction
from systrade.backtest.spec001 import run_spec001, spec001_signals
from systrade.backtest.types import (
    BacktestConfig,
    BacktestResult,
    Fill,
    MarketSlice,
    SignalBook,
)

__all__ = [
    "SPEC001_COSTS",
    "ZERO_COSTS",
    "BacktestConfig",
    "BacktestResult",
    "CostModel",
    "Fill",
    "MarketSlice",
    "Metrics",
    "SignalBook",
    "UnlaggedSignalError",
    "assert_fills_are_lagged",
    "buy_and_hold_spy",
    "format_report",
    "metrics_from_equity",
    "minimum_commission_impact",
    "run_backtest",
    "run_spec001",
    "size_long_entry",
    "spec001_signals",
    "stop_fraction",
    "unlagged_fills",
    "vectorised_zero_cost_equity",
]
