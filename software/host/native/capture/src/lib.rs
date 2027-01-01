//! The edge between Python (`flopshot/cameras/capture_lib.py`, ctypes) and the reader of the
//! stream cameras (`reader.rs`, issue #603). Windows only: on other systems the library is empty.
//!
//! - A camera is a number (`table.rs`). Each function can come from each thread at the same time.
//! - A function returns a number that is not negative, or one of the values `ERROR_...`. A panic
//!   does not go into Python.
//! - ctypes releases the lock of Python during a call: a read that waits stops no other thread.
//!
//! **Increase `ABI` with each change of a function, of an argument or of a result.** Python does
//! not use a library with a number that it does not know.

#![cfg(windows)]

mod clock;
mod jpeg;
mod queue;
mod reader;
mod table;

use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::Arc;
use std::time::Duration;

use windows::core::HSTRING;

use queue::{Batch, Read};
use reader::{Camera, Control, Format, Input, OpenError};
use table::Table;

/// The version of this interface: `ABI` of `capture_lib.py`.
pub const ABI: u32 = 2;
/// The hash of the sources of this library (`sources_hash` of `flopshot/native_sources.py`).
/// `build_library.py` gives it to the compiler. It is empty after a `cargo build` without that
/// script: Python then does not use the library in a checkout.
const SOURCES: &str = match option_env!("FLOPSHOT_CAPTURE_SOURCES") {
    Some(hash) => hash,
    None => "",
};
/// A null pointer, or a value that is not possible.
pub const ERROR_ARGUMENT: i64 = -1;
pub const ERROR_PANIC: i64 = -2;
/// No open camera has this handle.
pub const ERROR_HANDLE: i64 = -3;
/// Windows reports an error: the HRESULT is in the output.
pub const ERROR_WINDOWS: i64 = -4;

/// The results of `flopshot_capture_read`.
pub const READ_TIMEOUT: i64 = 0;
pub const READ_FRAME: i64 = 1;
pub const READ_CLOSED: i64 = 2;
pub const READ_ENDED: i64 = 3;
pub const READ_TOO_LARGE: i64 = 4;

const FRAMES_MAX: u32 = 4096;
const DETAIL_BYTES: usize = 240;

static CAMERAS: Table<Camera> = Table::new();

#[repr(C)]
pub struct OpenReport {
    /// `reader::Stage`.
    pub stage: i32,
    pub hr: i32,
    /// UTF-8 with a zero at the end: the frame rates of the camera with the size, if it has a
    /// different rate only.
    pub detail: [u8; DETAIL_BYTES],
}

#[repr(C)]
pub struct FrameInfo {
    pub arrival_ns: i64,
    pub stamp_ns: i64,
    /// The size of the frame, also of one that is too large for the buffer.
    pub bytes: u64,
    pub discontinuity: i32,
    /// The error of the end of the stream.
    pub hr: i32,
}

#[repr(C)]
pub struct BatchInfo {
    /// The number of the frames in the buffers.
    pub count: u64,
    /// All the frames that the queue dropped, until the last frame of this batch.
    pub dropped: u64,
    /// The size of the next frame, if it is too large for the buffer.
    pub bytes: u64,
    /// The error of the end of the stream.
    pub hr: i32,
}

fn guarded(body: impl FnOnce() -> Result<i64, i64>) -> i64 {
    match catch_unwind(AssertUnwindSafe(body)) {
        Ok(Ok(status) | Err(status)) => status,
        Err(_) => ERROR_PANIC,
    }
}

/// The place for a result.
///
/// # Safety
/// `p` is null, or it is a place for a `T` that nothing else uses during the call.
unsafe fn place<'a, T>(p: *mut T) -> Result<&'a mut T, i64> {
    if p.is_null() || !p.is_aligned() {
        return Err(ERROR_ARGUMENT);
    }
    Ok(unsafe { &mut *p })
}

fn camera(handle: i64) -> Result<Arc<Camera>, i64> {
    CAMERAS.get(handle).ok_or(ERROR_HANDLE)
}

/// The version of the interface.
#[no_mangle]
pub extern "C" fn flopshot_capture_abi() -> u32 {
    ABI
}

/// Writes `SOURCES` (ASCII, no zero at the end) to `out`. Returns its length.
///
/// # Safety
/// `out` has `size` elements.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_sources(out: *mut u8, size: usize) -> i64 {
    guarded(|| {
        if out.is_null() || size < SOURCES.len() {
            return Err(ERROR_ARGUMENT);
        }
        unsafe { std::ptr::copy_nonoverlapping(SOURCES.as_ptr(), out, SOURCES.len()) };
        Ok(SOURCES.len() as i64)
    })
}

