# SPDX-License-Identifier: GPL-3.0-or-later
"""holdover_score.py, on settings, edges and errors with known answers."""

from pathlib import Path

import numpy as np
import pytest
from filter_gain import SECONDS_PER_HOUR
from holdover_score import (
    HELD,
    REAL,
    REPLAY,
    SETTINGS,
    Score,
    Window,
    at_end,
    clock_errors,
    held_excess,
    read_settings,
    real_at,
    report,
    score,
    slope,
    tau_at,
    windows,
)
from room_days import STEP
from test_pps import START_UNIX, simulate, simulate_phc

# 2026-11-28 00:00 UTC, an odd day since the epoch.
ODD_DAY = 1795824000
CYCLE = 6 * SECONDS_PER_HOUR
LOCKED = 2 * SECONDS_PER_HOUR
TEST = {"START": ODD_DAY, "END": ODD_DAY + 2 * CYCLE, "CYCLE": CYCLE, "LOCKED": LOCKED}


def test_read_settings_takes_the_shipped_file() -> None:
    settings = read_settings(SETTINGS)
    assert set(settings) == {"START", "END", "CYCLE", "LOCKED"}
    assert settings["LOCKED"] < settings["CYCLE"]


def test_read_settings_skips_comments_and_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "holdover.conf"
    path.write_text("# a comment\n\nSTART=10\n  END=20\n")
    assert read_settings(path) == {"START": 10, "END": 20}


def test_tau_at_takes_the_alternate_on_its_days() -> None:
    assert tau_at(ODD_DAY, 180, 0, "odd") == 0
    assert tau_at(ODD_DAY + 86400, 180, 0, "odd") == 180
    assert tau_at(ODD_DAY, 180, 0, "even") == 180
    assert tau_at(ODD_DAY, 180, None, "odd") == 180


def test_windows_are_the_holdovers_ended_by_the_last_second() -> None:
    end_first = ODD_DAY + CYCLE
    assert windows(TEST, end_first - 1, 180, 0, "odd") == []
    assert windows(TEST, end_first, 180, 0, "odd") == [Window(ODD_DAY + LOCKED, 4, 0)]
    assert len(windows(TEST, ODD_DAY + 10 * CYCLE, 180, 0, "odd")) == 2


def test_clock_errors_follow_a_realtime_clock_running_fast(tmp_path: Path) -> None:
    path = tmp_path / "run.csv"
    simulate(path, lambda t: 0.0, seconds=600, real_rate_ppm=0.5)
    times, errors = clock_errors([str(path)])
    expected = 0.5 * (times - START_UNIX)
    assert np.max(np.abs(errors - expected)) < 10


def test_clock_errors_keep_only_the_edge_on_the_second(tmp_path: Path) -> None:
    path = tmp_path / "run.csv"
    simulate_phc(path, 1.0, seconds=100)
    times, errors = clock_errors([str(path)])
    assert len(times) == 100
    assert np.all(np.abs(errors) < 1)


def test_real_at_is_the_median_near_the_second() -> None:
    times = np.arange(100.0)
    errors = np.where(times == 50, 1000.0, times)
    assert real_at(times, errors, 50) == pytest.approx(50)
    assert np.isnan(real_at(times, errors, 500))


def test_score_starts_the_real_error_at_zero_and_integrates_the_replay() -> None:
    start = ODD_DAY + LOCKED
    window = Window(start, 2, 0)
    times = np.arange(start - 600.0, start + 3 * SECONDS_PER_HOUR)
    # A clock 0.1 ppm fast from 100 us ahead.
    errors = 100 + 0.1 * (times - start)
    grid = np.arange(start - SECONDS_PER_HOUR, start + 3 * SECONDS_PER_HOUR, STEP)
    # 0.1 ppm more error from the loss on: 360 us an hour.
    error = np.where(grid >= start, 0.1, 0.0)
    result = score(window, times, errors, grid, error)
    assert result.real == pytest.approx([360, 720])
    assert result.predicted["replay"] == pytest.approx([360, 720])
    assert "held" not in result.predicted


def test_score_is_nan_where_the_replay_knows_too_little() -> None:
    start = ODD_DAY + LOCKED
    times = np.arange(start - 600.0, start + 3 * SECONDS_PER_HOUR)
    grid = np.arange(start - SECONDS_PER_HOUR, start + 3 * SECONDS_PER_HOUR, STEP)
    error = np.where(grid >= start, np.nan, 0.0)
    result = score(Window(start, 1, 0), times, np.zeros(len(times)), grid, error)
    assert np.isnan(result.predicted["replay"][0])


def test_held_excess_is_the_last_frequency_over_the_minutes_mean() -> None:
    start = 10_000.0
    at = start - np.array([1200.0, 800.0, 400.0, 4.0])
    tracking = np.column_stack([at, [9.0, 1.0, 2.0, 3.0]])
    # 1200 s before is outside the 15 minutes: mean 2, last 3.
    assert held_excess(tracking, start) == pytest.approx(1.0)
    assert np.isnan(held_excess(tracking, at[0]))


def test_score_holds_chronyds_frequency_when_given() -> None:
    start = ODD_DAY + LOCKED
    times = np.arange(start - 600.0, start + 3 * SECONDS_PER_HOUR)
    grid = np.arange(start - SECONDS_PER_HOUR, start + 3 * SECONDS_PER_HOUR, STEP)
    error = np.zeros(len(grid))
    # chronyd's last estimate 0.01 ppm over its mean: the clock slows,
    # 36 us an hour.
    tracking = np.array([[start - 600.0, 5.0], [start - 4.0, 5.02]])
    result = score(
        Window(start, 2, 0), times, np.zeros(len(times)), grid, error, tracking
    )
    assert result.predicted["replay"] == pytest.approx([0, 0])
    assert result.predicted["held"] == pytest.approx([-36, -72])


def test_slope_is_real_over_predicted_through_the_origin() -> None:
    predicted = np.array([1.0, -2.0, 3.0])
    assert slope(2 * predicted, predicted) == pytest.approx(2)


def ended(tau: float, real: float, replay: float, held: float) -> Score:
    """A one-hour holdover ending at those errors."""
    return Score(
        Window(ODD_DAY, 1, tau),
        np.array([real]),
        {REPLAY: np.array([replay]), HELD: np.array([held])},
    )


def test_at_end_takes_a_feeds_windows_where_both_are_known() -> None:
    scores = [
        ended(0, 10.0, 3.0, 9.0),
        ended(0, np.nan, 4.0, 8.0),
        ended(180, 20.0, 5.0, 7.0),
    ]
    real, held = at_end(scores, 0, REAL, HELD)
    assert list(real) == [10.0]
    assert list(held) == [9.0]
    replay, held = at_end(scores, None, REPLAY, HELD)
    assert list(replay) == [3.0, 4.0, 5.0]
    assert list(held) == [9.0, 8.0, 7.0]


def test_report_splits_held_into_the_lines_term_and_the_estimates(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report([ended(0, 100.0, 30.0, 70.0), ended(0, -100.0, -30.0, -110.0)])
    lines = capsys.readouterr().out.splitlines()
    split = lines[
        lines.index("held's terms at the end:  tau   n  rms line  rms estimate") + 1
    ]
    # Line 30 and -30; estimate 40 and -80, RMS 63.
    assert split.split() == ["0", "2", "30", "63"]


def test_report_has_no_split_without_held(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report([Score(Window(ODD_DAY, 1, 0), np.array([1.0]), {REPLAY: np.array([2.0])})])
    assert "terms" not in capsys.readouterr().out
