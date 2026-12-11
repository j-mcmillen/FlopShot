"""Inspection of a firmware file before an update (issue #195). Pure Python: no esptool.

The file must be the merged binary that ``idf.py merge-bin`` makes for the address 0x0
(firmware README, section "Build"). Its layout:

- Offset 0x0: the second-stage bootloader, an ESP image for the ESP32-S3.
- Offset 0x8000: the partition table (``CONFIG_PARTITION_TABLE_OFFSET``, the ESP-IDF default).
- The offset of the factory app partition in that table (0x10000 with the default table): the
  application, an ESP image that starts with the application descriptor ``esp_app_desc_t``.

The module accepts ONLY this merged file. A plain application image (``flopshot.bin``, for the
address 0x10000) is refused with a text that says so: a write of it at 0x0 would replace the
bootloader, and the controller would not start (owner decision 3, 11 December 2026: a file that
is not recognisable as FlopShot firmware is refused, with no override).

The ESP image format (ESP-IDF ``esp_app_format.h``, esptool ``bin_image.py``):

- Header, 24 bytes: magic 0xE9, segment count, SPI mode, SPI speed (low 4 bits) and flash size
  (high 4 bits), entry address; the extended header: WP pin, 3 drive bytes, chip id (16 bits,
  ESP32-S3 = 9), minimum chip revision (8 bits, old), minimum and maximum chip revision (16
  bits each), 4 reserved bytes, ``hash_appended``.
- Segments: load address and data length (32 bits each), then the data.
- Padding with zeros so that the checksum byte is the last byte of a 16-byte block. The
  checksum is 0xEF XOR each data byte of each segment.
- If ``hash_appended`` is 1: the SHA-256 of all bytes from the header to the checksum byte.
  ESP-IDF builds the bootloader and the application with it. This module requires it for both.

The partition table: entries of 32 bytes (magic bytes AA 50, type, subtype, offset, size,
label of 16 bytes, flags), the MD5 entry (EB EB, 14 bytes FF, the MD5 of the entries before
it), and FF bytes at the end. ESP-IDF writes the MD5 entry while ``CONFIG_PARTITION_TABLE_MD5``
is on (the default; the FlopShot build does not change it). This module refuses a table without
it. An application partition must start at a multiple of 0x10000, at 0x10000 or later.

The application descriptor is at the start of the data of the first segment of the
application (``esp_ota_get_partition_description`` reads it there): magic word 0xABCD5432,
secure version, 8 reserved bytes, version[32], project_name[32], time[16], date[16],
idf_ver[32], app_elf_sha256[32].

After the end of the application image, the file may hold only 0xFF bytes (``merge-bin
--pad-to-size`` adds them).

Limits by design (the module cannot see these):

- The bootloader is not compared with a FlopShot bootloader. A different ESP32-S3 bootloader
  with a FlopShot application is accepted.
- The project name ``flopshot`` is the only identity of the application. A different program
  with the project name ``flopshot`` and a correct version is accepted.
- A file built before issue #195 has the git hash as its version: it is refused
  (``BAD_VERSION``).
"""

from __future__ import annotations

import codecs
import hashlib
import ntpath
import os
import re
import stat
import struct
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path

import numpy as np

#: The project name in ``project(flopshot)`` of software/firmware/CMakeLists.txt.
PROJECT_NAME = "flopshot"
#: The chip of the controller board.
CHIP_ID_ESP32S3 = 9
CHIP_NAME = "ESP32-S3"
#: Chip ids of the ESP image header (esptool ``IMAGE_CHIP_ID``), for the refusal text.
CHIP_NAMES = {
    0: "ESP32",
    2: "ESP32-S2",
    5: "ESP32-C3",
    9: "ESP32-S3",
    12: "ESP32-C2",
    13: "ESP32-C6",
    16: "ESP32-H2",
    18: "ESP32-P4",
    23: "ESP32-C5",
}

