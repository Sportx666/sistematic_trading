"""Hand-worked backtests on synthetic bars. No network, no market data."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from systrade.backtest.benchmark import buy_and_hold_spy
from systrade.backtest.costs import SPEC001_COSTS, ZERO_COSTS, CostModel
from systrade.backtest.engine import run_backtest, vectorised_zero_cost_equity
from systrade.backtest.lookahead import UnlaggedSignalError, assert_fills_are_lagged, unlagged_fills
from systrade.backtest.metrics import metrics_from_equity
from systrade.backtest.report import format_report, minimum_commission_impact
from systrade.backtest.sizing import size_long_entry, stop_fraction
from systrade.backtest.spec001 import refuse_reserved_period, spec001_signals
from systrade.backtest.types import BacktestConfig, Fill, MarketSlice, SignalBook
from systrade.data.adjust import build_history
from systrade.data.model import CorporateAction, DailyBar, SymbolHistory
from systrade.strategies.trend_following import simple_atr
from tests.market_fixtures import known_split_dividend

SESSIONS = (
    date(2020, 1, 2),
    date(2020, 1, 3),
    date(2020, 1, 6),
    date(2020, 1, 7),
    date(2020, 1, 8),
)
FX = {session: 1.25 for session in SESSIONS}


def _bar(session: date, price: float, *, open_: float | None = None) -> DailyBar:
    open_price = price if open_ is None else open_
    high = max(open_price, price)
    low = min(open_price, price)
    return DailyBar(session, open_price, high, low, price, 1_000.0)


def _slice(
    symbol: str,
    closes: list[float],
    *,
    opens: list[float] | None = None,
    actions: tuple[CorporateAction, ...] = (),
    sessions: tuple[date, ...] = SESSIONS,
) -> MarketSlice:
    raw = tuple(
        _bar(session, close, open_=None if opens is None else opens[index])
        for index, (session, close) in enumerate(zip(sessions, closes, strict=True))
    )
    history = build_history(symbol, raw, actions)
    return MarketSlice(symbol, history.bars, history.adjusted, history.actions)


def _book(
    symbol: str,
    targets: list[int],
    *,
    stop: float = 0.05,
    sessions: tuple[date, ...] = SESSIONS,
) -> SignalBook:
    target_map = {session: targets[index] for index, session in enumerate(sessions)}
    stop_map = {session: stop for index, session in enumerate(sessions) if targets[index] == 1}
    score_map = {session: 1.0 for session in sessions}
    return SignalBook(
        targets={symbol: target_map},
        stop_fraction={symbol: stop_map},
        rank_score={symbol: score_map},
    )


def _zero_config() -> BacktestConfig:
    return BacktestConfig(costs=ZERO_COSTS, max_positions=1, max_weight=1.0)


def test_stop_fraction_maps_adjusted_distance_to_a_return() -> None:
    assert stop_fraction(2.0, 100.0, 3.0) == pytest.approx(0.06)


def test_simple_atr_matches_spec_mean() -> None:
    highs = [10.0, 12.0, 11.0]
    lows = [9.0, 10.0, 10.0]
    closes = [10.0, 11.0, 10.5]
    atr = simple_atr(highs, lows, closes, 2)
    assert atr[0] is None
    # TR0 = 1, TR1 = max(2, 2, 0) = 2, mean 1.5
    assert atr[1] == pytest.approx(1.5)


def test_golden_zero_cost_round_trip() -> None:
    # FX 1.25. Equity €2,000 = $2,500. Stop fraction 5%.
    # Signal long on 2020-01-02. Fill 2020-01-03 open 100.
    # Risk budget €20 = $25. Risk/share = 100 * 0.05 = 5. Shares = floor(25/5) = 5.
    # 25% cap does not bind when max_weight is 1.
    # Buy 5 * 100 = $500 = €400. Cash €1,600.
    # 2020-01-03 close 102: position €408, equity €2,008.
    # Exit signal 2020-01-07. Sell 2020-01-08 open 104.
    # Proceeds 5 * 104 = $520 = €416. Cash €2,016. P&L €16.
    opens = [100.0, 100.0, 101.0, 103.0, 104.0]
    closes = [100.0, 102.0, 103.0, 103.0, 105.0]
    market = _slice("AAA", closes, opens=opens)
    signals = _book("AAA", [1, 1, 1, 0, 0])
    result = run_backtest((market,), signals, FX, _zero_config(), sessions=SESSIONS)
    assert len(result.fills) == 2
    buy, sell = result.fills
    assert buy.session == date(2020, 1, 3)
    assert buy.signal_session == date(2020, 1, 2)
    assert buy.shares == 5
    assert buy.fill_price == pytest.approx(100.0)
    assert sell.session == date(2020, 1, 8)
    assert sell.fill_price == pytest.approx(104.0)
    assert result.equity[1].equity_eur == pytest.approx(2_008.0)
    assert result.equity[-1].equity_eur == pytest.approx(2_016.0)
    assert result.trades[0].pnl_eur == pytest.approx(16.0)
    assert result.costs_paid_eur == pytest.approx(0.0)


def test_golden_costs_match_hand_arithmetic() -> None:
    # Same path, SPEC-001 costs. Slippage 5 bp.
    # Buy fill = 100 * 1.0005 = 100.05. Risk/share = 100.05 * 0.05 = 5.0025.
    # Shares = floor(25 / 5.0025) = 4.
    # Notional USD = 400.20. EUR = 400.20 / 1.25 = 320.16.
    # Commission = max(1, 0.0005 * 320.16) = 1. Half-spread = 0.032016.
    # Spend = 321.192016. Cash = 1678.807984.
    opens = [100.0, 100.0, 101.0, 103.0, 104.0]
    closes = [100.0, 102.0, 103.0, 103.0, 105.0]
    market = _slice("AAA", closes, opens=opens)
    signals = _book("AAA", [1, 1, 1, 0, 0])
    config = BacktestConfig(costs=SPEC001_COSTS, max_positions=1, max_weight=1.0)
    result = run_backtest((market,), signals, FX, config, sessions=SESSIONS)
    buy, sell = result.fills
    assert buy.shares == 4
    assert buy.fill_price == pytest.approx(100.05)
    assert buy.notional_eur == pytest.approx(320.16)
    assert buy.commission_eur == pytest.approx(1.0)
    assert buy.half_spread_eur == pytest.approx(0.032016)
    sell_price = 104.0 * (1.0 - 0.0005)
    assert sell.fill_price == pytest.approx(sell_price)
    sell_notional_eur = 4 * sell_price / 1.25
    assert sell.commission_eur == pytest.approx(1.0)
    assert sell.half_spread_eur == pytest.approx(0.0001 * sell_notional_eur)
    expected_cash = (
        2_000.0 - (320.16 + 1.0 + 0.032016) + (sell_notional_eur - 1.0 - 0.0001 * sell_notional_eur)
    )
    assert result.equity[-1].cash_eur == pytest.approx(expected_cash)
    assert result.equity[-1].equity_eur == pytest.approx(expected_cash)
    assert result.costs_paid_eur > 2.0


def test_zero_cost_matches_vectorised_reference() -> None:
    opens = [100.0, 100.0, 101.0, 103.0, 104.0]
    closes = [100.0, 102.0, 103.0, 103.0, 105.0]
    market = _slice("AAA", closes, opens=opens)
    targets = {session: value for session, value in zip(SESSIONS, [1, 1, 1, 0, 0], strict=True)}
    stops = {session: 0.05 for session in SESSIONS}
    config = _zero_config()
    engine = run_backtest((market,), _book("AAA", [1, 1, 1, 0, 0]), FX, config, sessions=SESSIONS)
    reference = vectorised_zero_cost_equity(market, targets, stops, FX, config, sessions=SESSIONS)
    assert [point.equity_eur for point in engine.equity] == pytest.approx(list(reference))


def test_costs_strictly_lower_returns_when_trades_occur() -> None:
    opens = [100.0, 100.0, 101.0, 103.0, 104.0]
    closes = [100.0, 102.0, 103.0, 103.0, 105.0]
    market = _slice("AAA", closes, opens=opens)
    signals = _book("AAA", [1, 1, 1, 0, 0])
    gross = run_backtest((market,), signals, FX, _zero_config(), sessions=SESSIONS)
    net = run_backtest(
        (market,),
        signals,
        FX,
        BacktestConfig(costs=SPEC001_COSTS, max_positions=1, max_weight=1.0),
        sessions=SESSIONS,
    )
    assert gross.fills
    assert net.equity[-1].equity_eur < gross.equity[-1].equity_eur


def test_future_data_shift_does_not_change_past_decisions() -> None:
    opens = [100.0, 100.0, 101.0, 103.0, 104.0]
    closes = [100.0, 102.0, 103.0, 103.0, 105.0]
    market = _slice("AAA", closes, opens=opens)
    signals = _book("AAA", [1, 1, 1, 0, 0])
    base = run_backtest((market,), signals, FX, _zero_config(), sessions=SESSIONS)
    shocked_closes = [100.0, 102.0, 103.0, 50.0, 40.0]
    shocked_opens = [100.0, 100.0, 101.0, 50.0, 40.0]
    shocked = _slice("AAA", shocked_closes, opens=shocked_opens)
    after = run_backtest((shocked,), signals, FX, _zero_config(), sessions=SESSIONS)
    cutoff = date(2020, 1, 6)
    base_fills = [fill for fill in base.fills if fill.session <= cutoff]
    after_fills = [fill for fill in after.fills if fill.session <= cutoff]
    assert base_fills == after_fills
    base_orders = [order for order in base.orders if order.signal_session <= cutoff]
    after_orders = [order for order in after.orders if order.signal_session <= cutoff]
    assert base_orders == after_orders
    assert [point.equity_eur for point in base.equity if point.session <= cutoff] == pytest.approx(
        [point.equity_eur for point in after.equity if point.session <= cutoff]
    )


def test_unlagged_fills_are_flagged() -> None:
    lagged = Fill(
        symbol="AAA",
        side="buy",
        signal_session=date(2020, 1, 2),
        session=date(2020, 1, 3),
        shares=1,
        raw_open=100.0,
        fill_price=100.0,
        notional_usd=100.0,
        notional_eur=80.0,
        commission_eur=0.0,
        half_spread_eur=0.0,
        fx_cost_eur=0.0,
        usd_per_eur=1.25,
    )
    unlagged = Fill(
        symbol="AAA",
        side="buy",
        signal_session=date(2020, 1, 3),
        session=date(2020, 1, 3),
        shares=1,
        raw_open=100.0,
        fill_price=100.0,
        notional_usd=100.0,
        notional_eur=80.0,
        commission_eur=0.0,
        half_spread_eur=0.0,
        fx_cost_eur=0.0,
        usd_per_eur=1.25,
    )
    assert unlagged_fills((lagged,)) == ()
    assert unlagged_fills((unlagged,)) == (unlagged,)
    assert_fills_are_lagged((lagged,))
    with pytest.raises(UnlaggedSignalError, match="not after"):
        assert_fills_are_lagged((unlagged,))
    with pytest.raises(ValueError, match="fill_lag_sessions"):
        BacktestConfig(fill_lag_sessions=0)


def test_engine_fills_are_lagged() -> None:
    market = _slice(
        "AAA",
        [100.0, 102.0, 103.0, 103.0, 105.0],
        opens=[100.0, 100.0, 101.0, 103.0, 104.0],
    )
    result = run_backtest(
        (market,), _book("AAA", [1, 1, 1, 0, 0]), FX, _zero_config(), sessions=SESSIONS
    )
    assert_fills_are_lagged(result.fills)
    for fill in result.fills:
        assert fill.session > fill.signal_session


def test_determinism() -> None:
    market = _slice(
        "AAA",
        [100.0, 102.0, 103.0, 103.0, 105.0],
        opens=[100.0, 100.0, 101.0, 103.0, 104.0],
    )
    signals = _book("AAA", [1, 1, 1, 0, 0])
    first = run_backtest((market,), signals, FX, _zero_config(), sessions=SESSIONS)
    second = run_backtest((market,), signals, FX, _zero_config(), sessions=SESSIONS)
    assert first == second


def test_split_and_dividend_while_holding() -> None:
    bars, actions = known_split_dividend()
    history = build_history("AAA", bars, actions)
    market = MarketSlice("AAA", history.bars, history.adjusted, history.actions)
    sessions = tuple(bar.session for bar in bars)
    fx = {session: 1.25 for session in sessions}
    # Enter on the first close, hold through the split and the dividend.
    targets = [1, 1, 1, 1, 1, 0]
    signals = SignalBook(
        targets={"AAA": {session: targets[i] for i, session in enumerate(sessions)}},
        stop_fraction={"AAA": {sessions[0]: 0.05}},
        rank_score={"AAA": {session: 1.0 for session in sessions}},
    )
    result = run_backtest(
        (market,),
        signals,
        fx,
        _zero_config(),
        sessions=sessions,
    )
    buy = result.fills[0]
    # Fill on 2020-08-28 open 496. Risk $25 / (496 * 0.05) = 1.008 -> 1 share.
    assert buy.session == date(2020, 8, 28)
    assert buy.shares == 1
    # 4-for-1 on 2020-08-31: 1 share becomes 4.
    # $1 dividend on 2020-09-02: 4 * 1 / 1.25 = EUR 3.20.
    assert result.dividends_eur == pytest.approx(3.2)
    last = result.equity[-1]
    # Exit is signalled on the last bar, so the sell cannot fill.
    assert len(result.fills) == 1
    assert last.positions_eur == pytest.approx(4 * 127 / 1.25)


def test_split_preserves_equity_across_the_ex_date() -> None:
    sessions = (
        date(2020, 8, 27),
        date(2020, 8, 28),
        date(2020, 8, 31),
        date(2020, 9, 1),
    )
    # Buy on 08-28 at 100. Hold into a 2-for-1 on 08-31. Raw open and close halve.
    closes = [100.0, 100.0, 50.0, 51.0]
    opens = [100.0, 100.0, 50.0, 50.5]
    actions = (CorporateAction(date(2020, 8, 31), "split", 2.0),)
    raw = tuple(
        DailyBar(
            session,
            opens[i],
            max(opens[i], closes[i]),
            min(opens[i], closes[i]),
            closes[i],
            1_000.0,
        )
        for i, session in enumerate(sessions)
    )
    history = build_history("AAA", raw, actions)
    market = MarketSlice("AAA", history.bars, history.adjusted, history.actions)
    fx = {session: 1.0 for session in sessions}
    signals = SignalBook(
        targets={"AAA": {session: 1 for session in sessions}},
        stop_fraction={"AAA": {sessions[0]: 0.05}},
        rank_score={"AAA": {session: 1.0 for session in sessions}},
    )
    result = run_backtest((market,), signals, fx, _zero_config(), sessions=sessions)
    # Fill 08-28: 1% of 2000 = 20, risk/share = 5, shares = 4. Cost 400. Cash 1600.
    assert result.fills[0].shares == 4
    before = result.equity[1]  # 08-28 close 100: 1600 + 400 = 2000
    after = result.equity[2]  # 08-31: 8 shares * 50 = 400, equity 2000
    assert before.equity_eur == pytest.approx(2_000.0)
    assert after.equity_eur == pytest.approx(2_000.0)
    assert after.positions_eur == pytest.approx(400.0)


def test_missing_fx_does_not_assume_parity() -> None:
    market = _slice("AAA", [100.0, 102.0, 103.0, 103.0, 105.0])
    with pytest.raises(ValueError, match="parity is not assumed"):
        run_backtest(
            (market,),
            _book("AAA", [1, 1, 1, 0, 0]),
            {},
            _zero_config(),
            sessions=SESSIONS,
        )


def test_zero_share_skip_is_counted() -> None:
    # Price so high that 1% risk buys no whole share.
    market = _slice("AAA", [5_000.0, 5_000.0, 5_000.0, 5_000.0, 5_000.0])
    result = run_backtest(
        (market,),
        _book("AAA", [1, 1, 0, 0, 0], stop=0.05),
        FX,
        _zero_config(),
        sessions=SESSIONS,
    )
    assert result.fills == ()
    assert result.skips.zero_shares == 1


def test_minimum_commission_impact_is_reported() -> None:
    lines = minimum_commission_impact(SPEC001_COSTS)
    text = "\n".join(lines)
    assert "€2,000" in text
    assert "without the minimum" in text
    # €400 ticket: 5 bp = €0.20, minimum €1 binds, round trip €2.
    assert "notional €400" in text
    assert "€2.00" in text


def test_report_compares_spy_and_lists_skips() -> None:
    market = _slice(
        "SPY",
        [100.0, 102.0, 103.0, 103.0, 105.0],
        opens=[100.0, 100.0, 101.0, 103.0, 104.0],
    )
    strategy = run_backtest(
        (market,), _book("SPY", [1, 1, 1, 0, 0]), FX, _zero_config(), sessions=SESSIONS
    )
    benchmark = buy_and_hold_spy(market, FX, _zero_config(), sessions=SESSIONS)
    report = format_report(strategy, benchmark, title="test", basis="same sessions")
    assert "SPY buy-and-hold" in report
    assert "zero shares" in report
    metrics = metrics_from_equity(strategy.equity, strategy.trades)
    assert metrics.n_trades == 1


def test_reserved_periods_are_refused() -> None:
    refuse_reserved_period(date(2005, 1, 1), date(2016, 12, 31))
    with pytest.raises(ValueError, match="reserved for M5"):
        refuse_reserved_period(date(2005, 1, 1), date(2017, 1, 3))
    with pytest.raises(ValueError, match="reserved for M5"):
        refuse_reserved_period(date(2020, 1, 2), date(2020, 12, 31))


def test_spec001_signals_use_adjusted_closes_only() -> None:
    closes = [100.0 + offset for offset in range(220)] + [100.0]
    sessions = tuple(date(2010, 1, 4) + timedelta(days=i) for i in range(len(closes)))
    # Sessions need not be NYSE dates for the signal book builder.
    bars = tuple(
        DailyBar(session, close, close, close, close, 1_000.0)
        for session, close in zip(sessions, closes, strict=True)
    )
    history = SymbolHistory("AAA", bars, bars, ())
    book = spec001_signals((history,))
    targets = [book.targets["AAA"][session] for session in sessions]
    assert targets[199] == 1
    assert targets[219] == 1
    assert targets[220] == 0
    assert book.stop_fraction["AAA"][sessions[199]] > 0.0


def test_cost_model_rejects_negative_and_zero_multiplier() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        CostModel(commission_bps=-1.0)
    with pytest.raises(ValueError, match="multiplier"):
        CostModel(multiplier=0.0)
    doubled = SPEC001_COSTS.scaled(2.0)
    assert doubled.commission_eur(100.0) == pytest.approx(2.0)


def test_size_long_entry_skips_when_commission_eats_the_budget() -> None:
    decision = size_long_entry(
        equity_eur=2_000.0,
        risk_fraction=0.01,
        usd_per_eur=1.25,
        expected_fill=100.0,
        stop_frac=0.05,
        max_weight=0.25,
        cash_eur=2_000.0,
        buy_cash_eur_per_share=80.0,
        round_trip_commission_eur=11.0,
    )
    assert decision.skipped
    assert decision.skip_reason == "commission"
