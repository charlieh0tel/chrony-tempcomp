# Data

Each host's readings, fetched from its chronymon with
[`study/fetch.py`](../study/fetch.py) on 2026-11-04, in one-minute
buckets, since the host's `tempcomp` sensor last changed, at most 14
days.  NumPy `.npz`, each array one value per bucket, NaN where the
bucket has none:

- `at`: the bucket's time, Unix seconds.
- `temperature`: chronyd's `tempcomp` sensor reading, millidegrees
  Celsius, as `tempcomp.log` has it.
- `compensation`: the compensation chronyd applied, ppm, from
  `tempcomp.log`.
- `frequency`: chronyd's frequency, ppm, from its tracking report or
  `tracking.log`.  The clock's own frequency is `frequency -
  compensation`.

| File | Host | Sensor | Step | Reference | From | To (UTC) |
|---|---|---|---|---|---|---|
| `apu-0.npz` | apu-0 | SoC thermal zone | 0.1 °C | PPS | 2026-10-25 01:43 | 2026-11-04 08:11 |
| `chronos.npz` | chronos | thermal zone | 0.454 °C | PPS | 2026-11-02 18:18 | 2026-11-04 08:10 |
| `draws.npz` | draws | board sensor | 0.538 °C | PPS | 2026-10-26 02:24 | 2026-11-04 08:11 |
| `tare.npz` | tare | CPU coretemp | 1 °C | NTP | 2026-10-31 22:03 | 2026-11-04 08:10 |

The steps were measured on 2026-11-04 from an hour of each sensor's
raw readings, the gaps between distinct values.  apu-0's compensation
from 2026-10-25 17:10 on is a point table with the drift's own sign,
which doubles the drift in `frequency`; `frequency - compensation` is
unaffected.

`lag.txt` and `sysid.txt` are `study/lag.py` and `study/sysid.py` on
these files.

`draws-pps.csv` is `study/pps_raw.py` on draws, 2026-11-05 17:14:50 to
19:16 UTC: 30 min idle, `stress-ng --cpu 0` for 30 min from 17:45:16,
then cooling.  Its first lines say what it is from; `stamp_*` were
recorded as `real_*`, and `unix_read_ns` is `stamp_read_ns`, as
`CLOCK_REALTIME` stamped these edges.  `draws-pps.txt` is
`study/pps_step.py --bin 15` on it.  `draws-pps-chronyd.npz` is
`study/fetch.py --days 1 draws` just after it, for `--chronyd`.

`apu-0-pps-check.csv` is `study/pps_raw.py --phc /dev/ptp2` on apu-0,
2026-11-06 07:27:57 to 07:29:56 UTC, the recorder's first real run on a
PHC pin, idle: a row per event, of both pulse edges.

`apu-0-cycles.npz` and `draws-cycles.npz` are `study/pps_cycles.py bin`
on a recording of 2026-11-06 15:50 to 2026-11-07 04:14 UTC, with the
room's temperature from apu-0's `smartclock-sensord` database (a TEMPer
stick, every 10 s, in the same corner of the room).  `at_N`, `ppm_N`,
`sensor_N` and `ambient_N` are N s bins, 15 and 60; `load_on` and
`load_off` the 4 cycles' times; `first_off` the end of the load step
before them; `unusable` apu-0's spans without a GPS fix.  The raw CSV
files, 11 and 6 MB, are not here.  `cycles.txt` is its `report` on them:

    pps_cycles.py report apu-0-cycles.npz --sensor-lag 3 --ambient-lag 10 --sensor-only-lag 15
    pps_cycles.py report draws-cycles.npz --sensor-lag 1 --ambient-lag 30 --sensor-only-lag 2

`room.npz` is `study/room_days.py reduce` on that database, one-minute
samples (`at`, `value`).  `room-days.txt` is its `report` on
`room.npz apu-0.npz draws.npz`.

`smoothing.txt` is `study/smoothing.py draws.npz --run draws-pps.csv`,
and `smoothing-apu-0.txt` is `study/smoothing.py --step 0.1 apu-0.npz`.
`filter-gain-draws.txt` is `study/filter_gain.py` on draws's recording
of 2026-11-06 15:52 to 11-08 17:55 UTC (archived, not here), its load
steps and an hour after each left out, with the installed line:

    filter_gain.py pps-20261106T155224.csv --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --line 54514 0 0.0001834 -6.856e-9 \
        --exclude 1793982144:1793987547 1794000510:1794010421

`filter-gain-apu-0.txt` is the same on apu-0's recording of 2026-11-06
15:50 to 11-08 20:37 UTC, also leaving out its two spans without a fix:

    filter_gain.py pps-20261106T155019.csv --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --line 63223 0 0.0001283 -6.25e-9 \
        --exclude 1793982019:1793987419 1794000506:1794010407 \
        1794004511:1794004583 1794010649:1794012844

`filter-gain-draws-all.txt` and `filter-gain-apu-0-all.txt` add each
host's second recording, as copied at 19:00 UTC on 2026-11-10 (archived
in `2026-11-10/`; draws's from 18:13 UTC on 11-08, apu-0's from 23:19
UTC), with the same sensor, line and spans as above and
`--taus 0 180 300 450`; its first row, off, is no compensation.  These
minutes include test 2's first off day: the crystal's frequency does not
depend on what chronyd applies.  `filter-gain-draws-fit.txt` and
`filter-gain-apu-0-fit.txt` add `--fit`: the line fitted for each time
constant about the same T0, each whole day scored on the fit to the
others; only whole days are held out, three on each host:

    filter_gain.py pps-20261106T155224.csv pps-20261108T181345.csv --fit ...
    filter_gain.py pps-20261106T155019.csv pps-20261108T231921.csv --fit ...

`smoothing-off.txt` is `study/smoothing.py --compensation off draws.npz`,
its 5 whole days before the `tempcomp` line came on.

`chronyd-step-draws.txt` and `chronyd-step-apu-0.txt` are
`study/chronyd_step.py` on each host's chronyd logs as copied at 00:55
UTC on 2026-11-12 (archived in `2026-11-12/`, `chrony/`): test 2's three
switches at midnight UTC, and the regression's samples over the whole
logs, from 2026-10-11 on draws and 11-07 on apu-0:

    chronyd_step.py 2026-11-12/draws/chrony --source GPS
    chronyd_step.py 2026-11-12/apu-0/chrony --source PPS

`sensor-shift-draws-cycles.txt` and `sensor-shift-apu-0-cycles.txt` are
`study/sensor_shift.py --cycles` on `draws-cycles.npz` and
`apu-0-cycles.npz`, each load cycle predicted from the others.
`sensor-shift-draws-days.txt` and `sensor-shift-apu-0-days.txt` are the
same on the recordings behind `filter-gain-*-all.txt`, with the same
sensor and spans left out, each whole day predicted from the others:

    sensor_shift.py pps-20261106T155224.csv pps-20261108T181345.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --exclude 1793982144:1793987547 1794000510:1794010421
    sensor_shift.py pps-20261106T155019.csv pps-20261108T231921.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --exclude 1793982019:1793987419 1794000506:1794010407 \
        1794004511:1794004583 1794010649:1794012844

`filter-gain-draws-blend.txt` and `filter-gain-apu-0-blend.txt` are
`study/filter_gain.py` on the same sensor, line and spans as
`filter-gain-*-all.txt`, its second recordings copied further, to 08:03
UTC on 2026-11-12 (archived in `2026-11-12/`; no gap or spike after
11-10), with single lags and blends of a fast and a slow
lag, each with its fitted line, and each family chosen day by day on the
other days:

    filter_gain.py ... --fit --choose \
        --taus 0 60 120 180 300 450 600 900 1200 1800 \
        --blend-fast 15 30 60 120 --blend-slow 600 1200 1800 3600 \
        --blend-shares 0.2 0.4 0.6 0.8

`filter-gain-draws-1116.txt` and `filter-gain-apu-0-1116.txt` are the
same with `--fit --taus 0 300 450` (apu-0's 180, its installed time
constant, from a second run of `--taus 180`) on the recordings as copied
at 01:56 UTC on 2026-11-16 (archived in `2026-11-16/`): draws's second
recording to then, also leaving out `1794793860:1794797770`, the load of
compressing it on draws and an hour after; apu-0's second recording,
stopped at 03:17 UTC on 11-13 by its disk guard, and a third from 01:36
UTC on 11-14.  Whole days held out: 8 on draws, 6 on apu-0.

`filter-gain-apu-0-refit.txt` is apu-0's refit, on its two recordings
since its reboot on 11-08 only (`pps-20261108T231921.csv`,
`pps-20261114T013641.csv`, as above, no span left out), at its `TAU` of
180: the installed line, then the line `--fit` gives, each day scored on
the fit to the others, both on the same minutes.  `filter_gain.py`'s
`installed` and `fitted` put in one `report`; `--fit --taus 180` alone
gives the second row and its line.  Its line, T0 kept, is
`tools/hosts/apu-0/tempcomp-filter.conf`'s from 0.1.6.

`*-1126.txt` take in the recordings and chronyd's logs as copied at 23:10
UTC on 2026-11-26 (archived in `2026-11-26/`).  draws's second recording
runs to 01:38 UTC on 11-24, its card's replacement; apu-0's third to
00:11 UTC on 11-22, its SSD's.  draws's GPS receiver lost its fix (its
antenna's feed was down) from 01:10 UTC on 11-16 to 01:38 on 11-21: chronyd ran on NTP
from chronos, and the PPS edges, free-running, drifted 19 ms against it,
so the span to an hour after its return is left out too, as
`1794793860:1795228800`, which takes in the compression's load above.
apu-0's chronyd logs from 02:00 UTC on 11-16 to 08:53 on 11-22 rotated
away before the copy.

- `filter-gain-draws-1126.txt`: `filter_gain.py --fit --taus 0 180 300 450`
  on draws's two recordings, the spans above left out: 10 whole days.
- `filter-gain-apu-0-1126.txt`: the same on apu-0's three: 12 days.
- `filter-gain-apu-0-refit-1126.txt`: as `filter-gain-apu-0-refit.txt`,
  on apu-0's recordings from its 11-08 reboot to the SSD's replacement:
  12 days.  Its line, T0 kept, is apu-0's from 0.1.7.
- `chronyd-step-draws-1126.txt`: `chronyd_step.py --source GPS` on
  draws's logs; the switches while it was on NTP are skipped.
  `chronyd-step-apu-0-1126.txt`: the same on apu-0's, in two parts, the
  logs in `2026-11-16/` then those in `2026-11-26/`.

`holdover-score-apu-0-1129.txt` is `study/holdover_score.py` on apu-0's
test 3 recording as copied at 18:54 UTC on 2026-11-29 (not here, 36 MB),
its first 6 holdovers, with its sensor, its line from 0.1.7, its feeds and
its chronyd logs as copied at 18:49 UTC (archived in `2026-11-29/`):

    holdover_score.py pps-20261128T020945.csv --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --line 63223 0 0.0001288 -1.0461e-08 --tau 180 --alternate-tau 0 \
        --chrony-logs 2026-11-29/apu-0/chrony --source PPS

`estimate-error-*.txt` are `study/estimate_error.py`.
`estimate-error-draws-1126.txt` is on draws's two recordings and chronyd
logs as archived in `2026-11-06/` and `2026-11-26/`, the spans of
`*-1126.txt` left out: raw days, then test 2's filtered and off days:

    estimate_error.py 2026-11-26/draws/chrony pps-20261106T155224.csv pps-20261108T181345.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input --source GPS \
        --exclude 1793982144:1793987547 1794000510:1794010421 1794793860:1795228800

`estimate-error-draws-1129.txt` and `estimate-error-apu-0-1129.txt` are on
test 3's recordings and chronyd logs as copied at 19:33 UTC on 2026-11-29
(the same, later, in `2026-12-01/`), apu-0's holdovers left out:

    estimate_error.py chrony pps-20261128T020704.csv --sensor ... --source GPS
    estimate_error.py chrony pps-20261128T020945.csv --sensor ... --source PPS \
        --settings tools/tempcomp-holdover.conf

`2026-12-01/` holds test 3 whole, xz-compressed, as copied at 06:23 UTC
on 2026-12-01, after its last holdover; the recorders run on.  Each host
has its recording (`pps-20261128T020704.csv.xz` on draws,
`pps-20261128T020945.csv.xz` on apu-0), its `sourcestats.log` (`chronyc
sourcestats` every 5 min) and in `chrony/` chronyd's tracking,
tempcomp, refclocks, statistics and measurements logs from 11-27 on
(draws's rotate weekly, apu-0's daily).  chronyd's logs are read as
they are; `xz -dk` a recording first.  `*-1201.txt` are on these:

    holdover_score.py pps-20261128T020945.csv --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --line 63223 0 0.0001288 -1.0461e-08 --tau 180 --alternate-tau 0 \
        --chrony-logs 2026-12-01/apu-0/chrony --source PPS
    estimate_error.py 2026-12-01/apu-0/chrony pps-20261128T020945.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input --source PPS \
        --settings tools/tempcomp-holdover.conf
    estimate_error.py 2026-12-01/draws/chrony pps-20261128T020704.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input --source GPS

- `holdover-score-apu-0-1201.txt`: all 12 holdovers, 7 raw and 5
  filtered; it supersedes `holdover-score-apu-0-1129.txt`.
  Its last table splits held's prediction: the estimate's term is 465
  us RMS raw and 167 filtered, the line's 168 and 385.
- `estimate-error-apu-0-1201.txt`, `estimate-error-draws-1201.txt`:
  11-28 to 11-30, raw, filtered, raw; 12-01 is too short a day.  They
  supersede the `-1129` pair.

`room-apu-0-1202.npz` and `room-shack-1202.npz` are `study/room_days.py
reduce` (shack's with `--sensor-id 5`) on copies of the two
`smartclock-sensord` databases of 2026-12-03 01:30 UTC: apu-0's TEMPer
stick, by apu-0, from 10-12 (none 10-18 23:51 to 10-21 18:15); shack's,
by draws, from 10-08, with none from 11-07 00:00 to 11-26 20:46.
`wander-apu-0.txt` and `wander-draws.txt` are `study/wander.py` on each
host's recordings of 11-06, 11-08, 11-14 (apu-0; not here) and 11-28
(`2026-12-01/`), the load steps of 11-06 and 11-07 left out, and for
draws its GPS outage:

    wander.py apu-0-pps-*.csv --sensor /sys/class/hwmon/hwmon0/temp1_input --tau 300 \
        --room room-apu-0-1202.npz --room-tau 600 \
        --exclude 1793982144:1793987547 1794000510:1794010421
    wander.py draws-pps-*.csv --sensor /sys/class/hwmon/hwmon0/temp1_input --tau 600 \
        --room room-shack-1202.npz --room-tau 600 \
        --exclude 1793982144:1793987547 1794000510:1794010421 1794793860:1795228800

- apu-0, 21 days: the room takes the 4 h change from 36.5 to 30.4 ppb
  and the spread from 33.2 to 22.9; -25 ppb per degree C of room.
- draws, the 5 days shack's sensor covers: 26.5 to 22.4 ppb; -22 ppb
  per degree C.  With apu-0's room instead, 19 days: no gain (23.6 to
  23.9, -4 ppb per degree C).

`wander-draws-1223.txt` and `wander-draws-1223-600.txt` are the same on
draws's recordings to 12-23 (`2026-12-23/`), through its installed 180 s
and the 600 s above, with apu-0's room (`2026-12-23/ambient-apu-0.npz`)
unlagged:

    wander.py pps-*.csv --sensor /sys/class/hwmon/hwmon0/temp1_input --tau 180 \
        --room 2026-12-23/ambient-apu-0.npz --room-tau 0

- 26 days, about 600 h: the hourly medians change 16.6 ppb in 1 h and
  24.5 in 4 h through 180 s (20.1 and 26.9 through 600 s), as the 5
  days' 15.6 and 26.5.  apu-0's room still does nothing for draws
  (24.5 to 23.8, -7 ppb per degree C).  Shack's sensor, which took a
  sixth of it, is not in this run.

`2026-12-05/` holds each host's recording of 11-28 as copied at 03:08
UTC on 2026-12-05 (draws's ends at 00:46: it lost power, and its next
recording starts at 03:06), and `ambient-apu-0.npz`: the TEMPer stick by
apu-0 by the minute from 11-28 02:00, as smartclock-web gives it
(`http://apu-0:9980/api/sensors/history?quantity=temperature`, each
value the mean of its minute's readings), in `room_days.py reduce`'s
layout.

