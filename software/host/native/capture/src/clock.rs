//! The clock of `time.perf_counter_ns` of Python: QueryPerformanceCounter in nanoseconds.

use std::sync::OnceLock;

use windows::Win32::System::Performance::{QueryPerformanceCounter, QueryPerformanceFrequency};

/// The rounding of CPython (`_PyTimeFraction_Mul`): down, with no loss for large numbers.
pub fn ticks_to_ns(ticks: i64, frequency: i64) -> i64 {
    (i128::from(ticks) * 1_000_000_000 / i128::from(frequency.max(1))) as i64
}

/// The time now. The two calls cannot fail since Windows XP.
pub fn now_ns() -> i64 {
    static FREQUENCY: OnceLock<i64> = OnceLock::new();
    let frequency = *FREQUENCY.get_or_init(|| {
        let mut value = 0;
        let _ = unsafe { QueryPerformanceFrequency(&mut value) };
        value
    });
    let mut ticks = 0;
    let _ = unsafe { QueryPerformanceCounter(&mut ticks) };
    ticks_to_ns(ticks, frequency)
}

/// A time of Media Foundation (units of 100 ns) in nanoseconds.
pub fn media_to_ns(time: i64) -> i64 {
    time.saturating_mul(100)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The calculation of CPython: the fraction without common factors, then the integer part and
    /// the remainder apart.
    fn cpython(ticks: i64, frequency: i64) -> i64 {
        fn gcd(a: i64, b: i64) -> i64 {
            if b == 0 {
                a
            } else {
                gcd(b, a % b)
            }
        }
        let g = gcd(1_000_000_000, frequency);
        let (mul, div) = (1_000_000_000 / g, frequency / g);
        ticks / div * mul + ticks % div * mul / div
    }

    #[test]
    fn the_conversion_is_the_one_of_cpython() {
        for frequency in [10_000_000, 3_579_545, 2_441_406, 24_000_000, 1_000_000_000, 1] {
            let mut ticks: i64 = 7;
            while ticks < 1 << 52 {
                if ticks / frequency < 4_000_000_000 {
                    assert_eq!(ticks_to_ns(ticks, frequency), cpython(ticks, frequency));
                }
                ticks = ticks * 3 + 1;
            }
        }
        assert_eq!(ticks_to_ns(12_345_678, 10_000_000), 1_234_567_800);
        assert_eq!(ticks_to_ns(2, 3), 666_666_666); // down
        assert_eq!(media_to_ns(3), 300);
    }

    #[test]
    fn the_clock_does_not_go_back() {
        let first = now_ns();
        assert!(first > 0 && now_ns() >= first);
    }
}
