"""The frame files and the texts of the files (``flopshot.triage.sources``, issue #420)."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from flopshot.storage.model import FrameRecord
from flopshot.triage import sources
from flopshot.triage.sources import PATH_TEXT, frame_image, no_path

pytestmark = pytest.mark.light


@pytest.mark.parametrize(
    "text",
    [
        "shapes (3 / 4 / 5) differ",
        "ratio 1/2/3, speed 3 m/s and/or 4 km/h, /s, 3 /4/5, ~5/3 us",
        "x.cpp:123: error (-215:Assertion failed) a/b/c",
        "data/set/x.png is missing",
        "2 of 3 flashes. Firmware: no flash.",
        "</script> https" + "://example.org/a/b",
    ],
)
def test_a_text_without_a_full_path_stays(text: str) -> None:
    assert no_path(text) == text


@pytest.mark.parametrize(
    ("text", "short"),
    [
        ("cannot open /home/jordan", f"cannot open {PATH_TEXT}"),
        ("cannot open /home/jordan/data.", f"cannot open {PATH_TEXT}."),
        ("cannot open /home/jordan.smith", f"cannot open {PATH_TEXT}"),
        (r"cannot open C:\Users\Jordan", f"cannot open {PATH_TEXT}"),
        (
            "'/home/jordan/a.png' and '/home/jordan/b.png' differ in size 3",
            "'a.png' and 'b.png' differ in size 3",
        ),
        ("/home/jordan/a.png and /home/jordan/b.png", "a.png and b.png"),
        (r"denied: 'C:\\Users\\Jordan Smith\\AppData\\x.json'", "denied: 'x.json'"),
        (r"C:\Users\Jordan Smith\My data\x.png is bad", "x.png is bad"),
        ("/home/jordan/flop shot/s1/x.png end", "x.png end"),
        (r"\\nas\jordan\s\x.png", "x.png"),
        ("~/flop/jordan/x.png", "x.png"),
        ("file:///home/jordan/x.png", "x.png"),
        ("'/home/jordan smith'", f"'{PATH_TEXT}'"),
        ('"/home/o\'neil/x.png"', '"x.png"'),
        ("OpenCV(4.10.0) /io/a/x.cpp:12: error", "OpenCV(4.10.0) x.cpp:12: error"),
        ("/home/jordan/a.png, ratio 1/2", "a.png, ratio 1/2"),
    ],
)
def test_a_full_path_gives_only_its_file_name(text: str, short: str) -> None:
    assert no_path(text) == short


def _frame(file: str | None) -> FrameRecord:
    return FrameRecord(frame=0, status="ok", file=file)


def _png(image: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".png", image)
    assert ok
    return data.tobytes()


GREY = np.full((20, 30), 7, np.uint8)


def test_the_image_of_a_frame(tmp_path: Path) -> None:
    (tmp_path / "x.png").write_bytes(_png(GREY))
    image, problem = frame_image(tmp_path, _frame("x.png"))
    assert problem == "" and image is not None and np.array_equal(image, GREY)


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        (None, sources.MISSING),
        (b"", sources.NOT_AN_IMAGE),
        (b"this is a text", sources.NOT_AN_IMAGE),
        (_png(np.arange(60_000, dtype=np.uint8).reshape(200, 300))[:120], sources.NOT_AN_IMAGE),
        (_png(np.zeros((20, 30, 3), np.uint8)), sources.NOT_GREY),
        (_png(np.zeros((20, 30), np.uint16)), sources.NOT_GREY),
    ],
)
def test_the_reason_of_a_file_that_is_no_image(
    tmp_path: Path, data: bytes | None, problem: str
) -> None:
    if data is not None:
        (tmp_path / "x.png").write_bytes(data)
    assert frame_image(tmp_path, _frame("x.png")) == (None, problem)


@pytest.mark.parametrize("name", ["truth.json", "TRUTH.json", "Truth.JSON", "truth.json. "])
def test_the_truth_file_is_refused_before_it_is_opened(
    tmp_path: Path, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / name).write_bytes(_png(GREY))
    monkeypatch.setattr(sources, "load_frame_image", lambda *_a: pytest.fail("it was opened"))
    assert frame_image(tmp_path, _frame(name)) == (None, sources.NOT_PERMITTED)


@pytest.mark.skipif(os.name == "nt", reason="a link needs a right on Windows")
def test_a_link_to_the_truth_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "truth.json").write_bytes(_png(GREY))
    (tmp_path / "cam_a_0.png").symlink_to("truth.json")
    assert frame_image(tmp_path, _frame("cam_a_0.png")) == (None, sources.NOT_PERMITTED)