`cycle-apu-0.txt` and `cycle-draws.txt` are `study/cycle.py` on them,
the first span the furnace's cycling of 12-04 04:30 to 17:30 UTC, the
second the quiet 12-02 06:00 to 12-03 12:00:

    cycle.py pps-20261128T*.csv --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --spans 1796358600:1796405400 1796191200:1796299200 \
        --room 2026-12-05/ambient-apu-0.npz

- apu-0: the cycle is 49 ppb uncompensated; the sensor at a lag of 0 or
  60 s leaves 5.9 and 5.5, the quiet span's floor; at its installed 180
  s, 14.8.  The room through 300 s takes that to 5.8.
- draws: 60 ppb uncompensated; no lag clears it (19.4 at 180 s, 22.4 at
  its installed 300 s; quiet 8.4 and 9.2).  With the room, 15.2 (300 s,
  room unlagged) and 12.3 at best (450 s, room through 120 s).

`filter-gain-apu-0-1205.txt` and `filter-gain-draws-1205.txt` are
`study/filter_gain.py` on the same recordings with each host's installed
line (`--taus 0 30 60 90 120 180 300` and `0 60 120 180 300 450`): what a
shorter lag costs in the compensation's steps.  apu-0 at 60 s against
180: RMS 22.4 against 22.6 ppb, 19.1 against 23.7 on 12-04, steps 3.8
against 1.6 ppb.  draws at 180 s against 300: 28.4 against 29.0, 29.8
against 32.5 on 12-04, steps 3.5 against 2.3.

