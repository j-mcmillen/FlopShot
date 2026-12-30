//! The queue between the callbacks of Media Foundation and the thread of Python.
//!
//! A callback never waits for Python: a full queue drops its oldest frame. No lock of this file is
//! held during a call to Media Foundation.

use std::collections::VecDeque;
use std::sync::{Condvar, Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

/// A callback waits at most this time for the callback before it, which only copies a frame.
const TURN_LIMIT: Duration = Duration::from_secs(1);

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct Frame {
    pub data: Vec<u8>,
    pub arrival_ns: i64,
    pub stamp_ns: i64,
    /// Frames are missing directly before this one.
    pub discontinuity: bool,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Read {
    Frame(Frame),
    /// The next frame has this number of bytes. It stays in the queue.
    TooLarge(usize),
    Timeout,
    Closed,
    /// The stream ended with this HRESULT, and the queue is empty.
    Ended(i32),
}

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct Stats {
    pub received: u64,
    pub dropped: u64,
    pub queued: u64,
}

/// What a callback brings.
#[derive(Debug, Default)]
pub struct Outcome {
    pub frame: Option<Frame>,
    /// A frame came, but it is not usable: the next one has a gap before it.
    pub gap: bool,
    /// The stream ended with this HRESULT.
    pub end: Option<i32>,
}

#[derive(Default)]
struct State {
    frames: VecDeque<Frame>,
    received: u64,
    dropped: u64,
    gap: bool,
    end: Option<i32>,
    closed: bool,
    /// The callbacks that started, the number of the next one that may put its frame, and the
    /// callbacks that run now.
    begun: u64,
    next: u64,
    running: u64,
}

pub struct Queue {
    limit: usize,
    state: Mutex<State>,
    changed: Condvar,
}

/// One callback. It ends with `finish`, or without a result when it is dropped (a panic).
pub struct Turn<'a> {
    queue: &'a Queue,
    number: u64,
    /// False: the queue is closed, do not ask for a new sample.
    pub open: bool,
    ended: bool,
}

impl Turn<'_> {
    pub fn finish(mut self, outcome: Outcome) {
        self.ended = true;
        self.queue.end_turn(self.number, outcome);
    }
}

impl Drop for Turn<'_> {
    fn drop(&mut self) {
        if !self.ended {
            let gap = true;
            self.queue.end_turn(
                self.number,
                Outcome {
                    gap,
                    ..Outcome::default()
                },
            );
        }
    }
}

impl Queue {
    pub fn new(limit: usize) -> Self {
        Self {
            limit: limit.max(1),
            state: Mutex::default(),
            changed: Condvar::new(),
        }
    }

    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// The start of a callback, before it asks for the next sample. After that request the next
    /// callback can run at the same time in a different thread: the numbers keep the sequence.
    pub fn begin(&self) -> Turn<'_> {
        let mut state = self.lock();
        let number = state.begun;
        state.begun += 1;
        state.running += 1;
        Turn {
            queue: self,
            number,
            open: !state.closed,
            ended: false,
        }
    }

    fn end_turn(&self, number: u64, outcome: Outcome) {
        let (mut state, _) = self
            .changed
            .wait_timeout_while(self.lock(), TURN_LIMIT, |s| s.next < number && !s.closed)
            .unwrap_or_else(PoisonError::into_inner);
        state.next = state.next.max(number + 1);
        state.running -= 1;
        state.gap |= outcome.gap;
        if let Some(mut frame) = outcome.frame {
            state.received += 1;
            if !state.closed {
                frame.discontinuity |= std::mem::take(&mut state.gap);
                state.frames.push_back(frame);
                if state.frames.len() > self.limit {
                    state.frames.pop_front();
                    state.dropped += 1;
                    if let Some(first) = state.frames.front_mut() {
                        first.discontinuity = true;
                    }
                }
            }
        }
        if state.end.is_none() {
            state.end = outcome.end;
        }
        drop(state);
        self.changed.notify_all();
    }

    /// The end of the stream from a different place than a sample.
    pub fn end(&self, hr: i32) {
        self.lock().end.get_or_insert(hr);
        self.changed.notify_all();
    }

    /// No new request after this call, and each read ends.
    pub fn close(&self) {
        let mut state = self.lock();
        state.closed = true;
        let frames = std::mem::take(&mut state.frames);
        drop(state);
        self.changed.notify_all();
        drop(frames);
    }

    /// Waits until no callback runs. False: one still runs after `limit`.
    pub fn wait_idle(&self, limit: Duration) -> bool {
        let (state, _) = self
            .changed
            .wait_timeout_while(self.lock(), limit, |s| s.running > 0)
            .unwrap_or_else(PoisonError::into_inner);
        state.running == 0
    }

    /// The oldest frame, if it has at most `size` bytes. Waits at most `limit`.
    pub fn read(&self, limit: Duration, size: usize) -> Read {
        let end = Instant::now() + limit;
        let mut state = self.lock();
        loop {
            if state.closed {
                return Read::Closed;
            }
            if let Some(frame) = state.frames.pop_front() {
                let bytes = frame.data.len();
                if bytes <= size {
                    return Read::Frame(frame);
                }
                state.frames.push_front(frame);
                return Read::TooLarge(bytes);
            }
            if let Some(hr) = state.end {
                return Read::Ended(hr);
            }
            let left = end.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Read::Timeout;
            }
            state = self
                .changed
                .wait_timeout(state, left)
                .unwrap_or_else(PoisonError::into_inner)
                .0;
        }
    }

    pub fn stats(&self) -> Stats {
        let state = self.lock();
        Stats {
            received: state.received,
            dropped: state.dropped,
            queued: state.frames.len() as u64,
        }
    }
}

