"""Strategy implementations.

Each strategy has a spec in ``strategies/``. SPEC-001 is a draft until the
owner approves it; the signals are not final until that approval.
"""

from systrade.strategies.trend_following import (
    TrendFollowingParams,
    signals_from_closes,
    target_signals,
)

__all__ = [
    "TrendFollowingParams",
    "signals_from_closes",
    "target_signals",
]
