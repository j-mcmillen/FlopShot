"""The version of the app, the changelog and the compatibility table agree with the code (#430)."""

from __future__ import annotations

import datetime
import importlib.metadata
import inspect
import re
import tomllib
from pathlib import Path

import pytest
from firmware_source import FIRMWARE_MAIN, FirmwareSource

from flopshot import __version__
from flopshot.dataset.export import EXPORT_FORMAT_VERSION
from flopshot.firmware.update import APP_MIN_PROTO, SUPPORTED_PROTOCOLS
from flopshot.link.client import LinkClient
from flopshot.sim.controller import PROTO as SIM_PROTO
from flopshot.storage import annotations, model
from flopshot.storage.results import ANALYSIS_FORMAT_VERSION

HOST = Path(__file__).resolve().parents[1]
COMPATIBILITY = Path(__file__).resolve().parents[2] / "docs" / "compatibility.md"
NOT_RELEASED = "not released yet"
#: ``X.Y.Z``, or ``X.Y.Z.devN`` between releases.
VERSION = re.compile(r"(\d+\.\d+\.\d+)(\.dev\d+)?")
HEADING = re.compile(rf"## \[(\d+\.\d+\.\d+)\] - (\d{{4}}-\d{{2}}-\d{{2}}|{NOT_RELEASED})")


def _version() -> tuple[str, bool]:
    """The version without the part ``.devN``, and True if it is a development version."""
    m = VERSION.fullmatch(__version__)
    assert m is not None, __version__
    return m.group(1), m.group(2) is not None


def _rows() -> list[dict[str, str]]:
    """The rows of the first table of the document, the first row first."""
    lines = COMPATIBILITY.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| App |"))
    table = []
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        table.append([cell.strip() for cell in line.strip("|").split("|")])
    return [dict(zip(table[0], row, strict=True)) for row in table[2:]]


def test_the_installed_version_is_the_version_of_the_code() -> None:
    assert importlib.metadata.version("flopshot") == __version__, "run 'uv sync'"
    project = tomllib.loads((HOST / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert "version" not in project  # one source: flopshot/__init__.py
    assert project["dynamic"] == ["version"]


def _heading(line: str) -> tuple[str, str]:
    """The version and the date (or ``NOT_RELEASED``) of a heading of the changelog."""
    m = HEADING.fullmatch(line)
    assert m is not None, line
    if m.group(2) != NOT_RELEASED:
        datetime.date.fromisoformat(m.group(2))  # an error for a date that does not exist
    return m.group(1), m.group(2)


def test_a_date_that_does_not_exist_is_refused() -> None:
    assert _heading("## [0.1.0] - 2028-02-29") == ("0.1.0", "2028-02-29")
    for date in ("2027-13-45", "2027-02-29"):
        with pytest.raises(ValueError):
            _heading(f"## [0.1.0] - {date}")


def test_the_changelog_has_the_version() -> None:
    lines = (HOST / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
    headings = [line for line in lines if line.startswith("## ")]
    assert headings[0] == "## [Unreleased]"
    versions = [_heading(line) for line in headings[1:]]
    numbers = [tuple(map(int, version.split("."))) for version, _ in versions]
    assert numbers == sorted(set(numbers), reverse=True)
    version, development = _version()
    assert versions[0][0] == version
    assert (versions[0][1] == NOT_RELEASED) == development
    assert all(date != NOT_RELEASED for _, date in versions[1:])


@pytest.fixture(scope="module")
def firmware() -> FirmwareSource:
    names = ("main.c", "link_fmt.h")
    return FirmwareSource({n: (FIRMWARE_MAIN / n).read_text(encoding="utf-8") for n in names})


def test_the_first_row_of_the_compatibility_table_is_the_code(firmware: FirmwareSource) -> None:
    """If this fails, change the first row of ``software/docs/compatibility.md`` (its section 3
    gives the rules)."""
    version, development = _version()
    protocol = int(firmware.define("LINK_PROTO"))
    assert protocol == SIM_PROTO
    # The app makes its link client with the default value.
    lowest = inspect.signature(LinkClient).parameters["min_proto"].default
    assert lowest == APP_MIN_PROTO == min(SUPPORTED_PROTOCOLS)
    assert _rows()[0] == {
        "App": f"{version} ({NOT_RELEASED})" if development else version,
        "Firmware": firmware.string_define("FW_VERSION"),
        "Protocol": str(protocol),
        "Protocols that the app accepts": f"{min(SUPPORTED_PROTOCOLS)} to "
        f"{max(SUPPORTED_PROTOCOLS)}",
        "Shot record format": str(model.RECORD_FORMAT_VERSION),
        "Analysis result format": str(ANALYSIS_FORMAT_VERSION),
        "Image label format": str(annotations.FORMAT_VERSION),
        "Data set export format": str(EXPORT_FORMAT_VERSION),
    }


def test_the_other_rows_of_the_table_are_released_versions() -> None:
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", row["App"]) for row in _rows()[1:])