/// Something that happens one time.
#[derive(Default)]
pub struct Signal {
    set: Mutex<bool>,
    changed: Condvar,
}

impl Signal {
    pub fn set(&self) {
        *self.set.lock().unwrap_or_else(PoisonError::into_inner) = true;
        self.changed.notify_all();
    }

    /// False: it did not happen in the time `limit`.
    pub fn wait(&self, limit: Duration) -> bool {
        let set = self.set.lock().unwrap_or_else(PoisonError::into_inner);
        *self
            .changed
            .wait_timeout_while(set, limit, |set| !*set)
            .unwrap_or_else(PoisonError::into_inner)
            .0
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::thread;

    const NOW: Duration = Duration::ZERO;
    const LONG: Duration = Duration::from_secs(20);

    fn frame(k: i64) -> Outcome {
        let frame = Some(Frame {
            data: vec![k as u8; 3],
            stamp_ns: k,
            ..Frame::default()
        });
        Outcome {
            frame,
            ..Outcome::default()
        }
    }

    fn end(hr: i32) -> Outcome {
        Outcome {
            end: Some(hr),
            ..Outcome::default()
        }
    }

    fn next(queue: &Queue) -> (i64, bool) {
        match queue.read(NOW, 100) {
            Read::Frame(f) => (f.stamp_ns, f.discontinuity),
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn a_full_queue_drops_the_oldest_and_marks_the_gap() {
        let queue = Queue::new(3);
        for k in 0..5 {
            queue.begin().finish(frame(k));
        }
        let stats = queue.stats();
        assert_eq!((stats.received, stats.dropped, stats.queued), (5, 2, 3));
        assert_eq!([next(&queue), next(&queue)], [(2, true), (3, false)]);
        assert_eq!(next(&queue), (4, false));
        assert_eq!(queue.read(NOW, 100), Read::Timeout);
        let one = Queue::new(1);
        one.begin().finish(frame(0));
        one.begin().finish(frame(1));
        assert_eq!(next(&one), (1, true));
    }

    #[test]
    fn a_frame_that_is_not_usable_is_a_gap_before_the_next_one() {
        let queue = Queue::new(9);
        queue.begin().finish(Outcome {
            gap: true,
            ..Outcome::default()
        });
        queue.begin().finish(frame(1));
        queue.begin().finish(frame(2));
        drop(queue.begin()); // a panic in a callback
        queue.begin().finish(frame(3));
        assert_eq!(next(&queue), (1, true));
        assert_eq!(next(&queue), (2, false));
        assert_eq!(next(&queue), (3, true));
        assert_eq!(queue.stats().received, 3);
    }

    #[test]
    fn the_rest_comes_before_the_end_and_the_first_end_stays() {
        let queue = Queue::new(9);
        queue.begin().finish(frame(1));
        queue.begin().finish(end(-7));
        queue.end(-8);
        assert_eq!(next(&queue).0, 1);
        assert_eq!(queue.read(LONG, 100), Read::Ended(-7));
        assert_eq!(queue.read(LONG, 100), Read::Ended(-7));
    }

    #[test]
    fn a_frame_that_is_too_large_stays() {
        let queue = Queue::new(9);
        queue.begin().finish(frame(1));
        assert_eq!(queue.read(NOW, 2), Read::TooLarge(3));
        assert_eq!(queue.stats().queued, 1);
        assert!(matches!(queue.read(NOW, 3), Read::Frame(_)));
    }

    #[test]
    fn the_sequence_of_the_requests_stays_when_a_callback_is_faster() {
        let queue = Queue::new(9);
        thread::scope(|s| {
            let first = queue.begin();
            let second = queue.begin();
            let faster = s.spawn(move || second.finish(frame(2)));
            assert_eq!(queue.read(Duration::from_millis(50), 100), Read::Timeout);
            first.finish(frame(1));
            faster.join().unwrap();
        });
        assert_eq!([next(&queue).0, next(&queue).0], [1, 2]);
    }

    #[test]
    fn a_close_ends_a_read_that_waits_and_frees_the_frames() {
        let queue = Queue::new(9);
        thread::scope(|s| {
            let reader = s.spawn(|| queue.read(LONG, 100));
            thread::sleep(Duration::from_millis(30));
            queue.close();
            assert_eq!(reader.join().unwrap(), Read::Closed);
        });
        let late = queue.begin();
        assert!(!late.open && !queue.wait_idle(Duration::from_millis(10)));
        late.finish(frame(1));
        assert!(queue.wait_idle(NOW));
        assert_eq!(queue.stats().queued, 0);
        assert_eq!(queue.read(LONG, 100), Read::Closed);
    }

    #[test]
    fn a_frame_and_an_end_wake_a_read_that_waits() {
        for (outcome, frames) in [(frame(1), 1), (end(-7), 0)] {
            let queue = Queue::new(9);
            thread::scope(|s| {
                let reader = s.spawn(|| queue.read(LONG, 100));
                thread::sleep(Duration::from_millis(20));
                queue.begin().finish(outcome);
                let got = reader.join().unwrap();
                assert_eq!(matches!(got, Read::Frame(_)), frames == 1);
            });
        }
    }

    #[test]
    fn a_signal_stays() {
        let signal = Signal::default();
        assert!(!signal.wait(Duration::from_millis(5)));
        signal.set();
        assert!(signal.wait(NOW));
    }
}
