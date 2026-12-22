"""Event-ordered daily backtester.

Timing, on every session *t*:

1. Apply splits and cash dividends whose ex-date is *t* to shares held at the
   previous close.
2. Fill orders decided at an earlier close, at the raw open of *t*. Sells
   first, then buys.
3. Mark cash and positions at the raw close, converted to EUR.
4. Read targets for the close of *t* and queue orders for a later open.

Signals never see a later bar. Fills never use the signal session's prices.
``assert_paper_only`` runs before any simulation. This module does not talk
to a broker.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from systrade.backtest.costs import CostModel
from systrade.backtest.lookahead import assert_fills_are_lagged
from systrade.backtest.sizing import size_long_entry
from systrade.backtest.types import (
    BacktestConfig,
    BacktestResult,
    EquityPoint,
    Fill,
    MarketSlice,
    Order,
    SignalBook,
    SkipCounts,
    Trade,
)
from systrade.data.calendar import nyse_sessions
from systrade.data.model import CorporateAction, DailyBar
from systrade.safety import assert_paper_only


@dataclass
class _Position:
    shares: float
    entry_session: date
    entry_price: float
    entry_spend_eur: float
    entry_costs_eur: float
    dividends_eur: float = 0.0
    last_close: float = 0.0


@dataclass
class _SkipBox:
    zero_shares: int = 0
    insufficient_cash: int = 0
    no_fx: int = 0
    atr_zero: int = 0
    commission: int = 0
    max_positions: int = 0
    no_fill_bar: int = 0
    other: int = 0

    def add(self, reason: str) -> None:
        if reason == "zero_shares":
            self.zero_shares += 1
        elif reason == "insufficient_cash":
            self.insufficient_cash += 1
        elif reason == "no_fx":
            self.no_fx += 1
        elif reason == "atr_zero":
            self.atr_zero += 1
        elif reason == "commission":
            self.commission += 1
        elif reason == "max_positions":
            self.max_positions += 1
        elif reason == "no_fill_bar":
            self.no_fill_bar += 1
        else:
            self.other += 1

    def freeze(self) -> SkipCounts:
        return SkipCounts(
            zero_shares=self.zero_shares,
            insufficient_cash=self.insufficient_cash,
            no_fx=self.no_fx,
            atr_zero=self.atr_zero,
            commission=self.commission,
            max_positions=self.max_positions,
            no_fill_bar=self.no_fill_bar,
            other=self.other,
        )


@dataclass
class _Book:
    cash_eur: float
    cash_usd: float = 0.0
    positions: dict[str, _Position] = field(default_factory=dict)
    costs_paid_eur: float = 0.0
    dividends_eur: float = 0.0
    traded_notional_eur: float = 0.0


def run_backtest(
    markets: Sequence[MarketSlice],
    signals: SignalBook,
    fx_usd_per_eur: Mapping[date, float],
    config: BacktestConfig | None = None,
    *,
    sessions: Sequence[date] | None = None,
) -> BacktestResult:
    """Simulate the signal book. Same inputs always produce the same outputs."""
    assert_paper_only()
    settings = BacktestConfig() if config is None else config
    by_symbol = {market.symbol: market for market in markets}
    if len(by_symbol) != len(tuple(markets)):
        raise ValueError("markets must have unique symbols")
    calendar = tuple(sessions) if sessions is not None else _calendar_from_markets(markets)
    if calendar != tuple(sorted(calendar)) or len(set(calendar)) != len(calendar):
        raise ValueError("sessions must be unique and sorted")

    bars = {
        symbol: {bar.session: bar for bar in market.raw} for symbol, market in by_symbol.items()
    }
    actions = {symbol: _actions_by_session(market.actions) for symbol, market in by_symbol.items()}
    book = _Book(cash_eur=settings.starting_cash_eur)
    pending: list[Order] = []
    fills: list[Fill] = []
    trades: list[Trade] = []
    equity: list[EquityPoint] = []
    orders: list[Order] = []
    skips = _SkipBox()
    previous_targets = {symbol: 0 for symbol in by_symbol}

    for index, session in enumerate(calendar):
        fx = _require_fx(fx_usd_per_eur, session)
        _apply_corporate_actions(book, actions, session, fx)
        due = [order for order in pending if order.fill_session == session]
        pending = [order for order in pending if order.fill_session != session]
        _fill_due_orders(
            book,
            due,
            bars,
            calendar,
            session,
            fx_usd_per_eur,
            settings,
            fills,
            trades,
            skips,
        )
        equity.append(_mark(book, bars, session, fx))
        new_orders = _orders_from_close(
            by_symbol,
            signals,
            previous_targets,
            calendar,
            index,
            session,
            settings.fill_lag_sessions,
            skips,
        )
        pending.extend(new_orders)
        orders.extend(new_orders)

    assert_fills_are_lagged(fills)
    average_equity = (
        sum(point.equity_eur for point in equity) / len(equity)
        if equity
        else settings.starting_cash_eur
    )
    turnover = book.traded_notional_eur / average_equity if average_equity > 0.0 else 0.0
    return BacktestResult(
        config=settings,
        fills=tuple(fills),
        trades=tuple(trades),
        equity=tuple(equity),
        orders=tuple(orders),
        skips=skips.freeze(),
        costs_paid_eur=book.costs_paid_eur,
        turnover=turnover,
        dividends_eur=book.dividends_eur,
    )


def vectorised_zero_cost_equity(
    market: MarketSlice,
    targets: Mapping[date, int],
    stop_fraction: Mapping[date, float],
    fx_usd_per_eur: Mapping[date, float],
    config: BacktestConfig | None = None,
    *,
    sessions: Sequence[date] | None = None,
) -> tuple[float, ...]:
    """Independent zero-cost path for one name: lag the target, fill the next open.

    Share counts use the same SPEC-001 sizing rule. Costs must be zero. The
    event engine has to match this curve when costs are off.
    """
    settings = BacktestConfig() if config is None else config
    costs = settings.costs
    if (
        costs.commission_min_eur != 0.0
        or costs.slippage_bps != 0.0
        or costs.commission_bps != 0.0
        or costs.half_spread_bps != 0.0
        or costs.commission_fixed_eur != 0.0
        or costs.fx_conversion_bps != 0.0
    ):
        raise ValueError("vectorised reference requires a zero-cost model")
    calendar = tuple(sessions) if sessions is not None else tuple(bar.session for bar in market.raw)
    raw = {bar.session: bar for bar in market.raw}
    cash_eur = settings.starting_cash_eur
    shares = 0.0
    pending_entry: tuple[date, float] | None = None
    pending_exit_signal: date | None = None
    previous = 0
    curve: list[float] = []
    for index, session in enumerate(calendar):
        bar = raw.get(session)
        fx = _require_fx(fx_usd_per_eur, session)
        if bar is None:
            raise ValueError(f"missing bar on {session.isoformat()}")
        if pending_exit_signal is not None and shares > 0.0:
            signal_fx = _require_fx(fx_usd_per_eur, pending_exit_signal)
            cash_eur += shares * bar.open / signal_fx
            shares = 0.0
            pending_exit_signal = None
        if pending_entry is not None and shares == 0.0:
            signal_session, fraction = pending_entry
            signal_fx = _require_fx(fx_usd_per_eur, signal_session)
            decision = size_long_entry(
                equity_eur=cash_eur,
                risk_fraction=settings.risk_fraction,
                usd_per_eur=signal_fx,
                expected_fill=bar.open,
                stop_frac=fraction,
                max_weight=settings.max_weight,
                cash_eur=cash_eur,
                buy_cash_eur_per_share=bar.open / signal_fx,
                round_trip_commission_eur=0.0,
            )
            if decision.shares >= 1:
                cash_eur -= decision.shares * bar.open / signal_fx
                shares = float(decision.shares)
            pending_entry = None
        curve.append(cash_eur + shares * bar.close / fx)
        target = int(targets.get(session, 0))
        if previous == 0 and target == 1:
            entry_fraction = stop_fraction.get(session)
            can_fill = index + settings.fill_lag_sessions < len(calendar)
            if entry_fraction is not None and entry_fraction > 0.0 and can_fill:
                pending_entry = (session, entry_fraction)
        elif previous == 1 and target == 0 and (shares > 0.0 or pending_entry is not None):
            pending_exit_signal = session
            pending_entry = None
        previous = target
    return tuple(curve)


def _calendar_from_markets(markets: Sequence[MarketSlice]) -> tuple[date, ...]:
    sessions = {bar.session for market in markets for bar in market.raw}
    if not sessions:
        return ()
    return nyse_sessions(min(sessions), max(sessions))


def _actions_by_session(
    actions: Sequence[CorporateAction],
) -> dict[date, tuple[CorporateAction, ...]]:
    grouped: dict[date, list[CorporateAction]] = {}
    for action in actions:
        grouped.setdefault(action.session, []).append(action)
    return {session: tuple(items) for session, items in grouped.items()}


def _fx_on_or_before(fx: Mapping[date, float], session: date) -> float | None:
    if session in fx:
        rate = float(fx[session])
        return rate if rate > 0.0 else None
    earlier = [day for day in fx if day <= session]
    if not earlier:
        return None
    rate = float(fx[max(earlier)])
    return rate if rate > 0.0 else None


def _require_fx(fx: Mapping[date, float], session: date) -> float:
    rate = _fx_on_or_before(fx, session)
    if rate is None:
        raise ValueError(
            f"no USD-per-EUR rate known on or before {session.isoformat()}; parity is not assumed"
        )
    return rate


def _apply_corporate_actions(
    book: _Book,
    actions: Mapping[str, Mapping[date, tuple[CorporateAction, ...]]],
    session: date,
    fx: float,
) -> None:
    for symbol, position in book.positions.items():
        day_actions = actions.get(symbol, {}).get(session, ())
        if not day_actions:
            continue
        shares_before = position.shares
        dividend = sum(action.amount for action in day_actions if action.kind == "dividend")
        split = 1.0
        for action in day_actions:
            if action.kind == "split":
                split *= action.amount
        if dividend > 0.0:
            credited = (shares_before * dividend) / fx
            book.cash_eur += credited
            book.dividends_eur += credited
            position.dividends_eur += credited
        if split != 1.0:
            position.shares *= split
            if position.last_close > 0.0:
                position.last_close /= split


def _next_nyse_after(calendar: Sequence[date], session: date) -> date | None:
    for day in calendar:
        if day > session:
            return day
    return None


def _fill_due_orders(
    book: _Book,
    due: Sequence[Order],
    bars: Mapping[str, Mapping[date, DailyBar]],
    calendar: Sequence[date],
    session: date,
    fx_map: Mapping[date, float],
    settings: BacktestConfig,
    fills: list[Fill],
    trades: list[Trade],
    skips: _SkipBox,
) -> None:
    sells = [order for order in due if order.side == "sell"]
    buys = [order for order in due if order.side == "buy"]
    buys.sort(key=lambda order: (-order.rank_score, order.symbol))
    for order in sells:
        _fill_sell(book, order, bars, calendar, session, fx_map, settings, fills, trades, skips)
    held = len(book.positions)
    for order in buys:
        if order.symbol in book.positions:
            continue
        if held >= settings.max_positions:
            skips.add("max_positions")
            continue
        if _fill_buy(book, order, bars, calendar, session, fx_map, settings, fills, skips):
            held += 1


def _fill_bar_ok(
    order: Order,
    bars: Mapping[str, Mapping[date, DailyBar]],
    calendar: Sequence[date],
    session: date,
    lag: int,
) -> DailyBar | None:
    if lag == 1:
        expected = _next_nyse_after(calendar, order.signal_session)
        if expected != session:
            return None
    bar = bars.get(order.symbol, {}).get(session)
    if bar is None or bar.volume <= 0.0 or bar.open <= 0.0:
        return None
    return bar


def _fill_sell(
    book: _Book,
    order: Order,
    bars: Mapping[str, Mapping[date, DailyBar]],
    calendar: Sequence[date],
    session: date,
    fx_map: Mapping[date, float],
    settings: BacktestConfig,
    fills: list[Fill],
    trades: list[Trade],
    skips: _SkipBox,
) -> None:
    position = book.positions.get(order.symbol)
    if position is None:
        return
    bar = _fill_bar_ok(order, bars, calendar, session, settings.fill_lag_sessions)
    if bar is None:
        skips.add("no_fill_bar")
        return
    fx = _fx_on_or_before(fx_map, order.signal_session)
    if fx is None:
        skips.add("no_fx")
        return
    costs = settings.costs
    fill_price = costs.sell_fill(bar.open)
    notional_usd = position.shares * fill_price
    notional_eur = notional_usd / fx
    commission = costs.commission_eur(notional_eur)
    spread = costs.half_spread_eur(notional_eur)
    fx_cost = costs.fx_cost_eur(notional_eur)
    proceeds = notional_eur - commission - spread - fx_cost
    book.cash_eur += proceeds
    book.costs_paid_eur += commission + spread + fx_cost
    book.traded_notional_eur += notional_eur
    fills.append(
        Fill(
            symbol=order.symbol,
            side="sell",
            signal_session=order.signal_session,
            session=session,
            shares=position.shares,
            raw_open=bar.open,
            fill_price=fill_price,
            notional_usd=notional_usd,
            notional_eur=notional_eur,
            commission_eur=commission,
            half_spread_eur=spread,
            fx_cost_eur=fx_cost,
            usd_per_eur=fx,
        )
    )
    pnl = proceeds + position.dividends_eur - position.entry_spend_eur
    trades.append(
        Trade(
            symbol=order.symbol,
            entry_session=position.entry_session,
            exit_session=session,
            shares=position.shares,
            entry_price=position.entry_price,
            exit_price=fill_price,
            pnl_eur=pnl,
            costs_eur=position.entry_costs_eur + commission + spread + fx_cost,
            dividends_eur=position.dividends_eur,
        )
    )
    del book.positions[order.symbol]


def _fill_buy(
    book: _Book,
    order: Order,
    bars: Mapping[str, Mapping[date, DailyBar]],
    calendar: Sequence[date],
    session: date,
    fx_map: Mapping[date, float],
    settings: BacktestConfig,
    fills: list[Fill],
    skips: _SkipBox,
) -> bool:
    bar = _fill_bar_ok(order, bars, calendar, session, settings.fill_lag_sessions)
    if bar is None:
        skips.add("no_fill_bar")
        return False
    if order.stop_fraction is None or order.stop_fraction <= 0.0:
        skips.add("atr_zero")
        return False
    fx = _fx_on_or_before(fx_map, order.signal_session)
    if fx is None:
        skips.add("no_fx")
        return False
    costs = settings.costs
    fill_price = costs.buy_fill(bar.open)
    equity_eur = _equity_at_open(book, bars, session, fx)
    one_notional_eur = fill_price / fx
    per_share = (
        one_notional_eur
        + costs.commission_eur(one_notional_eur)
        + costs.half_spread_eur(one_notional_eur)
        + costs.fx_cost_eur(one_notional_eur)
    )
    decision = size_long_entry(
        equity_eur=equity_eur,
        risk_fraction=settings.risk_fraction,
        usd_per_eur=fx,
        expected_fill=fill_price,
        stop_frac=order.stop_fraction,
        max_weight=settings.max_weight,
        cash_eur=book.cash_eur,
        buy_cash_eur_per_share=per_share,
        round_trip_commission_eur=0.0,
    )
    if decision.skipped:
        skips.add(decision.skip_reason or "other")
        return False
    shares = decision.shares
    notional_usd = shares * fill_price
    notional_eur = notional_usd / fx
    round_trip = costs.round_trip_commission_eur(notional_eur)
    risk_budget = settings.risk_fraction * equity_eur
    if round_trip > 0.5 * risk_budget:
        skips.add("commission")
        return False
    commission = costs.commission_eur(notional_eur)
    spread = costs.half_spread_eur(notional_eur)
    fx_cost = costs.fx_cost_eur(notional_eur)
    spend = notional_eur + commission + spread + fx_cost
    if spend > book.cash_eur + 1e-9:
        affordable = _affordable_shares(book.cash_eur, fill_price, fx, costs)
        if affordable < 1:
            skips.add("insufficient_cash")
            return False
        shares = min(shares, affordable)
        notional_usd = shares * fill_price
        notional_eur = notional_usd / fx
        commission = costs.commission_eur(notional_eur)
        spread = costs.half_spread_eur(notional_eur)
        fx_cost = costs.fx_cost_eur(notional_eur)
        spend = notional_eur + commission + spread + fx_cost
        if spend > book.cash_eur + 1e-9 or shares < 1:
            skips.add("insufficient_cash")
            return False
    gross = _gross_exposure_at_open(book, bars, session, fx) + notional_eur
    if equity_eur > 0.0 and gross / equity_eur > settings.max_gross_exposure + 1e-9:
        skips.add("insufficient_cash")
        return False
    book.cash_eur -= spend
    book.costs_paid_eur += commission + spread + fx_cost
    book.traded_notional_eur += notional_eur
    book.positions[order.symbol] = _Position(
        shares=float(shares),
        entry_session=session,
        entry_price=fill_price,
        entry_spend_eur=spend,
        entry_costs_eur=commission + spread + fx_cost,
        last_close=bar.close,
    )
    fills.append(
        Fill(
            symbol=order.symbol,
            side="buy",
            signal_session=order.signal_session,
            session=session,
            shares=float(shares),
            raw_open=bar.open,
            fill_price=fill_price,
            notional_usd=notional_usd,
            notional_eur=notional_eur,
            commission_eur=commission,
            half_spread_eur=spread,
            fx_cost_eur=fx_cost,
            usd_per_eur=fx,
        )
    )
    return True


def _affordable_shares(cash_eur: float, fill_price: float, fx: float, costs: CostModel) -> int:
    shares = int(cash_eur / (fill_price / fx))
    while shares >= 1:
        notional_eur = shares * fill_price / fx
        spend = (
            notional_eur
            + costs.commission_eur(notional_eur)
            + costs.half_spread_eur(notional_eur)
            + costs.fx_cost_eur(notional_eur)
        )
        if spend <= cash_eur + 1e-9:
            return shares
        shares -= 1
    return 0


def _price_at_open(
    book: _Book,
    bars: Mapping[str, Mapping[date, DailyBar]],
    symbol: str,
    session: date,
) -> float:
    bar = bars.get(symbol, {}).get(session)
    if bar is not None:
        return bar.open
    return book.positions[symbol].last_close or book.positions[symbol].entry_price


def _equity_at_open(
    book: _Book,
    bars: Mapping[str, Mapping[date, DailyBar]],
    session: date,
    fx: float,
) -> float:
    positions = 0.0
    for symbol, position in book.positions.items():
        positions += position.shares * _price_at_open(book, bars, symbol, session) / fx
    return book.cash_eur + book.cash_usd / fx + positions


def _gross_exposure_at_open(
    book: _Book,
    bars: Mapping[str, Mapping[date, DailyBar]],
    session: date,
    fx: float,
) -> float:
    total = 0.0
    for symbol, position in book.positions.items():
        total += position.shares * _price_at_open(book, bars, symbol, session) / fx
    return total


def _mark(
    book: _Book,
    bars: Mapping[str, Mapping[date, DailyBar]],
    session: date,
    fx: float,
) -> EquityPoint:
    positions_eur = 0.0
    for symbol, position in book.positions.items():
        bar = bars.get(symbol, {}).get(session)
        if bar is not None:
            position.last_close = bar.close
        price = position.last_close if position.last_close > 0.0 else position.entry_price
        positions_eur += position.shares * price / fx
    equity = book.cash_eur + book.cash_usd / fx + positions_eur
    exposure = positions_eur / equity if equity > 0.0 else 0.0
    return EquityPoint(
        session=session,
        equity_eur=equity,
        cash_eur=book.cash_eur,
        cash_usd=book.cash_usd,
        positions_eur=positions_eur,
        exposure=exposure,
        usd_per_eur=fx,
    )


def _orders_from_close(
    markets: Mapping[str, MarketSlice],
    signals: SignalBook,
    previous_targets: dict[str, int],
    calendar: Sequence[date],
    index: int,
    session: date,
    lag: int,
    skips: _SkipBox,
) -> list[Order]:
    fill_index = index + lag
    fill_session = calendar[fill_index] if fill_index < len(calendar) else None
    created: list[Order] = []
    for symbol in sorted(markets):
        series = signals.targets.get(symbol, {})
        target = int(series.get(session, previous_targets[symbol]))
        if target not in (0, 1):
            raise ValueError(f"{symbol} target on {session.isoformat()} must be 0 or 1")
        previous = previous_targets[symbol]
        previous_targets[symbol] = target
        if previous == target:
            continue
        if fill_session is None:
            skips.add("no_fill_bar")
            continue
        if previous == 0 and target == 1:
            fraction = signals.stop_fraction.get(symbol, {}).get(session)
            score = float(signals.rank_score.get(symbol, {}).get(session, 0.0))
            created.append(
                Order(
                    symbol=symbol,
                    side="buy",
                    signal_session=session,
                    fill_session=fill_session,
                    stop_fraction=fraction,
                    rank_score=score,
                )
            )
        elif previous == 1 and target == 0:
            created.append(
                Order(
                    symbol=symbol,
                    side="sell",
                    signal_session=session,
                    fill_session=fill_session,
                    stop_fraction=None,
                    rank_score=0.0,
                )
            )
    return created
