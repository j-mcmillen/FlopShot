"""Free disk space of the data root (shot record format, section 9; design sections 9 and 12).

- Less than ``WARN_FREE_BYTES``: the app shows a warning.
- Less than ``NO_ARM_FREE_BYTES``: the app does not arm, and it disarms after the current record.

"GB" here is the unit that Windows Explorer shows as GB (2**30 bytes). Thus the limits agree
with the free space that the user sees, and they are a little larger than 10**9-byte limits.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

GB = 2**30
WARN_FREE_BYTES = 10 * GB
NO_ARM_FREE_BYTES = 2 * GB


class Usage(NamedTuple):
    total: int
    used: int
    free: int


UsageFunction = Callable[[Path], Usage]
"""The same signature as ``shutil.disk_usage``; tests give a fake."""


class DiskLevel(StrEnum):
    OK = "ok"
    LOW = "low"  # warn
    CRITICAL = "critical"  # do not arm


@dataclass(frozen=True, slots=True)
class DiskStatus:
    path: Path
    free_bytes: int
    total_bytes: int
    level: DiskLevel

    @property
    def warn(self) -> bool:
        return self.level is not DiskLevel.OK

    @property
    def can_arm(self) -> bool:
        return self.level is not DiskLevel.CRITICAL

    @property
    def free_gb(self) -> float:
        return self.free_bytes / GB


def level_for(free_bytes: int) -> DiskLevel:
    if free_bytes < NO_ARM_FREE_BYTES:
        return DiskLevel.CRITICAL
    if free_bytes < WARN_FREE_BYTES:
        return DiskLevel.LOW
    return DiskLevel.OK


def _existing(path: Path) -> Path:
    """The path, or its nearest parent that exists (the data root can be new)."""
    path = Path(path).absolute()
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return path


def check_free_space(data_root: Path, usage: UsageFunction | None = None) -> DiskStatus:
    """The free space of the disk of ``data_root`` and its level.

    ``usage``: a function like ``shutil.disk_usage``; None uses ``shutil.disk_usage``.
    """
    fn = usage if usage is not None else shutil.disk_usage
    target = _existing(Path(data_root))
    u = fn(target)
    return DiskStatus(target, int(u.free), int(u.total), level_for(int(u.free)))
