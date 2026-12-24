#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 1 of docs/design.md: a first-order filter between a sensor and
chronyd's tempcomp.  Reads SENSOR every PERIOD seconds and writes the
filtered value, in the sensor's own units, to OUTPUT, for a chrony.conf
line `tempcomp OUTPUT ...`.

Usage:
  tempcomp-filter run      filter until stopped (the systemd unit)
  tempcomp-filter check    exit 1 unless configured (the unit's condition)
  tempcomp-filter off      write OFF_VALUE to OUTPUT: no compensation
  tempcomp-filter step F READING DT TAU
                           print one filter step, for the tests
  tempcomp-filter adapt F QUICK READING DT TAU
                           print one adaptive step, F and QUICK after it
  tempcomp-filter tau [UNIX_SECONDS]
                           print the time constant in force then (now)

Settings, NAME=VALUE lines from DEFAULTS (default
/etc/default/tempcomp-filter), then each HOST_SETTINGS/*.conf (default
/etc/tempcomp-filter.d, where a host's package puts them), or the
environment:
  SENSOR     the sensor file, e.g. /sys/class/hwmon/hwmon0/temp1_input
  TAU        time constant, seconds; 0 passes the reading through
             (default 300)
  FAST_TAU   if set, the time constant while the sensor moves: a second
             lag of FAST_TAU follows the sensor, and the filter's own time
             constant runs from TAU down to FAST_TAU as that lag goes
             from ADAPT_FROM to ADAPT_TO (the sensor's units) away from
             the filtered value.  Quiet while the temperature is still,
             quick while it moves (study/filter_gain.py --adapt-fast)
  ADAPT_FROM, ADAPT_TO  see FAST_TAU; both needed with it
  ALTERNATE_TAU  if set, the time constant on ALTERNATE_DAYS, for
             comparing two (docs/status.md, test 2); `off` writes OFF_VALUE
             those days, the filter running on at TAU
  ALTERNATE_DAYS  `odd` or `even` UTC days since the epoch (default odd)
  PERIOD     seconds between readings (default 5)
  OUTPUT     where chronyd reads it (default /run/chrony/tempcomp-filter,
             which Debian's AppArmor profile for chronyd lets it read)
  STATE      the filter's state (default /run/tempcomp-filter/state)
  OFF_VALUE  the tempcomp line's T0 when its k0 is 0: no compensation
  GAP_TAUS   restart from the reading after a gap of this many TAU
             (default 10)
  STATS_INTERVAL  seconds between summaries in the log (default 900)

Logs its start, a change of time constant, a restart from the reading
after a gap, a sensor's or the output's failure and recovery, and every
STATS_INTERVAL the readings taken and failed, the sensor's range and last
reading, the filtered value and the value written.

A stop, a restart or a crash leaves the last value, a sane temperature;
a restart carries on from the saved state.  Only `off` (the package runs it
on removal) turns compensation off.

Standard library only, and Python 3.11: it runs on the hosts' own.
"""

from __future__ import annotations

import math
import os
import shlex
import socket
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

NAME = "tempcomp-filter"
DEFAULTS = "/etc/default/tempcomp-filter"
HOST_SETTINGS = "/etc/tempcomp-filter.d"
SECONDS_PER_DAY = 86400
# ALTERNATE_TAU's value for days without compensation.
OFF = "off"
# The remainder of the UTC day number on each kind of ALTERNATE_DAYS.
DAY_PARITY = {"odd": 1, "even": 0}
USAGE_STATUS = 2


class SettingsError(Exception):
    """A setting is missing or makes no sense."""


@dataclass(frozen=True)
class Settings:
    """The filter's settings, as the files and the environment give them.
    `source` is the defaults file, named in complaints."""

    source: str
    sensor: str
    off_value: str
    tau: float
    fast_tau: float
    adapt_from: float | None
    adapt_to: float | None
    alternate_tau: str
    alternate_days: str
    period: float
    output: Path
    state: Path
    gap_taus: float
    stats_interval: float

    def adapts(self, tau: float) -> bool:
        """Whether the time constant follows the sensor, at time constant
        `tau`."""
        return 0 < self.fast_tau < tau

    def tau_at(self, unix_seconds: float) -> str:
        """The time constant in force at a Unix time, as it is set: TAU,
        or ALTERNATE_TAU on its days."""
        parity = DAY_PARITY.get(self.alternate_days, DAY_PARITY["odd"])
        alternate = int(unix_seconds) // SECONDS_PER_DAY % 2 == parity
        if self.alternate_tau and alternate:
            return self.alternate_tau
        return format_number(self.tau)

    def describe(self, tau: str) -> str:
        """Time constant `tau`, for the log."""
        if tau == OFF:
            return (
                f"off (writing {self.off_value}, "
                f"filtering at tau {format_number(self.tau)} s)"
            )
        if self.adapts(float(tau)):
            return (
                f"tau {tau} s, {format_number(self.fast_tau)} s as the sensor moves "
                f"({format_number(self.adapt_from)} to "
                f"{format_number(self.adapt_to)} apart)"
            )
        return f"tau {tau} s"

    def check(self) -> None:
        """Raises SettingsError unless the filter can run."""
        for name, value in (("SENSOR", self.sensor), ("OFF_VALUE", self.off_value)):
            if not value:
                raise SettingsError(f"set {name} in {self.source}")
        if not os.access(self.sensor, os.R_OK):
            raise SettingsError(f"cannot read {self.sensor}")
        if self.alternate_tau and self.alternate_tau != OFF:
            try:
                float(self.alternate_tau)
            except ValueError:
                raise SettingsError(
                    f"ALTERNATE_TAU is neither a number nor {OFF}, in {self.source}"
                ) from None
        if self.fast_tau > 0 and (
            self.adapt_from is None
            or self.adapt_to is None
            or self.adapt_to <= self.adapt_from
        ):
            raise SettingsError(
                f"FAST_TAU wants ADAPT_FROM below ADAPT_TO, in {self.source}"
            )


def format_number(value: float | None) -> str:
    """A setting as it was written: 300, not 300.0."""
    if value is None:
        return "unset"
    return str(int(value)) if value == int(value) else str(value)


def read_assignments(path: Path) -> dict[str, str]:
    """The NAME=VALUE lines of a settings file, quoted as a shell would
    have them, comments and anything else skipped."""
    found = {}
    for line in path.read_text().splitlines():
        words = shlex.split(line, comments=True)
        if len(words) == 1 and "=" in words[0]:
            name, value = words[0].split("=", 1)
            found[name] = value
    return found


def load(environment: Mapping[str, str]) -> Settings:
    """The settings: the environment, then the defaults file, then each
    host settings file in name order, the later winning."""
    values = dict(environment)
    source = values.get("DEFAULTS") or DEFAULTS
    host_settings = Path(values.get("HOST_SETTINGS") or HOST_SETTINGS)
    for path in (Path(source), *sorted(host_settings.glob("*.conf"))):
        if path.is_file() and os.access(path, os.R_OK):
            values.update(read_assignments(path))

    def number(name: str, default: float) -> float:
        text = values.get(name, "")
        try:
            return float(text) if text else default
        except ValueError:
            raise SettingsError(f"{name} is not a number: {text}") from None

    def optional(name: str) -> float | None:
        return number(name, math.nan) if values.get(name) else None

    return Settings(
        source=source,
        sensor=values.get("SENSOR", ""),
        off_value=values.get("OFF_VALUE", ""),
        tau=number("TAU", 300),
        fast_tau=number("FAST_TAU", 0),
        adapt_from=optional("ADAPT_FROM"),
        adapt_to=optional("ADAPT_TO"),
        alternate_tau=values.get("ALTERNATE_TAU", ""),
        alternate_days=values.get("ALTERNATE_DAYS") or "odd",
        period=number("PERIOD", 5),
        output=Path(values.get("OUTPUT") or "/run/chrony/tempcomp-filter"),
        state=Path(values.get("STATE") or "/run/tempcomp-filter/state"),
        gap_taus=number("GAP_TAUS", 10),
        stats_interval=number("STATS_INTERVAL", 900),
    )


def gain(elapsed: float, tau: float) -> float:
    """The share of the way to a reading a lag of `tau` s goes in `elapsed`
    s; all of it with no time constant."""
    return 1 - math.exp(-elapsed / tau) if tau > 0 else 1.0


def step(filtered: float, reading: float, elapsed: float, tau: float) -> float:
    """`filtered` moved toward the reading by one step of `elapsed` s."""
    return filtered + gain(elapsed, tau) * (reading - filtered)


def adapt(
    filtered: float,
    quick: float,
    reading: float,
    elapsed: float,
    tau: float,
    fast_tau: float,
    adapt_from: float,
    adapt_to: float,
) -> tuple[float, float]:
    """(`filtered`, the fast lag `quick`), each moved toward the reading by
    one step of `elapsed` s: `quick` by `fast_tau`, `filtered` by a gain
    between `tau`'s and `fast_tau`'s as `quick` is `adapt_from` to
    `adapt_to` from it."""
    quick_gain = gain(elapsed, fast_tau)
    quick += quick_gain * (reading - quick)
    apart = abs(quick - filtered)
    quickness = min(1.0, max(0.0, (apart - adapt_from) / (adapt_to - adapt_from)))
    slow_gain = gain(elapsed, tau)
    filtered += (slow_gain + quickness * (quick_gain - slow_gain)) * (
        reading - filtered
    )
    return filtered, quick


def log(message: str) -> None:
    print(f"{NAME}: {message}", flush=True)


def err(message: str) -> None:
    print(f"{NAME}: {message}", file=sys.stderr, flush=True)


def write_atomically(value: str, path: Path) -> None:
    """Writes a line so a reader sees the old file or the new, never part."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value + "\n")
    temporary.replace(path)


def uptime_seconds() -> float:
    """Seconds since boot, the same clock across restarts of the filter."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def ping_watchdog() -> None:
    """Tells systemd the loop is alive, when it is listening."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
            notify.sendto(b"WATCHDOG=1", address)
    except OSError as error:
        err(f"cannot ping the watchdog: {error}")


@dataclass
class Summary:
    """Since the last summary in the log: readings taken and failed, the
    sensor's lowest and highest reading and its last, as read."""

    since: float
    count: int = 0
    failed: int = 0
    low: str = ""
    high: str = ""
    last: str = ""

    def take(self, text: str) -> None:
        self.count += 1
        self.last = text
        if not self.low or float(text) < float(self.low):
            self.low = text
        if not self.high or float(text) > float(self.high):
            self.high = text


@dataclass
class State:
    """The filter between readings: its value, the uptime it was taken at
    and the adaptive filter's fast lag.  Kept in STATE across restarts."""

    filtered: float | None = None
    taken: float = 0.0
    quick: float | None = None
    # What was last written to OUTPUT, for the summary.
    written: str = field(default="", compare=False)

    @classmethod
    def read(cls, path: Path) -> State:
        """The saved state, or none where there is no usable one."""
        try:
            words = path.read_text().split()
            filtered, taken = float(words[0]), float(words[1])
            quick = float(words[2]) if len(words) > 2 else filtered
        except (OSError, IndexError, ValueError):
            return cls()
        return cls(filtered, taken, quick)

    def save(self, path: Path) -> None:
        write_atomically(f"{self.filtered:.3f} {self.taken:.3f} {self.quick:.3f}", path)


def read_sensor(path: str) -> tuple[str, float] | None:
    """The sensor's reading, as text and as a number, or None if it cannot
    be read."""
    try:
        text = Path(path).read_text().split()[0]
        return text, float(text)
    except (OSError, IndexError, ValueError):
        return None


def advance(
    settings: Settings, state: State, reading: float, now: float, tau: float
) -> None:
    """Takes a reading into the filter at time constant `tau`."""
    since = now - state.taken
    if state.filtered is None or state.quick is None:
        state.filtered = state.quick = reading
    elif tau > 0 and since > tau * settings.gap_taus:
        log(
            f"restarting from the reading, {format_number(reading)}, after {since:.3f} s"
        )
        state.filtered = state.quick = reading
    elif (
        settings.adapts(tau)
        and settings.adapt_from is not None
        and settings.adapt_to is not None
    ):
        state.filtered, state.quick = adapt(
            state.filtered,
            state.quick,
            reading,
            since,
            tau,
            settings.fast_tau,
            settings.adapt_from,
            settings.adapt_to,
        )
    else:
        state.filtered = state.quick = step(state.filtered, reading, since, tau)
    state.taken = now


def run(settings: Settings) -> None:
    """Filters until stopped."""
    settings.check()
    state = State.read(settings.state)
    tau = settings.tau_at(time.time())
    summary = Summary(uptime_seconds())
    # The uptime the sensor, or the output, began failing at.
    failing: float | None = None
    unwritten: float | None = None
    if state.filtered is not None:
        log(
            f"start: {settings.sensor}, {settings.describe(tau)}; "
            f"carrying on from {state.filtered:.1f}"
        )
    else:
        log(
            f"start: {settings.sensor}, {settings.describe(tau)}; from the first reading"
        )
    while True:
        now = uptime_seconds()
        if settings.tau_at(time.time()) != tau:
            tau = settings.tau_at(time.time())
            log(f"{settings.describe(tau)} from today (UTC)")
        filter_tau = settings.tau if tau == OFF else float(tau)
        taken = read_sensor(settings.sensor)
        if taken is None:
            summary.failed += 1
            if failing is None:
                kept = "nothing" if state.filtered is None else f"{state.filtered:.1f}"
                err(f"cannot read {settings.sensor}; keeping {kept}")
                failing = now
        else:
            text, reading = taken
            if failing is not None:
                log(f"{settings.sensor} read again after {now - failing:.3f} s")
                failing = None
            summary.take(text)
            advance(settings, state, reading, now, filter_tau)
            state.written = (
                settings.off_value if tau == OFF else f"{state.filtered:.1f}"
            )
            try:
                # chrony's runtime directory goes while chrony is stopped.
                write_atomically(state.written, settings.output)
            except OSError:
                if unwritten is None:
                    err(f"cannot write {settings.output}; retrying")
                    unwritten = now
            else:
                if unwritten is not None:
                    log(
                        f"{settings.output} written again after {now - unwritten:.3f} s"
                    )
                    unwritten = None
            state.save(settings.state)
        since = now - summary.since
        if since >= settings.stats_interval:
            filtered = "none" if state.filtered is None else f"{state.filtered:.1f}"
            log(
                f"last {since:.3f} s: {summary.count} readings, {summary.failed} failed; "
                f"sensor {summary.low or 'none'} to {summary.high or 'none'}, "
                f"last {summary.last or 'none'}; "
                f"filtered {filtered}, written {state.written or 'none'}"
            )
            summary = Summary(now)
        ping_watchdog()
        time.sleep(settings.period)


def off(settings: Settings) -> None:
    """Writes the value that means no compensation."""
    if not settings.off_value:
        raise SettingsError(f"set OFF_VALUE in {settings.source}")
    write_atomically(settings.off_value, settings.output)


def usage() -> int:
    lines = (__doc__ or "").splitlines()
    first = lines.index("Usage:")
    print("\n".join(lines[first : lines.index("", first)]), file=sys.stderr)
    return USAGE_STATUS


def main(arguments: Sequence[str]) -> int:
    name, *rest = arguments or [""]
    try:
        settings = load(os.environ)
        if name == "run" and not rest:
            run(settings)
        elif name == "check" and not rest:
            settings.check()
        elif name == "off" and not rest:
            off(settings)
        elif name == "step" and len(rest) == 4:
            print(f"{step(*map(float, rest)):.1f}")
        elif name == "adapt" and len(rest) == 5:
            if settings.adapt_from is None or settings.adapt_to is None:
                raise SettingsError("adapt wants FAST_TAU, ADAPT_FROM and ADAPT_TO")
            start, start_quick, reading, elapsed, tau = map(float, rest)
            filtered, quick = adapt(
                start,
                start_quick,
                reading,
                elapsed,
                tau,
                settings.fast_tau,
                settings.adapt_from,
                settings.adapt_to,
            )
            print(f"{filtered:.1f} {quick:.1f}")
        elif name == "tau" and len(rest) <= 1:
            print(settings.tau_at(float(rest[0]) if rest else time.time()))
        else:
            return usage()
    except SettingsError as error:
        err(str(error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
