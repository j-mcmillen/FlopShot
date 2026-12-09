"""Background work of the shot browser: no file work in the UI thread, no Qt in the workers.

Each "lane" is one worker thread (a ``ThreadPoolExecutor`` with one worker), so the jobs of
one lane run in order: the index lane (the index, the edits, the statistics), the detail lane
(the record that the window shows) and the file lane (export, CSV, report). A job is a plain
function: it must not touch a Qt object. Its result goes into a queue; a ``QTimer`` in the UI
thread empties the queue and calls ``on_done`` or ``on_error`` there. ``post`` puts any
function into the same queue (from any thread). A function posted with ``keep=True`` (a
command to the core) runs also when the runner closes: ``close`` calls it.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QObject, QTimer

log = logging.getLogger(__name__)

#: Time between two drains of the result queue.
DRAIN_INTERVAL_MS = 15
LANES = ("index", "detail", "files")


class JobRunner(QObject):
    """Runs jobs in worker threads and gives their results to the UI thread."""

    def __init__(self, parent: QObject | None = None, interval_ms: int = DRAIN_INTERVAL_MS) -> None:
        super().__init__(parent)
        self._queue: queue.SimpleQueue[tuple[Callable[[], None], bool]] = queue.SimpleQueue()
        self._pools = {
            lane: ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"browser-{lane}")
            for lane in LANES
        }
        self._futures: set[Future[None]] = set()
        self._lock = threading.Lock()
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.drain)
        self._timer.start()

    @property
    def closed(self) -> bool:
        return self._closed

    def submit(
        self,
        lane: str,
        job: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
    ) -> bool:
        """Run ``job`` in the worker of ``lane``. False if the runner is closed."""
        if self._closed:
            return False

        def run() -> None:
            try:
                result = job()
            except Exception as exc:
                log.debug("browser job failed", exc_info=True)
                if on_error is not None:
                    error = exc  # the name ``exc`` ends with the except block
                    self._queue.put((lambda: on_error(error), False))
                return
            if on_done is not None:
                self._queue.put((lambda: on_done(result), False))

        future = self._pools[lane].submit(run)
        with self._lock:
            self._futures.add(future)
        future.add_done_callback(self._forget)
        return True

    def _forget(self, future: Future[None]) -> None:
        with self._lock:
            self._futures.discard(future)

    def post(self, function: Callable[[], None], *, keep: bool = False) -> None:
        """Call ``function`` in the UI thread at the next drain. Any thread can call this.
        ``keep``: call it also if the runner closes before the next drain."""
        self._queue.put((function, keep))

    def busy(self) -> bool:
        with self._lock:
            return bool(self._futures)

    def drain(self) -> int:
        """UI thread: call the queued functions. Returns their number."""
        count = 0
        while True:
            try:
                function, keep = self._queue.get_nowait()
            except queue.Empty:
                return count
            count += 1
            if self._closed and not keep:
                continue
            try:
                function()
            except Exception:  # a slot error must not stop the drain
                log.exception("shot browser: error in a result slot")

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """For tests: wait until no job runs, then drain. False after ``timeout``."""
        deadline = time.monotonic() + timeout
        while True:
            self.drain()
            if not self.busy() and self._queue.empty():
                return True
            if time.monotonic() > deadline:
                return False
            time.sleep(0.005)

    def close(self) -> None:
        """Stop the drain and the waiting jobs. A job that runs completes; its result is lost.
        The functions posted with ``keep=True`` run now. The window closes the runner only
        when no edit job waits or runs (``BrowserWindow.close_refusal``)."""
        self._closed = True
        self._timer.stop()
        for pool in self._pools.values():
            pool.shutdown(wait=False, cancel_futures=True)
        self.drain()
