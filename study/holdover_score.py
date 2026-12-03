#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Test 3's real holdovers against filter_gain.py's replay of them.

Usage:
  holdover_score.py RUN.csv ... --sensor PATH --line T0 K0 K1 K2 \
      --tau SECONDS [--alternate-tau SECONDS] [--alternate-days odd|even] \
      [--settings tempcomp-holdover.conf] [--chrony-logs DIRECTORY --source NAME]

The holdovers are tempcomp-holdover's (`--settings`, its START, END, CYCLE
and LOCKED), those the recordings cover to the end.  The feed in each is
tempcomp-filter's for its UTC day: `--tau`, or `--alternate-tau` on
`--alternate-days` since the epoch, as its TAU, ALTERNATE_TAU and
ALTERNATE_DAYS.

Real: the clock's time error, positive ahead, from the recorder's
CLOCK_REALTIME stamp of each PPS edge on the second, the median over a
minute about each hour into the holdover, less its value at the start.
Predicted: filter_gain.held_error, the replay's error left by the line
through that feed, from the same start, chronyd's frequency at the loss the
mean of the 15 minutes before.  With `--chrony-logs`, held: the same with
the frequency chronyd held instead, its loop's last estimate from
`--source` in tracking.log, less its mean over those 15 minutes (the loop's
frequency with the compensation undone, so the compensation's own steps
are not in it).  Each hour's real and predictions, then by feed at the end
for each prediction: the RMS of real, of it, of real less it, and real's
least-squares slope on it.  Then held's two terms by feed: the line's
(replay) and the estimate's (held less replay), the RMS of each.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from chronyd_step import TRACKING_FREQUENCY, TRACKING_SOURCE, table
from filter_gain import (
    ESTIMATE_MINUTES,
    SECONDS_PER_HOUR,
    Filter,
    held_error,
    installed,
    read_readings,
)
from pps_raw import NANOSECONDS
from pps_step import MAX_LATENCY, ON_SECOND, load_run, unix_edges
from raw_minutes import place, read_piece
from room_days import SECONDS_PER_DAY, STEP, rms

SETTINGS = Path(__file__).parent.parent / "tools" / "tempcomp-holdover.conf"
# Seconds each side of an hour whose edges' median is the real error.
HALF_MINUTE = 30
MICROSECONDS = 1000
# The series' names: the recorder's, and the predictions'.
REAL = "real"
REPLAY = "replay"
HELD = "held"


@dataclass(frozen=True)
class Window:
    """A holdover: Unix seconds from `start` for `hours`, under `tau`."""

    start: int
    hours: int
    tau: float


@dataclass(frozen=True)
class Score:
    """A window's time errors, us, an element an hour into it, the last at
    its end; NaN where unknown."""

    window: Window
    real: np.ndarray
    # Each prediction's name to its errors.
    predicted: dict[str, np.ndarray]


def read_settings(path: str | Path) -> dict[str, int]:
    """tempcomp-holdover's settings, its KEY=VALUE lines."""
    settings = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            settings[key] = int(value)
    return settings


def tau_at(
    second: int, tau: float, alternate: float | None, alternate_days: str
) -> float:
    """tempcomp-filter's time constant on the UTC day of `second`."""
    parity = 0 if alternate_days == "even" else 1
    if alternate is not None and second // SECONDS_PER_DAY % 2 == parity:
        return alternate
    return tau


def windows(
    settings: dict[str, int],
    last: float,
    tau: float,
    alternate: float | None,
    alternate_days: str,
) -> list[Window]:
    """The holdovers ended by `last`, Unix seconds."""
    hours = (settings["CYCLE"] - settings["LOCKED"]) // SECONDS_PER_HOUR
    found = []
    for cycle in range(settings["START"], settings["END"], settings["CYCLE"]):
        start = cycle + settings["LOCKED"]
        if start + hours * SECONDS_PER_HOUR <= last:
            found.append(
                Window(start, hours, tau_at(start, tau, alternate, alternate_days))
            )
    return found


