"""SPEC-002 AUD runner on synthetic bars. No network, no market data."""

from __future__ import annotations

from datetime import date

import pytest

from systrade.backtest.costs import CostModel
from systrade.backtest.spec002 import (
    IN_SAMPLE_END,
    SPEC002_COSTS,
    refuse_dates_after_in_sample,
    refuse_reserved_period,
    run_spec002,
    tbill_hurdle_curve,
)
from systrade.data.adjust import build_history
from systrade.data.calendar import nyse_sessions
from systrade.data.model import DailyBar, SymbolHistory
from systrade.strategies.absolute_momentum import month_end_sessions


def _bar(session: date, price: float, *, open_: float | None = None) -> DailyBar:
    open_price = price if open_ is None else open_
    high = max(open_price, price)
    low = min(open_price, price)
    return DailyBar(session, open_price, high, low, price, 1_000.0)


def _history(closes: dict[date, float], sessions: tuple[date, ...]) -> SymbolHistory:
    raw = tuple(_bar(session, closes[session]) for session in sessions)
    return build_history("SPY", raw, ())


def _window() -> tuple[date, ...]:
    return nyse_sessions(date(2005, 6, 1), date(2006, 8, 31))


def _rising_closes(sessions: tuple[date, ...]) -> dict[date, float]:
    closes: dict[date, float] = {}
    price = 100.0
    for session in sessions:
        closes[session] = price
        price += 0.05
    return closes


def test_date_guard_rejects_a_print_after_2016() -> None:
    with pytest.raises(ValueError, match="after 2016-12-31"):
        refuse_dates_after_in_sample((date(2016, 12, 30), date(2017, 1, 3)), what="a SPY bar")


def test_reserved_period_is_refused() -> None:
    with pytest.raises(ValueError, match="reserved"):
        refuse_reserved_period(date(2006, 6, 1), date(2017, 1, 3))
    with pytest.raises(ValueError, match="2006-06-01"):
        refuse_reserved_period(date(2006, 5, 1), date(2016, 12, 31))


def test_run_refuses_a_spy_bar_after_the_cutoff() -> None:
    sessions = nyse_sessions(date(2005, 6, 1), date(2006, 7, 31))
    closes = _rising_closes(sessions)
    history = _history(closes, sessions)
    late = _bar(date(2017, 1, 3), 100.0)
    tainted = SymbolHistory(
        symbol="SPY",
        bars=history.bars + (late,),
        adjusted=history.adjusted + (late,),
        actions=(),
    )
    fx = {session: 0.75 for session in sessions}
    yields = {session: 1.0 for session in sessions}
    with pytest.raises(ValueError, match="after 2016-12-31"):
        run_spec002(
            tainted,
            fx,
            yields,
            start=date(2006, 6, 1),
            end=date(2006, 7, 31),
        )


def test_fill_is_the_next_open_after_month_end() -> None:
    sessions = _window()
    closes = _rising_closes(sessions)
    history = _history(closes, sessions)
    fx = {session: 0.80 for session in sessions}
    yields = {session: 0.0 for session in sessions}
    result = run_spec002(
        history,
        fx,
        yields,
        start=date(2006, 6, 1),
        end=date(2006, 8, 31),
        costs=SPEC002_COSTS,
    )
    assert result.fills
    first = result.fills[0]
    ends = month_end_sessions(sessions)
    assert first.signal_session in ends
    assert first.session > first.signal_session
    assert first.session == next(session for session in sessions if session > first.signal_session)
    eval_first = date(2006, 6, 1)
    assert result.equity[0].session == eval_first
    assert result.equity[0].positions_eur == 0.0


def test_cash_leg_stays_in_cash_when_spy_lags_tbills() -> None:
    sessions = _window()
    closes = {session: 100.0 for session in sessions}
    history = _history(closes, sessions)
    fx = {session: 0.80 for session in sessions}
    yields = {session: 5.0 for session in sessions}
    result = run_spec002(
        history,
        fx,
        yields,
        start=date(2006, 6, 1),
        end=date(2006, 8, 31),
        cash_earns_tbill=False,
    )
    assert result.fills == ()
    assert result.switches == 0
    assert all(point.positions_eur == 0.0 for point in result.equity)
    assert result.equity[-1].equity_eur == pytest.approx(2_000.0)


