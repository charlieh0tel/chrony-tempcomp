#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the crystal's frequency does that its lagged sensor does not
explain, and how much of that the room's temperature does.

Usage:
  wander.py RUN.csv ... --sensor PATH --tau SECONDS \
      [--room ROOM.npz --room-tau SECONDS] [--exclude FROM:TO ...]

The recorder's frequency by the minute (raw_minutes.py) is fitted with a
quadratic in the sensor through a first-order lag of `--tau`, with one
intercept per recording: a host's clock rate shifts at a reboot (apu-0's
by 10 ppm on 2026-11-21).  Each UTC day is predicted from the others.  The
wander is what is left, by its hourly medians: their spread, and the RMS
of their change over 1 and 4 h, ppb.

With `--room` (`room_days.py reduce`), the same with a term in the room's
temperature through a lag of `--room-tau`, both rows on the minutes the
room is known for, and the room's coefficient from all of them.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from common import MAD_SIGMA, lag
from filter_gain import PPB_PER_PPM, SECONDS_PER_HOUR
from raw_minutes import exclude, place, read_piece, span
from room_days import MILLIDEGREES, SECONDS_PER_DAY, STEP, TRIM, near, rms, trimmed_fit

# Room lags left out after a stretch without readings, while the lag settles.
SETTLE_TAUS = 3
# Minutes an hour needs for a median.
MIN_HOUR_MINUTES = 45
# Hours over which the wander's change is reported.
CHANGE_HOURS = (1, 4)


@dataclass(frozen=True)
class Minutes:
    """Recordings by the minute, one after another."""

    at: np.ndarray  # Unix seconds.
    frequency: np.ndarray  # ppm; NaN where unknown or excluded.
    sensor: np.ndarray  # Degrees C through the lag.
    piece: np.ndarray  # Which recording, from 0.


@dataclass(frozen=True)
class Wander:
    """Hourly medians of a residual, ppb."""

    hours: int
    spread: float
    # RMS change over each of CHANGE_HOURS.
    change: tuple[float, ...]


def fill(values: np.ndarray) -> np.ndarray:
    """`values` with its NaN interpolated from its neighbors."""
    known = np.isfinite(values)
    index = np.arange(len(values))
    filled: np.ndarray = np.interp(index, index[known], values[known])
    return filled


def minutes(
    pieces: Sequence[tuple[np.ndarray, np.ndarray, np.ndarray]],
    tau: float,
    excluded: Sequence[tuple[float, float]] = (),
) -> Minutes:
    """read_piece's (Unix seconds, ppm, degrees C) per recording, each on
    its own grid, its sensor lagged from its own start."""
    at, frequency, sensor, piece = [], [], [], []
    for number, one in enumerate(pieces):
        arrays = place([one])
        exclude(arrays, excluded)
        at.append(arrays["at"])
        frequency.append(arrays["frequency"])
        sensor.append(lag(fill(arrays["temperature"]) / MILLIDEGREES, tau, STEP))
        piece.append(np.full(len(arrays["at"]), number))
    return Minutes(
        *(np.concatenate(column) for column in (at, frequency, sensor, piece))
    )


