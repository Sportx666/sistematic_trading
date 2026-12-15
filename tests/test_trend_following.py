"""SPEC-001 signals on hand-built closes. Not market data."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from systrade.strategies.trend_following import (
    TrendFollowingParams,
    signals_from_closes,
    target_signals,
)


def _prices(closes: list[float]) -> pd.DataFrame:
    sessions = [date(2020, 1, 1) + timedelta(days=offset) for offset in range(len(closes))]
    return pd.DataFrame(
        {
            "session": pd.Series(sessions, dtype="object"),
            "close_adj": pd.Series(closes, dtype="float64"),
        }
    )


def _default_example() -> pd.DataFrame:
    """200 flat closes, 20 higher closes, one dip, one new high.

    With the default windows the targets are 200 flats, 20 longs, one flat,
    one long. The averages that justify the flips are written in the test.
    """
    closes = [10.0] * 200 + [12.0] * 20 + [10.0, 13.0]
    return _prices(closes)


def test_default_parameters_match_the_spec() -> None:
    params = TrendFollowingParams()
    assert params.trend_window == 200
    assert params.breakout_window == 20
    assert TrendFollowingParams(trend_window=100, breakout_window=10).trend_window == 100
    assert TrendFollowingParams(trend_window=250, breakout_window=60).breakout_window == 60


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"trend_window": 99}, "100 to 250"),
        ({"trend_window": 251}, "100 to 250"),
        ({"breakout_window": 9}, "10 to 60"),
        ({"breakout_window": 61}, "10 to 60"),
    ],
)
def test_research_ranges_are_enforced(kwargs: dict[str, int], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        TrendFollowingParams(**kwargs)


def test_windows_reject_bools_and_non_integers() -> None:
    with pytest.raises(TypeError):
        TrendFollowingParams(trend_window=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        signals_from_closes([1.0, 1.0], trend_window=4, breakout_window=False)  # type: ignore[arg-type]


def test_known_signals_at_the_default_windows() -> None:
    # Index 199 is the first full 200-session window. Every close is 10, so
    # the average is 10 and the close is not strictly above it: still flat.
    # Index 200: average (199 * 10 + 12) / 200 = 10.01, prior 20 closes are
    # 10, so 12 is a breakout above the trend.
    # Index 219: window is 180 closes at 10 and 20 at 12, average 10.2.
    # 12 stays above it.
    # Index 220: that window plus a 10 is still average 10.2, and 10 is below.
    # Index 221: prior 20-session high is 12, close 13 breaks it, and
    # 13 is above the average (about 10.2).
    frame = _default_example()
    expected = [0] * 200 + [1] * 20 + [0, 1]
    assert target_signals(frame).tolist() == expected


def test_warmup_stays_flat_when_the_last_bar_would_otherwise_break_out() -> None:
    # 199 closes: one short of a 200-session average. The last bar is a new
    # high. It must not enter.
    closes = [50.0] * 198 + [80.0]
    assert target_signals(_prices(closes)).tolist() == [0] * 199


def test_the_first_full_window_can_enter() -> None:
    # Index 199 is the first bar with 200 closes. Average is 10.01 and the
    # prior 20 closes are 10, so 12 enters. One bar earlier must stay flat.
    closes = [10.0] * 199 + [12.0]
    assert target_signals(_prices(closes)).tolist() == [0] * 199 + [1]


def test_breakout_below_the_average_does_not_enter() -> None:
    # Index 200 closes at 11, above the prior 20 closes of 10, but the
    # 200-session average is (149 * 30 + 50 * 10 + 11) / 200 = 24.905.
    closes = [30.0] * 150 + [10.0] * 50 + [11.0]
    assert target_signals(_prices(closes)).tolist() == [0] * 201


def test_pullback_above_the_average_stays_long() -> None:
    # Windows are short on purpose so each bar can be checked by hand.
    # target_signals refuses these lengths; they are outside the spec range.
    closes = [10.0, 10.0, 10.0, 10.0, 14.0, 13.0]
    # t=4 enters: average 11, prior high 10.
    # t=5: average 11.75, close 13 is below the prior high and still above
    # the average, so the target stays long.
    assert signals_from_closes(closes, trend_window=4, breakout_window=2) == (0, 0, 0, 0, 1, 1)


def test_equal_to_the_average_does_not_enter_or_exit() -> None:
    flat = [10.0, 10.0, 10.0]
    assert signals_from_closes(flat, trend_window=3, breakout_window=1) == (0, 0, 0)
    # t=2 enters (8 > 16/3 and 8 > 4). t=3: average of 4, 8, 6 is 6, so a
    # close of 6 does not exit.
    held = [4.0, 4.0, 8.0, 6.0]
    assert signals_from_closes(held, trend_window=3, breakout_window=1) == (0, 0, 1, 1)
    exited = [4.0, 4.0, 8.0, 6.0, 5.0]
    assert signals_from_closes(exited, trend_window=3, breakout_window=1) == (0, 0, 1, 1, 0)


def test_equal_to_the_prior_high_does_not_enter() -> None:
    # t=2: average of 4, 8, 8 is 20/3, close 8 is above it, prior high is 8.
    closes = [4.0, 8.0, 8.0]
    assert signals_from_closes(closes, trend_window=3, breakout_window=2) == (0, 0, 0)


def test_back_above_the_average_without_a_new_high_stays_flat() -> None:
    # t=4 enters, t=5 exits (9 < 10.75). t=6 is back above the average
    # (12 > 11.25) but the prior high is 14, so it does not re-enter.
    closes = [10.0, 10.0, 10.0, 10.0, 14.0, 9.0, 12.0]
    assert signals_from_closes(closes, trend_window=4, breakout_window=2) == (
        0,
        0,
        0,
        0,
        1,
        0,
        0,
    )


def test_future_bars_do_not_change_past_signals() -> None:
    frame = _default_example()
    full = target_signals(frame)
    for end in (0, 100, 199, 200, 210, 220):
        prefix = target_signals(frame.iloc[: end + 1])
        pd.testing.assert_series_equal(prefix, full.iloc[: end + 1])

    crashed = frame.copy(deep=True)
    crashed.loc[crashed.index[211] :, "close_adj"] = 0.01
    held = target_signals(crashed)
    pd.testing.assert_series_equal(held.iloc[:211], full.iloc[:211])
    assert int(full.iloc[210]) == 1

    spiked = frame.copy(deep=True)
    spiked.loc[spiked.index[101] :, "close_adj"] = 1_000.0
    early = target_signals(spiked)
    pd.testing.assert_series_equal(early.iloc[:101], full.iloc[:101])
    assert int(full.iloc[100]) == 0


def test_signal_on_t_uses_the_close_on_t() -> None:
    frame = _default_example()
    full = target_signals(frame)
    assert int(full.iloc[200]) == 1
    changed = frame.copy(deep=True)
    changed.loc[changed.index[200], "close_adj"] = 10.0
    after = target_signals(changed)
    assert int(after.iloc[200]) == 0
    pd.testing.assert_series_equal(after.iloc[:200], full.iloc[:200])


def test_a_uniform_scale_does_not_change_signals() -> None:
    frame = _default_example()
    scaled = frame.copy(deep=True)
    scaled["close_adj"] = scaled["close_adj"] * 4.0
    pd.testing.assert_series_equal(target_signals(scaled), target_signals(frame))


def test_raw_prices_are_ignored_and_the_frame_is_not_modified() -> None:
    frame = _default_example()
    original = frame.copy(deep=True)
    wider = frame.copy(deep=True)
    wider["open_raw"] = 0.01
    wider["close_raw"] = 999.0
    pd.testing.assert_series_equal(target_signals(wider), target_signals(frame))
    pd.testing.assert_frame_equal(frame, original)
    again = target_signals(frame)
    pd.testing.assert_series_equal(again, target_signals(original))


def test_session_index_matches_a_session_column() -> None:
    frame = _default_example()
    indexed = frame.set_index("session")
    by_column = target_signals(frame)
    by_index = target_signals(indexed)
    assert by_index.tolist() == by_column.tolist()
    assert by_column.name == "target"
    assert list(by_column.index) == list(frame.index)


def test_explicit_params_match_the_default_call() -> None:
    frame = _default_example()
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
    frame = _default_example()
    frame["symbol"] = "SPY"
    assert target_signals(frame).tolist() == target_signals(_default_example()).tolist()


def test_rejects_bad_input() -> None:
    with pytest.raises(TypeError, match="DataFrame"):
        target_signals([10.0, 11.0])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="close_adj"):
        target_signals(pd.DataFrame({"close": [10.0, 11.0]}))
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


def test_window_lengths_must_be_ordered_positive_integers() -> None:
    with pytest.raises(ValueError, match="at least 2"):
        signals_from_closes([1.0, 1.0], 1, 1)
    with pytest.raises(ValueError, match="at least 1"):
        signals_from_closes([1.0, 1.0], 4, 0)
    with pytest.raises(ValueError, match="shorter"):
        signals_from_closes([1.0, 1.0], 4, 4)


def test_rejects_non_prices_bad_params_missing_sessions_and_a_duplicate_index() -> None:
    with pytest.raises(ValueError, match="positive"):
        signals_from_closes([10.0, True], 3, 1)  # type: ignore[list-item]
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
