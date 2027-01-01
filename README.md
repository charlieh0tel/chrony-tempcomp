# chrony-tempcomp

Temperature compensation for [chrony](https://chrony-project.org/),
from chrony's own logs, for a clock whose oscillator drifts with
temperature.

- [`tools/chrony_tempcomp.py`](tools/chrony_tempcomp.py) fits a
  `tempcomp` point table and `tools/install_points.sh` installs it
  (below).
- [`tools/tempcomp-filter.sh`](tools/tempcomp-filter.sh), with its
  systemd unit, filters the sensor for `tempcomp` (the design's phase 1);
  `tools/build_deb.sh` packages it as `dist/tempcomp-filter_*_all.deb`,
  and with `--host HOST` a host's settings and `tempcomp` line from
  `tools/hosts/HOST` as `tempcomp-filter-HOST`.
- [`crates/tempcomp-filter`](crates/tempcomp-filter) is that filter as a
  Rust daemon, to replace the shell one; not packaged or on a host yet.
  `cargo run -- --config FILE run`, with the settings in design's phase 1.
- [`tools/tempcomp-holdover.sh`](tools/tempcomp-holdover.sh), with its
  timer, makes chronyd hold over on a fixed cycle for test 3, every
  source noselect for part of each cycle and given back after;
  `tools/build_deb.sh --holdover` packages it as `tempcomp-holdover`,
  which needs chrony 4.4 or later (`chronyc selectopts`).
- The `tau` option for chrony's `tempcomp` is in a fork,
  <https://github.com/charlieh0tel/chrony>: `tempcomp-tau` on chrony's
  master, for upstream, and `debian/tau`, the patch on 4.9 with
  `packaging/build_deb.sh`, which builds Debian's newest chrony with it
  for trixie and bookworm (in CI, amd64 and arm64; a `v` tag makes a
  release).  `tools/build_deb.sh --tau HOST` packages a host's
  `tempcomp` line with the option as `tempcomp-tau-HOST`, in place of
  the filter and its host package.
- [docs/design.md](docs/design.md): why chrony's `tempcomp` fed a raw
  sensor reading fails when the sensor is coarse or noisy, or out of
  step with the crystal; how the lag is found; a filter program to feed it
  instead; and a proposal for chrony to filter the reading itself.
- [docs/status.md](docs/status.md): the hosts, what is done, and what
  is next.
- [study](study): the scripts that measure how hosts' frequency
  follows their sensors, and [data](data): the readings they were run
  on.

## Point table

A point table rather than the `k0 k1 k2` quadratic, because real crystals
are not always quadratic: one test box's has a +3 ppm anomaly between 80.5 and
82 °C on the board sensor that no polynomial follows.

### Needs

- python3 with numpy
- chrony logging both, in `chrony.conf` or `conf.d`:

      log tracking tempcomp
      tempcomp /sys/class/thermal/thermal_zone0/temp 15 0 0 0 0

  A `tempcomp` line with zero coefficients logs the sensor without
  compensating.  An existing point table is fine too: under it
  tracking.log records what is left once it has compensated, so the fit
  adds tempcomp.log's compensation back to get the clock's own frequency.
- Some days of logs covering the temperatures the box sees.

### Use

`/var/log/chrony` is readable only by `_chrony`, so copy it first:

    sudo sh -c 'mkdir -p /tmp/chronylogs && cp -a /var/log/chrony/. /tmp/chronylogs/ && chown -R $SUDO_USER: /tmp/chronylogs'

Fit, checking against the last day held out:

    tools/chrony_tempcomp.py /tmp/chronylogs --holdout-days 1 \
        --extend-low 50000 --extend-high 90000 -o tempcomp.points

Install it, with a backup of `/etc/chrony` and rollback if chronyd fails:

    sudo tools/install_points.sh tempcomp.points

The report goes to stderr.  Bins flagged "frequency moves fast here" are
where a little sensor noise is worth a lot of ppm.

### Notes

- Temperatures are in the sensor's units (millidegrees for sysfs).
- Each point is `comp = fref - own(T)`, `own` the clock's own frequency.
  chrony gives the kernel `freq - comp` and logs `freq = own + comp`, so
  under the table the logged frequency sits at `fref` (default: the
  median).  chrony ignores any |comp| above 10 ppm.
- chrony interpolates linearly and extends the first and last segments, so
  pad the ends: `--extend-low` adds a quadratic guess through the coolest
  data and `--extend-high` holds the hottest value flat.  Both are guesses;
  refit once the logs cover those temperatures.
- chronyd exits on any comment or blank line in the points file, so
  the script never writes one and `install_points.sh` checks for them.
- `--source` picks which reference's tracking rows to trust (default
  `PPS`).  Rows while chrony followed a network source are much noisier.
- A board or CPU sensor beats an ambient one: on one test box the acpitz sensor
  predicted frequency to 0.018 ppm below the anomaly against 0.066 ppm for
  a TEMPer stick beside the box, with no lag to correct.

## License

GPL-3.0-or-later; see LICENSE.