`2026-12-07/` holds apu-0's chronyd logs, recording of 11-28 and
`sourcestats.log` as copied on 2026-12-07 UTC, and `furnace.spans`: the
furnace's hours, where the ambient sensor's 5 to 90 min band has an SD
over 0.5 C, with 30 min either side.  `estimate-error-apu-0-1207.txt` is
`study/estimate_error.py` on them, apu-0 on chrony 4.9 with `tau 180`
from 12-03 05:44 UTC; `-quiet` leaves the furnace's hours out and
`-furnace` leaves out all else:

    estimate_error.py chrony pps-20261128T020945.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input --source PPS \
        [--exclude $(cat 2026-12-07/furnace.spans)]

- 12-04, 12-05, 12-06: spread 8.4, 5.6 and 5.6 ppb; 3.6, 4.9 and 5.2
  without the furnace's hours; 14.6, 7.7 and 8.1 in them.  The userspace
  filter's 11-29 was 4.6, the raw 12-02 22.5.

`2026-12-11/` holds draws's chronyd logs (the current and `.1`),
its recording of 12-05 and `sourcestats.log` as copied at 04:12 UTC on
2026-12-11 (its recording of 11-28 is whole in `2026-12-05/`);
`ambient-apu-0.npz`, the same sensor from 12-02 00:00; and
`furnace.spans`, the furnace's hours to then, taken as before.
`estimate-error-draws-1211.txt` is `study/estimate_error.py` on them,
draws on chrony 4.9 with `tau 300` from 12-03 05:44 UTC; `-quiet` and
`-furnace` as apu-0's:

    estimate_error.py chrony pps-20261128T020704.csv pps-20261205T030600.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input --source GPS \
        [--exclude $(cat 2026-12-11/furnace.spans)]

