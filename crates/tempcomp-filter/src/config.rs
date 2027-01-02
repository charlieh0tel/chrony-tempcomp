// SPDX-License-Identifier: GPL-3.0-or-later
//! The settings file, typed and checked.

use std::fs::read_to_string;
use std::io;
use std::path::{Path, PathBuf};
use std::time::Duration;

use serde::Deserialize;
use thiserror::Error;

use crate::filter::Shape;

const DEFAULT_OUTPUT: &str = "/run/chrony/tempcomp-filter";
const DEFAULT_STATE: &str = "/run/tempcomp-filter/state";
const DEFAULT_PERIOD: f64 = 5.0;
const DEFAULT_SUMMARY_INTERVAL: f64 = 900.0;

#[derive(Debug, Error)]
pub(crate) enum ConfigError {
    #[error(transparent)]
    Read(#[from] io::Error),
    #[error(transparent)]
    Parse(#[from] toml::de::Error),
    #[error("{0} must be a positive number of seconds")]
    NotPositive(&'static str),
    #[error("{0} must be a finite number")]
    NotFinite(&'static str),
    #[error("fast_tau must not be over slow_tau")]
    FastOverSlow,
    #[error("adapt_from must be 0 or more and below adapt_to")]
    Thresholds,
}

/// The file as written.  Times are in seconds, readings in the sensor's own
/// units.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct File {
    sensor: PathBuf,
    off_reading: f64,
    slow_tau: f64,
    fast_tau: f64,
    adapt_from: f64,
    adapt_to: f64,
    #[serde(default = "default_output")]
    output: PathBuf,
    #[serde(default = "default_state")]
    state: PathBuf,
    #[serde(default = "default_period")]
    period: f64,
    #[serde(default = "default_summary_interval")]
    summary_interval: f64,
}

fn default_output() -> PathBuf {
    DEFAULT_OUTPUT.into()
}

fn default_state() -> PathBuf {
    DEFAULT_STATE.into()
}

fn default_period() -> f64 {
    DEFAULT_PERIOD
}

fn default_summary_interval() -> f64 {
    DEFAULT_SUMMARY_INTERVAL
}

/// The settings in force.
#[derive(Clone, Debug)]
pub(crate) struct Settings {
    pub(crate) sensor: PathBuf,
    /// Where chronyd reads the filtered value.
    pub(crate) output: PathBuf,
    /// The filter's state, kept across restarts.
    pub(crate) state: PathBuf,
    /// The reading the `tempcomp` line gives 0 at: no compensation.
    pub(crate) off_reading: f64,
    pub(crate) shape: Shape,
    /// Between readings.
    pub(crate) period: Duration,
    /// Between summaries in the log.
    pub(crate) summary_interval: Duration,
}

impl Settings {
    pub(crate) fn load(path: &Path) -> Result<Self, ConfigError> {
        Self::parse(&read_to_string(path)?)
    }

    fn parse(text: &str) -> Result<Self, ConfigError> {
        let file: File = toml::from_str(text)?;
        let slow_tau = seconds("slow_tau", file.slow_tau)?;
        let fast_tau = seconds("fast_tau", file.fast_tau)?;
        if fast_tau > slow_tau {
            return Err(ConfigError::FastOverSlow);
        }
        let adapt_from = finite("adapt_from", file.adapt_from)?;
        let adapt_to = finite("adapt_to", file.adapt_to)?;
        if adapt_from < 0.0 || adapt_from >= adapt_to {
            return Err(ConfigError::Thresholds);
        }
        Ok(Self {
            sensor: file.sensor,
            output: file.output,
            state: file.state,
            off_reading: finite("off_reading", file.off_reading)?,
            shape: Shape {
                slow_tau,
                fast_tau,
                adapt_from,
                adapt_to,
            },
            period: seconds("period", file.period)?,
            summary_interval: seconds("summary_interval", file.summary_interval)?,
        })
    }
}

fn seconds(name: &'static str, value: f64) -> Result<Duration, ConfigError> {
    Duration::try_from_secs_f64(value)
        .ok()
        .filter(|duration| !duration.is_zero())
        .ok_or(ConfigError::NotPositive(name))
}

fn finite(name: &'static str, value: f64) -> Result<f64, ConfigError> {
    if value.is_finite() {
        Ok(value)
    } else {
        Err(ConfigError::NotFinite(name))
    }
}

#[cfg(test)]
mod tests {
    use super::{ConfigError, Settings};
    use std::fs::read_dir;
    use std::path::Path;
    use std::time::Duration;

    const APU_0: &str = "\
sensor = \"/sys/temp1_input\"
off_reading = 63223
slow_tau = 300
fast_tau = 60
adapt_from = 60
adapt_to = 220
";

    fn with(key: &str, value: &str) -> Result<Settings, ConfigError> {
        let kept = APU_0
            .lines()
            .filter(|line| !line.starts_with(key))
            .collect::<Vec<_>>()
            .join("\n");
        Settings::parse(&format!("{kept}\n{key} = {value}\n"))
    }

    #[test]
    fn a_host_s_settings_take_the_rest_from_the_defaults() {
        let settings = Settings::parse(APU_0).unwrap();
        assert_eq!(settings.shape.slow_tau, Duration::from_secs(300));
        assert_eq!(settings.shape.fast_tau, Duration::from_secs(60));
        assert_eq!(settings.period, Duration::from_secs(5));
        assert_eq!(settings.summary_interval, Duration::from_secs(900));
        assert_eq!(settings.output, Path::new("/run/chrony/tempcomp-filter"));
    }

    #[test]
    fn the_settings_shipped_are_good() {
        let tools = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tools");
        let hosts = read_dir(tools.join("hosts"))
            .unwrap()
            .map(|host| host.unwrap().path().join("tempcomp-filter.toml"));
        for path in hosts.chain([tools.join("tempcomp-filter.example.toml")]) {
            if let Err(e) = Settings::load(&path) {
                panic!("{}: {e}", path.display());
            }
        }
    }

    #[test]
    fn a_missing_or_unknown_setting_is_refused() {
        let missing = APU_0.replace("slow_tau = 300\n", "");
        assert!(matches!(
            Settings::parse(&missing),
            Err(ConfigError::Parse(_))
        ));
        assert!(matches!(with("tau", "180"), Err(ConfigError::Parse(_))));
    }

    #[test]
    fn a_time_must_be_positive() {
        for value in ["0", "-5", "nan", "inf"] {
            for key in ["slow_tau", "fast_tau", "period", "summary_interval"] {
                assert!(
                    matches!(with(key, value), Err(ConfigError::NotPositive(name)) if name == key),
                    "{key} = {value}"
                );
            }
        }
    }

    #[test]
    fn a_reading_must_be_finite() {
        for key in ["off_reading", "adapt_from", "adapt_to"] {
            assert!(matches!(with(key, "nan"), Err(ConfigError::NotFinite(name)) if name == key));
        }
    }

    #[test]
    fn the_fast_time_constant_may_equal_the_slow_but_not_pass_it() {
        assert!(with("fast_tau", "300").is_ok());
        assert!(matches!(
            with("fast_tau", "301"),
            Err(ConfigError::FastOverSlow)
        ));
    }

    #[test]
    fn the_thresholds_must_rise_from_zero_or_more() {
        for value in ["220", "500", "-1"] {
            assert!(matches!(
                with("adapt_from", value),
                Err(ConfigError::Thresholds)
            ));
        }
        assert!(with("adapt_from", "0").is_ok());
    }
}
