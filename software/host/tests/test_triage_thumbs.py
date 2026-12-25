"""The small images of the triage report (issue #420, ``flopshot.triage.thumbs``).

The tests use a small synthetic session (2 full swings, 320 x 200) and the example frames.
Each ``truth.json`` of the session is replaced by a text that is not JSON.
"""

from __future__ import annotations

import base64
import builtins
import hashlib
import io
import math
import shutil
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from flopshot.storage import names
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session
from flopshot.triage import thumbs
from flopshot.triage.model import CameraFacts, Circle, RecordTriage, Thumb

pytestmark = pytest.mark.light

#: The place of the ball at rest in camera A of the session (px).
REST_A = (103.0, 101.0, 12.0)


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("triage-thumbs")
    spec = full_swing_session(seed=31, shots=2, scale=0.25, distance_m=0.6, name="thumbs")
    folder = write_session(spec, root).folder
    truths = list(folder.rglob(names.TRUTH_JSON))
    assert truths
    for path in truths:
        path.write_text("this is not JSON", encoding="utf-8")
    return folder


@pytest.fixture
def copy(session: Path, tmp_path: Path) -> Path:
    """A copy of the session: a test can put a fault into it."""
    target = tmp_path / session.name
    shutil.copytree(session, target)
    return target


def _record(number: int = 1, **changes: Any) -> RecordTriage:
    cameras = {
        "b": CameraFacts("b", frame_files=("cam_b_0.png",)),
        "a": CameraFacts("a", frame_files=("cam_a_0.png",), rest_circle=REST_A),
    }
    fields: dict[str, Any] = {"cameras": cameras} | changes
    return RecordTriage(number, "shot", f"{number:04d}_shot", **fields)


def _frame(session: Path, camera: str = "a") -> Path:
    return names.record_path(session, 1, "shot") / f"cam_{camera}_0.png"


