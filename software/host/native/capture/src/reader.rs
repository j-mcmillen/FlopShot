//! One camera: an asynchronous source reader of Media Foundation (`IMFSourceReader`).
//!
//! - The callback takes the time, asks for the next sample, and copies the JPEG bytes to the queue
//!   (`queue.rs`). It does not wait for Python and it decodes nothing.
//! - **The stop** (`close`): no new request, wait for the callbacks that run, `Flush`, wait for
//!   `OnFlush`, release the reader, `Shutdown` of the source. A read without a callback can wait
//!   forever at the stop (measured, issue #603). If the camera sends no frames, the release needs
//!   4.3 s. The steps run in a thread of their own: the caller waits only for a limited time.
//! - **Check the stop with a camera after each change of `stop` or `Source`.** The tests use a video
//!   file, and they stay green without three of its steps: the wait for the callbacks (`wait_idle`),
//!   `Flush` with the wait for `OnFlush`, and the `Shutdown` of the source. The check: `python -m
//!   flopshot.cameras.capture_check` (README of the app), and an unplugged camera.
//! - **No lock is held during a call to Media Foundation**, because it can call the callback.
//! - A callback that comes late finds a closed queue and no reader. The reference counts of COM and
//!   `Arc` keep its data.
//!
//! The objects of Media Foundation are free-threaded: `Free` tells it to the compiler.

use std::ffi::c_void;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::{Arc, Mutex, PoisonError};
use std::thread;
use std::time::Duration;

use windows::core::{implement, w, IUnknown, Interface, Result, HRESULT, HSTRING, PCWSTR};
use windows::Win32::Foundation::E_FAIL;
use windows::Win32::Media::DirectShow::{IAMCameraControl, IAMVideoProcAmp};
use windows::Win32::Media::MediaFoundation::*;
use windows::Win32::System::Com::{
    CoDecrementMTAUsage, CoIncrementMTAUsage, CoInitializeEx, CoUninitialize, COINIT_MULTITHREADED,
    CO_MTA_USAGE_COOKIE,
};

use crate::clock;
use crate::jpeg;
use crate::queue::{Frame, Outcome, Queue, Signal};

const STREAM: u32 = MF_SOURCE_READER_FIRST_VIDEO_STREAM.0 as u32;
const ALL_STREAMS: u32 = MF_SOURCE_READER_ALL_STREAMS.0 as u32;
/// The limits of the parts of the stop. The two waits are usually less than 20 ms.
const IDLE_LIMIT: Duration = Duration::from_secs(1);
const FLUSH_LIMIT: Duration = Duration::from_secs(2);
/// The largest difference of the frame rate, relative: the rate is a fraction of whole numbers.
/// 119.88 is not 120.
const RATE_TOLERANCE: f64 = 5e-4;

/// The place where an open failed.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(i32)]
pub enum Stage {
    /// Media Foundation does not start.
    System = 1,
    /// The source: for example no camera has this link.
    Source = 2,
    Reader = 3,
    /// The camera has no MJPG type with this size and this rate.
    Format = 4,
    /// The request for the first sample.
    Start = 5,
}

#[derive(Debug)]
pub struct OpenError {
    pub stage: Stage,
    pub hr: i32,
    pub detail: String,
}

type Opened<T> = std::result::Result<T, OpenError>;

trait At<T> {
    fn at(self, stage: Stage) -> Opened<T>;
}

impl<T> At<T> for Result<T> {
    fn at(self, stage: Stage) -> Opened<T> {
        self.map_err(|e| OpenError {
            stage,
            hr: e.code().0,
            detail: String::new(),
        })
    }
}

/// An object of Media Foundation in a different thread.
struct Free<T>(T);
// SAFETY: the source reader and the media sources are free-threaded objects of the MTA.
unsafe impl<T> Send for Free<T> {}

/// COM for the time of one call in the thread of the caller. In a thread with an apartment
/// (STA), the call uses that one.
struct ComThread(bool);

