"""Work that the core thread must not do itself: requests that wait for an ack, and small
file writes (labels.json, session.json, the free disk space).

A job runner has one thread and one queue. It runs each job and gives a ``JobDone`` to
``post`` (the core queue). Thus the core never waits for the link or the disk, and the
result comes back as one more input of the core.

``ManualJobs`` keeps the jobs until a test runs them: no threads.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Any, Protocol

log = logging.getLogger(__name__)

Post = Callable[[object], None]


@dataclass(frozen=True, slots=True)
class JobDone:
    """The result of one job. ``error`` is the exception if the job raised one."""

    tag: str
    result: Any = None
    error: BaseException | None = None
    data: dict[str, Any] = field(default_factory=dict)


class Jobs(Protocol):
    def submit(self, tag: str, fn: Callable[[], Any], **data: Any) -> None: ...

    def drop_queued(self, tags: Collection[str] | None = None) -> list[str]:
        """Remove the jobs that did not start (only those with a tag in ``tags``, if given).
        Returns their tags. The other jobs stay in the queue, in their order."""
        ...

    def close(self, timeout: float | None = None) -> None: ...


def run_job(tag: str, fn: Callable[[], Any], data: dict[str, Any]) -> JobDone:
    try:
        return JobDone(tag, fn(), None, data)
    except Exception as exc:
        return JobDone(tag, None, exc, data)


class JobRunner:
    """One worker thread. ``submit`` never blocks."""

    def __init__(self, post: Post, name: str) -> None:
        self._post = post
        self._queue: queue.SimpleQueue[tuple[str, Callable[[], Any], dict[str, Any]] | None] = (
            queue.SimpleQueue()
        )
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._closed = False
        self._thread.start()

    def submit(self, tag: str, fn: Callable[[], Any], **data: Any) -> None:
        if self._closed:
            raise RuntimeError("the job runner is closed")
        self._queue.put((tag, fn, data))

    def drop_queued(self, tags: Collection[str] | None = None) -> list[str]:
        """Remove the jobs that did not start (the job in work continues). Their tags.

        With ``tags``: only the jobs with one of these tags; the others go back into the
        queue in their order. Call it from the thread that submits (the core thread).
        """
        dropped: list[str] = []
        kept: list[tuple[str, Callable[[], Any], dict[str, Any]]] = []
        stop_marker = False
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is None:
                stop_marker = True
            elif tags is None or item[0] in tags:
                dropped.append(item[0])
            else:
                kept.append(item)
        for item in kept:
            self._queue.put(item)
        if stop_marker:
            self._queue.put(None)
        return dropped

    def close(self, timeout: float | None = None) -> None:
        """Run the queued jobs, then stop the thread."""
        if not self._closed:
            self._closed = True
            self._queue.put(None)
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            done = run_job(*item)
            try:
                self._post(done)
            except Exception:
                log.exception("job runner: cannot give the result of %s", done.tag)


class ManualJobs:
    """For tests: ``run()`` runs the queued jobs (and the jobs that they add) in order."""

    def __init__(self) -> None:
        self.queued: list[tuple[str, Callable[[], Any], dict[str, Any]]] = []
        self.tags: list[str] = []  # all tags ever submitted
        self.closed = False
        self.after_close: list[JobDone] = []

    def submit(self, tag: str, fn: Callable[[], Any], **data: Any) -> None:
        if self.closed:  # as JobRunner.submit (issue #293)
            raise RuntimeError("the job runner is closed")
        self.queued.append((tag, fn, data))
        self.tags.append(tag)

    def run(self) -> list[JobDone]:
        out: list[JobDone] = []
        while self.queued:
            tag, fn, data = self.queued.pop(0)
            out.append(run_job(tag, fn, data))
        return out

    def drop_queued(self, tags: Collection[str] | None = None) -> list[str]:
        dropped = [tag for tag, _, _ in self.queued if tags is None or tag in tags]
        self.queued = [job for job in self.queued if tags is not None and job[0] not in tags]
        return dropped

    def close(self, timeout: float | None = None) -> None:
        """As ``JobRunner.close``: the queued jobs run; nobody gets their results."""
        self.after_close = self.run()
        self.closed = True