def room_lagged(
    found: Minutes, room_at: np.ndarray, room: np.ndarray, tau: float
) -> np.ndarray:
    """The room's degrees C through a lag of `tau` at each of `found`'s
    minutes; NaN without a reading near (room_days.near), and for SETTLE_TAUS of
    the lag after."""
    known = near(found.at, room_at)
    settle = int(SETTLE_TAUS * tau // STEP)
    lagged = np.full(len(found.at), np.nan)
    for number in np.unique(found.piece):
        inside = np.flatnonzero(found.piece == number)
        good = known[inside]
        if not good.any():
            continue
        values = lag(np.interp(found.at[inside], room_at, room), tau, STEP)
        unknown = np.flatnonzero(~good)
        for offset in range(settle + 1):
            good[np.minimum(unknown + offset, len(good) - 1)] = False
        lagged[inside[good]] = values[good]
    return lagged


def design(found: Minutes, room: np.ndarray | None = None) -> np.ndarray:
    """Columns: the sensor about its mean and its square, the room about
    its mean if given, then an intercept per recording."""
    sensor = found.sensor - found.sensor.mean()
    columns = [sensor, sensor * sensor]
    if room is not None:
        columns.append(room - np.nanmean(room))
    intercepts = found.piece[:, None] == np.unique(found.piece)[None, :]
    return np.column_stack([*columns, intercepts.astype(float)])


def held_out(
    x: np.ndarray, y: np.ndarray, at: np.ndarray, good: np.ndarray
) -> np.ndarray:
    """y less its prediction, each UTC day's from a fit to the others'
    `good` minutes; NaN where not good."""
    day = at // SECONDS_PER_DAY
    residual = np.full(len(y), np.nan)
    for number in np.unique(day[good]):
        held = good & (day == number)
        fitted = good & (day != number)
        # A recording wholly in the held day has no intercept to predict by.
        used = x[fitted].any(axis=0)
        beta = trimmed_fit(x[fitted][:, used], y[fitted])
        seen = ~x[held][:, ~used].any(axis=1)
        residual[np.flatnonzero(held)[seen]] = (
            y[held][seen] - x[held][seen][:, used] @ beta
        )
    return residual


def wander(at: np.ndarray, residual: np.ndarray) -> Wander:
    """`residual`, ppb, by its hourly medians, outliers past TRIM robust
    deviations left out."""
    known = np.isfinite(residual)
    center = np.median(residual[known])
    deviation = MAD_SIGMA * np.median(np.abs(residual[known] - center))
    known &= np.abs(np.where(known, residual, center) - center) < TRIM * deviation
    hour = (at // SECONDS_PER_HOUR).astype(int)
    medians = {
        int(number): float(np.median(residual[known & (hour == number)]))
        for number in np.unique(hour[known])
        if (known & (hour == number)).sum() >= MIN_HOUR_MINUTES
    }
    change = tuple(
        rms(
            np.array(
                [
                    medians[h + apart] - medians[h]
                    for h in medians
                    if h + apart in medians
                ]
            )
        )
        for apart in CHANGE_HOURS
    )
    return Wander(len(medians), float(np.std(list(medians.values()))), change)


def describe(label: str, found: Wander) -> str:
    changes = "  ".join(f"{value:6.1f}" for value in found.change)
    return f"{label:16}  {found.hours:5d}  {found.spread:6.1f}  {changes}"


def report(found: Minutes, room: np.ndarray | None) -> None:
    good = np.isfinite(found.frequency)
    if room is not None:
        good &= np.isfinite(room)
        room = np.where(good, room, np.nanmean(room))
    days = len(np.unique(found.at[good] // SECONDS_PER_DAY))
    print(f"wander of the crystal about its fit, ppb, over {days} held-out days")
    header = "  ".join(f"{f'{hours} h':>6}" for hours in CHANGE_HOURS)
    print(f"fit               hours  spread  {header}")
    fits = {"sensor": design(found)}
    if room is not None:
        fits["sensor and room"] = design(found, room)
    for label, x in fits.items():
        residual = held_out(x, found.frequency, found.at, good) * PPB_PER_PPM
        print(describe(label, wander(found.at, residual)))
    if room is not None:
        x = fits["sensor and room"]
        beta = trimmed_fit(x[good], found.frequency[good])
        print(
            f"\nper degree C: sensor {beta[0] * PPB_PER_PPM:+.0f} ppb at its mean,"
            f" room {beta[2] * PPB_PER_PPM:+.0f} ppb"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", help="pps_raw.py CSV files")
    parser.add_argument("--sensor", required=True, help="a sensor the runs read")
    parser.add_argument("--tau", type=float, required=True, help="the sensor's lag")
    parser.add_argument("--room", help="a .npz from room_days.py reduce")
    parser.add_argument("--room-tau", type=float, help="the room's lag")
    parser.add_argument("--exclude", nargs="*", type=span, default=[], help="FROM:TO")
    args = parser.parse_args()
    if (args.room is None) != (args.room_tau is None):
        parser.error("--room and --room-tau go together")
    found = minutes(
        [read_piece(path, args.sensor) for path in args.runs], args.tau, args.exclude
    )
    room = None
    if args.room is not None:
        data = np.load(args.room)
        room = room_lagged(found, data["at"], data["value"], args.room_tau)
    report(found, room)


if __name__ == "__main__":
    main()