impl ComThread {
    fn new() -> Self {
        Self(unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) }.is_ok())
    }
}

impl Drop for ComThread {
    fn drop(&mut self) {
        if self.0 {
            unsafe { CoUninitialize() };
        }
    }
}

/// Keeps the MTA while a camera is open, also when no thread of Python is in a call.
struct Mta(CO_MTA_USAGE_COOKIE);

impl Mta {
    fn new() -> Result<Self> {
        unsafe { CoIncrementMTAUsage() }.map(Self)
    }
}

impl Drop for Mta {
    fn drop(&mut self) {
        let _ = unsafe { CoDecrementMTAUsage(self.0) };
    }
}

/// `MFStartup`, which counts the calls.
struct Startup;

impl Startup {
    fn new() -> Result<Self> {
        unsafe { MFStartup(MF_VERSION, MFSTARTUP_FULL) }.map(|()| Self)
    }
}

impl Drop for Startup {
    fn drop(&mut self) {
        let _ = unsafe { MFShutdown() };
    }
}

/// The media source. The application must shut it down, also after an error.
struct Source(IMFMediaSource);

impl Drop for Source {
    fn drop(&mut self) {
        // After the release of the reader, the source is already shut down (0xC00D3E85): correct.
        let _ = unsafe { self.0.Shutdown() };
    }
}

/// The parts of an open camera. The sequence of the fields is the sequence of the release.
struct Parts {
    reader: IMFSourceReader,
    source: Source,
    _startup: Startup,
    _mta: Mta,
}

/// The data of the callback and of the reads.
struct Shared {
    queue: Queue,
    /// None before the start and after the stop. (The reader holds the callback: this is a circle
    /// until the stop.)
    reader: Mutex<Option<Free<IMFSourceReader>>>,
    flushed: Signal,
}

impl Shared {
    fn reader(&self) -> Option<IMFSourceReader> {
        let reader = self.reader.lock().unwrap_or_else(PoisonError::into_inner);
        reader.as_ref().map(|r| r.0.clone())
    }

    fn set_reader(&self, reader: Option<IMFSourceReader>) {
        let mut place = self.reader.lock().unwrap_or_else(PoisonError::into_inner);
        let old = std::mem::replace(&mut *place, reader.map(Free));
        drop(place); // the release of the old one is not under the lock
        drop(old);
    }

    fn sample(
        &self,
        arrival_ns: i64,
        hr: HRESULT,
        flags: u32,
        time: i64,
        data: Option<&IMFSample>,
    ) {
        let turn = self.queue.begin();
        let mut end = end_of_stream(hr, flags);
        // First the request: the camera has a place for the next frame during the copy.
        if turn.open && end.is_none() {
            if let Some(reader) = self.reader() {
                end = request(&reader).err().map(|e| e.code().0);
            }
        }
        let mut outcome = Outcome {
            end,
            ..Outcome::default()
        };
        // No data and the flag MF_SOURCE_READERF_STREAMTICK (at each start): no frame.
        if let Some(sample) = data {
            match copy(sample) {
                Ok((data, discontinuity)) if !data.is_empty() => {
                    outcome.frame = Some(Frame {
                        data,
                        arrival_ns,
                        stamp_ns: clock::media_to_ns(time),
                        discontinuity,
                    });
                }
                _ => outcome.gap = true,
            }
        }
        turn.finish(outcome);
    }
}

fn request(reader: &IMFSourceReader) -> Result<()> {
    unsafe { reader.ReadSample(STREAM, 0, None, None, None, None) }
}