def clock_errors(paths: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
    """(Unix seconds, us ahead) of each PPS edge on the second."""
    times, errors = [], []
    for path in paths:
        run = load_run(path)
        edges = unix_edges(run)
        latency = run.stamp_read - run.stamp_edge
        ahead = (edges + NANOSECONDS // 2) % NANOSECONDS - NANOSECONDS // 2
        good = (latency >= 0) & (latency < MAX_LATENCY) & (np.abs(ahead) < ON_SECOND)
        times.append(edges[good] / NANOSECONDS)
        errors.append(ahead[good] / MICROSECONDS)
    order = np.argsort(np.concatenate(times))
    return np.concatenate(times)[order], np.concatenate(errors)[order]


def real_at(times: np.ndarray, errors: np.ndarray, second: float) -> float:
    """The median error within HALF_MINUTE of `second`, NaN if none."""
    inside = errors[
        np.searchsorted(times, second - HALF_MINUTE) : np.searchsorted(
            times, second + HALF_MINUTE
        )
    ]
    return float(np.median(inside)) if len(inside) else np.nan


def held_excess(tracking: np.ndarray, start: float) -> float:
    """How far chronyd's last frequency before `start` is above its mean
    over the ESTIMATE_MINUTES before, ppm; NaN if none.  `tracking` is
    (Unix seconds, ppm) rows in time order."""
    before = tracking[
        (tracking[:, 0] >= start - ESTIMATE_MINUTES * STEP) & (tracking[:, 0] < start)
    ]
    if not len(before):
        return np.nan
    return float(before[-1, 1] - before[:, 1].mean())


def score(
    window: Window,
    times: np.ndarray,
    errors: np.ndarray,
    grid: np.ndarray,
    error: np.ndarray,
    tracking: np.ndarray | None = None,
) -> Score:
    """`window` scored on the recorder's errors and the replay's minute
    `error` (frequency plus compensation, ppm) on `grid`, and with
    chronyd's `tracking` frequency (see held_excess) if given."""
    marks = window.start + SECONDS_PER_HOUR * np.arange(window.hours + 1)
    at_start, *after = (real_at(times, errors, float(mark)) for mark in marks)
    first = int((window.start - grid[0]) // STEP)
    replayed = [
        held_error(error, first, hour * SECONDS_PER_HOUR // STEP)
        for hour in range(1, window.hours + 1)
    ]
    predicted = {
        REPLAY: np.array([np.nan if value is None else value for value in replayed])
    }
    if tracking is not None:
        # A frequency held too high slows the clock: ppm times seconds, us.
        seconds = SECONDS_PER_HOUR * np.arange(1, window.hours + 1)
        excess = held_excess(tracking, window.start)
        predicted[HELD] = predicted[REPLAY] - excess * seconds
    return Score(window, np.array(after) - at_start, predicted)


def slope(real: np.ndarray, predicted: np.ndarray) -> float:
    """Least squares of real on predicted through the origin."""
    return float(np.sum(real * predicted) / np.sum(predicted * predicted))


def label(tau: float | None) -> str:
    return "all" if tau is None else f"{tau:.0f}"


def at_end(
    scores: Sequence[Score], tau: float | None, first: str, second: str
) -> tuple[np.ndarray, np.ndarray]:
    """Series `first` and `second` (REAL or a prediction's name) at the
    end of each window under `tau` (None: all), where both are known."""

    def ends(name: str) -> np.ndarray:
        return np.array(
            [
                (s.real if name == REAL else s.predicted[name])[-1]
                for s in scores
                if tau is None or s.window.tau == tau
            ]
        )

    one, other = ends(first), ends(second)
    known = ~np.isnan(one) & ~np.isnan(other)
    return one[known], other[known]


def report(scores: Sequence[Score]) -> None:
    if not scores:
        print("no holdover ended in the recordings")
        return
    hours = max(score.window.hours for score in scores)
    names = list(scores[0].predicted)
    width = 6 * (len(names) + 1)
    print("time error, us, real/" + "/".join(names) + ", at each hour of holdover")
    print(
        "window (UTC)       tau  "
        + "  ".join(f"{f'{h} h':<{width}}" for h in range(1, hours + 1))
    )
    for score in scores:
        when = datetime.fromtimestamp(score.window.start, UTC).strftime(
            "%Y-%m-%d %H:%M"
        )
        cells = "  ".join(
            f"{'/'.join(f'{value:.0f}' for value in column):<{width}}"
            for column in zip(score.real, *score.predicted.values(), strict=True)
        )
        print(f"{when}  {score.window.tau:4.0f}  {cells}")
    print()
    print("at the end:  tau   n  rms real  rms predicted  rms real-predicted  slope")
    feeds = [*sorted({score.window.tau for score in scores}), None]
    for name in names:
        print(name)
        for tau in feeds:
            real, predicted = at_end(scores, tau, REAL, name)
            if not len(real):
                print(f"{label(tau):>16}   0")
                continue
            print(
                f"{label(tau):>16}  {len(real):2d}  {rms(real):8.0f}"
                f"  {rms(predicted):13.0f}  {rms(real - predicted):18.0f}"
                f"  {slope(real, predicted):5.2f}"
            )
    if HELD not in names:
        return
    print()
    print("held's terms at the end:  tau   n  rms line  rms estimate")
    for tau in feeds:
        line, held = at_end(scores, tau, REPLAY, HELD)
        if len(line):
            print(
                f"{label(tau):>29}  {len(line):2d}  {rms(line):8.0f}"
                f"  {rms(held - line):12.0f}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", help="pps_raw.py CSV files")
    parser.add_argument("--sensor", required=True, help="chronyd's tempcomp sensor")
    parser.add_argument(
        "--line", nargs=4, type=float, required=True, metavar=("T0", "K0", "K1", "K2")
    )
    parser.add_argument("--tau", type=float, required=True, help="TAU")
    parser.add_argument("--alternate-tau", type=float, help="ALTERNATE_TAU")
    parser.add_argument(
        "--alternate-days",
        choices=("odd", "even"),
        default="odd",
        help="ALTERNATE_DAYS",
    )
    parser.add_argument("--settings", default=SETTINGS, help="tempcomp-holdover's")
    parser.add_argument(
        "--chrony-logs", type=Path, help="chronyd's log directory, for tracking.log"
    )
    parser.add_argument("--source", help="the reference chronyd was on, as logged")
    args = parser.parse_args()
    if (args.chrony_logs is None) != (args.source is None):
        parser.error("--chrony-logs and --source go together")
    tracking = None
    if args.chrony_logs is not None:
        tracking = table(
            args.chrony_logs,
            "tracking",
            (TRACKING_FREQUENCY,),
            args.source,
            TRACKING_SOURCE,
        )
    times, errors = clock_errors(args.runs)
    found = windows(
        read_settings(args.settings),
        times[-1],
        args.tau,
        args.alternate_tau,
        args.alternate_days,
    )
    arrays = place([read_piece(path, args.sensor) for path in args.runs])
    pieces = [read_readings(path, args.sensor) for path in args.runs]
    grid = arrays["at"]
    shapes = sorted({Filter(window.tau) for window in found}, key=lambda s: s.tau)
    comps, _ = installed(grid, pieces, args.line, shapes)
    report(
        [
            score(
                window,
                times,
                errors,
                grid,
                arrays["frequency"] + comps[Filter(window.tau)],
                tracking,
            )
            for window in found
        ]
    )


if __name__ == "__main__":
    main()
