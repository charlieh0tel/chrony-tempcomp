# SPDX-License-Identifier: GPL-3.0-or-later
"""cycle.py, on simulated recordings with known answers."""

import cycle
import numpy as np
import pytest
import room_days
import wander
from common import lag

MINUTES = 3 * room_days.SECONDS_PER_DAY // room_days.STEP
# Seconds of the room's cycle, and of the crystal's and sensor's lags
# behind the room.
PERIOD = 3000.0
CRYSTAL_TAU = 60.0
SENSOR_TAU = 600.0
# ppm per degree C of the crystal.
SLOPE = -0.1
ROOM_SLOPE = -0.02
# ppm of noise in each minute's frequency: trimmed_fit wants some.
NOISE = 1e-4
SEED = 1
WHOLE = (0.0, MINUTES * room_days.STEP)


def simulate(
    room_slope: float,
) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray], np.ndarray]:
    """A recording (Unix seconds, ppm, millidegrees C) whose room cycles,
    the sensor far behind it; and the room, degrees C.  The frequency
    follows the sensor through CRYSTAL_TAU and the room by `room_slope`."""
    rng = np.random.default_rng(SEED)
    at = room_days.STEP * np.arange(MINUTES, dtype=float)
    room = 22 + 3 * np.sin(2 * np.pi * at / PERIOD)
    sensor = 60 + lag(room - 22, SENSOR_TAU, room_days.STEP)
    ppm = (
        SLOPE * (lag(sensor, CRYSTAL_TAU, room_days.STEP) - 60)
        + room_slope * room
        + NOISE * rng.standard_normal(MINUTES)
    )
    return (at, ppm, sensor * room_days.MILLIDEGREES), room


def test_smooth_holds_the_ends() -> None:
    assert list(cycle.smooth(np.array([0.0, 3.0, 6.0]), 3)) == [1, 3, 5]


def test_band_passes_a_cycle_and_not_a_ramp() -> None:
    minute = np.arange(2000.0)
    ramp = 0.01 * minute
    wave = np.sin(2 * np.pi * minute / 50)
    inside = slice(cycle.BAND_LONG, -cycle.BAND_LONG)
    assert np.abs(cycle.band(ramp)[inside]).max() == pytest.approx(0, abs=1e-9)
    assert np.std(cycle.band(wave)[inside]) == pytest.approx(np.std(wave), rel=0.1)


def test_band_spread_wants_coverage() -> None:
    at = room_days.STEP * np.arange(600.0)
    values = np.sin(2 * np.pi * at / PERIOD)
    assert cycle.band_spread(at, values, (0, at[-1])) > 0.5
    sparse = values.copy()
    sparse[: int(len(sparse) * (1 - cycle.COVERAGE)) + 5] = np.nan
    assert np.isnan(cycle.band_spread(at, sparse, (0, at[-1])))
    assert np.isnan(cycle.band_spread(at, values, (at[-1] + 1, at[-1] + 2)))


def test_the_crystals_own_lag_leaves_least() -> None:
    piece, _ = simulate(0)
    left = {
        tau: cycle.band_spread(
            piece[0], cycle.residual(wander.minutes([piece], tau))[0], WHOLE
        )
        for tau in (0.0, CRYSTAL_TAU, 600.0)
    }
    assert left[CRYSTAL_TAU] < left[0.0]
    assert left[CRYSTAL_TAU] < left[600.0] / 2


def test_the_room_takes_what_is_left_and_gives_its_slope() -> None:
    piece, room = simulate(ROOM_SLOPE)
    found = wander.minutes([piece], CRYSTAL_TAU)
    lagged = wander.room_lagged(found, piece[0], room, 0)
    left, beta = cycle.residual(found, lagged)
    assert beta[2] == pytest.approx(ROOM_SLOPE, rel=0.01)
    assert cycle.band_spread(piece[0], left, WHOLE) < NOISE
    assert cycle.band_spread(piece[0], cycle.residual(found)[0], WHOLE) > 10 * (
        cycle.band_spread(piece[0], left, WHOLE)
    )


def test_report_has_a_row_for_each_fit(capsys: pytest.CaptureFixture[str]) -> None:
    piece, room = simulate(ROOM_SLOPE)
    cycle.report([piece], [WHOLE], (0.0, 60.0), (), (piece[0], room), (0.0, 120.0))
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines[2:]] == [
        "off",
        "sensor",
        "room",
        "room",
        "sensor",
        "room",
        "room",
    ]