- 12-04 to 12-10: spread 15.3, 12.1, 11.1, 17.6, 13.0, 9.8 and 9.3 ppb
  (the furnace off all of 12-09).  Without the furnace's hours 7.7 to
  9.9, the userspace filter's (8.0 on 11-29, 6.2 on 12-01).  In them
  20.5 to 31.1 on the four days with enough: no better than the raw
  sensor's 20.1 and 25.4.

`2026-12-23/` holds both hosts' chronyd logs, recordings and
`sourcestats.log` as copied at about 22:10 UTC on 2026-12-23: apu-0's
logs from 12-19 only (those of 12-07 to 12-18 rotated away), its
recording of 11-28 in two parts (`cat pps-20261128T020945.csv.xz.0? |
xz -d`); draws's logs from 12-06 and its recording of 12-05.
`ambient-apu-0.npz` is the same sensor from 11-28 02:00, and
`furnace.spans` the furnace's hours from 12-03 to then, taken as
before.  `estimate-error-apu-0-1223*.txt` and
`estimate-error-draws-1223*.txt` are `study/estimate_error.py` on them
as before, apu-0 with `tau 120` from 12-12 18:49 UTC and draws with
`tau 180` from 12-11 17:16:

- apu-0, 12-19 to 12-23: spread 6.8 to 8.9 ppb; 4.9 to 8.0 without the
  furnace's hours, 7.1 to 12.2 in them.  At 180 s: 3.6 to 5.2 and 7.7
  to 14.6.
