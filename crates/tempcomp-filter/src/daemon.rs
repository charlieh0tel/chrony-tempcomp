// SPDX-License-Identifier: GPL-3.0-or-later
//! The loop's body: a reading taken, filtered, written and accounted for.

use std::fmt::Display;
use std::time::Duration;

use crate::config::Settings;
use crate::file::{read_number, write_reading};
use crate::filter::Filter;
use crate::state::State;

/// After a gap of this many slow time constants the saved value says nothing:
/// the filter starts again from the reading.
const GAP_TAUS: u32 = 10;

#[derive(Debug)]
pub(crate) struct Daemon {
    settings: Settings,
    state: Option<State>,
    sensor: Health,
    output: Health,
    saving: Health,
    summary: Summary,
}

/// Something that can fail, logged when it starts to and when it stops, not
/// every time between.
#[derive(Debug, Default)]
struct Health {
    failing_since: Option<Duration>,
}

/// What the log's next summary says.
#[derive(Debug)]
struct Summary {
    since: Duration,
    failed: u32,
    readings: u32,
    /// The sensor's lowest, highest and last reading.
    range: Option<(f64, f64, f64)>,
}

impl Daemon {
    pub(crate) fn start(settings: Settings, now: Duration) -> Self {
        // A state from the future is from another boot.
        let state = State::load(&settings.state)
            .unwrap_or_else(|e| {
                log(format_args!("{e}; starting without it"));
                None
            })
            .filter(|state| state.taken <= now);
        let shape = settings.shape;
        log(format_args!(
            "start: {}, tau {} s, {} s as the sensor moves ({} to {} apart); from {}",
            settings.sensor.display(),
            shape.slow_tau.as_secs_f64(),
            shape.fast_tau.as_secs_f64(),
            shape.adapt_from,
            shape.adapt_to,
            state.map_or("the first reading".into(), |state| format!(
                "{:.1}",
                state.filter.value
            )),
        ));
        Self {
            settings,
            state,
            sensor: Health::default(),
            output: Health::default(),
            saving: Health::default(),
            summary: Summary::starting(now),
        }
    }

    /// Takes a reading `now`, as time since boot.  A failure is logged and
    /// the next reading tries again; chronyd keeps its last compensation.
    pub(crate) fn update(&mut self, now: Duration) {
        match read_number(&self.settings.sensor) {
            Ok(reading) => {
                self.sensor.passed("the sensor", now);
                self.summary.count(reading);
                self.take(reading, now);
            }
            Err(e) => {
                self.sensor.failed(&e, now);
                self.summary.failed += 1;
            }
        }
        if now.saturating_sub(self.summary.since) >= self.settings.summary_interval {
            self.summary.log(now, self.state);
            self.summary = Summary::starting(now);
        }
    }

    fn take(&mut self, reading: f64, now: Duration) {
        let state = State {
            filter: self.filtered(reading, now),
            taken: now,
        };
        self.state = Some(state);
        // chrony's runtime directory goes while chrony is stopped.
        match write_reading(&self.settings.output, state.filter.value) {
            Ok(()) => self.output.passed("the output", now),
            Err(e) => self.output.failed(&e, now),
        }
        match state.save(&self.settings.state) {
            Ok(()) => self.saving.passed("the state", now),
            Err(e) => self.saving.failed(&e, now),
        }
    }

    fn filtered(&self, reading: f64, now: Duration) -> Filter {
        let Some(state) = self.state else {
            return Filter::starting_at(reading);
        };
        let shape = &self.settings.shape;
        let elapsed = now.saturating_sub(state.taken);
        if elapsed > shape.slow_tau * GAP_TAUS {
            log(format_args!(
                "starting again from the reading, {reading}, after {:.0} s",
                elapsed.as_secs_f64()
            ));
            return Filter::starting_at(reading);
        }
        state.filter.toward(reading, elapsed, shape)
    }
}

impl Health {
    fn failed(&mut self, error: &impl Display, now: Duration) {
        if self.failing_since.is_none() {
            log(format_args!("{error}; retrying"));
            self.failing_since = Some(now);
        }
    }

    fn passed(&mut self, what: &str, now: Duration) {
        if let Some(since) = self.failing_since.take() {
            log(format_args!(
                "{what} is back after {:.0} s",
                now.saturating_sub(since).as_secs_f64()
            ));
        }
    }
}

impl Summary {
    fn starting(since: Duration) -> Self {
        Self {
            since,
            failed: 0,
            readings: 0,
            range: None,
        }
    }

    fn count(&mut self, reading: f64) {
        self.readings += 1;
        let (low, high, _) = self.range.unwrap_or((reading, reading, reading));
        self.range = Some((low.min(reading), high.max(reading), reading));
    }

    fn log(&self, now: Duration, state: Option<State>) {
        let range = self.range.map_or("none".into(), |(low, high, last)| {
            format!("{low} to {high}, last {last}")
        });
        let value = state.map_or("none".into(), |state| format!("{:.1}", state.filter.value));
        log(format_args!(
            "last {:.0} s: {} readings, {} failed; sensor {range}; filtered {value}",
            now.saturating_sub(self.since).as_secs_f64(),
            self.readings,
            self.failed,
        ));
    }
}

