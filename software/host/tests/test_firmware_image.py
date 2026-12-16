"""The firmware file check (flopshot.firmware.image, issue #195): a good merged file gives its
report, and each broken file is refused with its reason."""

from __future__ import annotations

import codecs
import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest
from firmware_images import (
    DEFAULT_TABLE,
    ImageSpec,
    app_image,
    bootloader_image,
    esp_image,
    merged_image,
    partition_table,
)

from flopshot.firmware import image as firmware_image
from flopshot.firmware.image import (
    MAX_FILE_SIZE,
    PARTITION_TABLE_OFFSET,
    ImageError,
    Refusal,
    inspect_bytes,
    inspect_image,
    sha256_from_text,
)

FIRMWARE = Path(__file__).resolve().parents[2] / "firmware"


def _refusal(data: bytes) -> Refusal:
    with pytest.raises(ImageError) as info:
        inspect_bytes(data)
    assert str(info.value) == info.value.text and info.value.text
    return info.value.reason


def test_the_merged_file_gives_the_report(tmp_path: Path) -> None:
    data = merged_image(ImageSpec(version="0.7.0"))
    path = tmp_path / "fw.bin"
    path.write_bytes(data)
    image = inspect_image(path)
    assert image.version == "0.7.0"
    assert image.project_name == "flopshot"
    assert image.chip == "ESP32-S3"
    assert image.flash_size == 4 * 1024 * 1024
    assert image.app_offset == 0x10000
    assert image.app_partition_size == 0x100000
    assert image.app_size == len(app_image(ImageSpec()))
    assert image.bootloader_size == len(bootloader_image(ImageSpec()))
    assert image.size == len(data)
    assert image.sha256 == hashlib.sha256(data).hexdigest()
    assert image.build_date == "Dec 11 2026" and image.build_time == "10:20:30"
    assert image.idf_version == "v5.5"
    assert image.app_elf_sha256 == bytes(range(32)).hex()
    assert image.data == data
    text = "\n".join(image.report_lines())
    assert "0.7.0" in text and image.sha256 in text and "4 MB" in text


def test_a_sha256_file_next_to_the_file_is_checked(tmp_path: Path) -> None:
    data = merged_image()
    path = tmp_path / "flopshot-firmware-0.7.0-esp32s3.bin"
    path.write_bytes(data)
    assert inspect_image(path).sha256_file is None
    side = tmp_path / (path.name + ".sha256")
    side.write_text(f"{hashlib.sha256(data).hexdigest().upper()}  {path.name}\n", "utf-8")
    image = inspect_image(path)
    assert image.sha256_file == side.name
    assert f"agrees with {side.name}" in "\n".join(image.report_lines())
    side.write_text(f"{'0' * 64}  {path.name}\n", "utf-8")
    with pytest.raises(ImageError) as info:
        inspect_image(path)
    assert info.value.reason is Refusal.SHA256_MISMATCH
    side.write_text("no hash here\n", "utf-8")
    with pytest.raises(ImageError) as info:
        inspect_image(path)
    assert info.value.reason is Refusal.SHA256_MISMATCH


def _side_texts(digest: str) -> dict[str, bytes]:
    """The .sha256 files of the usual tools (the probe of the review of #197)."""
    table = (
        "\r\nAlgorithm       Hash                                                          "
        "         Path\r\n---------       ----                                            "
        f"                       ----\r\nSHA256          {digest.upper()}       C:\\x\\fw.bin\r\n"
    )
    return {
        "sha256sum": f"{digest}  fw.bin\n".encode(),
        "sha256sum binary mode": f"{digest} *fw.bin\n".encode(),
        "PowerShell > (UTF-16 LE)": (digest.upper() + "\r\n").encode("utf-16"),
        "UTF-16 BE with BOM": codecs.BOM_UTF16_BE + (digest + "\n").encode("utf-16-be"),
        "UTF-8 with BOM": (digest.upper() + "\r\n").encode("utf-8-sig"),
        "Get-FileHash table": table.encode("utf-8"),
        "Get-FileHash table (UTF-16)": table.encode("utf-16"),
    }


@pytest.mark.parametrize("kind", list(_side_texts("0" * 64)))
def test_the_sha256_file_of_each_usual_tool_is_read(tmp_path: Path, kind: str) -> None:
    data = merged_image()
    digest = hashlib.sha256(data).hexdigest()
    path = tmp_path / "fw.bin"
    path.write_bytes(data)
    side = tmp_path / "fw.bin.sha256"
    side.write_bytes(_side_texts(digest)[kind])
    assert inspect_image(path).sha256_file == "fw.bin.sha256"
    other = hashlib.sha256(b"other").hexdigest()
    side.write_bytes(_side_texts(other)[kind])
    with pytest.raises(ImageError) as info:
        inspect_image(path)
    assert info.value.reason is Refusal.SHA256_MISMATCH


