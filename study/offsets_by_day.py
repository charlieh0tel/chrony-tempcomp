#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""chronyd's own offsets, day by day, and what fed tempcomp.

Usage:
  offsets_by_day.py LOGS ... --source NAME [--settings tempcomp-holdover.conf]

For each UTC day of tracking.log's `--source` rows: the median and the RMS
of the offset's size, the days labeled and the hours left out as
estimate_error.py's.  The median is a typical update's; the RMS is mostly
the few largest (bursts of load, restarts).
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from chronyd_step import TEMPCOMP_COMPENSATION, TRACKING_SOURCE, table
from estimate_error import MIN_UPDATES, feed, kept, step_rms
from holdover_score import read_settings
from room_days import SECONDS_PER_DAY

# tracking.log's offset, seconds (chrony.conf(5), chrony 4.9).
TRACKING_OFFSET = 6
NS_PER_SECOND = 1e9


def sizes(offsets: np.ndarray) -> dict[int, np.ndarray]:
    """Each day's offsets' sizes, ns, from rows of Unix seconds and seconds;
    days of too few updates left out."""
    day = (offsets[:, 0] // SECONDS_PER_DAY).astype(int)
    by_day = {
        int(d): np.abs(offsets[day == d, 1]) * NS_PER_SECOND for d in np.unique(day)
    }
    return {d: size for d, size in by_day.items() if len(size) >= MIN_UPDATES}


def joined(tables: Iterable[np.ndarray]) -> np.ndarray:
    """One log's rows from several directories, in time order, each time
    once."""
    rows = np.concatenate(list(tables))
    return rows[np.unique(rows[:, 0], return_index=True)[1]]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("logs", nargs="+", type=Path, help="chronyd's log directories")
    parser.add_argument("--source", required=True, help="chronyd's reference")
    parser.add_argument("--settings", help="tempcomp-holdover's, to leave out")
    args = parser.parse_args()
    offsets = joined(
        table(path, "tracking", (TRACKING_OFFSET,), args.source, TRACKING_SOURCE)
        for path in args.logs
    )
    compensation = joined(
        table(path, "tempcomp", (TEMPCOMP_COMPENSATION,)) for path in args.logs
    )
    settings = read_settings(args.settings) if args.settings else None
    offsets = offsets[kept(offsets[:, 0], settings)]
    print("the size of chronyd's offset, ns")
    print("day          feed      updates  median   rms")
    for day, size in sizes(offsets).items():
        when = datetime.fromtimestamp(day * SECONDS_PER_DAY, UTC)
        print(
            f"{when:%Y-%m-%d}   {feed(step_rms(compensation, day)):8}"
            f"  {len(size):7d}  {np.median(size):6.0f}"
            f"  {np.sqrt(np.mean(size**2)):5.0f}"
        )


if __name__ == "__main__":
    main()
