# SPDX-License-Identifier: GPL-3.0-or-later
"""estimate_error.py, on logs and frequencies with known answers."""

import numpy as np
import pytest
from estimate_error import (
    MIN_UPDATES,
    SETTLE_SECONDS,
    SWITCH_SECONDS,
    days,
    errors,
    feed,
    kept,
    step_rms,
    trailing_mean,
)
from filter_gain import ESTIMATE_MINUTES
from room_days import SECONDS_PER_DAY, STEP

DAY = 20785
MIDNIGHT = DAY * SECONDS_PER_DAY
SETTINGS = {"START": MIDNIGHT + 21600, "END": MIDNIGHT + 43200}
SETTINGS |= {"CYCLE": 21600, "LOCKED": 7200}


def test_trailing_mean_is_the_minutes_before() -> None:
    values = np.arange(40.0)
    index = np.array([ESTIMATE_MINUTES, 30])
    assert trailing_mean(values, index) == pytest.approx([7.0, 22.0])


def test_trailing_mean_needs_most_of_the_minutes() -> None:
    values = np.where(np.arange(40) < 10, np.nan, 1.0)
    assert np.isnan(trailing_mean(values, np.array([ESTIMATE_MINUTES]))[0])
    assert trailing_mean(values, np.array([30]))[0] == pytest.approx(1.0)


def test_kept_leaves_out_the_switch_hour() -> None:
    at = MIDNIGHT + np.array([0.0, SWITCH_SECONDS - 1, SWITCH_SECONDS])
    assert list(kept(at, None)) == [False, False, True]


def test_kept_leaves_out_holdovers_and_the_settling_after() -> None:
    start = SETTINGS["START"]
    at = start + np.array(
        [-1.0, SETTLE_SECONDS - 1, SETTLE_SECONDS, 7199, 7200, 21600 + 100]
    )
    assert list(kept(at, SETTINGS)) == [True, False, True, True, False, False]
    after_end = SETTINGS["END"] + np.array([100.0, SETTLE_SECONDS])
    assert list(kept(after_end, SETTINGS)) == [False, True]


def test_errors_are_the_estimate_against_crystal_plus_compensation() -> None:
    grid = MIDNIGHT + STEP * np.arange(600.0)
    frequency = 4.0 + 0.001 * np.sin(np.arange(600) / 50)
    compensation = np.column_stack([grid + 1, 0.5 * np.ones(600)])
    at = grid[100:500] + 30
    index = np.arange(100, 500)
    noise = 0.01 * np.where(index % 2, 1, -1)
    # A constant offset between the logs and the recorder drops out.
    estimate = trailing_mean(frequency + 0.5, index) + 7.0 + noise
    found_at, error = errors(
        np.column_stack([at, estimate]), compensation, grid, frequency
    )
    assert found_at == pytest.approx(at)
    assert error == pytest.approx(noise - np.median(noise))


def test_step_rms_skips_switches_and_the_switch_hour() -> None:
    at = MIDNIGHT + SWITCH_SECONDS + 15 * np.arange(5.0)
    comp = np.array([0.0, 0.01, 0.0, 1.0, 1.01])
    compensation = np.column_stack([at, comp])
    # Steps 10, -10, (1000 skipped), 10 ppb.
    assert step_rms(compensation, DAY) == pytest.approx(10.0)
    early = np.column_stack([MIDNIGHT + 15 * np.arange(3.0), [0.0, 0.1, 0.0]])
    assert np.isnan(step_rms(early, DAY))


def test_feed_labels_by_step_rms() -> None:
    assert feed(0.0) == "off"
    assert feed(3.0) == "filtered"
    assert feed(80.0) == "raw"


def test_days_report_a_robust_spread_and_skip_short_days() -> None:
    rng = np.random.default_rng(1)
    count = MIN_UPDATES + 100
    at = MIDNIGHT + SWITCH_SECONDS + 16 * np.arange(count, dtype=float)
    error = rng.normal(0, 0.01, count)
    error[:10] = 5.0
    compensation = np.column_stack([at, np.zeros(count)])
    (day,) = days(at, error, compensation)
    assert day.day == DAY
    assert day.feed == "off"
    assert day.spread == pytest.approx(10.0, rel=0.1)
    assert days(at[: MIN_UPDATES - 1], error[: MIN_UPDATES - 1], compensation) == []
