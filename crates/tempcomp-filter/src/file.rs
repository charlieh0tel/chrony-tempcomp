// SPDX-License-Identifier: GPL-3.0-or-later
//! Reading the sensor and replacing files whole.

use std::ffi::OsString;
use std::fs::{OpenOptions, read_to_string, remove_file, rename};
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use thiserror::Error;

#[derive(Debug, Error)]
pub(crate) enum FileError {
    #[error("cannot read {path}: {source}")]
    Read { path: PathBuf, source: io::Error },
    #[error("{path} holds no number: {text:?}")]
    NotANumber { path: PathBuf, text: String },
    #[error("cannot write {path}: {source}")]
    Write { path: PathBuf, source: io::Error },
}

/// The finite number a sensor's file holds.
pub(crate) fn read_number(path: &Path) -> Result<f64, FileError> {
    let text = read_to_string(path).map_err(|source| FileError::Read {
        path: path.into(),
        source,
    })?;
    text.trim()
        .parse()
        .ok()
        .filter(|number: &f64| number.is_finite())
        .ok_or_else(|| FileError::NotANumber {
            path: path.into(),
            text,
        })
}

/// Writes a reading for chronyd, to a tenth of the sensor's unit.
pub(crate) fn write_reading(path: &Path, reading: f64) -> Result<(), FileError> {
    replace(path, &format!("{reading:.1}\n"))
}

/// Replaces a file, so that a reader sees the old one or the new, never
/// part.
pub(crate) fn replace(path: &Path, text: &str) -> Result<(), FileError> {
    write_and_rename(path, text).map_err(|source| FileError::Write {
        path: path.into(),
        source,
    })
}

fn write_and_rename(path: &Path, text: &str) -> io::Result<()> {
    let mut name = OsString::from(path);
    name.push(".tmp");
    let temporary = PathBuf::from(name);
    // `off` runs as root in a directory chrony's user owns: made anew, the
    // file cannot be a link someone left there.
    match remove_file(&temporary) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => return Err(e),
        _ => {}
    }
    OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temporary)?
        .write_all(text.as_bytes())?;
    rename(&temporary, path)
}

#[cfg(test)]
mod tests {
    use super::{FileError, read_number, replace, write_reading};
    use std::fs::{read_to_string, write};
    use std::os::unix::fs::symlink;
    use tempfile::tempdir;

    #[test]
    fn a_sensor_s_number_is_read_and_anything_else_refused() {
        let directory = tempdir().unwrap();
        let path = directory.path().join("sensor");
        write(&path, "62800\n").unwrap();
        assert!((read_number(&path).unwrap() - 62_800.0).abs() < f64::EPSILON);
        for text in ["", "warm\n", "nan\n", "inf\n"] {
            write(&path, text).unwrap();
            assert!(matches!(
                read_number(&path),
                Err(FileError::NotANumber { .. })
            ));
        }
    }

    #[test]
    fn a_reading_is_written_to_a_tenth() {
        let directory = tempdir().unwrap();
        let path = directory.path().join("output");
        write_reading(&path, 62_800.06).unwrap();
        assert_eq!(read_to_string(&path).unwrap(), "62800.1\n");
    }

    #[test]
    fn a_link_left_in_the_way_is_not_followed() {
        let directory = tempdir().unwrap();
        let (path, target) = (
            directory.path().join("output"),
            directory.path().join("target"),
        );
        write(&target, "kept").unwrap();
        symlink(&target, directory.path().join("output.tmp")).unwrap();
        replace(&path, "new").unwrap();
        assert_eq!(read_to_string(&path).unwrap(), "new");
        assert_eq!(read_to_string(&target).unwrap(), "kept");
    }
}
