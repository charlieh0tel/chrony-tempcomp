#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""chronyd's frequency estimate against the crystal's, day by day and feed
by feed.

Usage:
  estimate_error.py LOGS RUN.csv ... --sensor PATH --source NAME \
      [--exclude FROM:TO ...] [--settings tempcomp-holdover.conf]

What chronyd holds when its reference goes is its loop's last frequency
estimate (holdover_score.py), so the estimate's error at any moment is a
holdover's error rate from then.  The loop is not told of the compensation
(chronyd_step.py), so tracking.log's frequency (`--source`'s rows, in LOGS)
chases the crystal's plus the compensation; the truth is the recorder's
frequency plus tempcomp.log's compensation, the mean of the 15 minutes
before each update, as held_error takes it.  The difference less its
median over all is the error.  The hour after 00:00 UTC is left out (test 2 and 3 switch the
feed there), and with `--settings`, tempcomp-holdover's holdovers and the
half hour after each.

Each UTC day is labeled by its compensation's step RMS between chronyd's
readings: off (none), filtered, or raw.  For each day: the error's spread
(1.4826 times the median absolute deviation, robust to the loop's
transients) and its 95th percentile; then by feed, the median and range of
the days' spreads.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from chronyd_step import (
    TEMPCOMP_COMPENSATION,
    TRACKING_FREQUENCY,
    TRACKING_SOURCE,
    table,
)
from common import MAD_SIGMA
from filter_gain import ESTIMATE_MINUTES, PPB_PER_PPM, minute_mean
from holdover_score import read_settings
from raw_minutes import exclude, place, read_piece, span
from room_days import SECONDS_PER_DAY, STEP

# Seconds after 00:00 UTC left out.
SWITCH_SECONDS = 3600
# Seconds after a holdover left out, while the loop takes the reference back.
SETTLE_SECONDS = 1800
# Share of the 15 minutes the recorder must know for a truth.
COVERAGE = 0.8
# Compensation steps, ppm, at most this big count toward a day's step RMS;
# a bigger one is a switch of feed, not the sensor's noise.
MAX_STEP = 0.3
# Step RMS, ppb, below which a day is off, and below which it is filtered.
OFF_PPB = 0.5
FILTERED_PPB = 20.0
# Updates a day needs to be reported.
MIN_UPDATES = 1500
PERCENTILE = 95
FEEDS = ("raw", "filtered", "off")


@dataclass(frozen=True)
class Day:
    """A UTC day's estimate error, ppb."""

    day: int  # Days since the epoch.
    feed: str
    updates: int
    spread: float
    percentile: float
    step_rms: float


def trailing_mean(values: np.ndarray, index: np.ndarray) -> np.ndarray:
    """The mean of the ESTIMATE_MINUTES of `values` before each index, NaN
    where fewer than COVERAGE of them are known."""
    known = np.isfinite(values)
    total = np.concatenate([[0.0], np.cumsum(np.where(known, values, 0.0))])
    count = np.concatenate([[0], np.cumsum(known)])
    first = np.maximum(index - ESTIMATE_MINUTES, 0)
    counted = count[index] - count[first]
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = (total[index] - total[first]) / counted
    return np.where(counted >= COVERAGE * ESTIMATE_MINUTES, mean, np.nan)


def kept(at: np.ndarray, settings: dict[str, int] | None) -> np.ndarray:
    """Which update times count: not just after midnight UTC, not in a
    holdover or settling after one."""
    keep: np.ndarray = at % SECONDS_PER_DAY >= SWITCH_SECONDS
    if settings is not None:
        phase = (at - settings["START"]) % settings["CYCLE"]
        within = (at >= settings["START"]) & (at < settings["END"] + SETTLE_SECONDS)
        locked = (phase >= SETTLE_SECONDS) & (phase < settings["LOCKED"])
        keep &= ~within | locked
    return keep


