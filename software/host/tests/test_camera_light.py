"""The warning for a camera that is much darker than the other one (issue #680).

The levels are those of the bench on 1 January 2027: in the same shots, the lit frames of camera A
had 3.2 to 7.0 grey levels and those of camera B 0.2 to 1.4. After the cameras were connected
again, camera B had 3.5 to 7.5.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from test_analysis_streamflash import stored
from test_tee_stream_flashes import StreamRig

from flopshot.analysis import streamflash as sf
from flopshot.analysis.frames import NO_SHUTTER_TIMES, ball_record
from flopshot.calibration.camera_light import (
    WATCH_PAIRS,
    LightWatch,
    board_level,
    board_pair,
    dark_cause,
    light_warning,
)
from flopshot.core import outputs as out
from flopshot.core.calibration import LIGHT_EQUAL_TEXT

A = [3.2, 7.0, 6.1, 5.5, 4.0, 6.6]
B_DARK = [0.2, 1.4, 1.1, 0.9, 0.4, 1.0]
B_GOOD = [3.5, 7.5, 6.4, 5.9, 4.3, 7.0]
FLASH_NS = 105_000_000


# ------------------------------------------------------------------ light_warning


def test_equal_cameras_give_no_warning() -> None:
    assert light_warning(A, B_GOOD) is None and light_warning(B_GOOD, A) is None


@pytest.mark.parametrize("dark", ["A", "B"])
def test_a_camera_at_40_percent_is_named_with_the_remedy(dark: str) -> None:
    low = [0.4 * v for v in A]
    text = light_warning(low, A) if dark == "A" else light_warning(A, low)
    other = "B" if dark == "A" else "A"
    assert text is not None and text.startswith(f"Camera {dark} is much darker than camera {other}")
    assert "40 %" in text and f"Disconnect camera {dark} and connect it again." in text


def test_the_limit_is_0_7_of_the_light() -> None:
    assert light_warning(A, [0.69 * v for v in A]) and not light_warning(A, [0.71 * v for v in A])
    assert light_warning([0.69 * v for v in A], A) and not light_warning([0.71 * v for v in A], A)


def test_the_bench_levels() -> None:
    assert "Camera B" in (light_warning(A, B_DARK) or "")
    # The board pictures: B had 0.61 of A. Two good cameras had 0.95 to 1.09.
    assert "Camera B" in (light_warning(A, [0.61 * v for v in A]) or "")
    assert light_warning(A, [0.95 * v for v in A]) is None


def test_too_few_pairs_give_no_warning() -> None:
    assert light_warning(A[:3], B_DARK[:3]) is None and light_warning(A[:4], B_DARK[:4])
    assert light_warning([], []) is None


def test_dark_frames_do_not_count() -> None:
    """Without the rule the many dark frames (B has the larger noise) hide the dark camera."""
    dark_a, dark_b = [0.1] * 20, [0.4] * 20
    assert light_warning(A[:3] + dark_a, B_DARK[:3] + dark_b) is None  # 3 pairs only
    assert "Camera B" in (light_warning(A + dark_a, B_DARK + dark_b) or "")
    # A frame that is dark in only one camera counts, also with the level 0.
    assert "Camera B" in (light_warning(A, [0.0] * 6) or "")
    assert "Camera A" in (light_warning([0.0] * 6, A) or "")


def test_one_strange_pair_does_not_decide() -> None:
    assert light_warning(A, [*B_GOOD[:5], 0.0]) is None


# ------------------------------------------------------------------ with a board in the picture


def board_scene(part: float, light: float = 1.0, room: float = 3.0) -> np.ndarray:
    """A board (white 110 grey levels, black 30) in this part of the picture."""
    image = np.full((800, 1280), room)
    row, col = np.mgrid[0:800, 0 : round(1280 * part)]
    image[:, : col.shape[1]] = np.where((row // 40 + col // 16) % 2, 110.0, 30.0)
    return np.round(image * light).astype(np.uint8)


def board_warning(a: np.ndarray, b: np.ndarray, **kwargs: Any) -> str | None:
    pair = board_pair(board_level(a), board_level(b))
    assert pair is not None
    return light_warning([pair[0]] * 20, [pair[1]] * 20, board=True, **kwargs)


@pytest.mark.parametrize(("a", "b"), [(0.19, 0.10), (0.44, 0.25), (0.10, 0.19), (0.9, 0.3)])
def test_the_part_of_the_board_does_not_make_a_dark_camera(a: float, b: float) -> None:
    """The scenes of the review of pull request 682. The mean levels gave a warning."""
    one, two = board_scene(a), board_scene(b)
    assert light_warning([one.mean()] * 20, [two.mean()] * 20)
    assert board_warning(one, two) is None


@pytest.mark.parametrize("light", [0.45, 0.62])
@pytest.mark.parametrize(("a", "b"), [(0.19, 0.10), (0.25, 0.44), (0.3, 0.3), (0.0, 0.0)])
def test_a_dark_camera_is_found_with_a_board(light: float, a: float, b: float) -> None:
    text = board_warning(board_scene(a, room=8.0), board_scene(b, light, room=8.0)) or ""
    assert text.startswith("Camera B is possibly darker than camera A")
    assert "isconnect" not in text and "at the next start" in text


def test_pairs_that_do_not_tell_the_light() -> None:
    board, none = board_level(board_scene(0.3)), board_level(board_scene(0.0))
    assert board_pair(board, none) is None and board_pair(none, board) is None
    full = board_level(np.minimum(board_scene(0.3) * 2.5, 255).astype(np.uint8))
    assert board_pair(full, board) is None and board_pair(board, full) is None
    assert board_pair(none, none) == (3.0, 3.0)


# ------------------------------------------------------------------ the settings of the cameras


def test_other_settings_are_the_probable_cause() -> None:
    same: dict[str, Any] = {"exposure": -6, "gain": 15}
    for other, words in (
        ({"exposure": -7, "gain": 15}, "exposure -7, the other camera -6"),
        ({"exposure": -6, "gain": 4}, "gain 4, the other camera 15"),
    ):
        text = light_warning(A, B_DARK, settings={"a": same, "b": other}) or ""
        assert text.startswith("Camera B is much darker") and words in text
        assert "isconnect" not in text and "Probable cause: camera B has other settings" in text
        # The dark camera has more light in its settings: they are not the cause.
        assert "Disconnect" in (light_warning(B_DARK, A, settings={"a": same, "b": other}) or "")
    for settings in (None, {"a": same, "b": None}, {"a": same, "b": dict(same)}):
        assert "Disconnect camera B" in (light_warning(A, B_DARK, settings=settings) or "")  # type: ignore[arg-type]


# ------------------------------------------------------------------ LightWatch


def feed(
    watch: LightWatch,
    count: int,
    b: float,
    *,
    start: int = 0,
    seen: tuple[bool, bool] = (True,) * 2,
) -> list[str]:
    told = []
    for k in range(start, start + count):
        for camera, level, lit in (("a", 6.0, seen[0]), ("b", b, seen[1])):
            text = watch.add(camera, k * FLASH_NS, level, lit)  # type: ignore[arg-type]
            told += [] if text is None else [text]
    return told


def test_the_watch_tells_it_one_time_and_again_after_a_change() -> None:
    watch = LightWatch()
    assert feed(watch, 50, 6.2) == []
    told = feed(watch, 100, 2.4, start=50)
    assert len(told) == 1 and "Camera B" in told[0]
    assert feed(watch, 100, 3.3, start=150) == []  # 0.55: near the limit, no change
    assert feed(watch, 100, 6.2, start=250) == [""] and watch.dark is None
    assert len(feed(watch, 100, 2.4, start=350)) == 1


def test_the_light_is_equal_again_only_well_above_the_limit() -> None:
    """Noise near the limit does not repeat the warning."""
    watch = LightWatch()
    assert len(feed(watch, 60, 0.6 * 6.0)) == 1
    assert feed(watch, 100, 0.83 * 6.0, start=60) == [] and watch.dark == "b"
    assert feed(watch, 100, 0.87 * 6.0, start=160) == [""]


def test_a_camera_without_light_in_the_flashes_is_dark() -> None:
    """The light of camera B is below the limit of the search for the lit frame."""
    watch = LightWatch()
    told = feed(watch, 60, 0.6, seen=(True, False))
    assert len(told) == 1 and "Camera B" in told[0]


def test_flashes_between_two_exposures_are_no_dark_camera() -> None:
    """A good camera has no light of 1 of 4 flashes, and here of 1 of 2."""
    watch = LightWatch()
    told = []
    for k in range(400):
        told += feed(watch, 1, 6.0 if k % 2 else 0.0, start=k, seen=(True, bool(k % 2)))
    assert told == []


def test_frames_of_different_flashes_are_no_pair() -> None:
    watch = LightWatch()
    for k in range(3 * WATCH_PAIRS):
        camera, level = ("a", 6.0) if k % 2 else ("b", 1.0)
        assert watch.add(camera, k * FLASH_NS, level) is None  # type: ignore[arg-type]


# ------------------------------------------------------------------ the session


class DimRig(StreamRig):
    """Camera B gives only a part of the light."""

    part = 1.0

    def run(self, seconds: float) -> None:
        frame = self.rig.frame

        def dimmed(camera: Any, t_s: float, image: np.ndarray, **more: Any) -> Any:
            if camera == "b":
                image = (image * self.part).astype(np.uint8)
            return frame(camera, t_s, image=image, **more)

        self.rig.frame = dimmed  # type: ignore[method-assign]
        try:
            super().run(seconds)
        finally:
            self.rig.frame = frame  # type: ignore[method-assign]


def camera_messages(t: StreamRig) -> list[out.Message]:
    return [
        m
        for m in t.rig.of(out.Message)
        if m.source == "cameras" and ("darker" in m.text or m.text == LIGHT_EQUAL_TEXT)
    ]


@pytest.mark.parametrize("part", [0.3, 0.02])
def test_the_core_warns_one_time_in_a_session(tmp_path: Path, part: float) -> None:
    t = DimRig(tmp_path)
    t.scene.remove()  # no ball: the watch flashes go on
    t.watch_on()
    t.run(6.0)
    assert camera_messages(t) == []
    t.part = part
    t.run(12.0)
    (warning,) = camera_messages(t)
    assert warning.level == "warning" and "Camera B is much darker" in warning.text
    t.part = 1.0
    t.run(12.0)
    assert [m.text for m in camera_messages(t)[1:]] == [LIGHT_EQUAL_TEXT]


def test_no_check_while_the_camera_calibration_holds_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = StreamRig(tmp_path)
    monkeypatch.setattr(t.core, "board", SimpleNamespace(holds_gate=True))
    for k in range(60):
        t.core.on_watch_levels((("a", k * FLASH_NS, 6.0, True), ("b", k * FLASH_NS, 1.0, True)))
    assert camera_messages(t) == []


# ------------------------------------------------------------------ the shot


def test_the_cause_in_a_shot() -> None:
    dark = [0.0] * 15
    text = dark_cause(B_DARK + dark, A + dark, 6, "b")
    assert text.startswith("Probable cause: camera B is much darker than camera A")
    assert "camera A is much darker than camera B" in dark_cause(B_DARK + dark, A + dark, 6, "a")
    assert dark_cause(B_GOOD + dark, A + dark, 6, "b") == ""
    assert dark_cause(A + dark, B_DARK + dark, 6, "b") == ""  # the other camera is the dark one
    assert dark_cause(B_DARK, A, 3, "b") == "" and dark_cause([], A, 6, "b") == ""


@pytest.mark.parametrize("reason", [sf.NO_PATTERN, sf.BORDER_FLASH, sf.NO_LIGHT, sf.FRAME_LOST])
@pytest.mark.parametrize("dark", [True, False])
def test_the_text_of_the_record_names_the_dark_camera(reason: str, dark: bool) -> None:
    record = sf.with_flash_times(stored())
    cam = record.cameras["a"]
    assert cam.stream is not None
    frames = [
        replace(f, level=None if f.level is None else f.level * (0.2 if dark else 1.0),
                ball_flashes=[], club_flashes=[])
        for f in cam.frames
    ]  # fmt: skip
    stream = replace(cam.stream, shutter_source="none", shutter_reason=reason)
    record.cameras["b"] = cam
    record.cameras["a"] = replace(cam, frames=frames, stream=stream)
    _, notes = ball_record(record)
    assert notes["a"].startswith(f"{NO_SHUTTER_TIMES} {sf.REASON_TEXTS[reason]}")
    told = "Probable cause: camera A is much darker than camera B" in notes["a"]
    assert told == (dark and reason != sf.FRAME_LOST)
