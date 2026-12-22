"""Look-ahead checks for fills and decisions.

A signal computed at the close of day *t* may fill at the open of a later
session only. A fill on the signal session, or earlier, is unlagged.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from systrade.backtest.types import Fill


class UnlaggedSignalError(ValueError):
    """A fill used a signal from the same session or a later one."""


def unlagged_fills(fills: Sequence[Fill]) -> tuple[Fill, ...]:
    """Fills whose session is not strictly after the signal session."""
    return tuple(fill for fill in fills if fill.session <= fill.signal_session)


def assert_fills_are_lagged(fills: Sequence[Fill]) -> None:
    """Raise if any fill is on or before its signal session."""
    bad = unlagged_fills(fills)
    if bad:
        first = bad[0]
        raise UnlaggedSignalError(
            f"{first.symbol} fill on {first.session.isoformat()} is not after "
            f"signal session {first.signal_session.isoformat()}"
        )


def session_is_after(later: date, earlier: date) -> bool:
    return later > earlier