/// The clock of the arrival times in nanoseconds: the one of `time.perf_counter_ns`.
#[no_mangle]
pub extern "C" fn flopshot_capture_now() -> i64 {
    clock::now_ns()
}

/// Opens a camera and starts its stream. Returns the handle (1 or more).
///
/// `link`: the symbolic link (`length` UTF-16 units). `frames`: the size of the queue. `mmcss`: 1
/// gives the threads of the reader the class "Capture". Only the first frame shows that no other
/// program has the camera.
///
/// # Safety
/// `link` has `length` elements. `report` is a place for an `OpenReport`.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_open(
    link: *const u16,
    length: usize,
    width: u32,
    height: u32,
    rate: f64,
    frames: u32,
    mmcss: u32,
    report: *mut OpenReport,
) -> i64 {
    guarded(|| {
        let (link, format) =
            unsafe { source_arguments(link, length, width, height, rate, frames)? };
        let report = unsafe { place(report)? };
        let input = Input::Camera(&link);
        opened(
            Camera::open(input, format, frames as usize, mmcss != 0),
            report,
        )
    })
}

/// As `flopshot_capture_open`, with a video file (MJPG) in place of a camera. Only for the tests:
/// the complete path of the frames without a camera.
///
/// # Safety
/// As `flopshot_capture_open`.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_open_file(
    path: *const u16,
    length: usize,
    width: u32,
    height: u32,
    rate: f64,
    frames: u32,
    report: *mut OpenReport,
) -> i64 {
    guarded(|| {
        let (path, format) =
            unsafe { source_arguments(path, length, width, height, rate, frames)? };
        let report = unsafe { place(report)? };
        let input = Input::File(&path);
        opened(Camera::open(input, format, frames as usize, false), report)
    })
}

/// # Safety
/// `text` is null, or it has `length` elements.
unsafe fn source_arguments(
    text: *const u16,
    length: usize,
    width: u32,
    height: u32,
    rate: f64,
    frames: u32,
) -> Result<(HSTRING, Format), i64> {
    let good = !text.is_null()
        && text.is_aligned()
        && (1..=32_767).contains(&length)
        && width > 0
        && height > 0
        && rate.is_finite()
        && rate > 0.0
        && (1..=FRAMES_MAX).contains(&frames);
    if !good {
        return Err(ERROR_ARGUMENT);
    }
    let text = unsafe { std::slice::from_raw_parts(text, length) };
    let text = HSTRING::from_wide(text).map_err(|_| ERROR_ARGUMENT)?;
    Ok((
        text,
        Format {
            width,
            height,
            rate,
        },
    ))
}

fn opened(result: Result<Camera, OpenError>, report: &mut OpenReport) -> Result<i64, i64> {
    report.stage = 0;
    report.hr = 0;
    report.detail = [0; DETAIL_BYTES];
    match result {
        Ok(camera) => Ok(CAMERAS.add(Arc::new(camera))),
        Err(error) => {
            report.stage = error.stage as i32;
            report.hr = error.hr;
            let text = error.detail.as_bytes();
            let n = text.len().min(DETAIL_BYTES - 1);
            report.detail[..n].copy_from_slice(&text[..n]);
            Err(ERROR_WINDOWS)
        }
    }
}

/// The oldest frame of the queue: one of the values `READ_...`. Waits at most `limit_ms`.
///
/// # Safety
/// `info` is a place for a `FrameInfo`. `data` has `size` elements that nothing else uses.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_read(
    handle: i64,
    limit_ms: u32,
    info: *mut FrameInfo,
    data: *mut u8,
    size: usize,
) -> i64 {
    guarded(|| {
        let info = unsafe { place(info)? };
        if data.is_null() {
            return Err(ERROR_ARGUMENT);
        }
        let camera = camera(handle)?;
        let limit = Duration::from_millis(u64::from(limit_ms));
        Ok(match camera.queue().read(limit, size) {
            Read::Frame(frame) => {
                let n = frame.data.len(); // `size` at most
                unsafe { std::ptr::copy_nonoverlapping(frame.data.as_ptr(), data, n) };
                info.arrival_ns = frame.arrival_ns;
                info.stamp_ns = frame.stamp_ns;
                info.bytes = n as u64;
                info.discontinuity = i32::from(frame.discontinuity);
                info.hr = 0;
                READ_FRAME
            }
            Read::TooLarge(bytes) => {
                info.bytes = bytes as u64;
                READ_TOO_LARGE
            }
            Read::Timeout => READ_TIMEOUT,
            Read::Closed => READ_CLOSED,
            Read::Ended(hr) => {
                info.hr = hr;
                READ_ENDED
            }
        })
    })
}