- draws, 12-11 to 12-23: 9.1 to 23.9; 8.4 to 13.1 without, 14.3 to
  39.9 in them on the six days with enough.  At 300 s: 7.7 to 9.9 and
  20.5 to 31.1.

`cycle-apu-0-1223.txt` and `cycle-draws-1223.txt` are `study/cycle.py`
on each host's recordings to 12-23, the fit over all four weeks: five
spans of the furnace's cycling (12-04 01:16, 12-07 02:33, 12-12 23:17,
12-14 01:39 and 12-22 07:05 UTC, of 13 to 20 h) and the quiet 12-20:

    cycle.py pps-*.csv --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --spans 1796346960:1796406480 1796610780:1796666640 1797117420:1797188400 \
            1797212340:1797274680 1797923100:1797969180 1797724800:1797811200 \
        --room 2026-12-23/ambient-apu-0.npz --room-taus 0 300

- apu-0: the sensor through 60 s leaves 5 to 10 ppb of the first four
  spans' cycle, through 180 s 13 to 16, through 300 s 21 to 24; the
  quiet day 6 to 7.  12-22 leaves 21 at any lag (its PPS went for 35
  min in that span).  With the sensor through 60 s the room adds
  nothing.
- draws: 15 to 26 through 60 s, 20 to 32 through 180 s, 24 to 52
  through 300 s; the quiet day 10 to 12.  The room adds nothing at 60
  s either.

