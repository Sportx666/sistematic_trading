"""SPEC-001 signals on hand-built bars. Not market data."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from systrade.strategies.trend_following import (
    TrendFollowingParams,
    signals_from_ohlc,
    target_signals,
)


def _prices(
    closes: list[float],
    *,
    high: list[float] | None = None,
    low: list[float] | None = None,
) -> pd.DataFrame:
    sessions = [date(2020, 1, 1) + timedelta(days=offset) for offset in range(len(closes))]
    highs = closes if high is None else high
    lows = closes if low is None else low
    return pd.DataFrame(
        {
            "session": pd.Series(sessions, dtype="object"),
            "high_adj": pd.Series(highs, dtype="float64"),
            "low_adj": pd.Series(lows, dtype="float64"),
            "close_adj": pd.Series(closes, dtype="float64"),
        }
    )


def _ohlc(
    closes: list[float],
    *,
    high: list[float] | None = None,
    low: list[float] | None = None,
) -> tuple[list[float], list[float], list[float]]:
    return (closes if high is None else high, closes if low is None else low, closes)


def _trending_then_stop() -> pd.DataFrame:
    """Close rises by 1 each session from 100, then crashes to 100.

    High and low equal the close, so each step of 1 is a true range of 1.
    With the default windows the first full 200-session bar is an entry, the
    position stays long while the close makes new highs, and the crash exits
    because the ratcheted stop is the prior peak minus 3.
    """
    closes = [100.0 + offset for offset in range(220)] + [100.0]
    return _prices(closes)


def test_default_parameters_match_the_spec() -> None:
    params = TrendFollowingParams()
    assert params.trend_window == 200
    assert params.breakout_window == 20
    assert params.atr_window == 14
    assert params.atr_multiple == 3.0
    edge = TrendFollowingParams(
        trend_window=100,
        breakout_window=10,
        atr_window=20,
        atr_multiple=2,
    )
    assert edge.atr_window == 20
    assert edge.atr_multiple == 2.0
    assert TrendFollowingParams(atr_multiple=4).atr_multiple == 4.0
    assert TrendFollowingParams(atr_multiple=2.5).atr_multiple == 2.5


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"trend_window": 99}, "100 to 250"),
        ({"trend_window": 251}, "100 to 250"),
        ({"breakout_window": 9}, "10 to 60"),
        ({"breakout_window": 61}, "10 to 60"),
        ({"atr_window": 13}, "14 to 20"),
        ({"atr_window": 21}, "14 to 20"),
        ({"atr_multiple": 1.5}, "2 to 4"),
        ({"atr_multiple": 4.5}, "2 to 4"),
    ],
)
def test_research_ranges_are_enforced(kwargs: dict[str, int | float], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        TrendFollowingParams(**kwargs)  # type: ignore[arg-type]


def test_windows_reject_bools_and_non_integers() -> None:
    with pytest.raises(TypeError):
        TrendFollowingParams(trend_window=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        TrendFollowingParams(atr_multiple=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        signals_from_ohlc(
            [1.0, 1.0],
            [1.0, 1.0],
            [1.0, 1.0],
            trend_window=4,
            breakout_window=False,  # type: ignore[arg-type]
            atr_window=1,
            atr_multiple=2,
        )
    with pytest.raises(ValueError, match="finite"):
        TrendFollowingParams(atr_multiple=float("nan"))


def test_known_atr_exit_at_the_default_windows() -> None:
    # Index 199 is the first bar with 200 closes. The close is an arithmetic
    # line, so it is above its own average and above the prior 20 closes.
    # ATR is 1 (each step is a true range of 1) and the multiple is 3, so the
    # stop on a new high is the close minus 3, which the close is not below.
    # Index 219 still holds: peak 319, stop 316.
    # Index 220 closes at 100. The widened ATR pulls the candidate down, the
    # ratchet keeps the stop at 316, and 100 is below it.
    frame = _trending_then_stop()
    expected = [0] * 199 + [1] * 21 + [0]
    assert target_signals(frame).tolist() == expected


def test_warmup_stays_flat_when_the_last_bar_would_otherwise_break_out() -> None:
    closes = [50.0] * 198 + [80.0]
    assert target_signals(_prices(closes)).tolist() == [0] * 199


def test_the_first_full_window_can_enter() -> None:
    closes = [10.0] * 199 + [12.0]
    assert target_signals(_prices(closes)).tolist() == [0] * 199 + [1]


def test_breakout_below_the_average_does_not_enter() -> None:
    # Index 200 closes at 11, above the prior 20 closes of 10, but the
    # 200-session average is (149 * 30 + 50 * 10 + 11) / 200 = 24.905.
    closes = [30.0] * 150 + [10.0] * 50 + [11.0]
    assert target_signals(_prices(closes)).tolist() == [0] * 201


def test_hand_built_stop_exits_on_a_known_day() -> None:
    # High equals low equals close, ATR length 1, multiple 2, trend 3,
    # breakout 1. True range is the absolute close-to-close change.
    # t=3 enters: average 34/3, prior close 10, ATR 4, stop 14 - 8 = 6.
    # t=4 is a new high: ATR 2, candidate 16 - 4 = 12, stop ratchets 6 to 12.
    # t=5 closes at 11, which is below 12. The looser candidate (16 - 10 = 6)
    # is ignored because the stop does not fall. Exit is t=5, not t=4.
    highs, lows, closes = _ohlc([10.0, 10.0, 10.0, 14.0, 16.0, 11.0])
    assert signals_from_ohlc(
        highs,
        lows,
        closes,
        trend_window=3,
        breakout_window=1,
        atr_window=1,
        atr_multiple=2,
    ) == (0, 0, 0, 1, 1, 0)


def test_close_equal_to_the_stop_stays_long() -> None:
    # Same path as the known exit, but t=5 closes at 12, equal to the stop.
    highs, lows, closes = _ohlc([10.0, 10.0, 10.0, 14.0, 16.0, 12.0])
    assert signals_from_ohlc(
        highs,
        lows,
        closes,
        trend_window=3,
        breakout_window=1,
        atr_window=1,
        atr_multiple=2,
    ) == (0, 0, 0, 1, 1, 1)


def test_close_below_the_average_stays_long_while_the_stop_holds() -> None:
    # t=3 enters. Stop = 20 - 2 * 10 = 0. t=4 closes at 12. The 3-session
    # average is 14, so the close has lost the average. ATR is 8, the
    # candidate is 4, and the stop ratchets from 0 to 4. 12 is not below 4,
    # so the target stays long. The average is not an exit.
    highs, lows, closes = _ohlc([10.0, 10.0, 10.0, 20.0, 12.0])
    assert signals_from_ohlc(
        highs,
        lows,
        closes,
        trend_window=3,
        breakout_window=1,
        atr_window=1,
        atr_multiple=2,
    ) == (0, 0, 0, 1, 1)


def test_true_range_uses_high_and_low() -> None:
    # t=4 makes a new close high inside a wide bar. Range ATR is 6, so the
    # candidate is 16 - 12 = 4 and the stop stays 6. A close-only range of 2
    # would ratchet the stop to 12, and t=5's close of 10 would then exit.
    # With high and low in the range, 10 is still above 6.
    highs = [10.0, 10.0, 10.0, 14.0, 16.0, 10.0]
    lows = [10.0, 10.0, 10.0, 14.0, 10.0, 10.0]
    closes = [10.0, 10.0, 10.0, 14.0, 16.0, 10.0]
    assert signals_from_ohlc(
        highs,
        lows,
        closes,
        trend_window=3,
        breakout_window=1,
        atr_window=1,
        atr_multiple=2,
    ) == (0, 0, 0, 1, 1, 1)


def test_equal_to_the_average_or_the_prior_high_does_not_enter() -> None:
    flat = signals_from_ohlc(
        *_ohlc([10.0, 10.0, 10.0]),
        trend_window=3,
        breakout_window=1,
        atr_window=1,
        atr_multiple=2,
    )
    assert flat == (0, 0, 0)
    tied = signals_from_ohlc(
        *_ohlc([4.0, 8.0, 8.0]),
        trend_window=3,
        breakout_window=2,
        atr_window=1,
        atr_multiple=2,
    )
    assert tied == (0, 0, 0)


def test_after_the_stop_a_new_high_is_required_to_reenter() -> None:
    # t=5 exits at the stop from the known-exit series. t=6 is back above the
    # average but the prior two closes include 16, so 15 is not a new high.
    highs, lows, closes = _ohlc([10.0, 10.0, 10.0, 14.0, 16.0, 11.0, 15.0])
    assert signals_from_ohlc(
        highs,
        lows,
        closes,
        trend_window=3,
        breakout_window=2,
        atr_window=1,
        atr_multiple=2,
    ) == (0, 0, 0, 1, 1, 0, 0)


def test_future_bars_do_not_change_past_signals_or_the_stop() -> None:
    frame = _trending_then_stop()
    full = target_signals(frame)
    for end in (0, 100, 198, 199, 210, 219):
        prefix = target_signals(frame.iloc[: end + 1])
        pd.testing.assert_series_equal(prefix, full.iloc[: end + 1])

    # A later crash must not pull today's stop down through today's close.
    crashed = frame.copy(deep=True)
    crashed.loc[crashed.index[211] :, ["high_adj", "low_adj", "close_adj"]] = 0.01
    held = target_signals(crashed)
    pd.testing.assert_series_equal(held.iloc[:211], full.iloc[:211])
    assert int(full.iloc[210]) == 1

    # A later spike must not raise today's peak or today's stop.
    spiked = frame.copy(deep=True)
    spiked.loc[spiked.index[211] :, ["high_adj", "low_adj", "close_adj"]] = 10_000.0
    early = target_signals(spiked)
    pd.testing.assert_series_equal(early.iloc[:211], full.iloc[:211])
    assert int(full.iloc[210]) == 1
    assert int(full.iloc[220]) == 0


def test_signal_on_t_uses_the_bar_on_t() -> None:
    frame = _trending_then_stop()
    full = target_signals(frame)
    assert int(full.iloc[199]) == 1
    missed = frame.copy(deep=True)
    # Equal to the prior close, so the breakout fails. High and low follow.
    missed.loc[missed.index[199], ["high_adj", "low_adj", "close_adj"]] = 298.0
    after_entry = target_signals(missed)
    assert int(after_entry.iloc[199]) == 0
    pd.testing.assert_series_equal(after_entry.iloc[:199], full.iloc[:199])

    assert int(full.iloc[220]) == 0
    held = frame.copy(deep=True)
    held.loc[held.index[220], ["high_adj", "low_adj", "close_adj"]] = 320.0
    after_exit = target_signals(held)
    assert int(after_exit.iloc[220]) == 1
    pd.testing.assert_series_equal(after_exit.iloc[:220], full.iloc[:220])


def test_a_uniform_scale_does_not_change_signals() -> None:
    frame = _trending_then_stop()
    scaled = frame.copy(deep=True)
    for column in ("high_adj", "low_adj", "close_adj"):
        scaled[column] = scaled[column] * 4.0
    pd.testing.assert_series_equal(target_signals(scaled), target_signals(frame))


def test_raw_prices_are_ignored_and_the_frame_is_not_modified() -> None:
    frame = _trending_then_stop()
    original = frame.copy(deep=True)
    wider = frame.copy(deep=True)
    wider["open_raw"] = 0.01
    wider["close_raw"] = 999.0
    pd.testing.assert_series_equal(target_signals(wider), target_signals(frame))
    pd.testing.assert_frame_equal(frame, original)
    again = target_signals(frame)
    pd.testing.assert_series_equal(again, target_signals(original))


def test_session_index_matches_a_session_column() -> None:
    frame = _trending_then_stop()
    indexed = frame.set_index("session")
    by_column = target_signals(frame)
    by_index = target_signals(indexed)
    assert by_index.tolist() == by_column.tolist()
    assert by_column.name == "target"
    assert list(by_column.index) == list(frame.index)


def test_explicit_params_match_the_default_call() -> None:
    frame = _trending_then_stop()
    pd.testing.assert_series_equal(
        target_signals(frame, TrendFollowingParams()),
        target_signals(frame),
    )


def test_empty_frame_is_an_empty_target() -> None:
    frame = _prices([])
    result = target_signals(frame)
    assert result.tolist() == []
    assert result.name == "target"
    assert str(result.dtype) == "int64"


def test_one_symbol_column_is_accepted() -> None:
    frame = _trending_then_stop()
    frame["symbol"] = "SPY"
    assert target_signals(frame).tolist() == target_signals(_trending_then_stop()).tolist()


def test_rejects_bad_input() -> None:
    with pytest.raises(TypeError, match="DataFrame"):
        target_signals([10.0, 11.0])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="high_adj"):
        target_signals(pd.DataFrame({"close": [10.0, 11.0]}))
    with pytest.raises(ValueError, match="high_adj"):
        target_signals(_prices([10.0, 11.0]).drop(columns=["high_adj"]))
    with pytest.raises(ValueError, match="close_adj"):
        kept = _prices([10.0, 11.0]).drop(columns=["close_adj"])
        target_signals(kept)
    with pytest.raises(ValueError, match="numeric"):
        target_signals(_prices([10.0, 11.0]).assign(close_adj=["10", "11"]))
    with pytest.raises(ValueError, match="positive"):
        target_signals(_prices([10.0, 0.0]))
    with pytest.raises(ValueError, match="positive"):
        target_signals(_prices([10.0, -1.0]))
    with pytest.raises(ValueError, match="positive"):
        target_signals(_prices([10.0, float("nan")]))
    with pytest.raises(ValueError, match="positive"):
        target_signals(_prices([10.0, float("inf")]))
    with pytest.raises(ValueError, match=">="):
        target_signals(_prices([10.0, 10.0], high=[10.0, 9.0], low=[10.0, 10.0]))
    with pytest.raises(ValueError, match="between"):
        target_signals(_prices([10.0, 12.0], high=[10.0, 11.0], low=[10.0, 9.0]))
    with pytest.raises(ValueError, match="one symbol"):
        frame = _prices([10.0, 11.0, 12.0])
        frame["symbol"] = ["SPY", "QQQ", "SPY"]
        target_signals(frame)

    disordered = _prices([10.0, 11.0, 12.0])
    sessions = disordered["session"].tolist()
    sessions[0], sessions[2] = sessions[2], sessions[0]
    disordered["session"] = sessions
    with pytest.raises(ValueError, match="sorted"):
        target_signals(disordered)

    duplicated = _prices([10.0, 11.0])
    first = duplicated["session"].iloc[0]
    duplicated["session"] = [first, first]
    with pytest.raises(ValueError, match="unique"):
        target_signals(duplicated)

    indexed = _prices([10.0, 11.0, 12.0]).set_index("session")
    indexed = indexed.iloc[[0, 2, 1]]
    with pytest.raises(ValueError, match="sorted"):
        target_signals(indexed)


def test_window_lengths_must_be_ordered_positive_numbers() -> None:
    bars = ([1.0, 1.0], [1.0, 1.0], [1.0, 1.0])
    with pytest.raises(ValueError, match="at least 2"):
        signals_from_ohlc(*bars, trend_window=1, breakout_window=1, atr_window=1, atr_multiple=2)
    with pytest.raises(ValueError, match="at least 1"):
        signals_from_ohlc(*bars, trend_window=4, breakout_window=0, atr_window=1, atr_multiple=2)
    with pytest.raises(ValueError, match="shorter"):
        signals_from_ohlc(*bars, trend_window=4, breakout_window=4, atr_window=1, atr_multiple=2)
    with pytest.raises(ValueError, match="at least 1"):
        signals_from_ohlc(*bars, trend_window=4, breakout_window=1, atr_window=0, atr_multiple=2)
    with pytest.raises(ValueError, match="positive"):
        signals_from_ohlc(*bars, trend_window=4, breakout_window=1, atr_window=1, atr_multiple=0)
    with pytest.raises(ValueError, match="same length"):
        signals_from_ohlc(
            [1.0],
            [1.0, 1.0],
            [1.0, 1.0],
            trend_window=4,
            breakout_window=1,
            atr_window=1,
            atr_multiple=2,
        )


def test_rejects_non_prices_bad_params_missing_sessions_and_a_duplicate_index() -> None:
    with pytest.raises(ValueError, match="positive"):
        signals_from_ohlc(
            [10.0, 10.0],
            [10.0, 10.0],
            [10.0, True],  # type: ignore[list-item]
            trend_window=3,
            breakout_window=1,
            atr_window=1,
            atr_multiple=2,
        )
    with pytest.raises(TypeError, match="TrendFollowingParams"):
        target_signals(_prices([10.0, 11.0]), params="nope")  # type: ignore[arg-type]

    missing = _prices([10.0, 11.0])
    missing.loc[0, "session"] = None
    with pytest.raises(ValueError, match="missing"):
        target_signals(missing)

    duplicated = _prices([10.0, 11.0])
    duplicated.index = [0, 0]
    with pytest.raises(ValueError, match="unique index"):
        target_signals(duplicated)