/// All the frames that wait in the queue, the oldest first: one of the values `READ_...`. Waits at
/// most `limit_ms` for the first one, and after a wait also `gather_us` for a second one. `frames`
/// gets one `FrameInfo` for each frame, and `data` their bytes, one frame directly after the other.
/// The frames that have no place stay in the queue.
///
/// # Safety
/// `batch` is a place for a `BatchInfo`. `frames` has `most` elements and `data` has `size`
/// elements that nothing else uses.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_read_all(
    handle: i64,
    limit_ms: u32,
    gather_us: u32,
    batch: *mut BatchInfo,
    frames: *mut FrameInfo,
    most: usize,
    data: *mut u8,
    size: usize,
) -> i64 {
    guarded(|| {
        let batch = unsafe { place(batch)? };
        if frames.is_null() || !frames.is_aligned() || most == 0 || data.is_null() {
            return Err(ERROR_ARGUMENT);
        }
        let camera = camera(handle)?;
        let limit = Duration::from_millis(u64::from(limit_ms));
        let gather = Duration::from_micros(u64::from(gather_us));
        Ok(match camera.queue().read_all(limit, gather, size, most) {
            Batch::Frames(list, dropped) => {
                let mut start = 0; // the bytes of all the frames are `size` at most
                for (k, frame) in list.iter().enumerate() {
                    let n = frame.data.len();
                    unsafe {
                        std::ptr::copy_nonoverlapping(frame.data.as_ptr(), data.add(start), n);
                        frames.add(k).write(FrameInfo {
                            arrival_ns: frame.arrival_ns,
                            stamp_ns: frame.stamp_ns,
                            bytes: n as u64,
                            discontinuity: i32::from(frame.discontinuity),
                            hr: 0,
                        });
                    }
                    start += n;
                }
                batch.count = list.len() as u64;
                batch.dropped = dropped;
                READ_FRAME
            }
            Batch::TooLarge(bytes) => {
                batch.bytes = bytes as u64;
                READ_TOO_LARGE
            }
            Batch::Timeout => READ_TIMEOUT,
            Batch::Closed => READ_CLOSED,
            Batch::Ended(hr) => {
                batch.hr = hr;
                READ_ENDED
            }
        })
    })
}

/// Writes 3 numbers: the frames that came, the frames that the queue dropped, and the frames in the
/// queue.
///
/// # Safety
/// `out` is a place for 3 numbers.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_stats(handle: i64, out: *mut [u64; 3]) -> i64 {
    guarded(|| {
        let out = unsafe { place(out)? };
        let stats = camera(handle)?.queue().stats();
        *out = [stats.received, stats.dropped, stats.queued];
        Ok(0)
    })
}

fn status_of<T>(result: windows::core::Result<T>, hr: &mut i32) -> Result<T, i64> {
    *hr = 0;
    result.map_err(|e| {
        *hr = e.code().0;
        ERROR_WINDOWS
    })
}

/// Reads a control: `out` gets the value, the flags, the minimum, the maximum, the step, the
/// default and the possible flags. `control`: `Control::of`.
///
/// # Safety
/// `out` is a place for 7 numbers and `hr` for one.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_control_get(
    handle: i64,
    control: u32,
    out: *mut [i32; 7],
    hr: *mut i32,
) -> i64 {
    guarded(|| {
        let (out, hr) = unsafe { (place(out)?, place(hr)?) };
        let control = Control::of(control).ok_or(ERROR_ARGUMENT)?;
        *out = status_of(camera(handle)?.control(control), hr)?;
        Ok(0)
    })
}

/// Sets a control. `flags`: 1 is Auto, 2 is Manual.
///
/// # Safety
/// `hr` is a place for a number.
#[no_mangle]
pub unsafe extern "C" fn flopshot_capture_control_set(
    handle: i64,
    control: u32,
    value: i32,
    flags: i32,
    hr: *mut i32,
) -> i64 {
    guarded(|| {
        let hr = unsafe { place(hr)? };
        let control = Control::of(control).ok_or(ERROR_ARGUMENT)?;
        status_of(camera(handle)?.set_control(control, value, flags), hr)?;
        Ok(0)
    })
}

/// Stops the stream and releases the camera. A read that waits ends. 0: done. 1: the release goes
/// on after `limit_ms`. The handle is not good after this call.
#[no_mangle]
pub extern "C" fn flopshot_capture_close(handle: i64, limit_ms: u32) -> i64 {
    guarded(|| {
        let camera = CAMERAS.remove(handle).ok_or(ERROR_HANDLE)?;
        let done = camera.close(Duration::from_millis(u64::from(limit_ms)));
        Ok(i64::from(!done))
    })
}
