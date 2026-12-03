# SPDX-License-Identifier: GPL-3.0-or-later
"""wander.py, on simulated recordings with known answers."""

import numpy as np
import pytest
import room_days
import wander
from common import lag
from filter_gain import PPB_PER_PPM, SECONDS_PER_HOUR

DAYS = 6
SEED = 1
TAU = 300.0
ROOM_TAU = 600.0
# ppm per degree C of the sensor, and of the room.
SENSOR_SLOPE = -0.15
ROOM_SLOPE = -0.025
# ppm between the two recordings' clock rates.
SHIFT = 10.0
MINUTES_PER_DAY = room_days.SECONDS_PER_DAY // room_days.STEP


def simulate() -> tuple[
    list[tuple[np.ndarray, np.ndarray, np.ndarray]], np.ndarray, np.ndarray
]:
    """Two recordings of DAYS/2 days each, the second's rate SHIFT above
    the first's; the crystal follows the lagged sensor, its square and the
    lagged room.  With them, the room's (Unix seconds, degrees C)."""
    rng = np.random.default_rng(SEED)
    count = DAYS * MINUTES_PER_DAY
    at = room_days.STEP * (np.arange(count) + 0.5)
    half = count // 2
    pieces = []
    room = 22 + 2 * np.sin(2 * np.pi * at / 70000.0)
    for number, chosen in enumerate((slice(0, half), slice(half, count))):
        sensor = 60 + 3 * np.sin(2 * np.pi * at[chosen] / 5000.0)
        about = lag(sensor, TAU, room_days.STEP) - 60
        ppm = (
            number * SHIFT
            + SENSOR_SLOPE * about
            + 0.01 * about**2
            + ROOM_SLOPE * lag(room[chosen], ROOM_TAU, room_days.STEP)
            + 1e-4 * rng.standard_normal(len(about))
        )
        pieces.append((at[chosen], ppm, sensor))
    return pieces, at, room


def test_fill_interpolates_the_unknown() -> None:
    assert list(wander.fill(np.array([1.0, np.nan, 3.0, np.nan]))) == [1, 2, 3, 3]


def test_minutes_lag_each_recording_from_its_own_start() -> None:
    pieces, _, _ = simulate()
    found = wander.minutes(pieces, TAU)
    assert list(np.unique(found.piece)) == [0, 1]
    second = found.sensor[found.piece == 1]
    assert second[0] == pytest.approx(pieces[1][2][0])
    assert second == pytest.approx(lag(pieces[1][2], TAU, room_days.STEP))


def test_minutes_leave_out_the_excluded() -> None:
    pieces, at, _ = simulate()
    found = wander.minutes(pieces, TAU, [(at[1000], at[1100])])
    assert np.isnan(found.frequency[1000:1100]).all()
    assert np.isfinite(found.frequency[:800]).all()


def test_room_lagged_is_unknown_in_a_gap_and_while_settling_after() -> None:
    pieces, at, room = simulate()
    found = wander.minutes(pieces, TAU)
    missing = (at >= at[2000]) & (at < at[2600])
    lagged = wander.room_lagged(found, at[~missing], room[~missing], ROOM_TAU)
    settle = int(wander.SETTLE_TAUS * ROOM_TAU // room_days.STEP)
    reach = room_days.REDUCE_GAP // room_days.STEP
    assert np.isnan(lagged[2000 + reach : 2600 - reach + settle]).all()
    assert np.isfinite(lagged[: 2000 - reach]).all()
    assert np.isfinite(lagged[2600 + settle + 1 :]).all()
    whole = wander.room_lagged(found, at, room, ROOM_TAU)
    # The grid's minutes start half a step before the room's samples.
    assert whole[found.piece == 0] == pytest.approx(
        lag(room[found.piece == 0], ROOM_TAU, room_days.STEP), abs=0.01
    )


def test_room_lagged_is_unknown_for_a_recording_the_room_misses() -> None:
    pieces, at, room = simulate()
    found = wander.minutes(pieces, TAU)
    first = found.piece == 0
    lagged = wander.room_lagged(found, at[first], room[first], ROOM_TAU)
    assert np.isnan(lagged[~first][room_days.REDUCE_GAP // room_days.STEP + 1 :]).all()


def test_held_out_days_are_predicted_across_a_shift_of_rate() -> None:
    pieces, at, room = simulate()
    found = wander.minutes(pieces, TAU)
    good = np.isfinite(found.frequency)
    lagged = wander.room_lagged(found, at, room, ROOM_TAU)
    alone = wander.held_out(wander.design(found), found.frequency, found.at, good)
    both = wander.held_out(
        wander.design(found, lagged), found.frequency, found.at, good
    )
    assert room_days.rms(both) * PPB_PER_PPM < 1.0
    assert room_days.rms(alone) > 10 * room_days.rms(both)


def test_design_recovers_the_rooms_coefficient() -> None:
    pieces, at, room = simulate()
    found = wander.minutes(pieces, TAU)
    x = wander.design(found, wander.room_lagged(found, at, room, ROOM_TAU))
    beta = room_days.trimmed_fit(x, found.frequency)
    assert beta[2] == pytest.approx(ROOM_SLOPE, rel=0.02)
    assert beta[4] - beta[3] == pytest.approx(SHIFT, abs=0.01)


def test_held_out_skips_a_recording_wholly_in_the_held_day() -> None:
    at = room_days.STEP * (np.arange(2 * MINUTES_PER_DAY) + 0.5)
    piece = (at >= room_days.SECONDS_PER_DAY).astype(int)
    found = wander.Minutes(at, np.where(piece, 5.0, 1.0), np.sin(at / 900.0), piece)
    good = np.ones(len(at), dtype=bool)
    assert np.isnan(
        wander.held_out(wander.design(found), found.frequency, at, good)
    ).all()


def test_wander_is_the_hourly_medians_spread_and_change() -> None:
    hours = 8
    at = room_days.STEP * np.arange(hours * 60.0)
    hour = (at // SECONDS_PER_HOUR).astype(int)
    # Medians 0, 2, 4, ...; an outlier and a short hour change nothing.
    residual = 2.0 * hour
    residual[5] = 1e6
    residual[-30:] = np.nan
    found = wander.wander(at, residual)
    assert found.hours == hours - 1
    assert found.spread == pytest.approx(np.std(2.0 * np.arange(hours - 1)))
    assert found.change == pytest.approx((2.0, 8.0))
