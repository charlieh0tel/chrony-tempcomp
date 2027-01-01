// SPDX-License-Identifier: GPL-3.0-or-later
//! The filter's state, kept in /run across restarts.

use std::fs::read_to_string;
use std::io;
use std::path::{Path, PathBuf};
use std::time::Duration;

use serde::Deserialize;
use thiserror::Error;

use crate::file::{FileError, replace};
use crate::filter::Filter;

const VERSION: u32 = 1;

#[derive(Debug, Error)]
pub(crate) enum StateError {
    #[error("cannot read {path}: {source}")]
    Read { path: PathBuf, source: io::Error },
    #[error("{path} is not a state of version {VERSION} or before")]
    Unknown { path: PathBuf },
}

/// The filter, and the time since boot it was last moved at.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct State {
    pub(crate) filter: Filter,
    pub(crate) taken: Duration,
}

/// The file, version 1.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct File {
    version: u32,
    value: f64,
    fast: f64,
    /// Seconds since boot.
    taken: f64,
}

impl State {
    /// The saved state, if there is one, brought forward from any version.
    pub(crate) fn load(path: &Path) -> Result<Option<Self>, StateError> {
        let text = match read_to_string(path) {
            Ok(text) => text,
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
            Err(source) => {
                return Err(StateError::Read {
                    path: path.into(),
                    source,
                });
            }
        };
        from_current(&text)
            .or_else(|| from_shell(&text))
            .map(Some)
            .ok_or_else(|| StateError::Unknown { path: path.into() })
    }

    pub(crate) fn save(&self, path: &Path) -> Result<(), FileError> {
        let text = format!(
            "version = {VERSION}\nvalue = {:?}\nfast = {:?}\ntaken = {:?}\n",
            self.filter.value,
            self.filter.fast,
            self.taken.as_secs_f64()
        );
        replace(path, &text)
    }

    fn checked(value: f64, fast: f64, taken: f64) -> Option<Self> {
        (value.is_finite() && fast.is_finite()).then_some(())?;
        Some(Self {
            filter: Filter { value, fast },
            taken: Duration::try_from_secs_f64(taken).ok()?,
        })
    }
}

fn from_current(text: &str) -> Option<State> {
    let file: File = toml::from_str(text).ok()?;
    (file.version == VERSION).then_some(())?;
    State::checked(file.value, file.fast, file.taken)
}

/// The shell filter's (to 0.2.7): the value, the time and, from 0.2.6, the
/// fast lag, on one line.
fn from_shell(text: &str) -> Option<State> {
    let numbers = text
        .split_whitespace()
        .map(|word| word.parse().ok())
        .collect::<Option<Vec<f64>>>()?;
    match numbers[..] {
        [value, taken] => State::checked(value, value, taken),
        [value, taken, fast] => State::checked(value, fast, taken),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::{State, StateError};
    use crate::filter::Filter;
    use std::fs::write;
    use std::time::Duration;
    use tempfile::tempdir;

    const STATE: State = State {
        filter: Filter {
            value: 62_800.25,
            fast: 62_950.5,
        },
        taken: Duration::from_millis(1_234_560),
    };

    #[test]
    fn a_saved_state_loads_as_it_was() {
        let directory = tempdir().unwrap();
        let path = directory.path().join("state");
        assert_eq!(State::load(&path).unwrap(), None);
        STATE.save(&path).unwrap();
        assert_eq!(State::load(&path).unwrap(), Some(STATE));
    }

    #[test]
    fn the_shell_filter_s_state_is_brought_forward() {
        let directory = tempdir().unwrap();
        let path = directory.path().join("state");
        write(&path, "62800.25 1234.56 62950.5\n").unwrap();
        assert_eq!(State::load(&path).unwrap(), Some(STATE));
        write(&path, "62800.25 1234.56\n").unwrap();
        let without_fast = State {
            filter: Filter::starting_at(62_800.25),
            ..STATE
        };
        assert_eq!(State::load(&path).unwrap(), Some(without_fast));
    }

    #[test]
    fn anything_else_is_refused() {
        let directory = tempdir().unwrap();
        let path = directory.path().join("state");
        for text in [
            "",
            "62800",
            "a b c",
            "nan 1 2",
            "62800 -1 62800",
            "version = 2\nvalue = 1.0\nfast = 1.0\ntaken = 1.0\n",
        ] {
            write(&path, text).unwrap();
            assert!(
                matches!(State::load(&path), Err(StateError::Unknown { .. })),
                "{text:?}"
            );
        }
    }
}
