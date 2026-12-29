#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Whether the filter beats the unfiltered sensor, replayed on raw
recordings.

Usage:
  filter_gain.py RUN.csv ... --sensor PATH --line T0 K0 K1 K2 \
      [--taus SECONDS ...] [--exclude FROM:TO ...] \
      [--fit [--points UNITS ...]] \
      [--adapt-fast SECONDS ... --adapt-slow SECONDS ... \
       --adapt-from UNITS ... --adapt-to UNITS ...] [--choose]

The truth is the crystal's own frequency each minute, from PPS against
CLOCK_MONOTONIC_RAW.  The recorder's 1 Hz sensor readings are replayed as
chronyd reads them: an instant reading every `--interval` s, through the
`tempcomp` line (`--line`, in the sensor's units, as chrony.conf has it).
Filtered, the reading is taken every `--period` s through a first-order lag
of each time constant, as tempcomp-filter.sh does, and chronyd reads the
filter's output instead; a time constant of 0 is the unfiltered sensor.

A perfect line holds the frequency plus its compensation constant
(chrony_tempcomp.py: comp = fref - own), so what is left of that, less its
median, is the error.  Each scheme is scored on the same minutes: its RMS,
day by day, and the time error the error would build in holdover, from
each hour's start, with chronyd's frequency at the loss taken as the mean
error of the 15 minutes before it.  And the noise each pushes into chronyd:
the RMS of the compensation's change from one of chronyd's readings to the
next, a frequency step its loop then chases, which the per-minute fit does
not see.  A first row, off, scores no compensation at all.

With `--fit`, each time constant gets its own line, fitted to the crystal
through that filter (about `--line`'s T0), and each day is scored on the
line fitted to the other days: a fair test of the lag, where the installed
line, fitted to the unfiltered sensor, favors no filter.  With `--points`
too, what is fitted is tempcomp's other form, a table of the compensation at
each of those readings, printed as chrony.conf's points file has it.

`--blend-fast`, `--blend-slow` and `--blend-shares` add filters with a share
of the output through a second, slower lag: each combination.  With
`--choose`, a row per family (single lags, blends) scores each day on the
family's filter that did best on the other days, so a family of more
settings gains nothing from choosing on the scored day; its holdover
crosses midnight where the filter changes.

`--adapt-fast`, `--adapt-slow`, `--adapt-from` and `--adapt-to` add lags
whose time constant follows the sensor, as tempcomp-filter.sh's FAST_TAU
does: `--adapt-slow` while a second lag of `--adapt-fast` stays within
`--adapt-from` (the sensor's units) of the output, `--adapt-fast` once it
is `--adapt-to` away, and between them in proportion.  So the output is
quiet while the temperature is still and quick while it moves.  A family
of their own for `--choose`.
"""

from __future__ import annotations

import argparse
import itertools
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from pps_step import load_run
from raw_minutes import exclude, place, read_piece, span
from room_days import (
    MILLIDEGREES,
    SECONDS_PER_DAY,
    STEP,
    day_folds,
    nested,
    rms,
    trimmed_fit,
)

# Seconds between chronyd's readings (the tempcomp line's interval) and
# the filter's, as on draws.
INTERVAL = 15.0
PERIOD = 5.0
# Restart the filter from the reading after a gap of this many time
# constants, as tempcomp-filter.sh does.
GAP_TAUS = 10
TAUS = (0, 60, 120, 180, 300, 450, 600, 900)
# Holdover: hours held, minutes before the loss whose mean chronyd's
# frequency stands for, and the share of a span's minutes needed.
HOLDOVER_HOURS = (1, 4, 24)
ESTIMATE_MINUTES = 15
COVERAGE = 0.9
SECONDS_PER_HOUR = 3600
PPB_PER_PPM = 1000


@dataclass(frozen=True)
class Filter:
    """A first-order lag of time constant `tau` s (0: none), or with `share`
    of the output through a second, slower one of `slow` s; or, with `fast`,
    a lag whose time constant runs from `tau` down to `fast` s as a lag of
    `fast` s goes from `start` to `full` (the sensor's units) away from
    the output."""

    tau: float
    slow: float = 0.0
    share: float = 0.0
    fast: float = 0.0
    start: float = 0.0
    full: float = 0.0

    @property
    def adapts(self) -> bool:
        """Whether the time constant follows the sensor."""
        return self.fast > 0

    @property
    def passes(self) -> bool:
        """Whether the reading goes through unfiltered."""
        return self.tau <= 0 and self.share == 0

    @property
    def label(self) -> str:
        if self.adapts:
            return f"{self.fast:.0f}~{self.tau:.0f}@{self.start:.0f}-{self.full:.0f}"
        if self.share == 0:
            return f"{self.tau:.0f}"
        return f"{1 - self.share:.1f}x{self.tau:.0f}+{self.share:.1f}x{self.slow:.0f}"


@dataclass(frozen=True)
class Points:
    """A tempcomp points file: readings, rising, in the sensor's units, and
    the compensation at each, ppm."""

    readings: tuple[float, ...]
    compensations: tuple[float, ...]

    def rows(self) -> str:
        return "\n".join(
            f"{reading:.0f} {ppm:.4f}"
            for reading, ppm in zip(self.readings, self.compensations, strict=True)
        )


# A tempcomp line's T0, k0, k1 and k2, or its points.
Line = Sequence[float] | Points


def point_shares(readings: Sequence[float], value: np.ndarray) -> np.ndarray:
    """Each point's share (columns) of the compensation at each value: the
    line through the two nearest, past the ends too, as `get_tempcomp`."""
    at = np.asarray(readings, float)
    above = np.clip(np.searchsorted(at, value), 1, len(at) - 1)
    share = (value - at[above - 1]) / (at[above] - at[above - 1])
    shares = np.zeros((len(value), len(at)))
    rows = np.arange(len(value))
    shares[rows, above - 1] = 1 - share
    shares[rows, above] = share
    return shares


def compensation(line: Line, value: np.ndarray) -> np.ndarray:
    """chrony's tempcomp formula, ppm (`get_tempcomp`, `tempcomp.c`)."""
    if isinstance(line, Points):
        interpolated: np.ndarray = point_shares(line.readings, value) @ np.array(
            line.compensations
        )
        return interpolated
    t0, k0, k1, k2 = line
    d = value - t0
    ppm: np.ndarray = k0 + d * k1 + d * d * k2
    return ppm


def sample(times: np.ndarray, values: np.ndarray, ticks: np.ndarray) -> np.ndarray:
    """The last value at or before each tick, NaN before the first."""
    index = np.searchsorted(times, ticks, side="right") - 1
    return np.where(index >= 0, values[np.maximum(index, 0)], np.nan)


def ticks_over(times: np.ndarray, every: float) -> np.ndarray:
    return np.arange(times[0], times[-1], every)


def gain(elapsed: float, tau: float) -> float:
    """The share of the way to a reading a lag of `tau` s goes in `elapsed`
    s."""
    return float(1 - np.exp(-elapsed / tau)) if tau > 0 else 1.0


def adapted_gain(elapsed: float, shape: Filter, apart: float) -> float:
    """`gain` for the output of an adaptive `shape` whose fast lag is
    `apart` from it."""
    quickness = min(1.0, max(0.0, (apart - shape.start) / (shape.full - shape.start)))
    slow, fast = gain(elapsed, shape.tau), gain(elapsed, shape.fast)
    return slow + quickness * (fast - slow)


def filtered(
    times: np.ndarray, readings: np.ndarray, shape: Filter, period: float = PERIOD
) -> tuple[np.ndarray, np.ndarray]:
    """(the filter's ticks, its output at each): the last reading every
    `period` s, unreadable ones skipped, through `shape`'s lags."""
    known = ~np.isnan(readings)
    ticks = ticks_over(times, period)
    taken = sample(times[known], readings[known], ticks)
    output = np.full(len(ticks), np.nan)
    taus = (shape.tau, shape.slow)
    weights = (1 - shape.share, shape.share)
    gap = GAP_TAUS * max(taus)
    # Each lag's state, and an adaptive filter's fast lag.
    states = [np.nan, np.nan]
    quick = np.nan
    output_now, then = np.nan, -np.inf
    for i, (tick, reading) in enumerate(zip(ticks, taken, strict=True)):
        if np.isnan(reading):
            output[i] = output_now
            continue
        restart = np.isnan(states[0]) or tick - then > gap
        if shape.adapts and not restart:
            quick += gain(tick - then, shape.fast) * (reading - quick)
            states[0] += adapted_gain(tick - then, shape, abs(quick - states[0])) * (
                reading - states[0]
            )
        else:
            quick = reading
            for j, tau in enumerate(taus):
                if restart or tau <= 0:
                    states[j] = reading
                else:
                    states[j] += gain(tick - then, tau) * (reading - states[j])
        output_now = weights[0] * states[0] + weights[1] * states[1]
        then = tick
        output[i] = output_now
    return ticks, output


def chronyd_reads(
    times: np.ndarray, readings: np.ndarray, shape: Filter, interval: float = INTERVAL
) -> tuple[np.ndarray, np.ndarray]:
    """(chronyd's reading times, the value it reads at each): the sensor
    or the filter's output, every `interval` s."""
    if not shape.passes:
        times, readings = filtered(times, readings, shape)
    known = ~np.isnan(readings)
    ticks = ticks_over(times, interval)
    return ticks, sample(times[known], readings[known], ticks)


def applied(
    times: np.ndarray,
    readings: np.ndarray,
    line: Line,
    shape: Filter,
    interval: float = INTERVAL,
) -> tuple[np.ndarray, np.ndarray]:
    """(chronyd's reading times, the compensation it applies at each)."""
    ticks, values = chronyd_reads(times, readings, shape, interval)
    return ticks, compensation(line, values)


def minute_mean(ticks: np.ndarray, values: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """The mean of the values in each grid minute, NaN where none."""
    minute = ((ticks - grid[0]) // STEP).astype(int)
    inside = (minute >= 0) & (minute < len(grid)) & ~np.isnan(values)
    total = np.bincount(minute[inside], values[inside], len(grid))
    count = np.bincount(minute[inside], minlength=len(grid))
    with np.errstate(invalid="ignore"):
        return np.where(count > 0, total / np.maximum(count, 1), np.nan)


def minute_compensation(
    times: np.ndarray,
    readings: np.ndarray,
    line: Line,
    shape: Filter,
    grid: np.ndarray,
    interval: float = INTERVAL,
) -> np.ndarray:
    """The mean compensation chronyd applies in each grid minute."""
    return minute_mean(*applied(times, readings, line, shape, interval), grid)


def side_by_side(pieces: Sequence[np.ndarray]) -> np.ndarray:
    """One grid array from each file's, the first known value at each minute."""
    combined = np.full(len(pieces[0]), np.nan)
    for piece in pieces:
        combined = np.where(np.isnan(combined), piece, combined)
    return combined


def steps(
    times: np.ndarray,
    readings: np.ndarray,
    line: Line,
    shape: Filter,
    grid: np.ndarray,
    good: np.ndarray,
) -> np.ndarray:
    """The compensation's change, ppm, between chronyd's successive readings
    in the grid's good minutes."""
    ticks, applied_then = applied(times, readings, line, shape)
    change = np.diff(applied_then)
    minute = ((ticks[1:] - grid[0]) // STEP).astype(int)
    inside = (minute >= 0) & (minute < len(grid))
    inside[inside] &= good[minute[inside]]
    kept: np.ndarray = change[inside & ~np.isnan(change)]
    return kept


def held_error(error: np.ndarray, start: int, minutes: int) -> float | None:
    """Time error, us (ppm times seconds), after `minutes` held from minute
    `start`: the error's integral less the frequency chronyd held, the mean
    of the minutes before.  None where too little is known."""
    if start < ESTIMATE_MINUTES or start + minutes > len(error):
        return None
    before = error[start - ESTIMATE_MINUTES : start]
    held = error[start : start + minutes]
    known = ~np.isnan(held)
    if np.isnan(before).all() or known.mean() < COVERAGE:
        return None
    drift = np.nanmean(before)
    filled = np.interp(np.arange(len(held)), np.flatnonzero(known), held[known])
    return float(np.sum(filled - drift) * STEP)


def holdover_errors(error: np.ndarray, hours: int) -> np.ndarray:
    """`held_error` after `hours` from each hour's start."""
    span_minutes = hours * SECONDS_PER_HOUR // STEP
    starts = range(
        ESTIMATE_MINUTES, len(error) - span_minutes, SECONDS_PER_HOUR // STEP
    )
    results = [held_error(error, start, span_minutes) for start in starts]
    return np.array([result for result in results if result is not None])


def installed(
    grid: np.ndarray,
    pieces: Sequence[tuple[np.ndarray, np.ndarray]],
    line: Line,
    shapes: Sequence[Filter],
) -> tuple[dict[Filter, np.ndarray], dict[Filter, Line]]:
    """(each filter's compensation per grid minute, its line): the one line
    for all."""
    comps = {
        shape: side_by_side(
            [
                minute_compensation(times, readings, line, shape, grid)
                for times, readings in pieces
            ]
        )
        for shape in shapes
    }
    return comps, dict.fromkeys(shapes, line)


def fitted(
    grid: np.ndarray,
    frequency: np.ndarray,
    pieces: Sequence[tuple[np.ndarray, np.ndarray]],
    t0: float,
    shapes: Sequence[Filter],
    points: Sequence[float] = (),
) -> tuple[dict[Filter, np.ndarray], dict[Filter, Line]]:
    """(each filter's compensation per grid minute, its line): a quadratic
    in what chronyd reads, about `t0`, fitted to the crystal through each
    filter; each day's compensation from the fit to the others,
    the line from all.  The fit is linear in chronyd's minute means of d and
    d squared (d the value less `t0`), so the minute's mean compensation is
    exact.  k0 is left 0: chronyd's frequency takes up a constant.  With
    `points`, the compensation at each instead, 0 at `t0`."""
    comps: dict[Filter, np.ndarray] = {}
    lines: dict[Filter, Line] = {}
    for shape in shapes:
        reads = [chronyd_reads(times, readings, shape) for times, readings in pieces]
        # Each reading's row of the fit, a minute's mean of each column.
        designs = [
            point_shares(points, values)
            if points
            else np.vander(values - t0, 3, increasing=True)
            for _, values in reads
        ]
        x = np.column_stack(
            [
                side_by_side(
                    [
                        minute_mean(ticks, rows[:, column], grid)
                        for (ticks, _), rows in zip(reads, designs, strict=True)
                    ]
                )
                for column in range(designs[0].shape[1])
            ]
        )
        own = -frequency
        good = ~np.isnan(own) & ~np.isnan(x).any(axis=1)
        comp = np.full(len(grid), np.nan)
        for fit, held in day_folds(grid, good):
            if points and not np.abs(x[fit]).sum(axis=0).all():
                raise ValueError("a point no reading comes near on the other days")
            comp[held] = x[held] @ trimmed_fit(x[fit], own[fit])
        beta = trimmed_fit(x[good], own[good])
        comps[shape] = comp
        if points:
            beta = beta - point_shares(points, np.array([t0])) @ beta
            lines[shape] = Points(tuple(points), tuple(map(float, beta)))
        else:
            lines[shape] = (t0, 0.0, float(beta[1]), float(beta[2]))
    return comps, lines


def blends(
    fast: Sequence[float], slow: Sequence[float], shares: Sequence[float]
) -> list[Filter]:
    """A blend for each combination, the slow lag longer than the fast."""
    return [
        Filter(f, s, share)
        for f, s, share in itertools.product(fast, slow, shares)
        if s > f
    ]


def adaptives(
    fast: Sequence[float],
    slow: Sequence[float],
    start: Sequence[float],
    full: Sequence[float],
) -> list[Filter]:
    """An adaptive lag for each combination, the slow lag longer than the
    fast and `full` beyond `start`."""
    return [
        Filter(s, fast=f, start=a, full=b)
        for f, s, a, b in itertools.product(fast, slow, start, full)
        if s > f and b > a
    ]


def choose(
    frequency: np.ndarray,
    comps: dict[Filter, np.ndarray],
    family: Sequence[Filter],
    good: np.ndarray,
    day: np.ndarray,
    days: Sequence[int],
) -> tuple[np.ndarray, list[Filter]]:
    """(the compensation, each day's filter): each day's from the filter of
    `family` with the least error on the other days."""
    table = {}
    for shape in family:
        error = np.where(good, frequency + comps[shape], np.nan)
        error -= np.nanmedian(error)
        table[shape] = [error[good & (day == d)] for d in days]
    _, chosen = nested(table)
    comp = np.full(len(frequency), np.nan)
    for d, shape in zip(days, chosen, strict=True):
        comp[day == d] = comps[shape][day == d]
    return comp, chosen


def report(
    grid: np.ndarray,
    frequency: np.ndarray,
    pieces: Sequence[tuple[np.ndarray, np.ndarray]],
    comps: dict[Filter, np.ndarray],
    lines: dict[Filter, Line],
    families: dict[str, Sequence[Filter]] | None = None,
) -> None:
    """Scores each filter's compensation per grid minute, with its line for
    the steps, and each of `families` chosen day by day."""
    good = ~np.isnan(frequency)
    for comp in comps.values():
        good &= ~np.isnan(comp)
    day = ((grid - grid[0]) // SECONDS_PER_DAY).astype(int)
    days = list(np.unique(day[good]))
    width = max([5] + [len(shape.label) for shape in comps])
    print(f"{good.sum() / 1440:.2f} days of minutes, {len(days)} days started")
    print(
        f"  {'tau s' if width == 5 else 'filter':>{width}}  RMS ppm  by day ppm"
        + " " * max(0, 7 * len(days) - 10)
        + "".join(f"  {h:2d} h us" for h in HOLDOVER_HOURS)
        + "  step ppb  k1 ppm/unit k2 ppm/unit^2"
    )

    def scores(comp: np.ndarray) -> str:
        """RMS, by day and holdover of the error left with `comp`."""
        error = np.where(good, frequency + comp, np.nan)
        error -= np.nanmedian(error)
        by_day = " ".join(f"{rms(error[good & (day == d)]):.4f}" for d in days)
        holdover = ""
        for hours in HOLDOVER_HOURS:
            held = holdover_errors(error, hours)
            holdover += f"  {rms(held):7.1f}" if len(held) else "        -"
        return f"{rms(error[good]):.4f}   {by_day}{holdover}"

    # No compensation: the crystal's own frequency is the error.
    print(f"  {'off':>{width}}   {scores(np.zeros(len(grid)))}  {0:8.2f}")
    for shape, comp in comps.items():
        changes = np.concatenate(
            [
                steps(times, readings, lines[shape], shape, grid, good)
                for times, readings in pieces
            ]
        )
        noise = rms(changes) * PPB_PER_PPM
        line = lines[shape]
        terms = "points" if isinstance(line, Points) else f"{line[2]:.4e} {line[3]:.4e}"
        print(f"  {shape.label:>{width}}   {scores(comp)}  {noise:8.2f}  {terms}")
    for name, family in (families or {}).items():
        comp, chosen = choose(frequency, comps, family, good, day, days)
        print(f"  {name:>{width}}   {scores(comp)}")
        print(f"  {'':>{width}}   by day: " + ", ".join(s.label for s in chosen))
    for shape, line in lines.items():
        if isinstance(line, Points):
            print(f"\npoints, {shape.label}:\n{line.rows()}")


def read_readings(path: str, sensor: str) -> tuple[np.ndarray, np.ndarray]:
    """(Unix seconds, the sensor in its own units) of each row read."""
    run = load_run(path)
    return run.unix_read / 1e9, run.sensors[sensor] * MILLIDEGREES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", help="pps_raw.py CSV files")
    parser.add_argument("--sensor", required=True, help="chronyd's tempcomp sensor")
    parser.add_argument(
        "--line", nargs=4, type=float, required=True, metavar=("T0", "K0", "K1", "K2")
    )
    parser.add_argument("--taus", nargs="+", type=float, default=TAUS)
    parser.add_argument("--blend-fast", nargs="*", type=float, default=[])
    parser.add_argument("--blend-slow", nargs="*", type=float, default=[])
    parser.add_argument("--blend-shares", nargs="*", type=float, default=[])
    parser.add_argument("--adapt-fast", nargs="*", type=float, default=[])
    parser.add_argument("--adapt-slow", nargs="*", type=float, default=[])
    parser.add_argument("--adapt-from", nargs="*", type=float, default=[])
    parser.add_argument("--adapt-to", nargs="*", type=float, default=[])
    parser.add_argument(
        "--choose",
        action="store_true",
        help="add each family chosen for each day on the other days",
    )
    parser.add_argument("--exclude", nargs="*", type=span, default=[], help="FROM:TO")
    parser.add_argument(
        "--fit",
        action="store_true",
        help="fit the line for each time constant, about --line's T0, each"
        " day scored on the fit to the others",
    )
    parser.add_argument(
        "--points",
        nargs="+",
        type=float,
        default=[],
        help="with --fit: fit the compensation at these readings, not a line",
    )
    args = parser.parse_args()
    if args.points and not args.fit:
        parser.error("--points needs --fit")
    if args.points and (
        len(args.points) < 2 or sorted(set(args.points)) != args.points
    ):
        parser.error("--points needs two or more, rising")
    arrays = place([read_piece(path, args.sensor) for path in args.runs])
    exclude(arrays, args.exclude)
    pieces = [read_readings(path, args.sensor) for path in args.runs]
    grid = arrays["at"]
    lags = [Filter(tau) for tau in args.taus]
    blended = blends(args.blend_fast, args.blend_slow, args.blend_shares)
    adaptive = adaptives(
        args.adapt_fast, args.adapt_slow, args.adapt_from, args.adapt_to
    )
    shapes = lags + blended + adaptive
    families: dict[str, Sequence[Filter]] | None = None
    if args.choose:
        families = {"lag*": lags}
        if blended:
            families["blend*"] = blended
        if adaptive:
            families["adapt*"] = adaptive
    if args.fit:
        comps, lines = fitted(
            grid, arrays["frequency"], pieces, args.line[0], shapes, args.points
        )
    else:
        comps, lines = installed(grid, pieces, args.line, shapes)
    report(grid, arrays["frequency"], pieces, comps, lines, families)


if __name__ == "__main__":
    main()