def _snapshot(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def _decoded(thumb: Thumb) -> np.ndarray:
    head, data = thumb.data_uri.split(",", 1)
    assert head == "data:image/jpeg;base64"
    raw = base64.b64decode(data, validate=True)
    assert raw.startswith(b"\xff\xd8")
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    assert image is not None
    return image


def _balls(thumb: Thumb) -> list[Circle]:
    return [c for c in thumb.circles if c.kind == "ball"]


# ---------------------------------------------------------------- the good frames


def test_the_detector_finds_the_ball_images(session: Path) -> None:
    out = thumbs.record_thumbs(session, _record())
    assert [(t.camera, t.frame, t.file) for t in out] == [
        ("a", 0, "cam_a_0.png"),
        ("b", 0, "cam_b_0.png"),
    ]
    for t in out:
        balls = _balls(t)
        assert len(balls) >= 3
        assert all(0 <= c.x < 320 and 0 <= c.y < 200 and 9 < c.r < 15 for c in balls)
        # The ball flies to the right and up: x increases and y decreases.
        assert all(q.x > p.x and q.y < p.y for p, q in zip(balls, balls[1:], strict=False))
        assert (t.width, t.height, t.scale) == (320, 200, 1.0)
        assert _decoded(t).shape == (200, 320, 3)
        assert 5 < (t.mean_level or 0) < 200
        assert 0 < (t.saturated_fraction or 0) < 0.5
        assert t.text.startswith(f"A new detector run found {len(balls)} ball images")
    # The first ball image of camera A is the ball at rest.
    first = _balls(out[0])[0]
    assert math.dist((first.x, first.y), REST_A[:2]) < 3
    assert [c for c in out[0].circles if c.kind == "rest"] == [Circle(*REST_A, kind="rest")]
    assert not [c for c in out[1].circles if c.kind == "rest"]


def test_the_scale_and_the_size(session: Path) -> None:
    full = thumbs.record_thumbs(session, _record())
    small = thumbs.record_thumbs(session, _record(), max_width=160)
    for a, b in zip(full, small, strict=True):
        assert (b.width, b.height, b.scale) == (160, 100, 0.5)
        assert _decoded(b).shape == (100, 160, 3)
        assert b.circles == a.circles  # in the pixels of the full image
        assert (b.mean_level, b.saturated_fraction) == (a.mean_level, a.saturated_fraction)
    # A small frame does not become larger, and the data are small.
    large = thumbs.record_thumbs(session, _record(), max_width=1000)
    assert [t.width for t in large] == [320, 320]
    assert all(len(t.data_uri) < 25_000 for t in large)


def test_without_the_detector_only_the_ball_at_rest(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(thumbs, "detect_frames", lambda *a, **k: pytest.fail("it ran"))
    a, b = thumbs.record_thumbs(session, _record(), detect=False)
    assert a.circles == (Circle(*REST_A, kind="rest"),)
    assert b.circles == ()
    assert "did not run" in a.text


def test_a_missed_record_has_no_images(session: Path) -> None:
    assert thumbs.record_thumbs(session, RecordTriage(3, "missed", "0003_missed")) == ()
    assert thumbs.record_thumbs(session, _record(cameras={})) == ()


def test_no_write_and_no_read_of_the_truth(session: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _snapshot(session)
    opened: list[str] = []
    real_open, real_io = builtins.open, io.open

    def spy(real: Any) -> Any:
        def call(file: Any, *args: Any, **kwargs: Any) -> Any:
            opened.append(str(file))
            return real(file, *args, **kwargs)

        return call

    # ``Path.open``, ``read_bytes`` and ``read_text`` call ``io.open``.
    monkeypatch.setattr(builtins, "open", spy(real_open))
    monkeypatch.setattr(io, "open", spy(real_io))
    assert len(thumbs.record_thumbs(session, _record())) == 2
    monkeypatch.undo()
    assert any(p.endswith("cam_a_0.png") for p in opened)  # the spy works
    assert not [p for p in opened if p.endswith(names.TRUTH_JSON)]
    assert _snapshot(session) == before


# ---------------------------------------------------------------- the faults


def _faulty(session: Path) -> Thumb:
    """The image of camera A. Camera B must stay good."""
    a, b = thumbs.record_thumbs(session, _record())
    assert len(_balls(b)) >= 3
    return a


def test_a_missing_file(copy: Path) -> None:
    _frame(copy).unlink()
    t = _faulty(copy)
    assert (t.data_uri, t.width, t.height, t.circles) == ("", 0, 0, ())
    assert t.mean_level is None and t.saturated_fraction is None
    assert "missing" in t.text


@pytest.mark.parametrize("data", [b"", b"this is not an image", b"\x89PNG\r\n\x1a\n1234"])
def test_a_file_that_is_not_an_image(copy: Path, data: bytes) -> None:
    _frame(copy).write_bytes(data)
    t = _faulty(copy)
    assert t.data_uri == ""
    assert t.text == "The file is not an image."
    assert str(copy) not in t.text


def test_a_colour_image(copy: Path) -> None:
    _frame(copy).write_bytes(cv2.imencode(".png", np.zeros((20, 30, 3), np.uint8))[1].tobytes())
    assert _faulty(copy).text == "The file is not an 8-bit grey image."


def test_the_truth_file_as_a_frame_is_not_opened(
    copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    real = io.open

    def spy(file: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(str(file))
        return real(file, *args, **kwargs)

    monkeypatch.setattr(io, "open", spy)
    facts = {"a": CameraFacts("a", frame_files=(names.TRUTH_JSON, "cam_a_0.png"))}
    bad, good = thumbs.record_thumbs(copy, _record(cameras=facts))
    assert (bad.data_uri, bad.text) == ("", "The name of the image file is not permitted.")
    assert good.data_uri and any(p.endswith("cam_a_0.png") for p in opened)
    assert not [p for p in opened if p.endswith(names.TRUTH_JSON)]


def test_a_jpeg_frame_and_a_bad_jpeg_frame(copy: Path) -> None:
    folder = names.record_path(copy, 1, "shot")
    image = cv2.imread(str(_frame(copy)), cv2.IMREAD_GRAYSCALE)
    assert image is not None
    good = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
    (folder / "cam_a_0.jpg").write_bytes(good)
    (folder / "cam_a_1.jpg").write_bytes(b"not a JPEG")
    facts = {"a": CameraFacts("a", frame_files=("cam_a_0.jpg", "cam_a_1.jpg"))}
    t, bad = thumbs.record_thumbs(copy, _record(cameras=facts))
    assert len(_balls(t)) >= 3
    assert (bad.frame, bad.data_uri, bad.text) == (1, "", "The file is not an image.")


@pytest.mark.parametrize(("level", "saturated"), [(0, 0.0), (255, 1.0)])
def test_a_black_image_and_a_white_image(copy: Path, level: int, saturated: float) -> None:
    ok, data = cv2.imencode(".png", np.full((200, 320), level, np.uint8))
    assert ok
    _frame(copy).write_bytes(data.tobytes())
    t = _faulty(copy)
    assert _decoded(t).shape == (200, 320, 3)
    assert not _balls(t)
    assert (t.mean_level, t.saturated_fraction) == (level, saturated)
    why = "nothing is brighter than the background" if level else "no region that is brighter"
    assert t.text.startswith("No circles") and why in t.text


def test_a_failure_of_the_detector_stops_one_frame_only(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = thumbs.detect_frames

    def fail_on_a(inp: Any, *args: Any) -> Any:
        if "a" in inp.record.cameras:
            raise RuntimeError("injected in /home/somebody/x.py and /home/somebody")
        return real(inp, *args)

    monkeypatch.setattr(thumbs, "detect_frames", fail_on_a)
    t = _faulty(session)
    assert "RuntimeError: injected in x.py and (path)" in t.text and "somebody" not in t.text
    assert t.circles == (Circle(*REST_A, kind="rest"),)
    assert _decoded(t).shape == (200, 320, 3)


def test_a_damaged_shot_json_and_a_file_out_of_the_folder(copy: Path) -> None:
    (names.record_path(copy, 1, "shot") / names.SHOT_JSON).write_text("{", encoding="utf-8")
    assert len(_balls(_faulty(copy))) >= 3
    facts = {"a": CameraFacts("a", frame_files=("../0002_shot/cam_a_0.png",))}
    (t,) = thumbs.record_thumbs(copy, _record(cameras=facts))
    assert t.data_uri == "" and "not permitted" in t.text


# ---------------------------------------------------------------- the drawing


def test_each_kind_has_its_colour_and_its_shape() -> None:
    grey = np.full((60, 200), 128, np.uint8)
    circles = [Circle(60, 60, 20), Circle(160, 60, 20, "rest"), Circle(300, 60, 20, "club")]
    out = thumbs.draw_circles(grey, circles, 0.5)
    assert out.shape == (60, 200, 3)
    assert np.all(grey == 128)

    def is_kind(x: int, y: int, kind: str) -> bool:
        want = [int(thumbs.KIND_COLOURS[kind][k : k + 2], 16) for k in (5, 3, 1)]
        return bool(np.abs(out[y, x].astype(int) - want).max() < 60)

    assert is_kind(30 + 10, 30, "ball") and not is_kind(30, 30, "ball")
    assert is_kind(80 + 10, 30, "rest") and is_kind(80, 30, "rest")
    assert is_kind(150 + 10, 30 + 10, "club")  # the corner of the square
    assert set(thumbs.KIND_COLOURS) == set(thumbs.KIND_TEXT) == {"ball", "rest", "club"}