/// The HRESULT of the end, if this callback tells that the stream ended.
fn end_of_stream(hr: HRESULT, flags: u32) -> Option<i32> {
    let has = |flag: MF_SOURCE_READER_FLAG| flags & flag.0 as u32 != 0;
    if hr.is_err() {
        Some(hr.0)
    } else if has(MF_SOURCE_READERF_ERROR) {
        Some(E_FAIL.0)
    } else if has(MF_SOURCE_READERF_ENDOFSTREAM) {
        Some(MF_E_END_OF_STREAM.0)
    } else if has(MF_SOURCE_READERF_NATIVEMEDIATYPECHANGED)
        || has(MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED)
    {
        Some(MF_E_INVALIDMEDIATYPE.0) // never a different size or rate without an error
    } else {
        None
    }
}

/// The error of an event that ends the stream.
#[allow(non_upper_case_globals)] // the names of Windows
fn error_of_event(kind: MF_EVENT_TYPE) -> Option<HRESULT> {
    match kind {
        MEError => Some(E_FAIL),
        MEVideoCaptureDeviceRemoved => Some(MF_E_VIDEO_RECORDING_DEVICE_INVALIDATED),
        MEVideoCaptureDevicePreempted => Some(MF_E_VIDEO_RECORDING_DEVICE_PREEMPTED),
        _ => None,
    }
}

/// The JPEG bytes, and if Windows lost frames before them.
fn copy(sample: &IMFSample) -> Result<(Vec<u8>, bool)> {
    unsafe {
        let lost = sample.GetUINT32(&MFSampleExtension_Discontinuity);
        let buffer = sample.ConvertToContiguousBuffer()?;
        let (mut start, mut size) = (std::ptr::null_mut(), 0);
        buffer.Lock(&mut start, None, Some(&mut size))?;
        let data = if start.is_null() {
            Vec::new()
        } else {
            jpeg::trimmed(std::slice::from_raw_parts(start, size as usize)).to_vec()
        };
        let _ = buffer.Unlock();
        Ok((data, lost.is_ok_and(|v| v != 0)))
    }
}

/// A panic must not go into Media Foundation.
fn guarded(body: impl FnOnce()) {
    let _ = catch_unwind(AssertUnwindSafe(body));
}

#[implement(IMFSourceReaderCallback)]
struct Callback(Arc<Shared>);

impl IMFSourceReaderCallback_Impl for Callback_Impl {
    fn OnReadSample(
        &self,
        hr: HRESULT,
        _stream: u32,
        flags: u32,
        time: i64,
        sample: Option<&IMFSample>,
    ) -> Result<()> {
        let arrival_ns = clock::now_ns();
        guarded(|| self.0.sample(arrival_ns, hr, flags, time, sample));
        Ok(())
    }

    fn OnFlush(&self, _stream: u32) -> Result<()> {
        guarded(|| self.0.flushed.set());
        Ok(())
    }

    /// The events that the reader gives. The library does not ask the source for its events: the
    /// reader does that, and an event goes to only one of the two.
    fn OnEvent(&self, _stream: u32, event: Option<&IMFMediaEvent>) -> Result<()> {
        guarded(|| {
            let kind = event.and_then(|e| unsafe { e.GetType() }.ok()).unwrap_or(0);
            let status = event.and_then(|e| unsafe { e.GetStatus() }.ok());
            let Some(usual) = error_of_event(MF_EVENT_TYPE(kind as i32)) else {
                return;
            };
            self.0.queue.end(status.filter(|s| s.is_err()).unwrap_or(usual).0);
        });
        Ok(())
    }
}

fn attributes(size: u32) -> Result<IMFAttributes> {
    let mut made = None;
    unsafe { MFCreateAttributes(&mut made, size) }?;
    made.ok_or_else(|| E_FAIL.into())
}

fn source_of_camera(link: &HSTRING) -> Result<IMFMediaSource> {
    let wanted = attributes(2)?;
    unsafe {
        wanted.SetGUID(
            &MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE,
            &MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID,
        )?;
        wanted.SetString(
            &MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_SYMBOLIC_LINK,
            link,
        )?;
        MFCreateDeviceSource(&wanted)
    }
}