def test_sha256_from_text_takes_the_first_64_digit_token() -> None:
    a, b = "a" * 64, "b" * 64
    assert sha256_from_text(f"{a}  {b}.bin\n") == a
    assert sha256_from_text(f"x {a.upper()}\n") == a
    assert sha256_from_text("c" * 65) is None  # a longer hex token is not a SHA-256
    assert sha256_from_text("no hash") is None


@pytest.mark.parametrize("name", ["CON", "nul", "COM1.bin", "LPT3", r"C:\firmware\AUX.bin"])
def test_a_reserved_device_name_is_refused_without_an_open(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows device names: the check uses the name only. Each system runs it: the test
    sets the Windows switch, and a stat or an open fails the test."""
    monkeypatch.setattr(firmware_image, "_WINDOWS", True)

    def no_access(*args: object, **kw: object) -> None:
        raise AssertionError("the device was opened")

    monkeypatch.setattr(firmware_image.os, "stat", no_access)
    monkeypatch.setattr(firmware_image, "open", no_access, raising=False)
    with pytest.raises(ImageError) as info:
        inspect_image(name)
    assert info.value.reason is Refusal.UNREADABLE and "reserved device name" in info.value.text


def test_a_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ImageError) as info:
        inspect_image(tmp_path)
    assert info.value.reason is Refusal.UNREADABLE and "not a regular file" in info.value.text


def test_a_file_larger_than_16_mb_is_refused_before_it_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big = tmp_path / "big.bin"
    with big.open("wb") as f:
        f.truncate(MAX_FILE_SIZE + 1)

    def no_read(*args: object, **kw: object) -> None:
        raise AssertionError("the file was read")

    monkeypatch.setattr(firmware_image, "open", no_read, raising=False)
    with pytest.raises(ImageError) as info:
        inspect_image(big)
    assert info.value.reason is Refusal.TOO_LARGE


def test_inspect_image_gives_only_image_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "fw.bin"
    path.write_bytes(merged_image())

    def broken(data: bytes, where: object) -> None:
        raise RuntimeError("a fault")

    monkeypatch.setattr(firmware_image, "inspect_bytes", broken)
    with pytest.raises(ImageError) as info:
        inspect_image(path)
    assert "RuntimeError: a fault" in info.value.text
    with pytest.raises(ImageError):
        inspect_image("bad\0name.bin")  # ValueError of the system call


def test_the_app_is_found_at_the_offset_of_the_partition_table() -> None:
    table = [
        e if e[4] != "factory" else (0, 0, 0x20000, 0x180000, "factory") for e in DEFAULT_TABLE
    ]
    image = inspect_bytes(merged_image(ImageSpec(table=table, app_offset=0x20000)))
    assert image.app_offset == 0x20000 and image.app_partition_size == 0x180000


def test_without_a_factory_partition_ota_0_is_the_app() -> None:
    table = [
        (0x01, 0x02, 0x9000, 0x4000, "nvs"),
        (0x01, 0x00, 0xD000, 0x2000, "otadata"),
        (0x00, 0x10, 0x10000, 0x100000, "ota_0"),
        (0x00, 0x11, 0x110000, 0x100000, "ota_1"),
    ]
    assert inspect_bytes(merged_image(ImageSpec(table=table))).app_offset == 0x10000


def test_a_table_without_the_md5_entry_is_refused() -> None:
    """ESP-IDF writes the MD5 entry (CONFIG_PARTITION_TABLE_MD5, on in the FlopShot build)."""
    with pytest.raises(ImageError) as info:
        inspect_bytes(merged_image(ImageSpec(md5=False)))
    assert info.value.reason is Refusal.PARTITION_TABLE_DAMAGED and "MD5" in info.value.text


@pytest.mark.parametrize("offset", [0x0, 0x8000, 0x9000, 0x10100, 0x18000])
def test_an_app_partition_at_a_wrong_offset_is_refused(offset: int) -> None:
    table = [e if e[4] != "factory" else (0, 0, offset, 0x100000, "factory") for e in DEFAULT_TABLE]
    with pytest.raises(ImageError) as info:
        inspect_bytes(merged_image(ImageSpec(table=table)))
    assert info.value.reason is Refusal.BAD_APP_OFFSET
    assert f"0x{offset:x}" in info.value.text and "0x10000" in info.value.text


@pytest.mark.parametrize("version", ["0.6.0", "1.12.3", "0.7.0-rc1", "0.6.0-sim"])
def test_firmware_versions_parse(version: str) -> None:
    assert inspect_bytes(merged_image(ImageSpec(version=version))).version == version


@pytest.mark.parametrize("version", ["", "v0.6.0-3-g1a2b3c4", "1a2b3c4-dirty", "0.6", "1"])
def test_a_version_that_does_not_parse_is_refused(version: str) -> None:
    assert _refusal(merged_image(ImageSpec(version=version))) is Refusal.BAD_VERSION


def test_an_empty_file_is_refused() -> None:
    assert _refusal(b"") is Refusal.EMPTY


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ImageError) as info:
        inspect_image(tmp_path / "none.bin")
    assert info.value.reason is Refusal.UNREADABLE


def test_a_file_that_is_not_an_esp_image_is_refused() -> None:
    assert _refusal(b"PK\x03\x04" + bytes(5000)) is Refusal.NOT_ESP_IMAGE
    data = bytearray(merged_image())
    data[0] = 0xE8
    assert _refusal(bytes(data)) is Refusal.NOT_ESP_IMAGE


def test_an_image_for_another_chip_is_refused() -> None:
    with pytest.raises(ImageError) as info:
        inspect_bytes(merged_image(ImageSpec(boot_chip=0)))
    assert info.value.reason is Refusal.WRONG_CHIP and "for the ESP32." in info.value.text
    assert _refusal(merged_image(ImageSpec(app_chip=5))) is Refusal.WRONG_CHIP


def test_a_plain_application_image_is_refused_with_its_own_reason() -> None:
    with pytest.raises(ImageError) as info:
        inspect_bytes(app_image(ImageSpec()))
    assert info.value.reason is Refusal.PLAIN_APP_IMAGE
    assert "merge-bin" in info.value.text and "0x0" in info.value.text


def test_a_bootloader_without_a_partition_table_is_refused() -> None:
    assert _refusal(bootloader_image(ImageSpec())) is Refusal.NO_PARTITION_TABLE
    data = merged_image()
    assert _refusal(data[:PARTITION_TABLE_OFFSET]) is Refusal.NO_PARTITION_TABLE


def test_a_damaged_partition_table_is_refused() -> None:
    data = bytearray(merged_image())
    data[PARTITION_TABLE_OFFSET + 40] ^= 0x01  # in entry 2, before the MD5 entry
    assert _refusal(bytes(data)) is Refusal.PARTITION_TABLE_DAMAGED
    data = bytearray(merged_image())
    data[PARTITION_TABLE_OFFSET + 3 * 32 + 20] ^= 0xFF  # the MD5 sum
    assert _refusal(bytes(data)) is Refusal.PARTITION_TABLE_DAMAGED


def test_a_table_without_an_app_partition_is_refused() -> None:
    table = [e for e in DEFAULT_TABLE if e[0] != 0]
    assert _refusal(merged_image(ImageSpec(table=table))) is Refusal.NO_APP_PARTITION


def test_an_app_larger_than_its_partition_is_refused() -> None:
    table = [e if e[4] != "factory" else (0, 0, 0x10000, 0x800, "factory") for e in DEFAULT_TABLE]
    assert _refusal(merged_image(ImageSpec(table=table))) is Refusal.APP_TOO_LARGE


def test_an_app_without_the_descriptor_is_refused() -> None:
    assert _refusal(merged_image(ImageSpec(desc_magic=0x12345678))) is Refusal.NO_APP_DESCRIPTOR


def test_another_project_is_refused() -> None:
    with pytest.raises(ImageError) as info:
        inspect_bytes(merged_image(ImageSpec(project="hello_world")))
    assert info.value.reason is Refusal.NOT_FLOPSHOT and "hello_world" in info.value.text


@pytest.mark.parametrize("cut", [1, 20, 33, 600, 2000])
def test_a_truncated_file_is_refused(cut: int) -> None:
    data = merged_image()
    assert _refusal(data[:-cut]) is Refusal.TRUNCATED


def test_a_file_that_ends_before_the_app_is_refused() -> None:
    data = merged_image()
    assert _refusal(data[: PARTITION_TABLE_OFFSET + 0xC00]) is Refusal.TRUNCATED


def test_a_changed_byte_in_a_segment_is_found() -> None:
    data = merged_image()
    for where in (0x10000 + 24 + 8 + 300, 200):  # the app, the bootloader
        bad = bytearray(data)
        bad[where] ^= 0x40
        assert _refusal(bytes(bad)) is Refusal.DAMAGED


def _with_bootloader(boot: bytes) -> bytes:
    """A good merged file with ``boot`` in place of its bootloader (FF up to 0x8000)."""
    good = merged_image()
    return boot + b"\xff" * (PARTITION_TABLE_OFFSET - len(boot)) + good[PARTITION_TABLE_OFFSET:]


def test_an_image_without_the_appended_sha256_is_refused() -> None:
    """ESP-IDF appends the SHA-256 to the bootloader and to the application."""
    boot = esp_image([bytes(range(100))], hash_appended=False)
    with pytest.raises(ImageError) as info:
        inspect_bytes(_with_bootloader(boot))
    assert info.value.reason is Refusal.DAMAGED and "bootloader" in info.value.text
    assert "SHA-256" in info.value.text
    data = bytearray(merged_image())
    data[0x10000 + 23] = 0  # hash_appended of the application
    with pytest.raises(ImageError) as info:
        inspect_bytes(bytes(data))
    assert info.value.reason is Refusal.DAMAGED and "application" in info.value.text
    data[0x10000 + 23] = 2
    assert _refusal(bytes(data)) is Refusal.DAMAGED


def test_the_checksum_is_checked() -> None:
    boot = bytearray(esp_image([bytes(range(100))]))
    assert inspect_bytes(_with_bootloader(bytes(boot))).version == "0.7.0"
    boot[-33] ^= 0x01  # the checksum byte (before the SHA-256)
    with pytest.raises(ImageError) as info:
        inspect_bytes(_with_bootloader(bytes(boot)))
    assert info.value.reason is Refusal.DAMAGED and "checksum" in info.value.text


def test_only_ff_bytes_may_follow_the_application() -> None:
    good = merged_image()
    assert inspect_bytes(good + b"\xff" * 100_000).size == len(good) + 100_000
    for tail, first in ((bytes(4096), 0), (b"\xff" * 50 + b"\x00", 50), (b"\x01", 0)):
        with pytest.raises(ImageError) as info:
            inspect_bytes(good + tail)
        assert info.value.reason is Refusal.TRAILING_DATA
        assert f"0x{len(good) + first:x}" in info.value.text


def test_a_file_of_esptool_merge_bin_with_padding_is_accepted(tmp_path: Path) -> None:
    """The real esptool (offline, no port) merges the three parts and pads the file to 4 MB."""
    spec = ImageSpec()
    parts = {
        "0x0": bootloader_image(spec),
        "0x8000": partition_table(DEFAULT_TABLE),
        "0x10000": app_image(spec),
    }
    args = []
    for address, content in parts.items():
        (tmp_path / f"{address}.bin").write_bytes(content)
        args += [address, str(tmp_path / f"{address}.bin")]
    out = tmp_path / "merged.bin"
    run = subprocess.run(
        [sys.executable, "-I", "-m", "esptool", "--chip", "esp32s3", "merge-bin",
         "--pad-to-size", "4MB", "-o", str(out), *args],
        capture_output=True, text=True, check=False, cwd=tmp_path, timeout=120,
    )  # fmt: skip
    assert run.returncode == 0, run.stdout + run.stderr
    image = inspect_image(out)
    assert image.size == 4 * 1024 * 1024 and image.version == "0.7.0"
    assert image.data[: len(merged_image())] == merged_image()


def test_a_file_larger_than_the_flash_is_refused() -> None:
    data = merged_image(ImageSpec(flash_code=0))  # 1 MB in the header
    assert inspect_bytes(data).flash_size == 1024 * 1024
    assert _refusal(data + b"\xff" * (1024 * 1024)) is Refusal.TOO_LARGE


def test_too_many_segments_is_damaged() -> None:
    data = bytearray(merged_image())
    data[1] = 40
    assert _refusal(bytes(data)) is Refusal.DAMAGED


def test_the_firmware_build_takes_the_descriptor_version_from_fw_version() -> None:
    """The version of esp_app_desc_t must be FW_VERSION of main.c (the hello record): the
    top-level CMakeLists.txt reads it with this pattern and sets PROJECT_VER before project()."""
    main_c = (FIRMWARE / "main" / "main.c").read_text(encoding="utf-8")
    cmake = (FIRMWARE / "CMakeLists.txt").read_text(encoding="utf-8")
    lines = re.findall(r'^#define[ \t]+FW_VERSION[ \t]+"([^"]+)"', main_c, re.M)
    assert len(lines) == 1
    from flopshot.firmware.image import VERSION_RE

    assert VERSION_RE.match(lines[0])
    assert "main/main.c" in cmake and "FW_VERSION" in cmake
    assert cmake.index("set(PROJECT_VER") < cmake.index("project(flopshot)")


def test_the_firmware_package_does_not_import_esptool() -> None:
    # Qt: tests/test_no_qt.py examines all the modules out of flopshot.ui (issue #250).
    code = (
        "import sys, flopshot.firmware, flopshot.firmware.image, flopshot.firmware.update, "
        "flopshot.firmware.esptool_flasher, flopshot.firmware.cli; "
        "bad = [m for m in sys.modules if m.split('.')[0] == 'esptool']; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