IMAGE_MAGIC = 0xE9
CHECKSUM_SEED = 0xEF
MAX_SEGMENTS = 16
#: The image header with the extended header (24 bytes).
IMAGE_HEADER = struct.Struct("<BBBBIB3sHBHH4sB")
SEGMENT_HEADER = struct.Struct("<II")

PARTITION_TABLE_OFFSET = 0x8000
PARTITION_TABLE_MAX = 0xC00
PARTITION_ENTRY = struct.Struct("<2sBBII16sI")
PARTITION_MAGIC = b"\xaa\x50"
PARTITION_MD5_BEGIN = b"\xeb\xeb" + b"\xff" * 14
PARTITION_TYPE_APP = 0x00
PARTITION_SUBTYPE_FACTORY = 0x00
PARTITION_SUBTYPE_OTA_0 = 0x10

APP_DESC_MAGIC = 0xABCD5432
APP_DESC_SIZE = 256
#: Offsets in ``esp_app_desc_t``.
_DESC_FIELDS = {
    "version": (16, 32),
    "project_name": (48, 32),
    "time": (80, 16),
    "date": (96, 16),
    "idf_ver": (112, 32),
}
_DESC_ELF_SHA = (144, 32)

#: The flash size of the image header (high 4 bits of byte 3), in bytes.
FLASH_SIZES = {code: (1 << code) * 1024 * 1024 for code in range(8)}
#: The largest file that ``inspect_image`` reads: the flash of the controller (4 MB) has
#: space for less. A larger file is refused before it is read.
MAX_FILE_SIZE = 16 * 1024 * 1024
#: An application partition starts at a multiple of this (ESP-IDF partition rules).
APP_ALIGN = 0x10000
#: The largest ``<file>.sha256`` file that is read.
MAX_SHA256_FILE = 64 * 1024
#: True on Windows: the reserved device names (CON, NUL, COM1 ...) are refused. A variable so
#: that the tests can check the refusal on each system without a device.
_WINDOWS = os.name == "nt"

#: A firmware version: three numbers, and an optional suffix (``0.6.0``, ``0.7.0-rc1``,
#: ``0.6.0-sim``). A ``git describe`` text such as ``v0.6.0-3-g1a2b3c4`` or ``1a2b3c4-dirty``
#: does not parse: such a build did not take its version from ``FW_VERSION``.
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?$")


class Refusal(StrEnum):
    """Why a file is not accepted."""

    UNREADABLE = "unreadable"
    EMPTY = "empty"
    TOO_LARGE = "too_large"
    NOT_ESP_IMAGE = "not_esp_image"
    WRONG_CHIP = "wrong_chip"
    TRUNCATED = "truncated"
    DAMAGED = "damaged"
    PLAIN_APP_IMAGE = "plain_app_image"
    NO_PARTITION_TABLE = "no_partition_table"
    PARTITION_TABLE_DAMAGED = "partition_table_damaged"
    NO_APP_PARTITION = "no_app_partition"
    BAD_APP_OFFSET = "bad_app_offset"
    APP_TOO_LARGE = "app_too_large"
    TRAILING_DATA = "trailing_data"
    NO_APP_DESCRIPTOR = "no_app_descriptor"
    NOT_FLOPSHOT = "not_flopshot"
    BAD_VERSION = "bad_version"
    SHA256_MISMATCH = "sha256_mismatch"


class ImageError(Exception):
    """The file is refused. ``reason`` is the code, ``text`` (also ``str()``) the words."""

    def __init__(self, reason: Refusal, text: str) -> None:
        super().__init__(text)
        self.reason = reason
        self.text = text


