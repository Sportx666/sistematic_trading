"""SPEC-002 absolute momentum: SPY or cash after each month-end close.

The rules are ``strategies/SPEC-002-sp500-absolute-momentum.md``. On the last
NYSE session of each month the 12-month total return of SPY in USD is compared
with the compound 12-month T-bill return. The target is ``invested_weight``
when SPY is strictly higher, otherwise cash. This module computes that target.
It does not size a fill, convert FX, read the cache, or place an order.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

LOOKBACK_MONTHS = 12
DEFAULT_INVESTED_WEIGHT = 1.0
ALLOWED_WEIGHTS = tuple(round(step / 10.0, 1) for step in range(1, 11))


@dataclass(frozen=True)
class AbsoluteMomentumParams:
    """The two free parameters of SPEC-002.

    ``lookback_months`` is fixed at 12. ``invested_weight`` is the fraction of
    equity held in SPY when the signal is long. It starts at 1.0 and may be
    reduced only by the spec's in-sample drawdown rule.
    """

    lookback_months: int = LOOKBACK_MONTHS
    invested_weight: float = DEFAULT_INVESTED_WEIGHT

    def __post_init__(self) -> None:
        _require_int("lookback_months", self.lookback_months)
        if self.lookback_months != LOOKBACK_MONTHS:
            raise ValueError("lookback_months must be 12; SPEC-002 does not search it")
        _require_weight(self.invested_weight)


def month_end_sessions(sessions: Sequence[date]) -> tuple[date, ...]:
    """Last session of each calendar month in ``sessions``.

    ``sessions`` must be unique and sorted. A month whose last stored session
    is not the last NYSE session of that month is still treated as a month-end
    of this series: the caller is responsible for passing a complete calendar.
    """
    ordered = _unique_sorted(sessions)
    ends: list[date] = []
    for index, session in enumerate(ordered):
        if index + 1 == len(ordered) or (
            ordered[index + 1].year != session.year or ordered[index + 1].month != session.month
        ):
            ends.append(session)
    return tuple(ends)


def tbill_monthly_return(yield_percent: float) -> float:
    """Convert an annualised ``^IRX`` yield in percent to a monthly return."""
    _require_finite("yield_percent", yield_percent)
    return float((1.0 + yield_percent / 100.0) ** (1.0 / 12.0) - 1.0)


def tbill_daily_return(yield_percent: float) -> float:
    """Convert an annualised ``^IRX`` yield in percent to a daily return."""
    _require_finite("yield_percent", yield_percent)
    return float((1.0 + yield_percent / 100.0) ** (1.0 / 252.0) - 1.0)


def spy_total_return(close_now: float, close_lookback: float) -> float:
    """USD total return from the lookback adjusted close to today's."""
    _require_positive("close_now", close_now)
    _require_positive("close_lookback", close_lookback)
    return close_now / close_lookback - 1.0


def tbill_trailing_return(
    month_ends: Sequence[date],
    yields: Mapping[date, float],
    end_session: date,
    lookback_months: int,
) -> float | None:
    """Compound T-bill return over ``lookback_months`` month-ends ending at ``end_session``.

    Returns ``None`` when any required month-end yield is missing.
    """
    if end_session not in month_ends:
        raise ValueError(f"{end_session.isoformat()} is not a month-end session")
    index = tuple(month_ends).index(end_session)
    if index + 1 < lookback_months:
        return None
    window = tuple(month_ends)[index + 1 - lookback_months : index + 1]
    growth = 1.0
    for session in window:
        printed = _last_on_or_before(yields, session)
        if printed is None:
            return None
        growth *= 1.0 + tbill_monthly_return(printed)
    return growth - 1.0


def absolute_momentum_targets(
    sessions: Sequence[date],
    close_adj: Mapping[date, float],
    irx_yield: Mapping[date, float],
    params: AbsoluteMomentumParams | None = None,
) -> dict[date, float]:
    """Target weight on every session. Month-end decisions are held until the next one.

    A session's target uses only closes, yields and the calendar through that
    session. Changing a later bar must not change an earlier target.
    """
    settings = AbsoluteMomentumParams() if params is None else params
    ordered = _unique_sorted(sessions)
    ends = month_end_sessions(ordered)
    end_set = set(ends)
    targets: dict[date, float] = {}
    current = 0.0
    for session in ordered:
        if session in end_set:
            current = _month_end_target(session, ends, close_adj, irx_yield, settings)
        targets[session] = current
    return targets


def _month_end_target(
    session: date,
    ends: Sequence[date],
    close_adj: Mapping[date, float],
    irx_yield: Mapping[date, float],
    params: AbsoluteMomentumParams,
) -> float:
    index = tuple(ends).index(session)
    if index < params.lookback_months:
        return 0.0
    lookback = ends[index - params.lookback_months]
    close_now = close_adj.get(session)
    close_then = close_adj.get(lookback)
    if close_now is None or close_then is None:
        return 0.0
    tbill = tbill_trailing_return(ends, irx_yield, session, params.lookback_months)
    if tbill is None:
        return 0.0
    spy = spy_total_return(close_now, close_then)
    if spy > tbill:
        return params.invested_weight
    return 0.0


def _last_on_or_before(series: Mapping[date, float], session: date) -> float | None:
    if session in series:
        value = float(series[session])
        return value if math.isfinite(value) else None
    earlier = [day for day in series if day <= session]
    if not earlier:
        return None
    value = float(series[max(earlier)])
    return value if math.isfinite(value) else None


def _unique_sorted(sessions: Sequence[date]) -> tuple[date, ...]:
    ordered = tuple(sessions)
    if ordered != tuple(sorted(ordered)) or len(set(ordered)) != len(ordered):
        raise ValueError("sessions must be unique and sorted")
    return ordered


def _require_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")


def _require_weight(value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("invested_weight must be a real number")
    weight = float(value)
    if not any(abs(weight - allowed) < 1e-12 for allowed in ALLOWED_WEIGHTS):
        raise ValueError("invested_weight must be a multiple of 0.1 from 0.1 to 1.0")


def _require_finite(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{name} must be a real number")
    if not math.isfinite(float(value)):
        raise ValueError(f"{name} must be finite")


def _require_positive(name: str, value: float) -> None:
    _require_finite(name, value)
    if float(value) <= 0.0:
        raise ValueError(f"{name} must be positive")