So the compensation follows the crystal better through a short lag
while the room moves, where chronyd's loop did no better for it
(`estimate-error-*-1223*.txt`): the short lag's noise costs the loop
what the fit gains.

`filter-gain-apu-0-adapt-1223.txt` and `filter-gain-draws-adapt-1223.txt`
are `study/filter_gain.py` on the same recordings from 12-03 05:44 UTC
(apu-0's without its PPS's two losses), each host's installed line,
with lags whose time constant follows the sensor, chosen by held-out
day:

    filter_gain.py pps-*.csv --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --line T0 K0 K1 K2 --taus 0 30 60 120 180 300 \
        --adapt-fast 30 60 --adapt-slow 180 300 \
        --adapt-from 60 110 170 --adapt-to 220 330 --choose \
        --exclude 0:1796276640 1797958800:1797964200 1798011600:1798018200

(draws: `--adapt-from 100 200 300 --adapt-to 400 600`, its sensor's
step being 538 millidegrees, and only the first `--exclude`.)

- apu-0: every day's choice is 300 s going to 30 s as the fast lag
  stands 110 to 220 millidegrees off: 26.1 ppb RMS against 26.9 for
  the best single lag (60 s) and 27.8 for 180 s, in steps of 2.3 ppb
  against 4.4 and 2.0.  300 going to 60 s over 60 to 220 beats 180 s
  in every column: 26.5 ppb, 57 us after 1 h against 66, 329 after 4 h
  against 353, steps of 1.83 ppb against 1.96.  That one is
  `tempcomp-filter-apu-0` 0.2.6.
- draws: 300 s going to 30 s over 200 to 400: 37.9 ppb against 39.0
  (60 s) and 41.5 (180 s), in steps of 7.9 ppb against 10.6 and 4.5.
  None of the adaptive lags has steps as small as 180 s's.

`2026-12-26/` holds apu-0's chronyd logs (tracking, tempcomp,
statistics and measurements only) as copied at 17:47 UTC on 2026-12-26:
12-22 08:51 UTC on, the filter's trial from 12-24 06:30:16.  No
recording was copied with them.

