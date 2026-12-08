"""The session lock file ``session.lock`` (shot record format, section 6.1).

An open session keeps a lock on the first byte of ``session.lock`` in the session folder.
A second app (or a second ``Session`` object) that opens the same session gets
``SessionInUseError``. Thus two writers never give the same record number.

- Windows: ``msvcrt.locking`` (a byte-range lock; the system removes it when the process stops).
- Other systems: ``fcntl.flock``. Without both, there is no lock (a warning in the log).

The file stays in the folder after the end: a removal can race with a second app that opened
it at the same time.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

LOCK_FILE = "session.lock"


class SessionInUseError(RuntimeError):
    """Another app (or another Session object) has the session open."""


def _lock_fd(fd: int) -> None:
    """Lock the first byte of the file without a wait. OSError if another holder has it."""
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return
    try:
        import fcntl
    except ImportError:  # pragma: no cover - no lock on this system
        log.warning("no file lock on this system: two apps can open the same session")
        return
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_fd(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    try:
        import fcntl
    except ImportError:  # pragma: no cover
        return
    fcntl.flock(fd, fcntl.LOCK_UN)


class SessionLock:
    """The lock of one session folder. ``acquire`` takes it; ``release`` gives it back."""

    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / LOCK_FILE
        self._fd: int | None = None

    @classmethod
    def acquire(cls, folder: Path) -> SessionLock:
        lock = cls(folder)
        fd = os.open(lock.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            _lock_fd(fd)
        except OSError as exc:
            os.close(fd)
            raise SessionInUseError(
                f"the session {Path(folder).name} is in use by another FlopShot app "
                f"({LOCK_FILE} is locked). Close the other app, then try again."
            ) from exc
        lock._fd = fd
        return lock

    @property
    def held(self) -> bool:
        return self._fd is not None

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            _unlock_fd(fd)
        except OSError:
            log.warning("could not unlock %s", self.path)
        finally:
            os.close(fd)
