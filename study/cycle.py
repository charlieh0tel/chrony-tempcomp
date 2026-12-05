#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""What a cycle of the room's heat leaves in the crystal's frequency, by
the sensor's lag, and what the room's temperature takes of it.

Usage:
  cycle.py RUN.csv ... --sensor PATH --spans FROM:TO ... \
      [--taus SECONDS ...] [--room ROOM.npz --room-taus SECONDS ...] \
      [--exclude FROM:TO ...]

A furnace's cycle (some 50 minutes, on 2026-12-04) warms the crystal
before it warms the sensor, where the host's own load warms the sensor
first; a lag fitted for the one is late for the other.  The recorder's
frequency by the minute (raw_minutes.py) is fitted over all of the
recordings with a quadratic in the sensor through a first-order lag of
each of `--taus`, as wander.py fits it, and what is left is taken in the
band of BAND_SHORT to BAND_LONG minutes (one moving mean less the other):
its standard deviation over each of `--spans`, ppb.  A first row, off, is
the frequency itself.

With `--room` (minutes of a room sensor, as room_days.py reduce writes
them), each fit again with a term in the room's temperature through each
of `--room-taus`, and the room's coefficient.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

import numpy as np
from filter_gain import PPB_PER_PPM
from raw_minutes import read_piece, span
from room_days import trimmed_fit
from wander import Minutes, design, fill, minutes, room_lagged

# Minutes of the two moving means whose difference is the band.
BAND_SHORT = 5
BAND_LONG = 91
# Share of a span's minutes that must be known for its figure.
COVERAGE = 0.8
TAUS = (0, 60, 120, 180, 300, 450, 600)
ROOM_TAUS = (0, 120, 300, 600, 1200)


def smooth(values: np.ndarray, width: int) -> np.ndarray:
    """The moving mean over `width` samples, odd, the ends held."""
    padded = np.pad(values, width // 2, mode="edge")
    mean: np.ndarray = np.convolve(padded, np.ones(width) / width, "valid")
    return mean


def band(values: np.ndarray) -> np.ndarray:
    """`values`, by the minute, between BAND_SHORT and BAND_LONG minutes."""
    between: np.ndarray = smooth(values, BAND_SHORT) - smooth(values, BAND_LONG)
    return between


def band_spread(
    at: np.ndarray, residual: np.ndarray, within: tuple[float, float]
) -> float:
    """The standard deviation of `residual`'s band over `within` (Unix
    seconds), its unknown minutes interpolated; NaN where fewer than
    COVERAGE of them are known."""
    chosen = residual[(at >= within[0]) & (at < within[1])]
    if not len(chosen) or np.isfinite(chosen).mean() < COVERAGE:
        return float("nan")
    return float(np.std(band(fill(chosen))))


def residual(
    found: Minutes, room: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """(frequency less its fit, the fit's coefficients as wander.design
    orders them), fitted on the minutes the frequency, and the room if
    given, are known for."""
    good = np.isfinite(found.frequency)
    if room is not None:
        good &= np.isfinite(room)
        room = np.where(good, room, np.nanmean(room))
    x = design(found, room)
    beta = trimmed_fit(x[good], found.frequency[good])
    return found.frequency - x @ beta, beta


def row(
    label: str, at: np.ndarray, left: np.ndarray, spans: Sequence[tuple[float, float]]
) -> str:
    spreads = "  ".join(
        f"{band_spread(at, left, within) * PPB_PER_PPM:7.1f}" for within in spans
    )
    return f"{label:28}  {spreads}"


def report(
    pieces: Sequence[tuple[np.ndarray, np.ndarray, np.ndarray]],
    spans: Sequence[tuple[float, float]],
    taus: Sequence[float],
    excluded: Sequence[tuple[float, float]],
    room: tuple[np.ndarray, np.ndarray] | None,
    room_taus: Sequence[float],
) -> None:
    print(
        f"the crystal's frequency about its fit, {BAND_SHORT} to {BAND_LONG} min,"
        " SD in ppb over each span"
    )
    header = "  ".join(f"span {number:2d}" for number in range(1, len(spans) + 1))
    print(f"{'fit':28}  {header}")
    plain = minutes(pieces, 0, excluded)
    print(row("off", plain.at, plain.frequency, spans))
    for tau in taus:
        found = minutes(pieces, tau, excluded)
        print(row(f"sensor {tau:4.0f}", found.at, residual(found)[0], spans))
        if room is None:
            continue
        for room_tau in room_taus:
            lagged = room_lagged(found, room[0], room[1], room_tau)
            left, beta = residual(found, lagged)
            label = f"  room {room_tau:4.0f} {beta[2] * PPB_PER_PPM:+4.0f} ppb/C"
            print(row(label, found.at, left, spans))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", help="pps_raw.py CSV files")
    parser.add_argument("--sensor", required=True, help="a sensor the runs read")
    parser.add_argument(
        "--spans", nargs="+", type=span, required=True, help="FROM:TO to report"
    )
    parser.add_argument("--taus", nargs="+", type=float, default=TAUS)
    parser.add_argument("--room", help="a .npz of a room sensor's minutes")
    parser.add_argument("--room-taus", nargs="+", type=float, default=ROOM_TAUS)
    parser.add_argument("--exclude", nargs="*", type=span, default=[], help="FROM:TO")
    args = parser.parse_args()
    room = None
    if args.room is not None:
        data = np.load(args.room)
        room = (data["at"], data["value"])
    report(
        [read_piece(path, args.sensor) for path in args.runs],
        args.spans,
        args.taus,
        args.exclude,
        room,
        args.room_taus,
    )


if __name__ == "__main__":
    main()
