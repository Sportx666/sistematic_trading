"""SPEC-002 signals on hand-built month-end bars. Not market data."""

from __future__ import annotations

from datetime import date

import pytest

from systrade.data.calendar import nyse_sessions
from systrade.strategies.absolute_momentum import (
    AbsoluteMomentumParams,
    absolute_momentum_targets,
    month_end_sessions,
    spy_total_return,
    tbill_monthly_return,
    tbill_trailing_return,
)


def _month_ends_through(start: date, end: date) -> tuple[date, ...]:
    return month_end_sessions(nyse_sessions(start, end))


def test_default_parameters_match_the_spec() -> None:
    params = AbsoluteMomentumParams()
    assert params.lookback_months == 12
    assert params.invested_weight == 1.0


def test_lookback_is_not_searchable() -> None:
    with pytest.raises(ValueError, match="lookback_months"):
        AbsoluteMomentumParams(lookback_months=6)
    with pytest.raises(TypeError):
        AbsoluteMomentumParams(lookback_months=True)  # type: ignore[arg-type]


def test_weight_must_be_a_tenth() -> None:
    assert AbsoluteMomentumParams(invested_weight=0.7).invested_weight == 0.7
    with pytest.raises(ValueError, match="multiple of 0.1"):
        AbsoluteMomentumParams(invested_weight=0.75)


def test_month_end_is_the_last_session_of_the_month() -> None:
    sessions = nyse_sessions(date(2010, 1, 1), date(2010, 2, 28))
    ends = month_end_sessions(sessions)
    assert ends[0] == date(2010, 1, 29)
    assert ends[1] == date(2010, 2, 26)
    assert date(2010, 1, 28) not in ends


def test_tbill_monthly_conversion() -> None:
    monthly = tbill_monthly_return(12.0)
    assert monthly == pytest.approx((1.12) ** (1.0 / 12.0) - 1.0)


def test_signal_uses_month_end_closes_only() -> None:
    sessions = nyse_sessions(date(2009, 1, 1), date(2010, 2, 26))
    ends = month_end_sessions(sessions)
    assert len(ends) >= 14
    closes = {session: 100.0 for session in sessions}
    first_signal = ends[12]
    lookback = ends[0]
    for session in sessions:
        if session > lookback:
            closes[session] = 130.0
    yields = {session: 0.0 for session in sessions}
    targets = absolute_momentum_targets(sessions, closes, yields)
    prior = [session for session in sessions if session < first_signal]
    assert all(targets[session] == 0.0 for session in prior)
    held = [session for session in sessions if first_signal <= session < ends[13]]
    assert held
    assert all(targets[session] == 1.0 for session in held)
    # A crash on a non-month-end session does not change the held target.
    mid = next(session for session in sessions if session > first_signal and session not in ends)
    closes[mid] = 10.0
    again = absolute_momentum_targets(sessions, closes, yields)
    assert again[mid] == 1.0
    assert again[first_signal] == 1.0


def test_equality_holds_cash() -> None:
    sessions = nyse_sessions(date(2009, 1, 1), date(2010, 1, 29))
    ends = month_end_sessions(sessions)
    closes = {session: 100.0 for session in sessions}
    yields = {session: 0.0 for session in sessions}
    targets = absolute_momentum_targets(sessions, closes, yields)
    assert targets[ends[-1]] == 0.0


def test_spy_must_beat_tbills() -> None:
    sessions = nyse_sessions(date(2009, 1, 1), date(2010, 1, 29))
    ends = month_end_sessions(sessions)
    closes = {session: 100.0 for session in sessions}
    closes[ends[-1]] = 101.0
    low_yield = {session: 0.0 for session in sessions}
    high_yield = {session: 12.0 for session in sessions}
    assert absolute_momentum_targets(sessions, closes, low_yield)[ends[-1]] == 1.0
    assert absolute_momentum_targets(sessions, closes, high_yield)[ends[-1]] == 0.0
    trailing = tbill_trailing_return(ends, high_yield, ends[-1], 12)
    assert trailing is not None
    assert spy_total_return(101.0, 100.0) < trailing


def test_changing_a_later_close_does_not_change_an_earlier_target() -> None:
    sessions = nyse_sessions(date(2009, 1, 1), date(2010, 3, 31))
    ends = month_end_sessions(sessions)
    closes = {session: 100.0 + index for index, session in enumerate(sessions)}
    yields = {session: 1.0 for session in sessions}
    before = absolute_momentum_targets(sessions, closes, yields)
    pivot = ends[-2]
    closes[ends[-1]] = 1.0
    after = absolute_momentum_targets(sessions, closes, yields)
    for session in sessions:
        if session <= pivot:
            assert after[session] == before[session]
    assert before[pivot] in (0.0, 1.0)
