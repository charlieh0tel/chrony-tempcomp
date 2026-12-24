# SPDX-License-Identifier: GPL-3.0-or-later
"""tempcomp_filter.py: its step, and its loop on a fake sensor."""

import math
import os
import signal
import socket
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO

import pytest

SCRIPT = Path(__file__).with_name("tempcomp_filter.py")
# Seconds to wait for the loop to write.
WAIT = 10.0


def step(f: float, reading: float, dt: float, tau: float) -> float:
    result = subprocess.run(
        [SCRIPT, "step", str(f), str(reading), str(dt), str(tau)],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout)


def test_a_step_moves_toward_the_reading_by_its_time_constant() -> None:
    expected = 50000 + (1 - math.exp(-5 / 300)) * 1000
    assert step(50000, 51000, 5, 300) == pytest.approx(expected, abs=0.05)


def test_a_step_of_one_time_constant_covers_most_of_the_way() -> None:
    assert step(0, 1000, 300, 300) == pytest.approx(1000 * (1 - math.exp(-1)), abs=0.05)


def test_no_time_constant_passes_the_reading_through() -> None:
    assert step(50000, 51234, 5, 0) == 51234


def wait_for(path: Path, predicate: Callable[[str], bool] = lambda text: True) -> str:
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if path.exists() and predicate(path.read_text()):
            return path.read_text()
        time.sleep(0.05)
    raise AssertionError(f"{path} never written")


def settings(tmp_path: Path, sensor: Path, **changes: str) -> dict[str, str]:
    return {
        "PATH": os.environ["PATH"],
        "DEFAULTS": str(tmp_path / "none"),
        "HOST_SETTINGS": str(tmp_path / "none.d"),
        "SENSOR": str(sensor),
        "TAU": "300",
        "PERIOD": "0.1",
        "OUTPUT": str(tmp_path / "temp"),
        "STATE": str(tmp_path / "temp.state"),
        "OFF_VALUE": "54514",
    } | changes