@dataclass(frozen=True, slots=True)
class FirmwareImage:
    """A merged firmware file that passed all checks. ``data`` is the content that was
    checked: the update writes these bytes, not the file again."""

    path: Path
    size: int
    sha256: str
    chip: str
    flash_size: int  # bytes, from the image header of the bootloader
    bootloader_size: int
    app_offset: int
    app_size: int
    app_partition_size: int
    project_name: str
    version: str
    build_date: str
    build_time: str
    idf_version: str
    app_elf_sha256: str
    data: bytes = field(repr=False, compare=False)
    #: The name of the ``<file>.sha256`` file next to the file whose SHA-256 agrees (the CI
    #: build gives one), or None if there is no such file.
    sha256_file: str | None = None

    def report_lines(self) -> list[str]:
        """The report for a person, one item for each line."""
        mb = self.flash_size // (1024 * 1024)
        checked = f"agrees with {self.sha256_file}" if self.sha256_file else "no .sha256 file"
        return [
            f"File            {self.path}",
            f"Size            {self.size} bytes",
            f"SHA-256         {self.sha256} ({checked})",
            f"Chip            {self.chip}",
            f"Project         {self.project_name}",
            f"Version         {self.version}",
            f"Built           {self.build_date} {self.build_time}",
            f"ESP-IDF         {self.idf_version}",
            f"Flash size      {mb} MB (image header)",
            f"Application     at 0x{self.app_offset:x}, {self.app_size} bytes, "
            f"partition {self.app_partition_size} bytes",
        ]


@dataclass(frozen=True, slots=True)
class _Image:
    """One ESP image in the file."""

    offset: int
    end: int  # the first byte after the image (after the SHA-256 if it has one)
    chip_id: int
    flash_code: int
    first_segment: tuple[int, int]  # (file offset of the data, length)


def _xor(data: bytes | memoryview) -> int:
    if not len(data):
        return 0
    return int(np.bitwise_xor.reduce(np.frombuffer(data, dtype=np.uint8)))


def _chip_name(chip_id: int) -> str:
    return CHIP_NAMES.get(chip_id, f"chip id {chip_id}")


def _read_image(data: bytes, offset: int, what: str) -> _Image:
    """Walk one ESP image: header, segments, checksum and appended SHA-256."""
    view = memoryview(data)
    if offset + IMAGE_HEADER.size > len(data):
        raise ImageError(Refusal.TRUNCATED, f"The file ends in the header of the {what}.")
    (
        magic,
        count,
        _spi_mode,
        speed_size,
        _entry,
        _wp,
        _drv,
        chip_id,
        _min_rev,
        _min_rev_full,
        _max_rev_full,
        _reserved,
        hash_appended,
    ) = IMAGE_HEADER.unpack_from(data, offset)
    if magic != IMAGE_MAGIC:
        raise ImageError(
            Refusal.NOT_ESP_IMAGE,
            f"The {what} at 0x{offset:x} is not an ESP image (the first byte is 0x{magic:02x}, "
            f"not 0x{IMAGE_MAGIC:02x}).",
        )
    if chip_id != CHIP_ID_ESP32S3:
        raise ImageError(
            Refusal.WRONG_CHIP,
            f"The {what} is for the {_chip_name(chip_id)}. The controller is an {CHIP_NAME}.",
        )
    if not 1 <= count <= MAX_SEGMENTS:
        raise ImageError(Refusal.DAMAGED, f"The {what} has {count} segments (1 to 16 is correct).")
    if hash_appended != 1:
        raise ImageError(
            Refusal.DAMAGED,
            f"The {what} has no appended SHA-256 (hash_appended is {hash_appended}, not 1). "
            "ESP-IDF builds each image with it. The file is damaged or it is not an ESP-IDF "
            "build.",
        )
    pos = offset + IMAGE_HEADER.size
    checksum = CHECKSUM_SEED
    first: tuple[int, int] | None = None
    for i in range(count):
        if pos + SEGMENT_HEADER.size > len(data):
            raise ImageError(Refusal.TRUNCATED, f"The file ends in segment {i + 1} of the {what}.")
        _load, length = SEGMENT_HEADER.unpack_from(data, pos)
        pos += SEGMENT_HEADER.size
        if pos + length > len(data):
            raise ImageError(
                Refusal.TRUNCATED,
                f"The file ends in segment {i + 1} of the {what}: the segment has {length} bytes.",
            )
        if first is None:
            first = (pos, length)
        checksum ^= _xor(view[pos : pos + length])
        pos += length
    pos += 15 - (pos - offset) % 16  # the checksum is the last byte of a 16-byte block
    if pos >= len(data):
        raise ImageError(Refusal.TRUNCATED, f"The file ends before the checksum of the {what}.")
    if data[pos] != checksum:
        raise ImageError(
            Refusal.DAMAGED,
            f"The checksum of the {what} is not correct. The file is damaged.",
        )
    pos += 1
    if pos + 32 > len(data):
        raise ImageError(Refusal.TRUNCATED, f"The file ends before the SHA-256 of the {what}.")
    if hashlib.sha256(view[offset:pos]).digest() != data[pos : pos + 32]:
        raise ImageError(
            Refusal.DAMAGED, f"The SHA-256 of the {what} is not correct. The file is damaged."
        )
    pos += 32
    assert first is not None
    return _Image(offset, pos, chip_id, speed_size >> 4, first)


