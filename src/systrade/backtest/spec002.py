"""Run frozen SPEC-002 through an AUD cash account.

Default lookback only. ``invested_weight`` starts at 1.0 and may be reduced
only by the pre-registered 20% drawdown rule. This module does not search
CAGR. Any input date after 2016-12-31 is refused. Validation and hold-out
dates are not loaded.

Timing matches the rest of the backtester: a month-end signal uses the close
of session t and fills at the raw open of the next NYSE session. Same-bar
fills are rejected. ``LIVE_TRADING_ALLOWED`` stays False.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from systrade.backtest.costs import CostModel
from systrade.backtest.metrics import Metrics, metrics_from_equity
from systrade.backtest.types import EquityPoint, Trade
from systrade.data.model import CorporateAction, DailyBar, SymbolHistory
from systrade.safety import assert_paper_only
from systrade.strategies.absolute_momentum import (
    ALLOWED_WEIGHTS,
    AbsoluteMomentumParams,
    absolute_momentum_targets,
    tbill_daily_return,
)

IN_SAMPLE_START = date(2006, 6, 1)
IN_SAMPLE_END = date(2016, 12, 31)
LOOKBACK_START = date(2005, 6, 1)
RESERVED_START = date(2017, 1, 1)
STARTING_CASH_AUD = 2_000.0
DRAWDOWN_LIMIT = 0.20
SPEC002_COSTS = CostModel(
    commission_fixed_eur=0.0,
    commission_bps=0.0,
    commission_min_eur=0.0,
    half_spread_bps=1.0,
    slippage_bps=5.0,
    fx_conversion_bps=15.0,
)


@dataclass(frozen=True)
class Spec002Fill:
    """One AUD fill at a raw open, after slippage."""

    side: str
    signal_session: date
    session: date
    shares: float
    raw_open: float
    fill_price: float
    notional_aud: float
    commission_aud: float
    half_spread_aud: float
    fx_cost_aud: float
    slippage_aud: float
    usd_per_aud: float

    @property
    def costs_aud(self) -> float:
        return self.commission_aud + self.half_spread_aud + self.fx_cost_aud + self.slippage_aud


@dataclass(frozen=True)
class Spec002Result:
    """Deterministic output of one SPEC-002 run. Equity is AUD."""

    start: date
    end: date
    invested_weight: float
    cash_earns_tbill: bool
    costs: CostModel
    equity: tuple[EquityPoint, ...]
    fills: tuple[Spec002Fill, ...]
    costs_paid_aud: float
    switches: int
    month_end_equity: tuple[tuple[date, float], ...]


@dataclass
class _Book:
    cash_aud: float
    shares: float = 0.0
    last_close: float = 0.0
    costs_paid_aud: float = 0.0


def refuse_dates_after_in_sample(dates: Sequence[date], *, what: str) -> None:
    """Fail if any date is after the locked in-sample end."""
    late = [session for session in dates if session > IN_SAMPLE_END]
    if late:
        first = min(late)
        raise ValueError(
            f"SPEC-002 in-sample run saw {what} on {first.isoformat()}, "
            f"after {IN_SAMPLE_END.isoformat()}"
        )


def refuse_reserved_period(start: date, end: date) -> None:
    """SPEC-002 may describe in-sample only. Later segments stay untouched."""
    if end > IN_SAMPLE_END or start >= RESERVED_START:
        raise ValueError(
            "SPEC-002 validation (2017-2019) and locked hold-out (2020-2025) "
            "are reserved and are not run here"
        )
    if start < IN_SAMPLE_START:
        raise ValueError("SPEC-002 evaluation starts on 2006-06-01")
    if end < start:
        raise ValueError("end must be on or after start")


def run_spec002(
    spy: SymbolHistory,
    fx_usd_per_aud: Mapping[date, float],
    irx_yield: Mapping[date, float],
    *,
    start: date = IN_SAMPLE_START,
    end: date = IN_SAMPLE_END,
    costs: CostModel | None = None,
    invested_weight: float = 1.0,
    cash_earns_tbill: bool = False,
    buy_and_hold: bool = False,
) -> Spec002Result:
    """One SPEC-002 or buy-and-hold run on AUD equity."""
    assert_paper_only()
    refuse_reserved_period(start, end)
    _guard_history(spy, fx_usd_per_aud, irx_yield)
    model = SPEC002_COSTS if costs is None else costs
    params = AbsoluteMomentumParams(invested_weight=invested_weight)
    sessions = tuple(bar.session for bar in spy.bars if LOOKBACK_START <= bar.session <= end)
    if not sessions:
        raise ValueError("SPY has no sessions in the requested window")
    eval_sessions = tuple(session for session in sessions if start <= session <= end)
    if not eval_sessions:
        raise ValueError("no SPY sessions inside the evaluation window")
    refuse_dates_after_in_sample(eval_sessions, what="an evaluation session")

    close_adj = {bar.session: bar.close for bar in spy.adjusted if bar.session <= end}
    raw = {bar.session: bar for bar in spy.bars if bar.session <= end}
    actions = _actions_by_session(spy.actions, end)
    if buy_and_hold:
        targets = {session: 1.0 for session in sessions}
    else:
        targets = absolute_momentum_targets(sessions, close_adj, irx_yield, params)

    book = _Book(cash_aud=STARTING_CASH_AUD)
    pending: tuple[date, date, float] | None = None
    fills: list[Spec002Fill] = []
    equity: list[EquityPoint] = []
    switches = 0
    previous_target = 0.0

    for index, session in enumerate(eval_sessions):
        fx = _require_fx(fx_usd_per_aud, session)
        _apply_actions(book, actions.get(session, ()), fx)
        if pending is not None and pending[1] == session:
            signal_session, _fill_session, target = pending
            signal_fx = _require_fx(fx_usd_per_aud, signal_session)
            before = book.shares
            fill = _rebalance(book, target, raw, session, signal_session, signal_fx, model)
            if fill is not None:
                fills.append(fill)
                book.costs_paid_aud += fill.costs_aud
            after = book.shares
            if (before <= 0.0 < after) or (before > 0.0 and after <= 0.0):
                switches += 1
            pending = None
        if cash_earns_tbill:
            _accrue_cash(book, irx_yield, session)
        equity.append(_mark(book, raw, session, fx))
        target = float(targets.get(session, previous_target))
        month_end = _is_month_end(eval_sessions, index)
        should_trade = buy_and_hold and index == 0
        if not buy_and_hold and month_end:
            should_trade = True
        if should_trade and index + 1 < len(eval_sessions):
            pending = (session, eval_sessions[index + 1], target)
        previous_target = target

    _assert_lagged(fills)
    month_ends = _month_end_equity(equity)
    return Spec002Result(
        start=start,
        end=end,
        invested_weight=1.0 if buy_and_hold else invested_weight,
        cash_earns_tbill=cash_earns_tbill,
        costs=model,
        equity=tuple(equity),
        fills=tuple(fills),
        costs_paid_aud=book.costs_paid_aud,
        switches=switches,
        month_end_equity=month_ends,
    )


def choose_invested_weight(
    spy: SymbolHistory,
    fx_usd_per_aud: Mapping[date, float],
    irx_yield: Mapping[date, float],
    *,
    costs: CostModel | None = None,
) -> tuple[float, Spec002Result]:
    """Largest allowed weight whose 1x in-sample drawdown is at most 20%."""
    model = SPEC002_COSTS if costs is None else costs
    chosen: Spec002Result | None = None
    chosen_weight = 0.0
    for weight in reversed(ALLOWED_WEIGHTS):
        result = run_spec002(
            spy,
            fx_usd_per_aud,
            irx_yield,
            costs=model,
            invested_weight=weight,
            cash_earns_tbill=False,
        )
        drawdown = metrics_from_result(result).max_drawdown
        if drawdown <= DRAWDOWN_LIMIT + 1e-12:
            return weight, result
        chosen = result
        chosen_weight = weight
    if chosen is None:
        raise RuntimeError("weight search produced no run")
    return chosen_weight, chosen


def tbill_hurdle_curve(
    sessions: Sequence[date],
    irx_yield: Mapping[date, float],
    *,
    start_cash: float = STARTING_CASH_AUD,
) -> tuple[EquityPoint, ...]:
    """Cash compounded at the daily T-bill return. No trading costs."""
    refuse_dates_after_in_sample(sessions, what="a T-bill hurdle session")
    cash = start_cash
    curve: list[EquityPoint] = []
    for index, session in enumerate(sessions):
        printed = _last_yield_on_or_before(irx_yield, session)
        if printed is None:
            raise ValueError(f"no ^IRX yield known on or before {session.isoformat()}")
        if index > 0:
            cash *= 1.0 + tbill_daily_return(printed)
        curve.append(
            EquityPoint(
                session=session,
                equity_eur=cash,
                cash_eur=cash,
                cash_usd=0.0,
                positions_eur=0.0,
                exposure=0.0,
                usd_per_eur=1.0,
            )
        )
    return tuple(curve)


def metrics_from_result(result: Spec002Result) -> Metrics:
    """SPEC-001 metric set applied to the AUD equity curve."""
    trades: tuple[Trade, ...] = ()
    return metrics_from_equity(result.equity, trades)


def cagr_of(curve: Sequence[EquityPoint]) -> float:
    return metrics_from_equity(curve, ()).cagr


def _guard_history(
    spy: SymbolHistory,
    fx_usd_per_aud: Mapping[date, float],
    irx_yield: Mapping[date, float],
) -> None:
    if spy.symbol != "SPY":
        raise ValueError("SPEC-002 trades SPY only")
    refuse_dates_after_in_sample([bar.session for bar in spy.bars], what="a SPY bar")
    refuse_dates_after_in_sample([bar.session for bar in spy.adjusted], what="an adjusted SPY bar")
    refuse_dates_after_in_sample(
        [action.session for action in spy.actions], what="a corporate action"
    )
    refuse_dates_after_in_sample(tuple(fx_usd_per_aud), what="an AUDUSD print")
    refuse_dates_after_in_sample(tuple(irx_yield), what="an ^IRX print")


def _actions_by_session(
    actions: Sequence[CorporateAction],
    end: date,
) -> dict[date, tuple[CorporateAction, ...]]:
    grouped: dict[date, list[CorporateAction]] = {}
    for action in actions:
        if action.session <= end:
            grouped.setdefault(action.session, []).append(action)
    return {session: tuple(items) for session, items in grouped.items()}


def _apply_actions(book: _Book, actions: Sequence[CorporateAction], fx: float) -> None:
    if not actions or book.shares <= 0.0:
        if actions:
            split = 1.0
            for action in actions:
                if action.kind == "split":
                    split *= action.amount
            if split != 1.0 and book.shares > 0.0:
                book.shares *= split
        return
    shares_before = book.shares
    dividend = sum(action.amount for action in actions if action.kind == "dividend")
    split = 1.0
    for action in actions:
        if action.kind == "split":
            split *= action.amount
    if dividend > 0.0:
        book.cash_aud += (shares_before * dividend) / fx
    if split != 1.0:
        book.shares *= split
        if book.last_close > 0.0:
            book.last_close /= split


def _accrue_cash(book: _Book, irx_yield: Mapping[date, float], session: date) -> None:
    printed = _last_yield_on_or_before(irx_yield, session)
    if printed is None:
        raise ValueError(f"no ^IRX yield known on or before {session.isoformat()}")
    if book.cash_aud > 0.0:
        book.cash_aud *= 1.0 + tbill_daily_return(printed)


def _rebalance(
    book: _Book,
    target_weight: float,
    raw: Mapping[date, DailyBar],
    session: date,
    signal_session: date,
    fx: float,
    costs: CostModel,
) -> Spec002Fill | None:
    bar = raw.get(session)
    if bar is None or bar.volume <= 0.0 or bar.open <= 0.0:
        return None
    equity = book.cash_aud + book.shares * bar.open / fx
    if equity <= 0.0:
        return None
    target_value = target_weight * equity
    current_value = book.shares * bar.open / fx
    if target_weight <= 0.0:
        if book.shares <= 0.0:
            return None
        return _sell(book, book.shares, bar, session, signal_session, fx, costs)
    if current_value + 1e-9 < target_value:
        return _buy_toward(book, target_value, bar, session, signal_session, fx, costs)
    if current_value > target_value + 1e-9:
        sell_value = current_value - target_value
        sell_shares = sell_value * fx / bar.open
        sell_shares = min(sell_shares, book.shares)
        if sell_shares <= 0.0:
            return None
        return _sell(book, sell_shares, bar, session, signal_session, fx, costs)
    return None


def _buy_toward(
    book: _Book,
    target_value: float,
    bar: DailyBar,
    session: date,
    signal_session: date,
    fx: float,
    costs: CostModel,
) -> Spec002Fill | None:
    fill_price = costs.buy_fill(bar.open)
    current_value = book.shares * bar.open / fx
    desired_notional = max(target_value - current_value, 0.0)
    if desired_notional <= 0.0 or book.cash_aud <= 0.0:
        return None
    spend_per_aud = 1.0 + (costs.half_spread_eur(1.0) + costs.fx_cost_eur(1.0))
    affordable = book.cash_aud / spend_per_aud
    notional = min(desired_notional, affordable)
    if notional <= 1e-12:
        return None
    shares = notional * fx / fill_price
    commission = costs.commission_eur(notional)
    spread = costs.half_spread_eur(notional)
    fx_cost = costs.fx_cost_eur(notional)
    spend = notional + commission + spread + fx_cost
    if spend > book.cash_aud + 1e-9:
        return None
    slippage = shares * (fill_price - bar.open) / fx
    book.cash_aud -= spend
    book.shares += shares
    book.last_close = bar.close
    return Spec002Fill(
        side="buy",
        signal_session=signal_session,
        session=session,
        shares=shares,
        raw_open=bar.open,
        fill_price=fill_price,
        notional_aud=notional,
        commission_aud=commission,
        half_spread_aud=spread,
        fx_cost_aud=fx_cost,
        slippage_aud=slippage,
        usd_per_aud=fx,
    )


def _sell(
    book: _Book,
    shares: float,
    bar: DailyBar,
    session: date,
    signal_session: date,
    fx: float,
    costs: CostModel,
) -> Spec002Fill | None:
    if shares <= 0.0 or book.shares <= 0.0:
        return None
    quantity = min(shares, book.shares)
    fill_price = costs.sell_fill(bar.open)
    notional_usd = quantity * fill_price
    notional = notional_usd / fx
    commission = costs.commission_eur(notional)
    spread = costs.half_spread_eur(notional)
    fx_cost = costs.fx_cost_eur(notional)
    proceeds = notional - commission - spread - fx_cost
    slippage = quantity * (bar.open - fill_price) / fx
    book.cash_aud += proceeds
    book.shares -= quantity
    if book.shares <= 1e-12:
        book.shares = 0.0
    book.last_close = bar.close
    return Spec002Fill(
        side="sell",
        signal_session=signal_session,
        session=session,
        shares=quantity,
        raw_open=bar.open,
        fill_price=fill_price,
        notional_aud=notional,
        commission_aud=commission,
        half_spread_aud=spread,
        fx_cost_aud=fx_cost,
        slippage_aud=slippage,
        usd_per_aud=fx,
    )


def _mark(
    book: _Book,
    raw: Mapping[date, DailyBar],
    session: date,
    fx: float,
) -> EquityPoint:
    bar = raw.get(session)
    if bar is not None:
        book.last_close = bar.close
    price = book.last_close
    positions = book.shares * price / fx if price > 0.0 else 0.0
    equity = book.cash_aud + positions
    exposure = positions / equity if equity > 0.0 else 0.0
    return EquityPoint(
        session=session,
        equity_eur=equity,
        cash_eur=book.cash_aud,
        cash_usd=0.0,
        positions_eur=positions,
        exposure=exposure,
        usd_per_eur=fx,
    )


def _month_end_equity(equity: Sequence[EquityPoint]) -> tuple[tuple[date, float], ...]:
    rows: list[tuple[date, float]] = []
    for index, point in enumerate(equity):
        if index + 1 == len(equity) or (
            equity[index + 1].session.year != point.session.year
            or equity[index + 1].session.month != point.session.month
        ):
            rows.append((point.session, point.equity_eur))
    return tuple(rows)


def _is_month_end(sessions: Sequence[date], index: int) -> bool:
    session = sessions[index]
    if index + 1 == len(sessions):
        return True
    nxt = sessions[index + 1]
    return nxt.year != session.year or nxt.month != session.month


def _assert_lagged(fills: Sequence[Spec002Fill]) -> None:
    for fill in fills:
        if fill.session <= fill.signal_session:
            raise ValueError(
                f"fill on {fill.session.isoformat()} is not after signal "
                f"{fill.signal_session.isoformat()}"
            )


def _require_fx(fx: Mapping[date, float], session: date) -> float:
    rate = _last_on_or_before(fx, session)
    if rate is None or rate <= 0.0:
        raise ValueError(
            f"no USD-per-AUD rate known on or before {session.isoformat()}; parity is not assumed"
        )
    return rate


def _last_on_or_before(series: Mapping[date, float], session: date) -> float | None:
    value = _last_finite_on_or_before(series, session)
    if value is None or value <= 0.0:
        return None
    return value


def _last_yield_on_or_before(series: Mapping[date, float], session: date) -> float | None:
    return _last_finite_on_or_before(series, session)


def _last_finite_on_or_before(series: Mapping[date, float], session: date) -> float | None:
    if session in series:
        value = float(series[session])
        return value if math.isfinite(value) else None
    earlier = [day for day in series if day <= session]
    if not earlier:
        return None
    value = float(series[max(earlier)])
    return value if math.isfinite(value) else None


def load_cached_series(path_text: str) -> dict[date, float]:
    """Read ``session,value`` rows. Dates after the in-sample end are refused."""
    from pathlib import Path

    path = Path(path_text)
    rates: dict[date, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("session"):
            continue
        session_text, value_text = line.split(",", 1)
        session = date.fromisoformat(session_text)
        rates[session] = float(value_text)
    refuse_dates_after_in_sample(tuple(rates), what=f"a row in {path.name}")
    return rates


def cache_window_start() -> date:
    """First calendar day the SPEC-002 loader may request."""
    return LOOKBACK_START - timedelta(days=5)