fn log(message: impl Display) {
    eprintln!("tempcomp-filter: {message}");
}

#[cfg(test)]
mod tests {
    use super::Daemon;
    use crate::config::Settings;
    use crate::filter::Shape;
    use std::fs::{create_dir, read_to_string, remove_dir_all, remove_file, write};
    use std::path::Path;
    use std::time::Duration;
    use tempfile::{TempDir, tempdir};

    /// A sensor, and chrony's runtime directory, in a directory of their own.
    struct Host {
        directory: TempDir,
        settings: Settings,
    }

    impl Host {
        fn reading(reading: &str) -> Self {
            let directory = tempdir().unwrap();
            let at = |name: &str| directory.path().join(name);
            create_dir(at("chrony")).unwrap();
            let settings = Settings {
                sensor: at("sensor"),
                output: at("chrony/output"),
                state: at("state"),
                off_reading: 63_223.0,
                shape: Shape {
                    slow_tau: Duration::from_secs(300),
                    fast_tau: Duration::from_secs(60),
                    adapt_from: 60.0,
                    adapt_to: 220.0,
                },
                period: Duration::from_secs(5),
                summary_interval: Duration::from_secs(900),
            };
            let host = Self {
                directory,
                settings,
            };
            host.set(reading);
            host
        }

        fn set(&self, reading: &str) {
            write(&self.settings.sensor, reading).unwrap();
        }

        fn start(&self, now: u64) -> Daemon {
            Daemon::start(self.settings.clone(), Duration::from_secs(now))
        }

        fn output(&self) -> f64 {
            read_to_string(&self.settings.output)
                .unwrap()
                .trim()
                .parse()
                .unwrap()
        }

        fn chrony(&self) -> &Path {
            self.settings.output.parent().unwrap()
        }
    }

    fn update(daemon: &mut Daemon, now: u64) {
        daemon.update(Duration::from_secs(now));
    }

    #[test]
    fn it_starts_from_the_reading_and_follows_a_jump() {
        let host = Host::reading("60000\n");
        let mut daemon = host.start(100);
        update(&mut daemon, 100);
        assert!((host.output() - 60_000.0).abs() < 0.05);
        host.set("61000\n");
        update(&mut daemon, 160);
        assert!((host.output() - 60_632.1).abs() < 0.05);
    }

    #[test]
    fn a_restart_carries_on() {
        let host = Host::reading("60000\n");
        update(&mut host.start(100), 100);
        host.set("60050\n");
        update(&mut host.start(103), 105);
        assert!((host.output() - 60_000.8).abs() < 0.05);
    }

    #[test]
    fn a_long_gap_or_another_boot_starts_from_the_reading() {
        for later in [3_101, 50] {
            let host = Host::reading("60000\n");
            update(&mut host.start(100), 100);
            host.set("60050\n");
            update(&mut host.start(later), later);
            assert!((host.output() - 60_050.0).abs() < 0.05, "at {later}");
        }
    }

    #[test]
    fn a_sensor_that_goes_leaves_the_last_value_and_counts_the_gap() {
        let host = Host::reading("60000\n");
        let mut daemon = host.start(100);
        update(&mut daemon, 100);
        remove_file(&host.settings.sensor).unwrap();
        update(&mut daemon, 130);
        assert_eq!(daemon.summary.failed, 1);
        assert!((host.output() - 60_000.0).abs() < 0.05);
        host.set("61000\n");
        update(&mut daemon, 160);
        assert!((host.output() - 60_632.1).abs() < 0.05);
        assert!(daemon.sensor.failing_since.is_none());
    }

    #[test]
    fn an_output_that_goes_is_written_again_when_it_is_back() {
        let host = Host::reading("60000\n");
        let mut daemon = host.start(100);
        remove_dir_all(host.chrony()).unwrap();
        update(&mut daemon, 100);
        update(&mut daemon, 105);
        assert_eq!(daemon.output.failing_since, Some(Duration::from_secs(100)));
        create_dir(host.chrony()).unwrap();
        update(&mut daemon, 110);
        assert!(daemon.output.failing_since.is_none());
        assert!((host.output() - 60_000.0).abs() < 0.05);
    }

    #[test]
    fn a_bad_state_is_left_out() {
        let host = Host::reading("60000\n");
        write(&host.settings.state, "garbage").unwrap();
        update(&mut host.start(100), 100);
        assert!((host.output() - 60_000.0).abs() < 0.05);
        assert!(host.directory.path().join("state").exists());
    }

    #[test]
    fn a_summary_starts_the_next_one_s_counts() {
        let host = Host::reading("60000\n");
        let mut daemon = host.start(100);
        update(&mut daemon, 100);
        host.set("60100\n");
        update(&mut daemon, 105);
        assert_eq!(daemon.summary.readings, 2);
        assert_eq!(daemon.summary.range, Some((60_000.0, 60_100.0, 60_100.0)));
        update(&mut daemon, 1_000);
        assert_eq!(daemon.summary.readings, 0);
        assert_eq!(daemon.summary.since, Duration::from_secs(1_000));
    }
}
