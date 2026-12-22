"""Inputs and outputs of the daily backtester."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from systrade.backtest.costs import SPEC001_COSTS, CostModel
from systrade.data.model import CorporateAction, DailyBar


@dataclass(frozen=True)
class MarketSlice:
    """One symbol's raw bars, adjusted bars, and corporate actions."""

    symbol: str
    raw: tuple[DailyBar, ...]
    adjusted: tuple[DailyBar, ...]
    actions: tuple[CorporateAction, ...]

    def __post_init__(self) -> None:
        raw_sessions = tuple(bar.session for bar in self.raw)
        adj_sessions = tuple(bar.session for bar in self.adjusted)
        if raw_sessions != adj_sessions:
            raise ValueError(f"{self.symbol}: raw and adjusted sessions differ")
        if raw_sessions != tuple(sorted(raw_sessions)) or len(set(raw_sessions)) != len(
            raw_sessions
        ):
            raise ValueError(f"{self.symbol}: sessions must be sorted and unique")


@dataclass(frozen=True)
class SignalBook:
    """Targets known at each close. ``targets[symbol][session]`` is 0 or 1.

    ``stop_fraction`` is required on a 0-to-1 entry bar. ``rank_score`` breaks
    ties when more names want a slot than ``max_positions`` allows. Higher
    score wins; equal scores break by symbol ascending.
    """

    targets: Mapping[str, Mapping[date, int]]
    stop_fraction: Mapping[str, Mapping[date, float]]
    rank_score: Mapping[str, Mapping[date, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class BacktestConfig:
    """Account, timing and cost settings. Defaults match the programme and SPEC-001."""

    starting_cash_eur: float = 2_000.0
    risk_fraction: float = 0.01
    max_weight: float = 0.25
    max_positions: int = 4
    max_gross_exposure: float = 1.0
    fill_lag_sessions: int = 1
    costs: CostModel = field(default_factory=lambda: SPEC001_COSTS)

    def __post_init__(self) -> None:
        if self.starting_cash_eur <= 0.0:
            raise ValueError("starting_cash_eur must be positive")
        if not 0.0 < self.risk_fraction <= 0.02:
            raise ValueError("risk_fraction must be in (0, 0.02]")
        if not 0.0 < self.max_weight <= 1.0:
            raise ValueError("max_weight must be in (0, 1]")
        if self.max_positions < 1:
            raise ValueError("max_positions must be at least 1")
        if not 0.0 < self.max_gross_exposure <= 1.0:
            raise ValueError("max_gross_exposure must be in (0, 1]; no leverage")
        if self.fill_lag_sessions < 1:
            raise ValueError("fill_lag_sessions must be at least 1; same-bar fills are look-ahead")


@dataclass(frozen=True)
class Order:
    """An order decided at a close, waiting for a later open."""

    symbol: str
    side: str
    signal_session: date
    fill_session: date
    stop_fraction: float | None
    rank_score: float


@dataclass(frozen=True)
class Fill:
    """One completed buy or sell at a raw open, after slippage."""

    symbol: str
    side: str
    signal_session: date
    session: date
    shares: float
    raw_open: float
    fill_price: float
    notional_usd: float
    notional_eur: float
    commission_eur: float
    half_spread_eur: float
    fx_cost_eur: float
    usd_per_eur: float


@dataclass(frozen=True)
class Trade:
    """A round trip: one entry fill and the later exit fill."""

    symbol: str
    entry_session: date
    exit_session: date
    shares: float
    entry_price: float
    exit_price: float
    pnl_eur: float
    costs_eur: float
    dividends_eur: float


@dataclass(frozen=True)
class EquityPoint:
    """Close mark for one session, in EUR, plus USD cash and exposure."""

    session: date
    equity_eur: float
    cash_eur: float
    cash_usd: float
    positions_eur: float
    exposure: float
    usd_per_eur: float


@dataclass(frozen=True)
class SkipCounts:
    """Entry signals that did not become a fill."""

    zero_shares: int = 0
    insufficient_cash: int = 0
    no_fx: int = 0
    atr_zero: int = 0
    commission: int = 0
    max_positions: int = 0
    no_fill_bar: int = 0
    other: int = 0

    def total(self) -> int:
        return (
            self.zero_shares
            + self.insufficient_cash
            + self.no_fx
            + self.atr_zero
            + self.commission
            + self.max_positions
            + self.no_fill_bar
            + self.other
        )


@dataclass(frozen=True)
class BacktestResult:
    """Deterministic output of one run."""

    config: BacktestConfig
    fills: tuple[Fill, ...]
    trades: tuple[Trade, ...]
    equity: tuple[EquityPoint, ...]
    orders: tuple[Order, ...]
    skips: SkipCounts
    costs_paid_eur: float
    turnover: float
    dividends_eur: float