/// A camera, or a video file (only for the tests).
#[derive(Debug, Clone, Copy)]
pub enum Input<'a> {
    Camera(&'a HSTRING),
    File(&'a HSTRING),
}

fn make_source(input: Input) -> Result<IMFMediaSource> {
    match input {
        Input::Camera(link) => source_of_camera(link),
        Input::File(path) => source_of_file(path),
    }
}

/// `IMFSourceResolver::CreateObjectFromURL`. The crate `windows` has this method only with the
/// feature of the Windows shell, which makes the build much longer. This reads the function from
/// the table of the object. (`MFCreateSourceReaderFromURL` is not an alternative: with it, each
/// open and close kept about 14 handles.)
fn source_of_file(path: &HSTRING) -> Result<IMFMediaSource> {
    type Create = unsafe extern "system" fn(
        *mut c_void,
        PCWSTR,
        u32,
        *mut c_void,
        *mut MF_OBJECT_TYPE,
        *mut *mut c_void,
    ) -> HRESULT;
    let mut kind = MF_OBJECT_TYPE::default();
    let mut made = std::ptr::null_mut();
    let flags = MF_RESOLUTION_MEDIASOURCE.0 as u32;
    unsafe {
        let resolver = MFCreateSourceResolver()?;
        let table = *(resolver.as_raw() as *const *const Create);
        let create = *table.add(3); // after the three functions of IUnknown
        create(
            resolver.as_raw(),
            PCWSTR(path.as_ptr()),
            flags,
            std::ptr::null_mut(),
            &mut kind,
            &mut made,
        )
        .ok()?;
        IUnknown::from_raw(made).cast()
    }
}

/// What a source must give.
#[derive(Debug, Clone, Copy)]
pub struct Format {
    pub width: u32,
    pub height: u32,
    pub rate: f64,
}

/// The native MJPG type with this size and this rate.
fn native_type(reader: &IMFSourceReader, format: Format) -> Opened<IMFMediaType> {
    let mut rates = Vec::new();
    let mut index = 0;
    let last = loop {
        let kind = match unsafe { reader.GetNativeMediaType(STREAM, index) } {
            Ok(kind) => kind,
            Err(e) => break e.code(),
        };
        index += 1;
        let (subtype, size, rate) = unsafe {
            (
                kind.GetGUID(&MF_MT_SUBTYPE).unwrap_or_default(),
                kind.GetUINT64(&MF_MT_FRAME_SIZE).unwrap_or(0),
                kind.GetUINT64(&MF_MT_FRAME_RATE).unwrap_or(0),
            )
        };
        let wanted = u64::from(format.width) << 32 | u64::from(format.height);
        if subtype != MFVideoFormat_MJPG || size != wanted {
            continue;
        }
        let rate = (rate >> 32) as f64 / (rate & 0xFFFF_FFFF).max(1) as f64;
        if (rate - format.rate).abs() <= format.rate * RATE_TOLERANCE {
            return Ok(kind);
        }
        rates.push(format!("{rate:.3}"));
    };
    let normal = last == MF_E_NO_MORE_TYPES;
    Err(OpenError {
        stage: Stage::Format,
        hr: if normal { MF_E_INVALIDMEDIATYPE.0 } else { last.0 },
        detail: rates.join(", "),
    })
}

/// The camera control (`IAMCameraControl`, `IAMVideoProcAmp`) and its property number.
#[derive(Debug, Clone, Copy)]
pub enum Control {
    Camera(i32),
    Picture(i32),
}

impl Control {
    /// The sequence of `CONTROL_NAMES` in `capture_source.py`: exposure, focus, gain, brightness.
    pub fn of(number: u32) -> Option<Self> {
        [
            Self::Camera(4),
            Self::Camera(6),
            Self::Picture(9),
            Self::Picture(0),
        ]
        .get(number as usize)
        .copied()
    }
}

pub struct Camera {
    shared: Arc<Shared>,
    parts: Mutex<Option<Free<Parts>>>,
}

impl Camera {
    /// `mmcss`: the threads of the reader have the class "Capture" of the scheduler service.
    pub fn open(input: Input, format: Format, frames: usize, mmcss: bool) -> Opened<Self> {
        let _com = ComThread::new();
        // At an error, the end of this function releases the objects in the reverse sequence.
        let mta = Mta::new().at(Stage::System)?;
        let startup = Startup::new().at(Stage::System)?;
        let shared = Arc::new(Shared {
            queue: Queue::new(frames),
            reader: Mutex::new(None),
            flushed: Signal::default(),
        });
        let source = Source(make_source(input).at(Stage::Source)?);
        let reader = make_reader(&source.0, &shared, mmcss).at(Stage::Reader)?;
        let kind = native_type(&reader, format)?;
        unsafe { reader.SetCurrentMediaType(STREAM, None, &kind) }.at(Stage::Format)?;
        shared.set_reader(Some(reader.clone()));
        let first = request(&reader);
        let camera = Self {
            shared,
            parts: Mutex::new(Some(Free(Parts {
                reader,
                source,
                _startup: startup,
                _mta: mta,
            }))),
        };
        if first.is_err() {
            camera.close(FLUSH_LIMIT);
        }
        first.at(Stage::Start)?;
        Ok(camera)
    }

    pub fn queue(&self) -> &Queue {
        &self.shared.queue
    }

    /// Stop the stream and release the camera. False: the release goes on in its thread after
    /// `limit`. Only the first call does something.
    pub fn close(&self, limit: Duration) -> bool {
        self.shared.queue.close(); // each read ends
        let mut place = self.parts.lock().unwrap_or_else(PoisonError::into_inner);
        let parts = place.take();
        drop(place);
        let Some(parts) = parts else { return true };
        let shared = Arc::clone(&self.shared);
        let done = Arc::new(Signal::default());
        let told = Arc::clone(&done);
        let made = thread::Builder::new()
            .name("flopshot-capture-close".into())
            .spawn(move || {
                guarded(|| stop(&shared, parts));
                told.set();
            });
        // With no thread, the closure is dropped here: this releases the parts without a flush.
        made.is_err() || done.wait(limit)
    }

    fn source(&self) -> Result<IMFMediaSource> {
        let parts = self.parts.lock().unwrap_or_else(PoisonError::into_inner);
        let source = parts.as_ref().map(|p| p.0.source.0.clone());
        source.ok_or_else(|| MF_E_SHUTDOWN.into())
    }

    /// The value, its flags, the minimum, the maximum, the step, the default and the possible flags.
    pub fn control(&self, control: Control) -> Result<[i32; 7]> {
        let _com = ComThread::new();
        let source = self.source()?;
        let [mut value, mut flags, mut low, mut high, mut step, mut usual, mut caps] = [0; 7];
        unsafe {
            match control {
                Control::Camera(p) => {
                    let c: IAMCameraControl = source.cast()?;
                    c.GetRange(p, &mut low, &mut high, &mut step, &mut usual, &mut caps)?;
                    c.Get(p, &mut value, &mut flags)?;
                }
                Control::Picture(p) => {
                    let c: IAMVideoProcAmp = source.cast()?;
                    c.GetRange(p, &mut low, &mut high, &mut step, &mut usual, &mut caps)?;
                    c.Get(p, &mut value, &mut flags)?;
                }
            }
        }
        Ok([value, flags, low, high, step, usual, caps])
    }

    pub fn set_control(&self, control: Control, value: i32, flags: i32) -> Result<()> {
        let _com = ComThread::new();
        let source = self.source()?;
        unsafe {
            match control {
                Control::Camera(p) => source.cast::<IAMCameraControl>()?.Set(p, value, flags),
                Control::Picture(p) => source.cast::<IAMVideoProcAmp>()?.Set(p, value, flags),
            }
        }
    }
}

impl Drop for Camera {
    fn drop(&mut self) {
        self.close(Duration::ZERO);
    }
}

fn make_reader(
    source: &IMFMediaSource,
    shared: &Arc<Shared>,
    mmcss: bool,
) -> Result<IMFSourceReader> {
    let callback: IMFSourceReaderCallback = Callback(Arc::clone(shared)).into();
    let options = attributes(4)?;
    unsafe {
        options.SetUnknown(&MF_SOURCE_READER_ASYNC_CALLBACK, &callback)?;
        options.SetUINT32(&MF_READWRITE_DISABLE_CONVERTERS, 1)?; // no decoder
        if mmcss {
            options.SetString(&MF_READWRITE_MMCSS_CLASS, w!("Capture"))?;
            options.SetUINT32(&MF_READWRITE_MMCSS_PRIORITY, 1)?;
        }
        let reader = MFCreateSourceReaderFromMediaSource(source, &options)?;
        // Only the video: a different stream of the camera must not start.
        reader.SetStreamSelection(ALL_STREAMS, false)?;
        reader.SetStreamSelection(STREAM, true)?;
        Ok(reader)
    }
}

/// The stop, in its thread. The queue is closed: a callback asks for no new sample.
fn stop(shared: &Shared, parts: Free<Parts>) {
    let _com = ComThread::new();
    let Free(parts) = parts;
    shared.queue.wait_idle(IDLE_LIMIT);
    if unsafe { parts.reader.Flush(STREAM) }.is_ok() {
        shared.flushed.wait(FLUSH_LIMIT);
    }
    shared.set_reader(None);
    drop(parts); // the last references: the reader, then the source
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::queue::Read;

    const FORMAT: Format = Format {
        width: 1280,
        height: 800,
        rate: 120.0,
    };
    const NOW: Duration = Duration::ZERO;

    fn shared() -> Arc<Shared> {
        Arc::new(Shared {
            queue: Queue::new(4),
            reader: Mutex::new(None),
            flushed: Signal::default(),
        })
    }

    fn sample(data: &[u8], discontinuity: Option<u32>) -> IMFSample {
        unsafe {
            let buffer = MFCreateMemoryBuffer(data.len().max(1) as u32).unwrap();
            let mut start = std::ptr::null_mut();
            buffer.Lock(&mut start, None, None).unwrap();
            std::ptr::copy_nonoverlapping(data.as_ptr(), start, data.len());
            buffer.Unlock().unwrap();
            buffer.SetCurrentLength(data.len() as u32).unwrap();
            let sample = MFCreateSample().unwrap();
            sample.AddBuffer(&buffer).unwrap();
            if let Some(value) = discontinuity {
                sample
                    .SetUINT32(&MFSampleExtension_Discontinuity, value)
                    .unwrap();
            }
            sample
        }
    }

    /// The callback, called as Media Foundation does it: through COM.
    #[test]
    fn the_callback_puts_the_frames_into_the_queue() {
        let shared = shared();
        let callback: IMFSourceReaderCallback = Callback(Arc::clone(&shared)).into();
        let give = |hr: i32, flags: u32, time: i64, data: Option<&IMFSample>| unsafe {
            callback
                .OnReadSample(HRESULT(hr), 0, flags, time, data)
                .unwrap();
        };
        let picture = [0xFF, 0xD8, 1, 0xFF, 0xD9];
        give(0, MF_SOURCE_READERF_STREAMTICK.0 as u32, 0, None); // the first call is no frame
        let before = clock::now_ns();
        give(0, 0, 77, Some(&sample(&[0xFF, 0xD8, 1, 0xFF, 0xD9, 0, 0], Some(1))));
        give(0, 0, 78, Some(&sample(&picture, None)));
        give(0, 0, 79, Some(&sample(&[], None))); // no bytes: a gap before the next one
        give(0, 0, 80, Some(&sample(&picture, Some(0))));
        for (stamp, discontinuity) in [(7700, true), (7800, false), (8000, true)] {
            let Read::Frame(frame) = shared.queue.read(NOW, 99) else {
                panic!("no frame")
            };
            assert_eq!(frame.data, picture);
            assert_eq!((frame.stamp_ns, frame.discontinuity), (stamp, discontinuity));
            assert!(before <= frame.arrival_ns && frame.arrival_ns <= clock::now_ns());
        }
        assert_eq!(shared.queue.stats().received, 3);
        give(0xC00D_3704_u32 as i32, 1, 0, None);
        assert_eq!(
            shared.queue.read(NOW, 99),
            Read::Ended(0xC00D_3704_u32 as i32)
        );
        assert!(shared.queue.wait_idle(NOW));
        shared.queue.close();
        give(0, 0, 90, Some(&sample(&picture, None))); // a late one
        assert_eq!(shared.queue.stats().queued, 0);
        unsafe { callback.OnFlush(0) }.unwrap();
        assert!(shared.flushed.wait(NOW));
        drop(callback);
        assert_eq!(Arc::strong_count(&shared), 1);
    }

    #[test]
    fn each_kind_of_end_has_an_error() {
        let flag = |f: MF_SOURCE_READER_FLAG| end_of_stream(HRESULT(0), f.0 as u32);
        assert_eq!(flag(MF_SOURCE_READER_FLAG(0)), None);
        assert_eq!(flag(MF_SOURCE_READERF_STREAMTICK), None);
        assert_eq!(flag(MF_SOURCE_READERF_ERROR), Some(E_FAIL.0));
        assert_eq!(flag(MF_SOURCE_READERF_ENDOFSTREAM), Some(MF_E_END_OF_STREAM.0));
        for changed in [
            MF_SOURCE_READERF_NATIVEMEDIATYPECHANGED,
            MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED,
        ] {
            assert_eq!(flag(changed), Some(MF_E_INVALIDMEDIATYPE.0));
        }
        assert_eq!(end_of_stream(HRESULT(-5), 1), Some(-5));
    }

    #[test]
    fn a_device_event_ends_the_stream() {
        for (kind, status, want) in [
            (MEVideoCaptureDeviceRemoved, 0, MF_E_VIDEO_RECORDING_DEVICE_INVALIDATED.0),
            (MEVideoCaptureDevicePreempted, 0, MF_E_VIDEO_RECORDING_DEVICE_PREEMPTED.0),
            (MEError, -5, -5),
        ] {
            let shared = shared();
            let callback: IMFSourceReaderCallback = Callback(Arc::clone(&shared)).into();
            let event = |kind: MF_EVENT_TYPE| unsafe {
                let no_type = windows::core::GUID::zeroed();
                MFCreateMediaEvent(kind.0 as u32, &no_type, HRESULT(status), None).unwrap()
            };
            unsafe { callback.OnEvent(0, &event(MEBufferingStarted)) }.unwrap();
            assert_eq!(shared.queue.read(NOW, 99), Read::Timeout);
            unsafe { callback.OnEvent(0, &event(kind)) }.unwrap();
            assert_eq!(shared.queue.read(NOW, 99), Read::Ended(want));
        }
    }

    /// A link that no camera can have.
    #[test]
    fn a_link_that_does_not_exist_is_an_error() {
        let link = HSTRING::from(
            r"\\?\usb#vid_0000&pid_0000&mi_00#flopshot-test-no-camera#{e5323777-f976-4f5b-9b55-b94699c46e44}\global",
        );
        for _ in 0..3 {
            let error = Camera::open(Input::Camera(&link), FORMAT, 64, false).err().unwrap();
            assert_eq!(error.stage, Stage::Source, "{error:?}");
            assert!(error.hr < 0);
        }
    }
}