def _starts_with_app_desc(data: bytes, image: _Image) -> bool:
    start, length = image.first_segment
    return length >= 4 and struct.unpack_from("<I", data, start)[0] == APP_DESC_MAGIC


def _find_app_partition(data: bytes) -> tuple[int, int]:
    """The (offset, size) of the factory app partition, or of ota_0 without a factory app."""
    table = data[PARTITION_TABLE_OFFSET : PARTITION_TABLE_OFFSET + PARTITION_TABLE_MAX]
    if len(table) < PARTITION_ENTRY.size or table[:2] != PARTITION_MAGIC:
        raise ImageError(
            Refusal.NO_PARTITION_TABLE,
            f"The file has no partition table at 0x{PARTITION_TABLE_OFFSET:x}. Use the merged "
            "file of 'idf.py merge-bin' (firmware README, section \"Build\").",
        )
    apps: dict[int, tuple[int, int]] = {}
    md5_found = False
    pos = 0
    while pos + PARTITION_ENTRY.size <= len(table):
        entry = table[pos : pos + PARTITION_ENTRY.size]
        if entry[:16] == PARTITION_MD5_BEGIN:
            if hashlib.md5(table[:pos]).digest() != entry[16:]:
                raise ImageError(
                    Refusal.PARTITION_TABLE_DAMAGED,
                    "The MD5 sum of the partition table is not correct. The file is damaged.",
                )
            md5_found = True
            pos += PARTITION_ENTRY.size
            continue
        if entry[:2] != PARTITION_MAGIC:
            if entry != b"\xff" * PARTITION_ENTRY.size:
                raise ImageError(
                    Refusal.PARTITION_TABLE_DAMAGED,
                    f"Entry {pos // PARTITION_ENTRY.size + 1} of the partition table is not "
                    "correct. The file is damaged.",
                )
            break
        _magic, ptype, subtype, p_offset, p_size, _label, _flags = PARTITION_ENTRY.unpack(entry)
        if ptype == PARTITION_TYPE_APP:
            apps.setdefault(subtype, (p_offset, p_size))
        pos += PARTITION_ENTRY.size
    if not md5_found:
        raise ImageError(
            Refusal.PARTITION_TABLE_DAMAGED,
            "The partition table has no MD5 entry. The ESP-IDF build of FlopShot always writes "
            "one (CONFIG_PARTITION_TABLE_MD5). The file is damaged or it is not a FlopShot build.",
        )
    for subtype in (PARTITION_SUBTYPE_FACTORY, PARTITION_SUBTYPE_OTA_0):
        if subtype in apps:
            offset, size = apps[subtype]
            if offset < APP_ALIGN or offset % APP_ALIGN:
                raise ImageError(
                    Refusal.BAD_APP_OFFSET,
                    f"The partition table puts the application at 0x{offset:x}. An application "
                    f"partition starts at a multiple of 0x{APP_ALIGN:x}, at 0x{APP_ALIGN:x} or "
                    "later (after the bootloader and the partition table). The partition table "
                    "is not correct.",
                )
            return offset, size
    raise ImageError(Refusal.NO_APP_PARTITION, "The partition table has no factory app partition.")