def start(tmp_path: Path, sensor: Path, **changes: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [SCRIPT, "run"],
        env=settings(tmp_path, sensor, **changes),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def command(
    tmp_path: Path, sensor: Path, name: str, **changes: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [SCRIPT, name],
        check=False,
        env=settings(tmp_path, sensor, **changes),
        capture_output=True,
        text=True,
    )


def read(stream: IO[str] | None) -> str:
    """All of a process's piped output."""
    assert stream is not None
    return stream.read()


def stop(process: subprocess.Popen[str]) -> int:
    process.send_signal(signal.SIGTERM)
    return process.wait(timeout=WAIT)


def test_the_loop_starts_from_the_reading_and_a_stop_keeps_the_last(
    tmp_path: Path,
) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    process = start(tmp_path, sensor)
    try:
        assert float(wait_for(tmp_path / "temp")) == 50000
        sensor.write_text("60000\n")
        moved = float(wait_for(tmp_path / "temp", lambda text: float(text) > 50000))
        assert 50000 < moved < 50100
    finally:
        stop(process)
    assert 50000 < float((tmp_path / "temp").read_text()) < 50100


def test_a_restart_carries_on_from_the_state(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("60000\n")
    with open("/proc/uptime") as uptime:
        now = float(uptime.read().split()[0])
    (tmp_path / "temp.state").write_text(f"50000.0 {now}\n")
    process = start(tmp_path, sensor)
    try:
        assert 50000 <= float(wait_for(tmp_path / "temp")) < 50100
    finally:
        stop(process)


def test_a_long_gap_restarts_from_the_reading(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("60000\n")
    (tmp_path / "temp.state").write_text("50000.0 0\n")
    process = start(tmp_path, sensor, TAU="1")
    try:
        assert float(wait_for(tmp_path / "temp")) == 60000
    finally:
        stop(process)


def test_a_sensor_that_goes_is_logged_and_the_value_kept(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    process = start(tmp_path, sensor)
    wait_for(tmp_path / "temp")
    sensor.unlink()
    time.sleep(0.5)
    stop(process)
    assert "cannot read" in read(process.stderr)
    assert float((tmp_path / "temp").read_text()) == 50000


def test_off_writes_no_compensation(tmp_path: Path) -> None:
    result = command(tmp_path, tmp_path / "sensor", "off")
    assert result.returncode == 0
    assert (tmp_path / "temp").read_text() == "54514\n"


def test_check_wants_each_setting_and_a_readable_sensor(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    assert "cannot read" in command(tmp_path, sensor, "check").stderr
    sensor.write_text("50000\n")
    assert command(tmp_path, sensor, "check").returncode == 0
    unset = command(tmp_path, sensor, "check", OFF_VALUE="")
    assert unset.returncode == 1
    assert "set OFF_VALUE" in unset.stderr


def test_settings_come_from_the_defaults_file(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    defaults = tmp_path / "defaults"
    defaults.write_text("OFF_VALUE=12345\n")
    result = command(tmp_path, sensor, "off", DEFAULTS=str(defaults), OFF_VALUE="")
    assert result.returncode == 0
    assert (tmp_path / "temp").read_text() == "12345\n"


def test_host_settings_come_after_the_defaults(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    defaults = tmp_path / "defaults"
    defaults.write_text("OFF_VALUE=12345\n")
    host = tmp_path / "host.d"
    host.mkdir()
    (host / "host.conf").write_text("OFF_VALUE=23456\n")
    result = command(
        tmp_path,
        sensor,
        "off",
        DEFAULTS=str(defaults),
        HOST_SETTINGS=str(host),
        OFF_VALUE="",
    )
    assert result.returncode == 0
    assert (tmp_path / "temp").read_text() == "23456\n"


def tau_at(tmp_path: Path, unix_seconds: int, **changes: str) -> str:
    result = subprocess.run(
        [SCRIPT, "tau", str(unix_seconds)],
        check=True,
        env=settings(tmp_path, tmp_path / "sensor", **changes),
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def test_an_alternate_time_constant_holds_on_odd_utc_days(tmp_path: Path) -> None:
    day = 86400
    assert tau_at(tmp_path, 20000 * day + 5) == "300"
    assert tau_at(tmp_path, 20001 * day - 1, ALTERNATE_TAU="0") == "300"
    assert tau_at(tmp_path, 20001 * day, ALTERNATE_TAU="0") == "0"
    assert tau_at(tmp_path, 20002 * day, ALTERNATE_TAU="0") == "300"
    even = {"ALTERNATE_TAU": "off", "ALTERNATE_DAYS": "even"}
    assert tau_at(tmp_path, 20001 * day, **even) == "300"
    assert tau_at(tmp_path, 20002 * day, **even) == "off"


def today_alternates() -> dict[str, str]:
    """Settings that make today an ALTERNATE_TAU day."""
    odd = time.time() // 86400 % 2 == 1
    return {"ALTERNATE_DAYS": "odd" if odd else "even"}


def test_off_days_write_no_compensation_and_filter_on(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    with open("/proc/uptime") as uptime:
        now = float(uptime.read().split()[0])
    (tmp_path / "temp.state").write_text(f"40000.0 {now}\n")
    process = start(tmp_path, sensor, ALTERNATE_TAU="off", **today_alternates())
    try:
        assert wait_for(tmp_path / "temp") == "54514\n"
        state = wait_for(
            tmp_path / "temp.state", lambda text: float(text.split()[0]) > 40000
        )
        assert 40000 < float(state.split()[0]) < 40100
    finally:
        stop(process)
    assert "off (writing 54514, filtering at tau 300 s)" in read(process.stdout)


def test_no_time_constant_passes_readings_without_logging_gaps(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    process = start(tmp_path, sensor, TAU="0")
    wait_for(tmp_path / "temp")
    sensor.write_text("60000\n")
    assert (
        float(wait_for(tmp_path / "temp", lambda text: float(text) != 50000)) == 60000
    )
    stop(process)
    assert "restarting" not in read(process.stdout)


def test_an_output_that_goes_is_logged_once_and_written_again(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    directory = tmp_path / "chrony"
    directory.mkdir()
    output = directory / "temp"
    process = start(tmp_path, sensor, OUTPUT=str(output))
    wait_for(output)
    output.unlink()
    directory.rmdir()
    time.sleep(0.5)
    directory.mkdir()
    wait_for(output)
    # The recovery is logged after the output is written, before the state.
    state = tmp_path / "temp.state"
    before = state.read_text()
    wait_for(state, lambda text: text not in ("", before))
    stop(process)
    assert read(process.stderr).count("cannot write") == 1
    assert f"{output} written again after " in read(process.stdout)


def test_the_log_has_the_start_and_a_summary_each_interval(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    process = start(tmp_path, sensor, STATS_INTERVAL="0.3")
    wait_for(tmp_path / "temp")
    sensor.write_text("50400\n")
    time.sleep(1.0)
    stop(process)
    log = read(process.stdout)
    assert "start: " + str(sensor) + ", tau 300 s; from the first reading" in log
    summaries = [line for line in log.splitlines() if " readings, " in line]
    assert len(summaries) >= 2
    assert any("sensor 50000 to 50400" in line for line in summaries)
    assert all("0 failed" in line for line in summaries)


def test_a_restart_says_what_it_carries_on_from(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    with open("/proc/uptime") as uptime:
        now = float(uptime.read().split()[0])
    (tmp_path / "temp.state").write_text(f"49000.0 {now}\n")
    process = start(tmp_path, sensor)
    wait_for(tmp_path / "temp")
    stop(process)
    assert "carrying on from 49000.0" in read(process.stdout)


def test_a_gap_restart_is_logged(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("60000\n")
    (tmp_path / "temp.state").write_text("50000.0 0\n")
    process = start(tmp_path, sensor, TAU="1")
    wait_for(tmp_path / "temp")
    stop(process)
    assert "restarting from the reading, 60000, after" in read(process.stdout)


def test_a_failure_is_logged_once_and_its_recovery_with_its_length(
    tmp_path: Path,
) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    process = start(tmp_path, sensor)
    wait_for(tmp_path / "temp")
    sensor.unlink()
    time.sleep(0.6)
    sensor.write_text("50000\n")
    time.sleep(0.4)
    stop(process)
    assert read(process.stderr).count("cannot read") == 1
    assert f"{sensor} read again after " in read(process.stdout)


ADAPTIVE = {"FAST_TAU": "30", "ADAPT_FROM": "100", "ADAPT_TO": "200"}


def adapt(
    tmp_path: Path, f: float, quick: float, reading: float, dt: float, tau: float
) -> tuple[float, float]:
    result = subprocess.run(
        [SCRIPT, "adapt", str(f), str(quick), str(reading), str(dt), str(tau)],
        env=settings(tmp_path, tmp_path / "sensor", **ADAPTIVE),
        check=True,
        capture_output=True,
        text=True,
    )
    after, quick_after = result.stdout.split()
    return float(after), float(quick_after)


def test_an_adaptive_step_is_the_slow_lags_while_the_fast_lag_is_near(
    tmp_path: Path,
) -> None:
    after, quick = adapt(tmp_path, 50000, 50000, 50300, 5, 300)
    assert quick == pytest.approx(50000 + (1 - math.exp(-5 / 30)) * 300, abs=0.05)
    assert after == pytest.approx(step(50000, 50300, 5, 300), abs=0.05)


def test_an_adaptive_step_is_the_fast_lags_once_it_is_far(tmp_path: Path) -> None:
    after, _ = adapt(tmp_path, 50000, 50500, 51000, 5, 300)
    assert after == pytest.approx(step(50000, 51000, 5, 30), abs=0.05)


def test_an_adaptive_step_is_between_the_two_in_proportion(tmp_path: Path) -> None:
    # The fast lag ends 150 from the output: half way from 100 to 200.
    quick_gain = 1 - math.exp(-5 / 30)
    reading = 50000 + 150 / quick_gain
    after, quick = adapt(tmp_path, 50000, 50000, reading, 5, 300)
    assert quick == pytest.approx(50150, abs=0.1)
    slow, fast = step(50000, reading, 5, 300), step(50000, reading, 5, 30)
    assert after == pytest.approx((slow + fast) / 2, abs=0.1)


def test_the_adaptive_loop_follows_a_jump_and_keeps_its_fast_lag(
    tmp_path: Path,
) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    process = start(tmp_path, sensor, TAU="20", **(ADAPTIVE | {"FAST_TAU": "0.2"}))
    wait_for(tmp_path / "temp")
    sensor.write_text("52000\n")
    wait_for(tmp_path / "temp", lambda text: float(text) > 51900)
    stop(process)
    assert "0.2 s as the sensor moves" in read(process.stdout)
    assert len((tmp_path / "temp.state").read_text().split()) == 3


def test_check_wants_the_adaptive_thresholds_in_order(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    bad = command(tmp_path, sensor, "check", FAST_TAU="30", ADAPT_FROM="200")
    assert bad.returncode == 1 and "ADAPT_FROM below ADAPT_TO" in bad.stderr
    assert command(tmp_path, sensor, "check", **ADAPTIVE).returncode == 0


def test_check_wants_an_alternate_time_constant_it_can_use(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    bad = command(tmp_path, sensor, "check", ALTERNATE_TAU="fast")
    assert bad.returncode == 1 and "ALTERNATE_TAU" in bad.stderr
    assert command(tmp_path, sensor, "check", ALTERNATE_TAU="off").returncode == 0


def test_settings_files_are_read_as_a_shell_would(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    defaults = tmp_path / "defaults"
    defaults.write_text('# a comment\n\nOFF_VALUE="12345"  # the line\'s T0\n#TAU=1\n')
    result = command(tmp_path, sensor, "off", DEFAULTS=str(defaults), OFF_VALUE="")
    assert result.returncode == 0
    assert (tmp_path / "temp").read_text() == "12345\n"
    assert tau_at(tmp_path, 0, DEFAULTS=str(defaults)) == "300"


def test_a_state_that_cannot_be_read_starts_from_the_reading(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("60000\n")
    (tmp_path / "temp.state").write_text("garbage\n")
    process = start(tmp_path, sensor)
    assert float(wait_for(tmp_path / "temp")) == 60000
    stop(process)
    assert "from the first reading" in read(process.stdout)


def test_a_reading_that_is_no_number_counts_as_failed(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    process = start(tmp_path, sensor)
    wait_for(tmp_path / "temp")
    sensor.write_text("unknown\n")
    time.sleep(0.5)
    stop(process)
    assert "cannot read" in read(process.stderr)
    assert float((tmp_path / "temp").read_text()) == 50000


def test_the_watchdog_is_pinged_each_reading(tmp_path: Path) -> None:
    sensor = tmp_path / "sensor"
    sensor.write_text("50000\n")
    address = str(tmp_path / "notify")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
        notify.bind(address)
        notify.settimeout(WAIT)
        process = start(tmp_path, sensor, NOTIFY_SOCKET=address)
        try:
            assert notify.recv(64) == b"WATCHDOG=1"
        finally:
            stop(process)


def test_no_command_prints_the_usage(tmp_path: Path) -> None:
    result = command(tmp_path, tmp_path / "sensor", "nonsense")
    assert result.returncode == 2
    assert "tempcomp-filter run" in result.stderr
    assert "Settings" not in result.stderr