`2026-12-29/` holds apu-0's logs as copied at 17:47 UTC on 2026-12-29,
from 12-25 08:36 on, `sourcestats.log`, and its recording of 11-28 from
where `2026-12-23/`'s copy ends (12-23 22:04 UTC), with the header:
`pps-20261128T020945-from-1223.csv.xz`, a second file to name beside the
first.  `ambient-apu-0.npz` is the same sensor from 12-02 00:00, and
`furnace.spans` the furnace's hours from 12-03 05:44, taken as before.
`estimate-error-apu-0-1229*.txt` are `study/estimate_error.py` on the
adaptive filter's trial, from 2 h after its install, on the logs of
`2026-12-26/` and `2026-12-29/` together:

    estimate_error.py chrony pps-20261128T020945*.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input --source PPS \
        --exclude 0:1798101016 [$(cat 2026-12-29/furnace.spans)]

- Without the furnace's hours 2.4 to 4.7 ppb, but 21.9 on 12-25, when
  the sensor reached 78 C; in them 5.3, 9.6, 14.6 and 8.3.  The feed it
  calls `off` is the filter's: the feed is told by the size of the
  compensation's steps, and the filter's were under its limit.

`filter-gain-apu-0-points-1229.txt` is `study/filter_gain.py` on the
recording from 12-03 05:44 UTC to 12-29 17:48 (`2026-12-23/`'s copy and
`2026-12-29/`'s), without its PPS's two losses: the installed line, then a
quadratic and four tables of points, each fitted, and each day scored on
the fit to the others:

    filter_gain.py pps-20261128T020945*.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input \
        --line 63223 0 0.0001288 -1.0461e-08 --taus 180 \
        --adapt-fast 60 --adapt-slow 300 --adapt-from 60 --adapt-to 220 \
        --exclude 0:1796276640 1797958800:1797964200 1798011600:1798018200 \
        [--fit [--points 55000 58000 60500 63223 66000 69000 72000 75000]]

- Through the adaptive filter: the installed line leaves 148 ppb RMS, the
  quadratic 40, six points 34, eight 24, eleven 24, sixteen 23.  Eight's
  steps are no larger than the line's, 1.66 ppb.
- The recording spans 56.3 to 77.8 C, the time over 72 C 15 h on 4 days.
- Sixteen's first point, 54.5 C, is under every reading and came out at
  -33 ppm; `--points` refuses such a table since.

`2027-01-01/` holds apu-0's logs as copied at 20:17 UTC on 2027-01-01,
from 12-29 08:28 on, `sourcestats.log`, and its recording of 11-28 from
where `2026-12-29/`'s copy ends (12-29 17:48 UTC), with the header:
`pps-20261128T020945-from-1229.csv.xz`.  `ambient-apu-0.npz` and
`furnace.spans` are as there, to 01-01.  `estimate-error-apu-0-0101*.txt`
are `study/estimate_error.py` on the adaptive filter's second trial,
with the line as points (0.2.7), from 2 h after its install:

    estimate_error.py chrony pps-20261128T020945-from-1229.csv \
        --sensor /sys/class/hwmon/hwmon0/temp1_input --source PPS \
        --exclude 0:1798581700 [$(cat 2027-01-01/furnace.spans)]

- Without the furnace's hours 4.6 to 4.7 ppb; in them 6.6, 6.4 and 3.7
  (12-30, 12-31, 01-01).  `off` is again the filter's feed.

`offsets-by-day-draws.txt` and `offsets-by-day-apu-0.txt` are
`study/offsets_by_day.py`, the size of chronyd's own offsets each UTC day
by what fed `tempcomp`, on every chronyd log here (apu-0's 11-28 to 12-01
without its holdovers):

    offsets_by_day.py 2026-12-{01,11,23}/draws/chrony --source GPS
    offsets_by_day.py 2026-12-{01,07,23,26,29}/apu-0/chrony --source PPS \
        --settings tools/tempcomp-holdover.conf

- draws: median 330 to 414 ns on the 3 raw days, 57 to 108 on the
  filtered and 62 to 100 on the 3 with no compensation.
- apu-0: 55 to 99 raw, 2 to 8 filtered.  Its `off` from 12-25 is the
  adaptive filter's, its steps being under the label's limit.
