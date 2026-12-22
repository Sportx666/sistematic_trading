"""Whole-share position sizing for a long-only cash account.

SPEC-001 section 6 is the rule used by that strategy. The adjusted stop
distance ``k * ATR`` is turned into a fraction of the adjusted close, then
applied to the slipped raw fill. A euro risk budget is converted with the
dollars-per-euro rate known at the signal close. Parity is never assumed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class SizeDecision:
    """Share count, or a skip with the reason the issue asks to count."""

    shares: int
    skip_reason: str | None

    @property
    def skipped(self) -> bool:
        return self.shares < 1


def stop_fraction(atr: float, close_adj: float, atr_multiple: float) -> float:
    """``k * ATR / close`` in adjusted units. A return, so it maps onto a raw fill."""
    _positive(atr, "atr")
    _positive(close_adj, "close_adj")
    _positive(atr_multiple, "atr_multiple")
    return (atr_multiple * atr) / close_adj


def size_long_entry(
    *,
    equity_eur: float,
    risk_fraction: float,
    usd_per_eur: float,
    expected_fill: float,
    stop_frac: float,
    max_weight: float,
    cash_eur: float,
    buy_cash_eur_per_share: float,
    round_trip_commission_eur: float,
    commission_skip_fraction: float = 0.5,
) -> SizeDecision:
    """Shares to buy, or why the entry is skipped.

    ``expected_fill`` is the slipped raw open. ``stop_frac`` is the adjusted
    stop distance divided by the adjusted close on the signal bar.
    ``buy_cash_eur_per_share`` is the EUR cash needed for one share, including
    commission, half-spread and FX conversion on that share.
    """
    _positive(equity_eur, "equity_eur")
    _positive(risk_fraction, "risk_fraction")
    _positive(usd_per_eur, "usd_per_eur")
    _positive(expected_fill, "expected_fill")
    _positive(stop_frac, "stop_frac")
    _positive(max_weight, "max_weight")
    if cash_eur < 0.0 or not math.isfinite(cash_eur):
        raise ValueError("cash_eur must be a non-negative finite number")
    _positive(buy_cash_eur_per_share, "buy_cash_eur_per_share")
    if round_trip_commission_eur < 0.0 or not math.isfinite(round_trip_commission_eur):
        raise ValueError("round_trip_commission_eur must be a non-negative finite number")

    risk_budget_eur = risk_fraction * equity_eur
    if round_trip_commission_eur > commission_skip_fraction * risk_budget_eur:
        return SizeDecision(0, "commission")

    risk_budget_usd = risk_budget_eur * usd_per_eur
    risk_per_share = expected_fill * stop_frac
    risk_shares = math.floor(risk_budget_usd / risk_per_share)
    equity_usd = equity_eur * usd_per_eur
    cap_shares = math.floor(max_weight * equity_usd / expected_fill)
    shares = min(risk_shares, cap_shares)
    if shares < 1:
        return SizeDecision(0, "zero_shares")

    affordable = math.floor(cash_eur / buy_cash_eur_per_share)
    if affordable < 1:
        return SizeDecision(0, "insufficient_cash")
    if affordable < shares:
        shares = affordable
    if shares < 1:
        return SizeDecision(0, "insufficient_cash")
    return SizeDecision(shares, None)


def _positive(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{name} must be a real number")
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(f"{name} must be a positive finite number")
