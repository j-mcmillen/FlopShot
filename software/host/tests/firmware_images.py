"""A generator of small firmware files for the tests of flopshot.firmware (issue #195).

It writes the layout of ``idf.py merge-bin`` (bootloader at 0x0, partition table at 0x8000,
application at the factory partition) with the format rules of flopshot/firmware/image.py.
The segments hold test bytes, not code: the files are not real firmware.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field

from flopshot.firmware.image import (
    APP_DESC_MAGIC,
    CHECKSUM_SEED,
    CHIP_ID_ESP32S3,
    IMAGE_HEADER,
    IMAGE_MAGIC,
    PARTITION_ENTRY,
    PARTITION_MAGIC,
    PARTITION_MD5_BEGIN,
    PARTITION_TABLE_OFFSET,
    SEGMENT_HEADER,
)

FLASH_4MB = 2  # the flash size code of the image header (sdkconfig.defaults: 4 MB)


def esp_image(
    segments: list[bytes],
    *,
    chip_id: int = CHIP_ID_ESP32S3,
    flash_code: int = FLASH_4MB,
    hash_appended: bool = True,
    magic: int = IMAGE_MAGIC,
) -> bytes:
    """One ESP image: header, segments, checksum, SHA-256."""
    out = bytearray(
        IMAGE_HEADER.pack(
            magic, len(segments), 2, (flash_code << 4) | 0xF, 0x40375000, 0xEE, b"\0\0\0",
            chip_id, 0, 0, 0xFFFF, b"\0" * 4, 1 if hash_appended else 0,
        )
    )  # fmt: skip
    checksum = CHECKSUM_SEED
    for i, seg in enumerate(segments):
        out += SEGMENT_HEADER.pack(0x3C000000 + 0x10000 * i, len(seg))
        out += seg
        for b in seg:
            checksum ^= b
    out += b"\0" * (15 - len(out) % 16)
    out.append(checksum)
    if hash_appended:
        out += hashlib.sha256(out).digest()
    return bytes(out)


def app_desc(
    *,
    version: str = "0.7.0",
    project: str = "flopshot",
    date: str = "Dec 11 2026",
    time: str = "10:20:30",
    idf: str = "v5.5",
    magic: int = APP_DESC_MAGIC,
) -> bytes:
    def text(value: str, n: int) -> bytes:
        raw = value.encode("ascii")[: n - 1]
        return raw + b"\0" * (n - len(raw))

    desc = struct.pack("<II8s", magic, 0, b"\0" * 8)
    desc += text(version, 32) + text(project, 32) + text(time, 16) + text(date, 16)
    desc += text(idf, 32) + bytes(range(32)) + b"\0" * 80
    assert len(desc) == 256
    return desc


def partition_table(entries: list[tuple[int, int, int, int, str]], *, md5: bool = True) -> bytes:
    """Entries (type, subtype, offset, size, label), the MD5 entry, FF to 0xC00."""
    out = bytearray()
    for ptype, subtype, offset, size, label in entries:
        out += PARTITION_ENTRY.pack(
            PARTITION_MAGIC, ptype, subtype, offset, size, label.encode().ljust(16, b"\0"), 0
        )
    if md5:
        out += PARTITION_MD5_BEGIN + hashlib.md5(out).digest()
    out += b"\xff" * (0xC00 - len(out))
    return bytes(out)


DEFAULT_TABLE = [
    (0x01, 0x02, 0x9000, 0x6000, "nvs"),
    (0x01, 0x01, 0xF000, 0x1000, "phy_init"),
    (0x00, 0x00, 0x10000, 0x100000, "factory"),
]


@dataclass
class ImageSpec:
    """The parts of a merged test file. Change a field for a broken file."""

    version: str = "0.7.0"
    project: str = "flopshot"
    boot_chip: int = CHIP_ID_ESP32S3
    app_chip: int = CHIP_ID_ESP32S3
    flash_code: int = FLASH_4MB
    table: list[tuple[int, int, int, int, str]] = field(default_factory=lambda: list(DEFAULT_TABLE))
    md5: bool = True
    app_offset: int = 0x10000
    app_payload: int = 3000  # bytes after the descriptor in the first segment
    desc_magic: int = APP_DESC_MAGIC


def app_image(spec: ImageSpec) -> bytes:
    first = app_desc(version=spec.version, project=spec.project, magic=spec.desc_magic)
    first += bytes((i * 7) & 0xFF for i in range(spec.app_payload))
    second = bytes((i * 13 + 5) & 0xFF for i in range(1500))
    return esp_image([first, second], chip_id=spec.app_chip, flash_code=spec.flash_code)


def bootloader_image(spec: ImageSpec) -> bytes:
    return esp_image(
        [b"\x50" + bytes(range(1, 200)), bytes(600)],
        chip_id=spec.boot_chip,
        flash_code=spec.flash_code,
    )


def merged_image(spec: ImageSpec | None = None) -> bytes:
    """The merged file: bootloader, FF to 0x8000, table, FF to the app, the app."""
    spec = spec or ImageSpec()
    out = bytearray(bootloader_image(spec))
    out += b"\xff" * (PARTITION_TABLE_OFFSET - len(out))
    out += partition_table(spec.table, md5=spec.md5)
    out += b"\xff" * (spec.app_offset - len(out))
    out += app_image(spec)
    return bytes(out)
