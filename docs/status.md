# Status

Where the work stands, for whoever picks it up.  The design is
[design.md](design.md); this is the state of the hosts and what is
next.

## Done

- `tools/chrony_tempcomp.py` fixed: it fits the clock's own frequency
  (tracking.log's frequency with the compensation in force at each
  clock update, tempcomp.log's last reading at or before it, taken out)
  and writes the table against the drift (`comp = fref - own`), per
  chrony 4.6's `local.c`.  Before, a table had the drift's own sign
  and doubled it.  Pairing by the reading in force instead of
  interpolating is what the source says, but did not help the fit: on
  draws's logs of 2026-11-01 to 11-06, a day's held-out residual went
  from 0.0652 to 0.0678 ppm.
- The study (`study/`) and four hosts' readings (`data/`), from
  chronymon.
- chronymon (github.com/charlieh0tel/chronymon) fits the lag on its
  Temperature page by blocked cross-validation, against chronyd's
  frequency; it only observes.  Its owner has decided to drop that fit
  (not yet released).

## Hosts

| Host | Reference | tempcomp sensor | Step | tempcomp now |
|---|---|---|---|---|
| apu-0 | PPS (PHC `/dev/ptp2`) | `/sys/devices/virtual/thermal/thermal_zone0/hwmon0/temp1_input`, 15 s | 0.1 °C | eight points since 2026-12-29 20:01:40 UTC (0.2.7; phase 1); before, the quadratic below |
| chronos | PPS | `/sys/class/thermal/thermal_zone0/temp`, 32 s | 0.454 °C | `0 0 0 0` (logging only) |
| draws | PPS (`/dev/pps0`), gpsd | `/sys/class/hwmon/hwmon0/temp1_input`, 15 s | 0.538 °C | a line fitted by chronymon |
| tare | NTP only | coretemp `temp1_input`, 30 s | 1 °C | `0 0 0 0` (logging only) |

- apu-0's line since 2026-11-05 05:41 UTC, refitted with the fixed
  script from its logs of 2026-10-31 to 11-05 (58.7 to 71.7 °C,
  held-out residual 0.045 ppm):

      tempcomp /sys/devices/virtual/thermal/thermal_zone0/hwmon0/temp1_input 15 63223 0 0.0001283 -6.25e-09

  It replaced a point table with the wrong sign.  Outside 58.7 to
  71.7 °C it is extrapolation; the 80.5 to 82 °C anomaly once seen on
  this box is not in it.  Check after a day that the frequency's
  daily swing has fallen well below the clock's own (about 1.4 ppm).
- apu-0 over ssh: `apu-0.murgatroid.com`; the short name resolves to
  a Tailscale address that hangs.  The login is in group `_chrony`,
  so `/var/log/chrony` is readable without sudo.
- apu-0's PPS is the u-blox 1PPS, stamped by the NIC:
  `refclock PHC /dev/ptp2:extpps:pin=0 ... poll 2`.  `/dev/ptp2` is
  group `_chrony`, so its login can open it.  Kernel 6.12, clocksource
  `tsc`, Python 3.13.
- apu-0's u-blox lost its fix on 2026-11-06, its first `fix_lost` in
  chronymond's journal since 2026-10-25: 22:35:11 to 22:36:23 UTC and
  00:17:29 to 00:54:04 UTC (the 7th).  Without a fix the raw clock read 0.83
  ppm higher against its PPS, which came back with a 1.776 ms step,
  so such a span is not the crystal.  chronyd stopped using the PPS: no
  update from 00:17:44 to 00:48:52, when it took NTP at an offset of
  5.5 us.  The cause was other work on that GPS, not the host.  draws's journal has no such lines,
  and its `tracking.log` stayed on GPS throughout.
- Each host runs chronymon on port 8323; `study/fetch.py` reads it.
- Recorders still run on apu-0 and draws, in `~/tempcomp-run/`; apu-0's
  stops under 64 MB free, and that disk lasts about 8 days at its present
  loss.  A reboot or apu-0's coming SSD swap ends a recorder: start a new
  file after, and copy apu-0's off before the swap.  draws rebooted at
  17:56 UTC on 2026-11-08, ending its first file after 50 h (archived
  whole); its second started at 18:13 UTC, no load step.  Its
  `tempcomp` line changed at 17:55 UTC, just before, to chronymon's
  quadratic fit of the day before (T0 54514, 0, 1.834e-4, -6.856e-9): within
  about 0.05 ppm of the old line over its range.  Raw frequency is
  untouched; chronyd's readings with compensation on split there.
  apu-0 rebooted at 20:38 UTC on 2026-11-08, ending its first file
  (`pps-20261106T155019.csv`, 2.2 days, about 21 MB a day); its second
  started at 23:19 UTC, with 553 MB free.
- draws stalls as a whole host, about 400 times a day, at about 5% CPU:
  the recorder reads PPS edges up to 1 s late or loses them (957 of
  179259 over 50 h).  57 of chronymond's 62 missed polls of chronyd in
  that span (no reply in 3 s) fall on one, against 5.5% by chance.
  Likely writes to its 8 GB SD card; the misses rose from 5 a day to
  about 25 once the recorder ran, so it may add to them.  Edges are
  stamped by the kernel, so a stall loses samples without skewing them.  The SSD swap
  waits on the part.
- Raw recordings are kept out of the repo, in
  `~/data/chrony-tempcomp/` on the owner's machine, with their logs, the
  room's database and `SHA256SUMS`; `data/*-cycles.npz` is their bins to
  04:14 UTC on 2026-11-07.

## Tried and dropped

- **A thermal model with the room's temperature** (2027-01-01): the
  filtered sensor plus a lagged room term, fitted per host, or a Kalman
  filter of the same.  The rule, set first, was 25% less error than the
  adaptive filter in the furnace's hours on held-out days.  Percent
  change, 95% by days:

  | | Held out | Fitted on earlier days only |
  |---|---|---|
  | apu-0, fixed lag + room | -22 [-29, -14] | -7 [-18, +14] |
  | apu-0, Kalman | -24 [-31, -17] | -5 [-17, +19] |
  | apu-0, adaptive + room (added later) | -24.9 [-30, -18] | -12 [-19, +3] |
  | draws, fixed lag + room | -0.3 [-7, +7] | +16 [+4, +26] |

  The room does carry something: its data shifted by days gains nothing.
  But those hours' error is about 13 ppb on apu-0 and swings with the
  furnace, so most of it cancels: a quarter less is worth a few us in
  holdover at most (an estimate).  It would cost each host a room sensor
  (draws has none), a fallback for that sensor and a fit.
- Not settled: whether the room helps the slow drift, which is what adds
  up in holdover.  With the drift left in the score, apu-0's adaptive +
  room is 4% better in quiet hours held out and 4% fitted on earlier
  days, but 35% [-51, +2] when refitted each day on the days before.
  The scripts and their output are not in the repo.

## Working rules

- Ask before ssh to a host.  Changes on a host (chrony.conf, points
  files, services) are the owner's to make: give the exact line or
  command; sudo needs the owner's password.
- Send chronyd only read-only control requests.
- Ask before cloning, building or installing anything.

## Next

1. Find why draws fits about 10 min in quiet running when its crystal
   lags 0.75 min under load (design, "Held-out days").  The 7 min was a
   blend of that and the 0 that compensation forces; the room's stick
   does not close the gap, and neither the sensor's step nor chronyd's
   window explains it (design, "The 10 min").  Next: about 5 days of raw frequency from the
   recorders now running, judged on held-out days; one day would only be
   a trend.  Repeat on chronos once it is ready.  tare has no refclock
   (its `pps0` is a NIC's PTP device with no edges).
   `pps_raw.py --phc` works on apu-0: 2 minutes on 2026-11-06
   (`data/apu-0-pps-check.csv`) gave -22.711 ppm raw against chronyd's
   own -22.708, edge deviation 93 ns against draws's 919 ns, and
   chronyd's PPS samples stayed at 75 a minute.  The PHC free-runs 22.8 s
   behind, within 0.17 ppm of the raw clock over those 2 minutes; whether
   they share an oscillator is unmeasured.
2. Then revise the design's lags and the chrony proposal's guidance to
   what that shows.
3. Phase 1's filter is packaged (`tools/build_deb.sh`) and runs on draws
   at a 5 min `tau` (`tools/hosts/draws`): `tempcomp-filter` 0.1.1, read
   by chronyd from 2026-11-08 20:49:09 UTC.  chronyd ran uncompensated
   from its restart at 20:45:09 until then.  0.1.2 (logging) from 21:07:09;
   its upgrade held the compensation still from 21:05:53, as the package's
   blank settings replaced draws's.  Before: 2026-11-01 to
   11-08 on a line within 0.05 ppm of this one, unfiltered.  Whether it
   beats the unfiltered sensor, in three tests:
   1. Replay on the raw recording (`study/filter_gain.py`;
      `data/filter-gain-draws.txt`).  On draws's 1.9 quiet days the
      filter at 300 s leaves 0.0256 ppm RMS against 0.0412 unfiltered,
      better on each day; holdover error 44 against 65 us after 1 h, 248
      against 325 after 4 h.  180 s scores 0.0250, 600 s 0.0311.  The line
      was fitted to the unfiltered sensor, which favors it.  On apu-0's
      2.0 days (`data/filter-gain-apu-0.txt`; its 0.1 degree sensor has
      little step to smooth) 0.0277 at 180 s and 0.0276 at 300 s against
      0.0316, holdover even at 1 and 4 h; `TAU` 180 there
      (`tempcomp-filter-apu-0`), read by chronyd from its restart at
      01:16:44 UTC on 2026-11-09 (0.1.3, which writes into `/run/chrony`,
      as chronyd's AppArmor profile there reads only that and sysfs).
      With the second recordings to 19:00 UTC on 2026-11-10
      (`data/filter-gain-*-all.txt`, `*-fit.txt`), which take in test 2's
      first off day, and a line fitted for each `tau` (`--fit`; three whole
      days held out on each host, each scored on the fit to the others),
      the answer holds: draws best at 300 to 450 s, 0.0246 against 0.0400
      unfiltered (39% less), holdover 49 against 65 us after 1 h, 246
      against 326 after 4 h, 1.7 against 2.4 ms after 24 h; apu-0 best at
      450 s, 0.0393 against 0.0452 (13%), holdover even at 1 and 4 h and
      3.6 against 4.3 ms at 24 h.  No compensation, on the same minutes,
      leaves 0.49 ppm on draws and 0.44 on apu-0, and holdover errors of
      0.3 ms after 1 h, 3.5 to 4.2 ms after 4 h and 38 to 46 ms after 24 h:
      the filtered line cuts them 4 to 6 times at 1 h, 6 to 17 times at
      4 h and 11 to 27 times at 24 h.  The fitted lines barely move with
      `tau` (k1 within 1%), so fitting to the unfiltered sensor did not
      bias the choice; both sit near the installed lines (draws's k2
      -6.2e-9 against -6.86e-9, apu-0's k1 1.32e-4 and k2 -8.4e-9 against
      1.28e-4 and -6.25e-9).  apu-0's days since its reboot fit the
      installed line worse (0.05 to 0.06 ppm against 0.03), cause unknown.
      Repeat on more days:
      the crystal's own frequency each minute against the installed line
      on the sensor as chronyd reads it (an instant reading every 15 s)
      and on the filter's output (every 5 s through `tau`), same minutes;
      RMS of what is left, day by day, and the time error it would build
      over 1, 4 and 24 h of holdover.  Free of chronyd; tries other `tau`
      and two speeds without touching the host.
      To 01:56 UTC on 2026-11-16 (`data/filter-gain-*-1116.txt`; 8 whole
      days on draws, 6 on apu-0, whose recorder its disk guard stopped
      from 03:17 UTC on 11-13 to 01:36 on 11-14, a UPS's log flood having
      filled the disk): draws at 300 s 0.0259 against 0.0387 unfiltered,
      holdover 46 against 56 us after 1 h, 268 against 340 after 4 h, 1.9
      against 2.5 ms after 24 h; apu-0 at 180 s 0.0349 against 0.0400, 59
      against 61 us, 465 against 474, 2.8 against 3.1 ms.  No compensation
      leaves 0.24 to 0.30 ms after 1 h, 3.1 to 3.7 after 4 h, 33 to 38
      after 24 h: 4 to 5 times, 8 to 11 times and 14 to 17 times the
      filtered line's.  apu-0's fitted k2 is now -9.1e-9 against the
      installed -6.25e-9.  Its one day before the reboot fits the
      installed line better (0.026 against 0.051 ppm), every day since
      the refit: so refitted on the days since the reboot alone
      (`data/filter-gain-apu-0-refit.txt`), each held out, k1 1.250e-4 and
      k2 -1.081e-8 about the same T0 leave 0.0284 ppm against the
      installed line's 0.0532 on the same minutes, holdover 60 against 59
      us after 1 h, 379 against 543 after 4 h, 2.6 against 4.4 ms after
      24 h.  0.1.6 carried it and was never installed.  On the 12 days to
      the SSD's replacement on 11-22 (`data/filter-gain-apu-0-refit-1126.txt`)
      the refit, k1 1.288e-4 and k2 -1.046e-8, leaves 0.0383 ppm against
      0.0713, holdover 55 against 55 us after 1 h, 364 against 511 after
      4 h, 2.7 against 4.6 ms after 24 h; 0.1.7 carries it.  The SSD's
      replacement did not move the curve: on the filtered days after it
      (11-23, 11-25) chronyd's own frequency less the compensation sits
      0.019 and 0.021 ppm about the refit, against 0.058 and 0.015 about
      the installed line, as on the days before (0.026 and 0.026 against
      0.052 and 0.014).  What moved at the 11-08 reboot is unknown.
      To 11-24, draws's 10 whole days (`data/filter-gain-draws-1126.txt`,
      its 5 days without a GPS fix, its antenna's feed
      down, left out) at 300 s leave 0.0280 ppm
      against 0.0404 unfiltered, holdover 50 against 62 us after 1 h,
      279 against 347 after 4 h, 2.0 against 2.5 ms after 24 h; its
      fitted line is within 1% of the installed one, and the card's
      replacement moved nothing either (11-25: 0.017 about a refit,
      0.018 about the installed line).  apu-0's 12 days, its line fitted
      for each `tau` on all of them (`data/filter-gain-apu-0-1126.txt`):
      0.0375 at 180 s against 0.0424, 56 against 58 us, 401 against 415,
      2.5 against 2.7 ms.  No compensation leaves 0.26 to 0.27 ms after
      1 h, 3.1 ms after 4 h, 32 to 38 ms after 24 h.
   2. On the host: chronyd's frequency, less the compensation, wanders
      less when the compensation fits.  Its spread over 15 min to 4 h
      (`tracking.log`, `tempcomp.log`), the filter at `TAU` 300 and
      compensation off alternated daily for about a week, so weather and
      load even out.  Filtered against unfiltered is largely answered (the
      steadying below), so off is the comparison that matters.  A script's
      cron job on draws ran `TAU` 0 from 23:48 to 23:55 UTC on 2026-11-08
      and was removed, as changes to a host go in packages.  0.1.3's
      `ALTERNATE_TAU=0` alternated with unfiltered; 0.1.5's
      `ALTERNATE_TAU=off`, in `tempcomp-filter-draws`, writes `OFF_VALUE`
      on odd UTC days since the epoch (the first 2026-11-10), filtering on
      underneath, logged at each switch: on draws from 21:22 UTC on
      2026-11-09, and on apu-0 (`tempcomp-filter-apu-0`, `TAU` 180) from
      21:23 UTC, the same days.  The first off day began on time on
      both: at 00:00 UTC on 2026-11-10 the filter logged the switch and
      chronyd's next reading (00:00:09 on draws, 00:00:03 on apu-0) put
      the compensation to 0, a step of 0.887 ppm on draws and 0.293 on
      apu-0; the filter ran on underneath (60816 against a sensor of
      60148 to 62300 on draws, 65813 against 65200 to 66300 on apu-0),
      both stayed on their reference, and both recorders kept writing.  Each switch is a step in the
      compensation (as much as the line gives at the day's temperature),
      which chronyd must absorb; judge from an hour after it.
      Six whole days to 2026-11-16, each from an hour after its switch
      (`tracking.log`): off on 11-10, 12 and 14, filtered on 11-11, 13
      and 15.  draws's frequency step SD 2.2, 3.3, 2.7 ppb off against 1.9,
      1.7, 2.7 filtered, median offset 56 to 63 ns against 56 to 74: the
      two overlap.  apu-0's 0.48 to 0.56 ppb against 0.57 to 0.66, median
      offset 3.1 to 3.7 ns against 3.8 to 4.6: each filtered day a little
      noisier than the off days either side, the compensation's own motion
      being a change chronyd chases.  While locked, compensation is worth
      little either way; holdover decides.
      Test 2 ran to 11-26: every off day wrote T0 all day and every
      filtered day never did, on both hosts.  draws, on GPS and clear of
      its outage and reboot: off days 2.2 to 6.4 ppb step SD (median 3.2),
      filtered 1.7 to 3.6 (median 2.3); median offset 56 to 75 ns against
      56 to 89.  apu-0: 0.48 to 0.70 ppb against 0.54 to 0.66, median
      offset 2.4 to 3.7 ns against 3.5 to 4.6; the same verdict.
      chronyd took each switch in within 68 to 114 s on draws (10
      switches, 12 to 30 us of offset), 24 to 32 s on apu-0 (6, 0.8 to
      2.3 us) (`data/chronyd-step-*-1126.txt`).  0.1.7 ends test 2:
      `ALTERNATE_TAU` is gone from both host packages.
   3. Holdover: the reference cut for a few hours, the time error
      against the recorder's PPS.  The before-and-after numbers, and the
      chrony-dev question.
      A head-to-head of the feeds cannot decide in days: drawn from the
      replay's 3 h windows, 7 a feed shows smoothed ahead 66% of the
      time on draws and 53% on apu-0, 120 a feed 97% and 61%; each
      window's temperature moves far more than the feeds differ.  So
      test 3 checks the replay instead: each real holdover's time error
      against what the replay predicts for that window and feed.  If they
      agree, the replay's paired comparison (284 windows a host) stands.
      0.1.8: `tempcomp-holdover` (a timer each minute) makes every source
      chronyd lists noselect from 2 h into each 6 h cycle from 06:00 UTC
      on 2026-11-28 to 06:00 on 12-01, holdovers 08-12, 14-18, 20-24 and
      02-06 UTC, 12 a host, and gives back only what it changed; the host
      packages set `ALTERNATE_TAU=0`, the raw sensor on odd UTC days
      (11-28, 11-30), so the feed switches while locked.  Truth: the
      recorders, restarted at 02:07 (draws) and 02:09 UTC (apu-0) on
      11-28, and chronyd's refclock and statistics logs, which keep
      sampling a noselect source.
      draws runs chrony 4.3 (Debian 12), which has no `selectopts`
      (chrony 4.4): every call failed and it never held over, so test 3
      is apu-0's alone, 12 holdovers; 0.1.9's package needs chrony 4.4
      and is removed from draws.  draws still records both feeds, locked.
      0.1.10 ends it: `ALTERNATE_TAU` is gone from both host packages,
      the filter every day (`TAU` 180 on apu-0, 300 on draws), and
      `tempcomp-holdover` is removed from apu-0 (2026-12-02).
      draws's 5 days on NTP (11-16 to 11-21) already hold over between
      polls, and test 2 alternated through them (`tracking.log`, updates
      from chronos): filtered days polled at a median 1029 and 1031 s,
      off days at 259 and 260 s, and the median offset after a gap over
      600 s was 6.4 and 6.3 us filtered against 22 and 34 us off.  That is
      filtered against no compensation, not against the raw sensor: the
      raw margin is still the replay's alone.
      Test 3 ended at 06:00 UTC on 12-01, apu-0's sources given back as
      they were.  All 12 (`study/holdover_score.py`,
      `data/holdover-score-apu-0-1201.txt`; 7 raw, 5 filtered): the replay
      alone misses, real less predicted 371 us RMS after 4 h, slope 0.81
      (raw 472, -0.28; filtered 137, 1.11).  The gap is chronyd's held
      frequency: real less predicted is a straight line from the loss in
      each window (4 us RMS about it, first 6), and its slope is chronyd's
      last frequency estimate less its mean over the 15 minutes before
      (tracking.log), which the replay takes as 0.  Holding that estimate
      instead (`--chrony-logs`) leaves 71 us RMS, slope 0.94, alike for
      both feeds (raw 70 us, 0.97; filtered 71, 0.91).  So 4 h of
      holdover's error is two parts: the held estimate (held less
      replay), 465 us RMS raw against 167 filtered, 2.8 times; and the
      crystal leaving the line (the replay), 168 raw against 385
      filtered, which is the windows', not the feed's.  The second
      outweighed the first: real errors were 422 us RMS raw, 445 filtered.
      12 windows cannot compare the feeds by real holdover; the model,
      checked to 71 us, can.  `tau` does not touch that second part.
      `study/wander.py` (`data/wander-*.txt`) measures it: about the
      lagged sensor's fit, each day predicted from the others, the
      crystal's hourly medians change 20 ppb RMS in 1 h and 36 in 4 h
      on apu-0 (21 days), 16 and 26 on draws (5 days).  The room's
      temperature through a 10 min lag, from the sensor by each host,
      takes a sixth of the 4 h change (apu-0 36.5 to 30.4, draws 26.5
      to 22.4 with shack's sensor), at -25 and -22 ppb per degree C;
      apu-0's room does nothing for draws.  The rest is unexplained.
      The feed sets the first part (`study/estimate_error.py`,
      `data/estimate-error-*.txt`): chronyd's estimate against the
      recorder's crystal plus compensation, the spread of each update's
      error, was 19 to 24 ppb on all 6 raw days (draws 11-07, 11-08,
      11-28 and 11-30, apu-0 11-28 and 11-30), 4.6 to 14 on all 8
      filtered days (median 7 on draws's 6 of test 2), and 6 to 18 on
      draws's 4 days with no compensation.  Every raw day is worse than
      every filtered day; filtered beat off on each pair of neighbors;
      test 3's second raw day repeated its first on both hosts (apu-0
      18.6, 4.6, 21.5; draws 22.5, 8.1, 20.1 for 11-28, 11-29, 11-30).
      The raw sensor's steps (36 to 90 ppb RMS each reading) reach the
      kernel unannounced and the loop chases them.  At 20 ppb that alone
      is 72 us an hour of holdover, 290 after 4 h, against 25 and 100 at
      7 ppb: a cost of the raw sensor the replay does not count, so its
      19% and 5% understate the filter.
      The case for upstream (a `tau` on both forms of `tempcomp`, about
      120 s safe as a default on these data, as each fitted k1 and k2
      move under 1% between raw and 300 s) is set out, not sent, at
      https://claude.ai/artifact/VRX4msZuJ11ozU7vn9KYM2, from 11-29 on
      the mechanism first: the raw sensor's steps, chronyd's estimate
      chasing them (`estimate_error.py`), that estimate setting holdover
      (test 3), then the replay and the coefficients.  In chrony's git
      (4.9-17-g372462c), `read_timeout()` in `tempcomp.c` reads, computes
      and applies with no smoothing: the filter is a static and about 10
      lines there.  `parse_tempcomp()` in `conf.c` tells the forms apart
      by argument count (3 or 6), so a trailing option reworks it, with
      `CNF_GetTempComp()` and chrony.conf(5): about 50 to 70 lines.
      Decided for the patch (2026-11-29): a first-order lag on the
      temperature, before the polynomial or point table; `tau` in
      seconds, a keyword option, the parser reworked so others can
      follow; the update uses the time elapsed, not the interval; default
      about 120 s; seeded with the first reading, at start-up and after a
      restart, no state kept; if simple, a reading that cannot be read or
      fails the 10 ppm sanity check stays out of the filter, and a long
      gap restarts it.  Open: whether `tempcomp.log` takes the filtered
      temperature or a column more (upstream's tolerance for a layout
      change), and whether chrony.conf(5) should advise refitting.
      A second, separate patch: `LCL_SetTempComp()` in `local.c` changes
      the kernel's frequency without `invoke_parameter_change_handlers()`,
      which every other frequency change calls and through which
      `slew_sources()` corrects each source's samples
      (`SST_SlewSamples`), so the loop takes each compensation step for
      the crystal's; calling them would stop the chasing, not the steps,
      so `tau` is needed either way.  Untested; it wants a patched
      chronyd on a host, and the maintainer may have kept tempcomp out on
      purpose.
      The first patch is written (2026-12-02), in a fork,
      https://github.com/charlieh0tel/chrony: `tempcomp-tau` on master
      (4.9-17-g372462c) and `debian/tau` on 4.9, as decided, but with
      `tau` 0, no filter, the default, so a host without the option is
      as before, and no explicit restart after a gap: the weight from
      the elapsed time is 1 after a long one.  `tempcomp.log` takes
      the filtered temperature, its layout kept.  Checked by hand: a 1
      degree step through `tau 10` read each second moves 9.5% the
      first second; both forms parse with and without the option, and
      a bad option or value is fatal.  No test in chrony's own suites
      yet.  Both hosts take the newest chrony with it, not their
      release's: `debian/tau`'s `packaging/build_deb.sh`, and CI,
      build unstable's 4.9-2 for trixie and bookworm, amd64 and arm64,
      as 4.9-2~tau1+deb13 and +deb12 (release `v4.9-2-tau1`), its
      packaging put back to debhelper 13 with what 14 does unasked
      (the `Depends` variables, the `_chrony` user by sysusers).  So
      draws leaves 4.3 and gains `selectopts`, and can hold over.
      `tools/build_deb.sh --tau HOST` builds `tempcomp-tau-HOST`
      (0.2.1), the line on the sensor itself, read every 5 s as the
      filter read it, `tau` 180 on apu-0 and 300 on draws, in place of
      `tempcomp-filter` and its host package.  Chrony's version and
      the patch change together on each host, by choice: no days on
      4.9 with the filter between.  Installed on both on 2026-12-03,
      chronyd restarted at 05:44 UTC.  The first hours (06:00 to 15:30
      UTC, `tracking.log`) match the filter's same hours and not the
      raw day's between: apu-0's offset RMS 8 ns filtered (12-01), 182
      raw (12-02), 9 with `tau`; draws's 372, 934, 335.  apu-0's
      12-04 to 12-06 (`estimate_error.py`,
      `data/estimate-error-apu-0-1207*.txt`): spread 8.4, 5.6 and 5.6
      ppb, against the filter's 4.6 on 11-29 and the raw 22.5 on
      12-02; without the furnace's hours 3.6, 4.9 and 5.2, in them
      14.6, 7.7 and 8.1.  So `tau` matches the filter but for the
      furnace.  draws's 12-04 to 12-10
      (`data/estimate-error-draws-1211*.txt`; it lost power at 00:46
      UTC on 12-05, recorder back at 03:06): 9.3 to 17.6 ppb; without
      the furnace's hours 7.7 to 9.9, the filter's (8.0 and 6.2); in
      them 20.5 to 31.1, the raw sensor's figure (20.1 and 25.4).  To
      do: the patch sent with the case, the furnace's result in it.
      The furnace's vent by the hosts cycles the room every 50 min or
      so (apu-0's ambient sensor: up 6 C in minutes), 12-03 13:40 to
      19:40 and 12-04 04:20 to 17:40 UTC, and chronyd's frequency
      cycles with it on both, 0.3 of the compensation's swing (17 ppb
      SD on apu-0, 28 on draws, 5 to 90 min).  Not the patch's: the
      userspace filter left the same share on 11-27 and 12-01.  The
      lag that suits the host's own load or a quiet room is late for
      these cycles; the room's heat may reach the crystal by another
      path, even before the sensor, but no path was measured
      (`study/cycle.py`, `data/cycle-*.txt`, the recorder's minutes
      about a refit line): on apu-0 the sensor unlagged or through 60
      s leaves the quiet hours' 6 ppb, through its 180 s 14.8; on draws
      no lag clears it (19.4 at 180 s, 22.4 at its 300), and apu-0's
      ambient as a second term takes that to 12 to 15.  A shorter lag
      costs steps (`data/filter-gain-*-1205.txt`): apu-0 at 60 s, 3.8
      ppb against 1.6; draws at 180 s, 3.5 against 2.3.  Locked
      stability comes first, so apu-0's line goes to `tau` 60
      (`tempcomp-tau-apu-0` 0.2.2, installed 2026-12-11 at about
      04:15 UTC), 120 if the quiet hours lose by it; and draws's to
      180 (`tempcomp-tau-draws` 0.2.3, installed 12-11 at 17:16 UTC),
      which leaves 19.4 of the cycle.  apu-0's quiet hours did lose:
      in 36 h at 60 s (chronymon's minutes) its offset RMS was 9.3 ns
      against 3.5 at 180, at like sensor temperatures, and its skew
      4.3 ppb against 1.8, for a cycle of 12.5 ppb against 18.4 in
      the furnace's hours and not the replay's 5.5.  So to `tau` 120
      (0.2.4) on 12-12, 18:49 UTC.  Scored on 12-19 to 12-23
      (`data/estimate-error-*-1223*.txt`), neither shorter lag earns
      its place against the furnace.  apu-0 at 120 s: 4.9 to 8.0 ppb
      without the furnace's hours against 180's 3.6 to 5.2, and 7.1
      to 12.2 in them against 7.7 to 14.6; a fifth of the
      compensation's swing reaches chronyd's frequency in the
      furnace's hours at each of the three lags (0.24, 0.18, 0.21).
      So apu-0 goes back to `tau` 180 (0.2.5).  draws at 180 s, 12-11
      to 12-23: 8.4 to 13.1 without and 14.3 to 39.9 in them, against
      300's 7.7 to 9.9 and 20.5 to 31.1; the share 0.26 against 0.33,
      and apt's bursts cost 4.9 us at worst against 10.  It stays at
      180.  The lag is not the lever for the room's heat; the room's
      sensor as a second term is, and `tempcomp` reads one.  apu-0's
      PPS went twice (12-22 17:05 to 17:40 and 12-23 07:44 to 08:30
      UTC), chronyd on 10.0.0.239 meanwhile and 13 to 16 us off; not
      looked into.  apu-0's chronyd logs of 12-07 to 12-18 rotated
      away unarchived, so its 60 s has no score against the recorder.
      A time constant that follows the sensor, long while it is still
      and short while it moves, is not chronyd's `tau` but the
      userspace filter's `FAST_TAU` (0.2.6; design, phase 1).  Replayed
      on 12-03 to 12-23 (`filter_gain.py --adapt-fast`,
      `data/filter-gain-*-adapt-1223.txt`), apu-0's 300 s going to 60
      as a 60 s lag stands 60 to 220 millidegrees off leaves 26.5 ppb
      RMS against 180 s's 27.8, 329 us after 4 h against 353, in steps
      of 1.83 ppb against 1.96; draws's best by held-out days (300 to
      30 s, 200 to 400 off) leaves 37.9 against 41.5 but in steps of
      7.9 ppb against 4.5.  The replay promised as much of 60 s, so it
      is tried live on apu-0 alone, draws staying at `tau` 180 beside
      it: `tempcomp-filter-apu-0` 0.2.6 in place of
      `tempcomp-tau-apu-0`, chronyd reading the filter's file every 5
      s as it read the sensor, so only the filter differs.  Installed
      2026-12-24 at 06:30:16 UTC.  It runs three days, to the logs
      archived on 12-26, and wins if the furnace's hours are better
      than `tau` 180's and the others no worse; draws stays at `tau`
      180 whatever it finds.  Scored to 12-29
      (`data/2026-12-29/`, 90 h without the furnace's hours and 39 h
      in them): the offset's RMS was 2.5 and 3.8 ns against 180's 3.5
      and 4.8, the skew 1.1 and 1.3 ppb against 1.8 and 1.9.  Against
      the recorder (`data/estimate-error-apu-0-1229*.txt`) the quiet
      hours were 2.4 to 4.7 ppb against 3.6 to 5.2, but 21.9 on
      12-25, and the furnace's 5.3 to 14.6 against 6.5 to 14.6: no
      better, so it does not win, nor is the trial a fair one.  The
      sensor stood at 68.7 C (median) against 60.9, 46 C over the
      room and not 39 from about 00:00 UTC on 12-24, before the
      install; no load or journal entry accounts for it, and the
      crystal moved with it, so the heat is real.  43 % of the trial
      was past 69.4 C, where the line's quadratic turns over and the
      crystal does not: replayed on the trial the line leaves 0.228
      ppm RMS, no compensation 0.203.  So apu-0's line is refitted,
      as eight points: on held-out days of 12-03 to 12-29 they leave
      24 ppb RMS, the best quadratic 40 and the installed line 148
      (`data/filter-gain-apu-0-points-1229.txt`).  They are
      `tempcomp-filter-apu-0` 0.2.7's, the filter unchanged, and the
      trial runs again on them for three days, by the same rule.  draws, the
      control, lost power twice from 00:24 UTC on 12-29 and was not
      steady until 02:32; its recording has a gap from 00:25 to
      19:22.  Installed 2026-12-29 at 20:01:40 UTC and scored from
      22:01:40 to 01-01 20:17 (`data/2027-01-01/`, 38 h without the
      furnace's hours and 32 in them), it wins by the rule.  The
      offset's RMS was 3.0 and 3.1 ns against 180's 3.5 and 4.8, the
      skew 1.4 and 1.3 ppb against 1.8 and 1.9; against the recorder
      (`data/estimate-error-apu-0-0101*.txt`) 4.6 to 4.7 ppb against
      3.6 to 5.2, and in the furnace's hours 3.7, 6.4 and 6.6 against
      6.5 to 14.6.  The sensor stood at 62.8 C (median) against 60.9,
      at most 70.6: its height over the room fell back from 46 C to
      39.5 by 04:00 UTC on 12-30, and rose to 44 again from about
      18:00 on 12-31, both unexplained.  Hours at like temperatures
      (1 C bins) say the same by less: 3.1 ns against 3.5 over 31 h
      and 4.2 against 4.9 over 8 h of the furnace's.  The trial
      changed the line and the filter together.  Replayed on its
      recording (minutes, less their 6 h running mean, in the
      furnace's hours) the old line leaves 24.8 ppb through either
      filter, the points 12.4 through 180 s and 10.6 through the
      adaptive filter: the points are most of the gain, the filter
      about a seventh of what they leave.  draws, the control, did not
      change (182 ns RMS in the furnace's hours before, 185 in these),
      but its chronyd went from about 06:45 to 07:19 UTC on 12-31 and
      came back 131 us off, so its recording since is in doubt.  The
      filter's next form is a Rust daemon (design, phase 1).
      draws's crystal answers a burst of
      load in tens of seconds too: twice on 12-10 (10:59 and 14:05
      UTC; `apt-daily` and `apt-daily-upgrade`, its journal says) a
      core busy for a minute or two warmed the sensor 4 to 5 C
      and took the crystal 0.5 ppm in 20 to 40 s, and chronyd's
      offset to 7 and 10 us, the compensation through 300 s far
      behind.
      The ambient term is for study only.
   chronyd itself steadied when it began reading the filter
   (`tracking.log`, 2 h ending 10 min before chronyd's restart and 2 h
   starting 30 min after the switch, clear of the install and the
   settling): apu-0's frequency step SD 7.8 to 0.70 ppb, skew 17 to 2 ppb,
   offset RMS 120 to 10 ns; draws's 9.2 to 0.91 ppb, 29 to 2 ppb, 646 to
   140 ns.  (draws's 25.8 ppb and 5.6 us, given before, took in its
   restart at 20:45:09 and 4 min uncompensated.)  draws's 0.1.3 restart,
   filtered on both sides, spans taken the same way: 2.0 to 1.3 ppb, 183
   to 155 ns, about what spans a few hours apart differ by unchanged.
   Each jitter of an unfiltered reading is a frequency step chronyd
   chases (0.016 to 0.028 ppm per 0.1 degree on apu-0, its line's slope
   at its 5th to 95th percentile temperatures, 56.2 to 61.7 degrees, below
   T0; 0.057 to 0.121 per 0.538-degree step on draws).  apu-0's sensor is
   fine but noisy: 77% of its readings 15 s apart differ, by 0.1 to 0.4
   degrees (RMS 0.23), against draws's 48%, almost all one step; 0.23
   degrees at apu-0's median slope is 52 ppb, its raw step noise 48.  The replay, scoring the fit
   to the crystal each minute, does not see that; its step column does:
   the compensation's RMS change between chronyd's readings, 93 ppb
   unfiltered against 2.5 at 300 s on draws, 34 against 1.5 at 180 s on
   apu-0.  Against compensation
   off, which adds no such noise, test 2 and holdover still decide.
   0.1.3 on both hosts (draws's chrony restarted 01:17:20 UTC on
   2026-11-09, `TAU` 300 that day): output in `/run/chrony`, run as
   `_chrony` after chrony; settings from a per-host package in
   `/etc/tempcomp-filter.d`, `/etc/default/tempcomp-filter` shipped
   commented out; `ALTERNATE_TAU`; `TAU` 0 no longer logs a gap restart
   each reading.  0.1.5 (on draws from 21:22 UTC on 2026-11-09, apu-0 from 21:23) adds `ALTERNATE_TAU=off`
   and `ALTERNATE_DAYS`, and fixes a host package's first install (0.1.4,
   never installed): it left the filter stopped until chrony restarted.  The script is past the limit of shell (floats and stats
   through `awk`, several processes a reading): its next change moves it
   to Python, or to Rust with phase 2.
4. Integrate with chronymon.  chronymond reads the `tempcomp` line's
   sensor (`crates/chronymond/src/config.rs`, comments skipped), so with
   the filter it sees `/run/chrony/tempcomp-filter` and no more: not that
   the reading is filtered, nor its `tau`.  Its Temperature page, lag and
   refits then work on a sensor already `tau` behind, and the line it
   writes must name the filter's file.  To settle: how chronymond learns
   of the filter (its settings file, or a marker agreed with it), whether
   it fits against the raw sensor or the filtered one, and who owns the
   conf.d file.  chrony applies the line; the filter only delays the
   sensor (design, phase 1 and 2).
