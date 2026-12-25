"""The sleep of the computer (issue #428, design section 5.2).

A player gives no keyboard input for a long time, so the computer can go to sleep during a
session. This module has two parts:

- ``SleepBlock`` holds a request to the system that the computer does not go to sleep.
- ``WakeWatch`` finds that the computer slept and woke up, so that the app can measure the
  clocks again. The request does not prevent each sleep: the user can close the lid or push
  the power button.

``core/app.py`` uses them. No function of this module gives a command to the controller.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from types import TracebackType
from typing import Protocol

log = logging.getLogger(__name__)

#: Flags of ``SetThreadExecutionState``. The request is for the system and for the display
#: (owner decision of 25 December 2026): a player looks at the picture of the simulator and
#: gives no input for a long time, so the display must stay on also.
ES_CONTINUOUS = 0x8000_0000
ES_SYSTEM_REQUIRED = 0x0000_0001
ES_DISPLAY_REQUIRED = 0x0000_0002

#: The longest wait of ``hold()``, ``release()`` and ``WakeWatch.stop()`` for their thread. The
#: system call takes much less; the limit is only for a call that does not return.
THREAD_WAIT_S = 2.0

#: ``WakeWatch``: the time between two steps, and the shortest gap that is a wake.
WAKE_INTERVAL_S = 1.0
#: More than the usual small corrections of the system time and than the delay of a thread on a
#: busy computer. A shorter sleep gives no call: the link measures its clock relation each 10 s.
WAKE_LIMIT_S = 10.0


class SleepSystem(Protocol):
    """The two system calls. ``SleepBlock`` makes both in the same thread.

    Each call returns a value that is not 0 if it is successful, and 0 if it failed (as
    ``SetThreadExecutionState``). A call that raises is also a failed call.
    """

    def set_request(self) -> int: ...

    def clear_request(self) -> int: ...


class WindowsSleepSystem:
    """``kernel32.SetThreadExecutionState``.

    ``call``: a replacement of the Windows function, for tests.
    """

    def __init__(self, call: Callable[[int], int] | None = None) -> None:
        self._call = call

    def set_request(self) -> int:
        return self._state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)

    def clear_request(self) -> int:
        return self._state(ES_CONTINUOUS)

    def _state(self, flags: int) -> int:
        if self._call is None:
            self._call = _windows_call()
        return self._call(flags)


def _windows_call() -> Callable[[int], int]:
    import ctypes  # here: WinDLL exists only on Windows

    function = ctypes.WinDLL("kernel32").SetThreadExecutionState  # type: ignore[attr-defined]
    function.argtypes = [ctypes.c_uint32]
    function.restype = ctypes.c_uint32  # unsigned: ES_CONTINUOUS is the highest bit
    return function


def platform_sleep_system() -> SleepSystem | None:
    """The system calls of this platform, or None if the app has none for it."""
    return WindowsSleepSystem() if sys.platform == "win32" else None


class _Holder:
    """The thread of one request: it sets the request, waits, and clears it."""

    def __init__(self, system: SleepSystem) -> None:
        self._system = system
        self.answered = threading.Event()  # the set call returned or raised
        self.let_go = threading.Event()  # release() wants the end of the request
        self.set_error: str | None = None
        self.clear_error: str | None = None
        # A daemon thread: a request that nobody released must not keep the process alive.
        self.thread = threading.Thread(target=self._run, name="sleep-block", daemon=True)

    def _run(self) -> None:
        self.set_error = _call_error(self._system.set_request)
        self.answered.set()
        if self.set_error is not None:
            return
        self.let_go.wait()
        self.clear_error = _call_error(self._system.clear_request)


def _call_error(call: Callable[[], int]) -> str | None:
    """Make one system call. Returns the text of the error, or None."""
    try:
        return None if call() else "the system refused the call"
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


class SleepBlock:
    """Holds the request of the app that the computer does not go to sleep.

    Windows keeps the request for the thread that made it. Thus one own thread sets the
    request, lives while the request is held, and clears it. ``hold()`` and ``release()`` can
    come from any threads, also when the thread that called ``hold()`` is gone.

    When the process ends, also in a crash, Windows drops the request. Thus a missing
    ``release()`` does not keep the computer awake after the end of the app.

    On a platform other than Windows, ``hold()`` does nothing and returns False.

    As a context manager, the object holds the request in the ``with`` block. The block also
    runs if the request is not possible.
    """

    def __init__(self, system: SleepSystem | None = None) -> None:
        """``system``: the system calls (tests: a simulated system). None: the system of this
        platform."""
        self._system = system if system is not None else platform_sleep_system()
        self._lock = threading.Lock()
        self._holder: _Holder | None = None
        self._held = False
        self._text = "No request against the sleep of the computer."

    @property
    def held(self) -> bool:
        return self._held

    @property
    def supported(self) -> bool:
        """False on a platform with no request (not Windows): ``hold()`` then does nothing. This
        is not a fault of the session."""
        return self._system is not None

    @property
    def text(self) -> str:
        """For a message: what was done, or why nothing was done."""
        return self._text

    def hold(self) -> bool:
        """Set the request. True if it is held now. A second call changes nothing. After a
        failed call, the next call tries again. Never raises."""
        with self._lock:
            if self._held:
                return True
            if self._system is None:
                self._text = (
                    "The app cannot prevent the sleep of the computer on this system "
                    f"({sys.platform}). Switch the sleep off in the settings of the system."
                )
                return False
            error = self._start_holder(self._system)
            if error is None:
                self._held = True
                self._text = (
                    "The app asked the system not to go to sleep and to keep the display on "
                    "during the session."
                )
                return True
            self._text = (
                f"The app cannot prevent the sleep of the computer: {error}. "
                "Switch the sleep off in the settings of the system."
            )
            return False

    def _start_holder(self, system: SleepSystem) -> str | None:
        """Start the thread and wait for its set call. Returns the text of the error."""
        self._end_holder()  # an interrupted hold() can leave one
        holder = _Holder(system)
        self._holder = holder  # before the start: release() finds it also after an interrupt
        try:
            holder.thread.start()
        except Exception as exc:  # no new thread is possible
            self._holder = None
            return f"{type(exc).__name__}: {exc}"
        if not holder.answered.wait(THREAD_WAIT_S):
            holder.let_go.set()  # if the call returns later, the thread clears the request
            self._holder = None
            return f"no answer of the system in {THREAD_WAIT_S:g} s"
        if holder.set_error is not None:
            self._holder = None
        return holder.set_error

    def release(self) -> None:
        """Clear the request. Does nothing if no request is held. Safe from any thread. Never
        raises."""
        with self._lock:
            if self._holder is None:
                return
            self._held = False
            error = self._end_holder()
            if error is None:
                self._text = "The computer can go to sleep again."
            else:
                log.warning("the release of the sleep request failed: %s", error)
                self._text = (
                    f"The release of the request against the sleep failed: {error}. "
                    "The request ends at the latest when the app ends."
                )

    def _end_holder(self) -> str | None:
        """Let the thread clear the request, and wait for it. Returns the text of the error."""
        holder, self._holder = self._holder, None
        if holder is None:
            return None
        holder.let_go.set()
        try:
            holder.thread.join(THREAD_WAIT_S)
        except Exception as exc:  # the thread never started, or the interpreter ends
            return f"{type(exc).__name__}: {exc}"
        if holder.thread.is_alive():
            return f"no answer of the system in {THREAD_WAIT_S:g} s"
        return holder.clear_error

    def __enter__(self) -> SleepBlock:
        self.hold()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()


def session_sleep_block() -> SleepBlock:
    """The request object of one session of the app (``core/app.py``). The tests replace this
    function (``tests/conftest.py``), so that no test of the app makes the real system call."""
    return SleepBlock()


class WakeWatch:
    """Calls ``on_wake(gap_s)`` when the computer was stopped (sleep) for more than ``limit_s``.

    A thread makes a step each ``interval_s``. It compares the time between two steps on the
    monotonic clock and on the wall clock, and uses the longer one. Two clocks are necessary:
    on Windows the monotonic clock continues during the sleep, on Linux only the wall clock
    does. ``gap_s`` is the time between the two steps, thus the time of the sleep plus at most
    approximately ``interval_s``.

    A large forward step of the wall clock (a time correction, the user) also looks like a wake,
    and so does a process that got no processor time. Such a false call is not dangerous if
    ``on_wake`` only measures the clocks again. A backward step gives no call.

    ``on_wake`` runs in the thread of the watch. An error in it goes to the log, and the watch
    continues.
    """

    def __init__(
        self,
        on_wake: Callable[[float], None],
        *,
        interval_s: float = WAKE_INTERVAL_S,
        limit_s: float = WAKE_LIMIT_S,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        if not 0 < interval_s < limit_s:
            raise ValueError("interval_s must be more than 0 and less than limit_s")
        self._on_wake = on_wake
        self._interval_s = interval_s
        self._limit_s = limit_s
        self._monotonic = monotonic
        self._wall = wall
        self._lock = threading.Lock()  # start and stop
        self._step_lock = threading.Lock()  # the times of the last step
        self._last: tuple[float, float] | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the daemon thread. Does nothing if it runs. Never raises: without the watch,
        the session continues. A start after ``stop()`` is possible."""
        with self._lock:
            if self._thread is not None:
                return
            with self._step_lock:
                self._last = None  # the time before the start is not a gap
            self._stop = stop = threading.Event()
            thread = threading.Thread(
                target=self._run, args=(stop,), name="wake-watch", daemon=True
            )
            try:
                thread.start()
            except Exception:  # no new thread is possible
                log.exception("the wake watch did not start")
                return
            self._thread = thread

    def stop(self) -> None:
        """End the thread and wait for it (a maximum of ``THREAD_WAIT_S``, if ``on_wake`` runs at
        this moment). Idempotent, never raises. ``on_wake`` can call it."""
        with self._lock:
            thread, self._thread = self._thread, None
            self._stop.set()
        if thread is None or thread is threading.current_thread():
            return
        try:
            thread.join(THREAD_WAIT_S)
        except Exception:  # the interpreter ends
            log.exception("the wake watch did not stop")

    def check(self) -> float | None:
        """One step. Returns the gap if it is more than ``limit_s`` (after the call of
        ``on_wake``), or None. The first step only keeps the times."""
        with self._step_lock:
            now = (self._monotonic(), self._wall())
            last, self._last = self._last, now
        if last is None:
            return None
        gap_s = max(now[0] - last[0], now[1] - last[1])
        if gap_s <= self._limit_s:
            return None
        try:
            self._on_wake(gap_s)
        except Exception:
            log.exception("the function for the wake of the computer failed")
        return gap_s

    def _run(self, stop: threading.Event) -> None:
        self.check()
        while not stop.wait(self._interval_s):
            self.check()