def test_fx_conversion_marks_usd_exposure_in_aud() -> None:
    sessions = _window()
    closes = _rising_closes(sessions)
    history = _history(closes, sessions)
    yields = {session: 0.0 for session in sessions}
    cheap = run_spec002(
        history,
        {session: 0.50 for session in sessions},
        yields,
        start=date(2006, 6, 1),
        end=date(2006, 8, 31),
        costs=CostModel(
            commission_fixed_eur=0.0,
            commission_bps=0.0,
            commission_min_eur=0.0,
            half_spread_bps=0.0,
            slippage_bps=0.0,
            fx_conversion_bps=0.0,
        ),
    )
    rich = run_spec002(
        history,
        {session: 1.00 for session in sessions},
        yields,
        start=date(2006, 6, 1),
        end=date(2006, 8, 31),
        costs=CostModel(
            commission_fixed_eur=0.0,
            commission_bps=0.0,
            commission_min_eur=0.0,
            half_spread_bps=0.0,
            slippage_bps=0.0,
            fx_conversion_bps=0.0,
        ),
    )
    assert cheap.fills and rich.fills
    cheap_fill = cheap.fills[0]
    rich_fill = rich.fills[0]
    # Twice the USD-per-AUD rate buys twice the USD shares from the same AUD cash.
    assert rich_fill.shares == pytest.approx(2.0 * cheap_fill.shares, rel=1e-6)
    cheap_pos = next(point.positions_eur for point in cheap.equity if point.positions_eur > 0.0)
    rich_pos = next(point.positions_eur for point in rich.equity if point.positions_eur > 0.0)
    assert cheap_pos == pytest.approx(rich_pos, rel=1e-6)


def test_fee_charges_fx_spread_and_slippage() -> None:
    sessions = _window()
    closes = _rising_closes(sessions)
    history = _history(closes, sessions)
    fx = {session: 0.80 for session in sessions}
    yields = {session: 0.0 for session in sessions}
    result = run_spec002(
        history,
        fx,
        yields,
        start=date(2006, 6, 1),
        end=date(2006, 8, 31),
        costs=SPEC002_COSTS,
    )
    buy = next(fill for fill in result.fills if fill.side == "buy")
    assert buy.commission_aud == 0.0
    assert buy.fx_cost_aud == pytest.approx(0.0015 * buy.notional_aud)
    assert buy.half_spread_aud == pytest.approx(0.0001 * buy.notional_aud)
    assert buy.fill_price == pytest.approx(buy.raw_open * 1.0005)
    assert buy.slippage_aud > 0.0
    assert result.costs_paid_aud > 0.0
    assert SPEC002_COSTS.fx_conversion_bps == 15.0
    assert SPEC002_COSTS.commission_bps == 0.0
    assert SPEC002_COSTS.commission_min_eur == 0.0


def test_cash_earns_tbill_in_the_sensitivity() -> None:
    sessions = _window()
    closes = {session: 100.0 for session in sessions}
    history = _history(closes, sessions)
    fx = {session: 0.80 for session in sessions}
    yields = {session: 12.0 for session in sessions}
    flat = run_spec002(
        history,
        fx,
        yields,
        start=date(2006, 6, 1),
        end=date(2006, 8, 31),
        cash_earns_tbill=False,
    )
    paid = run_spec002(
        history,
        fx,
        yields,
        start=date(2006, 6, 1),
        end=date(2006, 8, 31),
        cash_earns_tbill=True,
    )
    assert paid.equity[-1].equity_eur > flat.equity[-1].equity_eur
    hurdle = tbill_hurdle_curve(
        tuple(point.session for point in flat.equity),
        yields,
    )
    assert hurdle[0].equity_eur == pytest.approx(2_000.0)
    assert hurdle[-1].equity_eur > 2_000.0


def test_in_sample_end_constant() -> None:
    assert date(2016, 12, 31) == IN_SAMPLE_END
