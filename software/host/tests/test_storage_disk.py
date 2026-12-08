"""Free disk space limits (format section 9) with an injected disk usage function."""

from __future__ import annotations

from pathlib import Path

from flopshot.storage.disk import (
    GB,
    NO_ARM_FREE_BYTES,
    WARN_FREE_BYTES,
    DiskLevel,
    Usage,
    check_free_space,
)


def fake(free: int):
    seen: list[Path] = []

    def usage(path: Path) -> Usage:
        seen.append(path)
        return Usage(total=500 * GB, used=500 * GB - free, free=free)

    return usage, seen


def test_limits() -> None:
    assert WARN_FREE_BYTES == 10 * 2**30
    assert NO_ARM_FREE_BYTES == 2 * 2**30


def test_levels(tmp_path: Path) -> None:
    cases = [
        (400 * GB, DiskLevel.OK, False, True),
        (WARN_FREE_BYTES, DiskLevel.OK, False, True),
        (WARN_FREE_BYTES - 1, DiskLevel.LOW, True, True),
        (NO_ARM_FREE_BYTES, DiskLevel.LOW, True, True),
        (NO_ARM_FREE_BYTES - 1, DiskLevel.CRITICAL, True, False),
        (0, DiskLevel.CRITICAL, True, False),
    ]
    for free, level, warn, can_arm in cases:
        usage, _ = fake(free)
        status = check_free_space(tmp_path, usage)
        assert (status.level, status.warn, status.can_arm) == (level, warn, can_arm), free
        assert status.free_bytes == free and status.total_bytes == 500 * GB


def test_data_root_that_does_not_exist_yet_uses_its_parent(tmp_path: Path) -> None:
    usage, seen = fake(50 * GB)
    status = check_free_space(tmp_path / "FlopShot" / "data", usage)
    assert seen == [tmp_path.absolute()]
    assert status.free_gb == 50.0


def test_real_disk_usage(tmp_path: Path) -> None:
    status = check_free_space(tmp_path)
    assert status.total_bytes > 0 and status.free_bytes >= 0