def errors(
    tracking: np.ndarray,
    compensation: np.ndarray,
    grid: np.ndarray,
    frequency: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """(update times, ppm) of the estimate's error: tracking's (Unix
    seconds, ppm) against the crystal's `frequency` per `grid` minute plus
    the compensation, rows of the same; only updates the grid covers."""
    at = tracking[:, 0]
    inside = (at >= grid[0]) & (at < grid[-1] + STEP)
    at = at[inside]
    index = ((at - grid[0]) // STEP).astype(int)
    comp = minute_mean(compensation[:, 0], compensation[:, 1], grid)
    error = tracking[inside, 1] - trailing_mean(frequency + comp, index)
    known = np.isfinite(error)
    return at[known], error[known] - np.median(error[known])


def step_rms(compensation: np.ndarray, day: int) -> float:
    """RMS, ppb, of the compensation's steps on `day` outside the switch
    hour, those up to MAX_STEP."""
    step = np.diff(compensation[:, 1])
    at = compensation[1:, 0]
    chosen = (
        (at // SECONDS_PER_DAY == day)
        & (at % SECONDS_PER_DAY >= SWITCH_SECONDS)
        & (np.abs(step) <= MAX_STEP)
    )
    if not chosen.any():
        return np.nan
    return float(np.sqrt(np.mean(step[chosen] ** 2)) * PPB_PER_PPM)


def feed(rms: float) -> str:
    if rms < OFF_PPB:
        return "off"
    return "filtered" if rms < FILTERED_PPB else "raw"


def days(at: np.ndarray, error: np.ndarray, compensation: np.ndarray) -> list[Day]:
    found = []
    for day in np.unique(at // SECONDS_PER_DAY).astype(int):
        today = error[at // SECONDS_PER_DAY == day]
        if len(today) < MIN_UPDATES:
            continue
        deviation = np.abs(today - np.median(today)) * PPB_PER_PPM
        rms = step_rms(compensation, day)
        found.append(
            Day(
                day,
                feed(rms),
                len(today),
                float(MAD_SIGMA * np.median(deviation)),
                float(np.percentile(deviation, PERCENTILE)),
                rms,
            )
        )
    return found


def report(found: Sequence[Day]) -> None:
    print("chronyd's frequency estimate less the crystal's, ppb")
    print("day          feed      updates  spread  p95  step rms")
    for day in found:
        when = datetime.fromtimestamp(day.day * SECONDS_PER_DAY, UTC)
        print(
            f"{when:%Y-%m-%d}   {day.feed:8}  {day.updates:7d}  {day.spread:6.1f}"
            f"  {day.percentile:4.0f}  {day.step_rms:8.1f}"
        )
    print()
    for name in FEEDS:
        spreads = [day.spread for day in found if day.feed == name]
        if spreads:
            print(
                f"{name:8}  days {len(spreads):2d}  median spread"
                f" {np.median(spreads):5.1f}  range {min(spreads):.1f}"
                f" to {max(spreads):.1f}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("logs", type=Path, help="chronyd's log directory")
    parser.add_argument("runs", nargs="+", help="pps_raw.py CSV files")
    parser.add_argument("--sensor", required=True, help="a sensor the runs read")
    parser.add_argument("--source", required=True, help="chronyd's reference")
    parser.add_argument("--exclude", nargs="*", type=span, default=[], help="FROM:TO")
    parser.add_argument("--settings", help="tempcomp-holdover's, to leave out")
    args = parser.parse_args()
    arrays = place([read_piece(path, args.sensor) for path in args.runs])
    exclude(arrays, args.exclude)
    tracking = table(
        args.logs, "tracking", (TRACKING_FREQUENCY,), args.source, TRACKING_SOURCE
    )
    compensation = table(args.logs, "tempcomp", (TEMPCOMP_COMPENSATION,))
    settings = read_settings(args.settings) if args.settings else None
    tracking = tracking[kept(tracking[:, 0], settings)]
    at, error = errors(tracking, compensation, arrays["at"], arrays["frequency"])
    report(days(at, error, compensation))


if __name__ == "__main__":
    main()
