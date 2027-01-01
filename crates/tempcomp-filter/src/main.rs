// SPDX-License-Identifier: GPL-3.0-or-later
//! Reads a temperature sensor and writes it, filtered, for the `tempcomp`
//! line of chrony.conf to read (docs/design.md, phase 1).

mod config;
mod daemon;
mod file;
mod filter;
mod state;

use std::path::PathBuf;
use std::process::ExitCode;
use std::thread;
use std::time::Duration;

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use rustix::time::{ClockId, clock_gettime};
use sd_notify::NotifyState;

use crate::config::Settings;
use crate::daemon::Daemon;

#[derive(Debug, Parser)]
#[command(version, about)]
struct Arguments {
    /// The settings file.
    #[arg(long, default_value = "/etc/tempcomp-filter.toml")]
    config: PathBuf,
    #[command(subcommand)]
    command: Command,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// Filter until stopped.
    Run,
    /// Check the settings and read the sensor once.
    Check,
    /// Write the reading that gives no compensation.
    Off,
}

fn main() -> ExitCode {
    match command(&Arguments::parse()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("tempcomp-filter: {e:#}");
            ExitCode::FAILURE
        }
    }
}

fn command(arguments: &Arguments) -> Result<()> {
    let settings = Settings::load(&arguments.config)
        .with_context(|| arguments.config.display().to_string())?;
    match arguments.command {
        Command::Run => run(settings),
        Command::Check => {
            file::read_number(&settings.sensor)?;
            Ok(())
        }
        Command::Off => {
            file::write_reading(&settings.output, settings.off_reading)?;
            Ok(())
        }
    }
}

fn run(settings: Settings) -> Result<()> {
    let period = settings.period;
    let mut daemon = Daemon::start(settings, since_boot());
    sd_notify::notify(&[NotifyState::Ready]).context("cannot notify systemd")?;
    loop {
        daemon.update(since_boot());
        sd_notify::notify(&[NotifyState::Watchdog]).context("cannot notify systemd")?;
        thread::sleep(period);
    }
}

/// Time since boot, suspended time included: what the saved state's age is
/// told by.
fn since_boot() -> Duration {
    Duration::try_from(clock_gettime(ClockId::Boottime)).unwrap_or_default()
}
