// SPDX-License-Identifier: GPL-3.0-or-later
//! The adaptive first-order filter.

use std::time::Duration;

/// The filter's time constants, and how far the fast lag stands from the
/// filtered value (the sensor's units) as the time constant goes from slow
/// to fast.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Shape {
    pub(crate) slow_tau: Duration,
    pub(crate) fast_tau: Duration,
    pub(crate) adapt_from: f64,
    pub(crate) adapt_to: f64,
}

/// The filter's two values, in the sensor's units.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Filter {
    /// What chronyd gets.
    pub(crate) value: f64,
    /// A lag of the fast time constant alone: how far it stands from `value`
    /// tells a moving temperature from a noisy one.
    pub(crate) fast: f64,
}

impl Filter {
    pub(crate) fn starting_at(reading: f64) -> Self {
        Self {
            value: reading,
            fast: reading,
        }
    }

    /// The filter moved toward a reading taken `elapsed` after the last.
    pub(crate) fn toward(self, reading: f64, elapsed: Duration, shape: &Shape) -> Self {
        let fast_gain = gain(elapsed, shape.fast_tau);
        let slow_gain = gain(elapsed, shape.slow_tau);
        let fast = self.fast + fast_gain * (reading - self.fast);
        let apart = (fast - self.value).abs();
        let quickness =
            ((apart - shape.adapt_from) / (shape.adapt_to - shape.adapt_from)).clamp(0.0, 1.0);
        let blended_gain = slow_gain + quickness * (fast_gain - slow_gain);
        Self {
            value: self.value + blended_gain * (reading - self.value),
            fast,
        }
    }
}

/// A first-order lag's share of the way to a reading after `elapsed`.
fn gain(elapsed: Duration, tau: Duration) -> f64 {
    -(-elapsed.div_duration_f64(tau)).exp_m1()
}

#[cfg(test)]
mod tests {
    use super::{Filter, Shape};
    use std::time::Duration;

    const SHAPE: Shape = Shape {
        slow_tau: Duration::from_secs(300),
        fast_tau: Duration::from_secs(60),
        adapt_from: 60.0,
        adapt_to: 220.0,
    };

    fn assert_near(actual: f64, expected: f64) {
        assert!(
            (actual - expected).abs() < 1e-6,
            "{actual} is not {expected}"
        );
    }

    #[test]
    fn near_the_fast_lag_it_is_the_slow_lag() {
        let next = Filter::starting_at(60_000.0).toward(60_050.0, Duration::from_secs(300), &SHAPE);
        assert_near(next.value, 60_000.0 + 50.0 * (1.0 - (-1.0_f64).exp()));
        assert_near(next.fast, 60_000.0 + 50.0 * (1.0 - (-5.0_f64).exp()));
    }

    #[test]
    fn far_from_the_fast_lag_it_is_the_fast_lag() {
        let next = Filter::starting_at(60_000.0).toward(61_000.0, Duration::from_secs(60), &SHAPE);
        assert_near(next.value, 60_000.0 + 1_000.0 * (1.0 - (-1.0_f64).exp()));
        assert_near(next.value, next.fast);
    }

    #[test]
    fn between_the_thresholds_it_is_between_the_lags_in_proportion() {
        let start = Filter {
            value: 60_000.0,
            fast: 60_140.0,
        };
        let next = start.toward(60_140.0, Duration::from_secs(5), &SHAPE);
        let slow = 1.0 - (-5.0_f64 / 300.0).exp();
        let fast = 1.0 - (-5.0_f64 / 60.0).exp();
        assert_near(next.value, 60_000.0 + 140.0 * (slow + fast) / 2.0);
    }

    #[test]
    fn a_fall_is_followed_as_a_rise_is() {
        let start = Filter::starting_at(60_000.0);
        let up = start.toward(60_500.0, Duration::from_secs(5), &SHAPE);
        let down = start.toward(59_500.0, Duration::from_secs(5), &SHAPE);
        assert_near(up.value - 60_000.0, 60_000.0 - down.value);
    }

    #[test]
    fn no_time_elapsed_moves_nothing() {
        let start = Filter::starting_at(60_000.0);
        assert_eq!(start.toward(70_000.0, Duration::ZERO, &SHAPE), start);
    }

    /// What the shell filter's (0.2.7) `adapt` printed for the same step.
    #[test]
    fn a_step_is_the_shell_filter_s() {
        let start = Filter {
            value: 62_800.0,
            fast: 62_950.0,
        };
        let next = start.toward(63_100.0, Duration::from_secs_f64(5.03), &SHAPE);
        assert_eq!(
            format!("{:.1} {:.1}", next.value, next.fast),
            "62817.2 62962.1"
        );
    }
}
