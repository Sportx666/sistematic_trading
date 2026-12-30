"""Download SPEC-002 inputs through 2016-12-31 and print the in-sample report.

    uv run python -m systrade.backtest.spec002_run

Does not load validation or hold-out dates. Live trading stays off.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from systrade.backtest.spec002 import (
    IN_SAMPLE_END,
    IN_SAMPLE_START,
    LOOKBACK_START,
    SPEC002_COSTS,
    Spec002Result,
    cagr_of,
    choose_invested_weight,
    load_cached_series,
    metrics_from_result,
    refuse_dates_after_in_sample,
    run_spec002,
    tbill_hurdle_curve,
)
from systrade.data.cache import DataCache, default_cache_dir, refresh_history
from systrade.data.model import SymbolHistory
from systrade.data.provider import YFinanceProvider
from systrade.data.validate import validate_history
from systrade.safety import assert_paper_only

DOWNLOAD_END_EXCLUSIVE = date(2017, 1, 1)


def main(argv: list[str] | None = None) -> int:
    del argv
    assert_paper_only()
    cache = DataCache(default_cache_dir())
    spy = _load_spy(cache)
    fx = _load_or_download_series(cache.root / "fx" / "AUDUSD.csv", "AUDUSD=X", LOOKBACK_START)
    irx = _load_or_download_series(cache.root / "rates" / "IRX.csv", "^IRX", LOOKBACK_START)
    report = format_in_sample_report(spy, fx, irx)
    print(report)
    return 0


def format_in_sample_report(
    spy: SymbolHistory,
    fx: dict[date, float],
    irx: dict[date, float],
) -> str:
    weight, main = choose_invested_weight(spy, fx, irx, costs=SPEC002_COSTS)
    rows: list[tuple[str, Spec002Result]] = []
    for multiplier in (1.0, 1.5, 2.0):
        costs = SPEC002_COSTS.scaled(multiplier)
        strategy = run_spec002(
            spy,
            fx,
            irx,
            costs=costs,
            invested_weight=weight,
            cash_earns_tbill=False,
        )
        hold = run_spec002(
            spy,
            fx,
            irx,
            costs=costs,
            buy_and_hold=True,
        )
        rows.append((f"SPEC-002 {multiplier:g}x", strategy))
        rows.append((f"Buy-and-hold {multiplier:g}x", hold))
    sensitivity = run_spec002(
        spy,
        fx,
        irx,
        costs=SPEC002_COSTS,
        invested_weight=weight,
        cash_earns_tbill=True,
    )
    sessions = tuple(point.session for point in main.equity)
    hurdle = tbill_hurdle_curve(sessions, irx)
    hurdle_cagr = cagr_of(hurdle)
    one_five = next(result for label, result in rows if label == "SPEC-002 1.5x")
    hold_one_five = next(result for label, result in rows if label == "Buy-and-hold 1.5x")
    strategy_metrics = metrics_from_result(one_five)
    hold_metrics = metrics_from_result(hold_one_five)
    main_metrics = metrics_from_result(main)
    fail_cagr = strategy_metrics.cagr <= hurdle_cagr
    fail_dd = main_metrics.max_drawdown > 0.20
    verdict = "FAIL" if fail_cagr or fail_dd else "PASS"
    lines = [
        f"SPEC-002 in-sample {IN_SAMPLE_START.isoformat()} to {IN_SAMPLE_END.isoformat()}",
        f"chosen invested_weight w={weight:.1f}",
        f"T-bill hurdle CAGR {hurdle_cagr:.4%}",
        ("label,total_return,cagr,max_drawdown,sharpe,switches,costs_paid_aud"),
    ]
    for label, result in rows:
        metrics = metrics_from_result(result)
        lines.append(
            f"{label},{metrics.total_return:.6f},{metrics.cagr:.6f},"
            f"{metrics.max_drawdown:.6f},{metrics.sharpe:.6f},"
            f"{result.switches},{result.costs_paid_aud:.4f}"
        )
    sens = metrics_from_result(sensitivity)
    lines.append(
        f"SPEC-002 cash earns T-bill 1x,{sens.total_return:.6f},{sens.cagr:.6f},"
        f"{sens.max_drawdown:.6f},{sens.sharpe:.6f},"
        f"{sensitivity.switches},{sensitivity.costs_paid_aud:.4f}"
    )
    beat_cagr = strategy_metrics.cagr > hold_metrics.cagr
    if hold_metrics.max_drawdown > 0.0:
        strat_ratio = strategy_metrics.cagr / strategy_metrics.max_drawdown
        hold_ratio = hold_metrics.cagr / hold_metrics.max_drawdown
        beat_ratio = strat_ratio > hold_ratio
    else:
        strat_ratio = float("nan")
        hold_ratio = float("nan")
        beat_ratio = False
    lines.append(f"beats buy-and-hold CAGR at 1.5x: {beat_cagr}")
    lines.append(
        f"CAGR/maxDD strategy {strat_ratio:.6f} buy-and-hold {hold_ratio:.6f} beats: {beat_ratio}"
    )
    lines.append(f"fail CAGR vs T-bills at 1.5x: {fail_cagr}")
    lines.append(f"fail drawdown at chosen w: {fail_dd}")
    lines.append(f"verdict: {verdict}")
    lines.append("month_end,equity_aud")
    for session, equity in main.month_end_equity:
        lines.append(f"{session.isoformat()},{equity:.4f}")
    return "\n".join(lines)


def _load_spy(cache: DataCache) -> SymbolHistory:
    if cache.contains("SPY"):
        history = cache.read("SPY")
        refuse_dates_after_in_sample([bar.session for bar in history.bars], what="a cached SPY bar")
        if history.bars[0].session <= LOOKBACK_START and history.bars[-1].session >= IN_SAMPLE_END:
            return history
    provider = YFinanceProvider()
    history = refresh_history("SPY", LOOKBACK_START, DOWNLOAD_END_EXCLUSIVE, provider, cache)
    refuse_dates_after_in_sample([bar.session for bar in history.bars], what="a downloaded SPY bar")
    report = validate_history(history)
    if report.issues:
        codes = ", ".join(sorted({issue.code for issue in report.issues}))
        print(f"SPY validation flags: {codes}")
    return history


def _load_or_download_series(path: Path, symbol: str, start: date) -> dict[date, float]:
    if path.is_file():
        series = load_cached_series(str(path))
        if series and min(series) <= IN_SAMPLE_START and max(series) >= IN_SAMPLE_END:
            refuse_dates_after_in_sample(tuple(series), what=f"a cached {path.name} print")
            return series
    series = _download_close_series(symbol, start, DOWNLOAD_END_EXCLUSIVE)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["session,value"]
    for session in sorted(series):
        lines.append(f"{session.isoformat()},{series[session]:.10f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return series


def _download_close_series(symbol: str, start: date, end: date) -> dict[date, float]:
    if end > DOWNLOAD_END_EXCLUSIVE:
        raise ValueError("SPEC-002 download end must stay on or before 2017-01-01 exclusive")
    import yfinance as yf

    frame = yf.Ticker(symbol).history(
        start=start.isoformat(),
        end=end.isoformat(),
        interval="1d",
        auto_adjust=False,
        actions=False,
        prepost=False,
        repair=False,
    )
    if frame.empty:
        raise ValueError(f"{symbol}: no rows downloaded")
    series: dict[date, float] = {}
    for label, close in zip(frame.index, frame["Close"].tolist(), strict=True):
        session = label.date() if hasattr(label, "date") else date.fromisoformat(str(label)[:10])
        series[session] = float(close)
    refuse_dates_after_in_sample(tuple(series), what=f"a downloaded {symbol} print")
    return series


if __name__ == "__main__":
    raise SystemExit(main())