def _c_text(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")


def inspect_bytes(data: bytes, path: Path | str = "<bytes>") -> FirmwareImage:
    """Check the content of a firmware file. Raises ``ImageError`` with the reason."""
    path = Path(path)
    if not data:
        raise ImageError(Refusal.EMPTY, "The file is empty.")
    boot = _read_image(data, 0, "bootloader")
    flash_size = FLASH_SIZES.get(boot.flash_code)
    if _starts_with_app_desc(data, boot):
        raise ImageError(
            Refusal.PLAIN_APP_IMAGE,
            "This is an application image only (for the address 0x10000). The update needs the "
            "merged file of 'idf.py merge-bin' for the address 0x0, with the bootloader and the "
            'partition table (firmware README, section "Build").',
        )
    if flash_size is None:
        raise ImageError(
            Refusal.DAMAGED,
            f"The image header gives an unknown flash size (code {boot.flash_code}).",
        )
    if len(data) > flash_size:
        raise ImageError(
            Refusal.TOO_LARGE,
            f"The file has {len(data)} bytes. That is more than the flash size of its image "
            f"header ({flash_size // (1024 * 1024)} MB).",
        )
    if boot.end > PARTITION_TABLE_OFFSET:
        raise ImageError(
            Refusal.DAMAGED,
            f"The bootloader ends at 0x{boot.end:x}, after the start of the partition table.",
        )
    app_offset, app_partition_size = _find_app_partition(data)
    if app_offset >= len(data):
        raise ImageError(
            Refusal.TRUNCATED,
            f"The file ends before the application (0x{app_offset:x}).",
        )
    app = _read_image(data, app_offset, "application")
    app_size = app.end - app_offset
    if app_size > app_partition_size:
        raise ImageError(
            Refusal.APP_TOO_LARGE,
            f"The application has {app_size} bytes. Its partition has {app_partition_size} bytes.",
        )
    tail = data[app.end :]
    if tail.strip(b"\xff"):
        first = app.end + len(tail) - len(tail.lstrip(b"\xff"))
        raise ImageError(
            Refusal.TRAILING_DATA,
            f"The file has data after the end of the application, at 0x{first:x}. A merged file "
            "of 'idf.py merge-bin' has only 0xFF bytes there. The file is damaged, or it is not "
            "a merged file.",
        )
    start, length = app.first_segment
    if length < APP_DESC_SIZE or not _starts_with_app_desc(data, app):
        raise ImageError(
            Refusal.NO_APP_DESCRIPTOR,
            "The application has no application description (esp_app_desc_t).",
        )
    desc = data[start : start + APP_DESC_SIZE]
    texts = {name: _c_text(desc[o : o + n]) for name, (o, n) in _DESC_FIELDS.items()}
    o, n = _DESC_ELF_SHA
    if texts["project_name"] != PROJECT_NAME:
        raise ImageError(
            Refusal.NOT_FLOPSHOT,
            f"The project name of the application is '{texts['project_name']}', not "
            f"'{PROJECT_NAME}'. This is not FlopShot firmware.",
        )
    version = texts["version"]
    if not VERSION_RE.match(version):
        raise ImageError(
            Refusal.BAD_VERSION,
            f"The version of the application is '{version}'. A FlopShot firmware version has "
            "the form 0.6.0. The build did not take its version from FW_VERSION (firmware "
            'README, section "Build").',
        )
    return FirmwareImage(
        path=path,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        chip=CHIP_NAME,
        flash_size=flash_size,
        bootloader_size=boot.end,
        app_offset=app_offset,
        app_size=app_size,
        app_partition_size=app_partition_size,
        project_name=texts["project_name"],
        version=version,
        build_date=texts["date"],
        build_time=texts["time"],
        idf_version=texts["idf_ver"],
        app_elf_sha256=desc[o : o + n].hex(),
        data=data,
    )


#: The first token of 64 hex digits (not a part of a longer hex token).
_SHA256_TEXT = re.compile(r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{64})(?![0-9A-Fa-f])")


def _decode_text(raw: bytes) -> str:
    """Text by its byte order mark: UTF-8 with or without a BOM, UTF-16 LE or BE (Windows
    PowerShell 5 writes UTF-16 LE with a BOM for ``>``)."""
    if raw.startswith(codecs.BOM_UTF8):
        return raw[len(codecs.BOM_UTF8) :].decode("utf-8", errors="replace")
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def sha256_from_text(text: str) -> str | None:
    """The first token of 64 hex digits in the text of a ``.sha256`` file, in lower case.
    It covers ``sha256sum`` ("<hash>  <name>", "<hash> *<name>"), the hash alone, and the
    table of PowerShell ``Get-FileHash``. None if there is no such token."""
    match = _SHA256_TEXT.search(text)
    return match.group(1).lower() if match else None


def _check_sha256_file(path: Path, sha256: str) -> str | None:
    """If ``<file>.sha256`` exists next to the file, its hash must agree (see
    ``sha256_from_text``). Returns its name, or None if there is none."""
    side = path.with_name(path.name + ".sha256")
    if not side.is_file():
        return None
    try:
        with side.open("rb") as f:
            raw = f.read(MAX_SHA256_FILE)
    except OSError as exc:
        raise ImageError(Refusal.UNREADABLE, f"Cannot read {side.name}: {exc}") from exc
    expected = sha256_from_text(_decode_text(raw))
    if expected is None:
        raise ImageError(Refusal.SHA256_MISMATCH, f"{side.name} has no SHA-256 value.")
    if expected != sha256:
        raise ImageError(
            Refusal.SHA256_MISMATCH,
            f"The SHA-256 of the file does not agree with {side.name}. The file is damaged or "
            "it is not the file of that build.",
        )
    return side.name


def _read_file(path: Path) -> bytes:
    """Read the file after the checks that do not open it: not a reserved device name of
    Windows, a regular file, not larger than ``MAX_FILE_SIZE``."""
    if _WINDOWS and ntpath.isreserved(str(path)):
        raise ImageError(
            Refusal.UNREADABLE,
            f"{path} is a reserved device name of Windows, not a file. Give the path of the "
            "firmware file.",
        )
    try:
        info = os.stat(path)
    except (OSError, ValueError) as exc:
        raise ImageError(Refusal.UNREADABLE, f"Cannot read {path}: {exc}") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ImageError(
            Refusal.UNREADABLE,
            f"{path} is not a regular file (a folder or a device). Give the path of the firmware "
            "file.",
        )
    if info.st_size > MAX_FILE_SIZE:
        raise ImageError(
            Refusal.TOO_LARGE,
            f"The file has {info.st_size} bytes. A firmware file has less than "
            f"{MAX_FILE_SIZE // (1024 * 1024)} MB.",
        )
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_FILE_SIZE + 1)
    except (OSError, ValueError) as exc:
        raise ImageError(Refusal.UNREADABLE, f"Cannot read {path}: {exc}") from exc
    if len(data) > MAX_FILE_SIZE:  # the file became larger after the stat
        raise ImageError(
            Refusal.TOO_LARGE, f"The file has more than {MAX_FILE_SIZE // (1024 * 1024)} MB."
        )
    return data


def inspect_image(path: Path | str) -> FirmwareImage:
    """Read and check a firmware file. Raises ``ImageError`` with the reason, and no other
    exception.

    If a file ``<file>.sha256`` lies next to it (the CI build gives one), its SHA-256 must
    agree."""
    try:
        path = Path(path)
        data = _read_file(path)
        image = inspect_bytes(data, path)
        side = _check_sha256_file(path, image.sha256)
    except ImageError:
        raise
    except Exception as exc:  # a fault of this module: a refusal, not a crash of the caller
        raise ImageError(
            Refusal.UNREADABLE, f"The check of the file failed: {type(exc).__name__}: {exc}"
        ) from exc
    return replace(image, sha256_file=side) if side else image
