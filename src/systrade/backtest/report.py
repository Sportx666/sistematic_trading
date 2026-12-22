"""Text report for one backtest, including the €2,000 minimum-commission note."""

from __future__ import annotations

from systrade.backtest.costs import CostModel
from systrade.backtest.metrics import Metrics, metrics_from_equity
from systrade.backtest.types import BacktestResult


def minimum_commission_impact(
    costs: CostModel,
    *,
    account_eur: float = 2_000.0,
    notionals_eur: tuple[float, ...] = (200.0, 400.0, 1_000.0, 2_000.0),
) -> tuple[str, ...]:
    """Round-trip commission with and without the minimum, as a percent of notional."""
    lines = [
        f"Minimum commission impact on a €{account_eur:,.0f} account "
        f"(minimum €{costs.commission_min_eur:.2f} per fill, "
        f"{costs.commission_bps:.1f} bp, multiplier {costs.multiplier:g}):"
    ]
    for notional in notionals_eur:
        with_min = costs.round_trip_commission_eur(notional)
        variable = (
            costs.multiplier
            * 2.0
            * (costs.commission_fixed_eur + (costs.commission_bps / 10_000.0) * notional)
        )
        pct_account = 100.0 * with_min / account_eur
        pct_notional = 100.0 * with_min / notional
        lines.append(
            f"  notional €{notional:,.0f}: round-trip commission €{with_min:.2f} "
            f"({pct_notional:.2f}% of notional, {pct_account:.2f}% of the account); "
            f"without the minimum €{variable:.2f}"
        )
    return tuple(lines)


def format_metrics(label: str, metrics: Metrics) -> str:
    profit_factor = (
        "inf" if metrics.profit_factor == float("inf") else f"{metrics.profit_factor:.3f}"
    )
    return (
        f"{label}: total {metrics.total_return:.2%}  CAGR {metrics.cagr:.2%}  "
        f"vol {metrics.annualised_volatility:.2%}  Sharpe {metrics.sharpe:.3f}  "
        f"Sortino {metrics.sortino:.3f}  maxDD {metrics.max_drawdown:.2%}  "
        f"DD duration {metrics.drawdown_duration} sessions  "
        f"win rate {metrics.win_rate:.1%}  profit factor {profit_factor}  "
        f"avg win €{metrics.average_win:.2f}  avg loss €{metrics.average_loss:.2f}  "
        f"exposure-adj {metrics.exposure_adjusted_return:.2%}  "
        f"trades {metrics.n_trades}  avg exposure {metrics.average_exposure:.1%}"
    )


def format_report(
    strategy: BacktestResult,
    benchmark: BacktestResult,
    *,
    title: str,
    basis: str,
) -> str:
    """Human-readable report. Metrics are computed from the equity curves."""
    strategy_metrics = metrics_from_equity(strategy.equity, strategy.trades)
    benchmark_metrics = metrics_from_equity(benchmark.equity, benchmark.trades)
    skips = strategy.skips
    lines = [
        title,
        basis,
        format_metrics("strategy", strategy_metrics),
        format_metrics("SPY buy-and-hold", benchmark_metrics),
        (
            f"costs paid €{strategy.costs_paid_eur:.2f}  "
            f"turnover {strategy.turnover:.3f}  "
            f"dividends €{strategy.dividends_eur:.2f}  "
            f"fills {len(strategy.fills)}"
        ),
        (
            f"skipped entries: zero shares {skips.zero_shares}, "
            f"insufficient cash {skips.insufficient_cash}, "
            f"no FX {skips.no_fx}, ATR zero {skips.atr_zero}, "
            f"commission {skips.commission}, max positions {skips.max_positions}, "
            f"no fill bar {skips.no_fill_bar}, other {skips.other}"
        ),
        *minimum_commission_impact(strategy.config.costs),
    ]
    return "\n".join(lines)
