"""Retail cost model for daily fills.

SPEC-001 section 8 fixes the defaults used by that strategy: commission is the
greater of €1 and 5 bp of EUR notional, half-spread is 1 bp per fill, and
slippage is 5 bp against the trader. Those figures are the spec's assumptions,
not a live broker quote.

``commission_fixed_eur`` is available so a ticket fee can be added later. The
SPEC-001 default is 0. FX conversion cost defaults to 0 because SPEC-001 does
not set one; that zero is an assumption, labelled in the report.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class CostModel:
    """Per-fill costs. ``multiplier`` scales every component, including the minimum."""

    commission_fixed_eur: float = 0.0
    commission_bps: float = 5.0
    commission_min_eur: float = 1.0
    half_spread_bps: float = 1.0
    slippage_bps: float = 5.0
    fx_conversion_bps: float = 0.0
    multiplier: float = 1.0

    def __post_init__(self) -> None:
        for name in (
            "commission_fixed_eur",
            "commission_bps",
            "commission_min_eur",
            "half_spread_bps",
            "slippage_bps",
            "fx_conversion_bps",
            "multiplier",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise TypeError(f"{name} must be a real number")
            number = float(value)
            if not math.isfinite(number) or number < 0.0:
                raise ValueError(f"{name} must be a non-negative finite number")
            object.__setattr__(self, name, number)
        if self.multiplier == 0.0:
            raise ValueError("multiplier must be positive; use a zero-cost model instead")

    def scaled(self, multiplier: float) -> CostModel:
        """Return the same model with costs multiplied. Not a parameter search."""
        if isinstance(multiplier, bool) or not isinstance(multiplier, int | float):
            raise TypeError("multiplier must be a real number")
        factor = float(multiplier)
        if not math.isfinite(factor) or factor <= 0.0:
            raise ValueError("multiplier must be a positive finite number")
        return replace(self, multiplier=self.multiplier * factor)

    @property
    def slippage_fraction(self) -> float:
        return self.multiplier * self.slippage_bps / 10_000.0

    def buy_fill(self, raw_open: float) -> float:
        """Raw open plus slippage. Half-spread is a cash cost, not a price."""
        _positive_price(raw_open, "raw_open")
        return raw_open * (1.0 + self.slippage_fraction)

    def sell_fill(self, raw_open: float) -> float:
        """Raw open minus slippage. Half-spread is a cash cost, not a price."""
        _positive_price(raw_open, "raw_open")
        price = raw_open * (1.0 - self.slippage_fraction)
        if price <= 0.0:
            raise ValueError("sell fill price must stay positive")
        return price

    def commission_eur(self, notional_eur: float) -> float:
        """Fixed plus percent, floored at the minimum, then scaled."""
        _non_negative(notional_eur, "notional_eur")
        variable = self.commission_fixed_eur + (self.commission_bps / 10_000.0) * notional_eur
        return self.multiplier * max(self.commission_min_eur, variable)

    def half_spread_eur(self, notional_eur: float) -> float:
        _non_negative(notional_eur, "notional_eur")
        return self.multiplier * (self.half_spread_bps / 10_000.0) * notional_eur

    def fx_cost_eur(self, converted_eur: float) -> float:
        _non_negative(converted_eur, "converted_eur")
        return self.multiplier * (self.fx_conversion_bps / 10_000.0) * converted_eur

    def round_trip_commission_eur(self, notional_eur: float) -> float:
        """Two fills at the same notional. Used by the entry skip in SPEC-001."""
        return 2.0 * self.commission_eur(notional_eur)


ZERO_COSTS = CostModel(
    commission_fixed_eur=0.0,
    commission_bps=0.0,
    commission_min_eur=0.0,
    half_spread_bps=0.0,
    slippage_bps=0.0,
    fx_conversion_bps=0.0,
    multiplier=1.0,
)

SPEC001_COSTS = CostModel()


def _positive_price(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{name} must be a real number")
    if not math.isfinite(float(value)) or float(value) <= 0.0:
        raise ValueError(f"{name} must be a positive finite price")


def _non_negative(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{name} must be a real number")
    if not math.isfinite(float(value)) or float(value) < 0.0:
        raise ValueError(f"{name} must be a non-negative finite number")
