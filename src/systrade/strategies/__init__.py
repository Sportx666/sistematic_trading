"""Strategy implementations.

Each strategy has a spec in ``strategies/``. SPEC-001 records the owner's
choice of an ATR trailing stop. The signals follow that file.
"""

from systrade.strategies.trend_following import (
    TrendFollowingParams,
    signals_from_ohlc,
    simple_atr,
    simple_sma,
    target_signals,
)

__all__ = [
    "TrendFollowingParams",
    "signals_from_ohlc",
    "simple_atr",
    "simple_sma",
    "target_signals",
]
