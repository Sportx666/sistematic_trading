"""Run SPEC-001 once on cached in-sample data. Does not download by default.

    uv run python -m systrade.backtest

Reserved validation and hold-out dates are refused. Live trading stays off.
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta

from systrade.backtest.costs import SPEC001_COSTS
from systrade.backtest.spec001 import IN_SAMPLE_END, IN_SAMPLE_START, run_spec001
from systrade.data.cache import DataCache, default_cache_dir
from systrade.data.model import UniverseData
from systrade.data.universe import starting_symbols
from systrade.safety import assert_paper_only


def main(argv: list[str] | None = None) -> int:
    assert_paper_only()
    parser = argparse.ArgumentParser(description="SPEC-001 in-sample backtest")
    parser.add_argument("--start", default=IN_SAMPLE_START.isoformat())
    parser.add_argument("--end", default=IN_SAMPLE_END.isoformat())
    parser.add_argument("--cost-multiplier", type=float, default=1.0)
    args = parser.parse_args(argv)
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    cache = DataCache(default_cache_dir())
    present = tuple(symbol for symbol in starting_symbols() if cache.contains(symbol))
    missing = tuple(symbol for symbol in starting_symbols() if symbol not in present)
    if missing:
        print("symbols not in the cache (skipped): " + ", ".join(missing))
    universe = cache.read_many(present)
    if not isinstance(universe, UniverseData):
        raise TypeError("cache read did not return UniverseData")
    fx = _load_cached_fx(cache, start, end)
    costs = SPEC001_COSTS.scaled(args.cost_multiplier)
    _strategy, _benchmark, report = run_spec001(universe, fx, start=start, end=end, costs=costs)
    print(report)
    return 0


def _load_cached_fx(cache: DataCache, start: date, end: date) -> dict[date, float]:
    """Read EURUSD from ``data/cache/fx/EURUSD.csv`` if present.

    The M2 cache stores the equity universe only. FX is a separate file:
    session, usd_per_eur. Parity is not assumed.
    """
    path = cache.root / "fx" / "EURUSD.csv"
    if not path.is_file():
        raise FileNotFoundError(
            f"missing {path}: SPEC-001 sizing needs dollars per euro; parity is not assumed"
        )
    rates: dict[date, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("session"):
            continue
        session_text, rate_text = line.split(",", 1)
        session = date.fromisoformat(session_text)
        if start - timedelta(days=10) <= session <= end:
            rates[session] = float(rate_text)
    if not rates:
        raise ValueError("FX file has no rates in the requested window")
    return rates


if __name__ == "__main__":
    raise SystemExit(main())
