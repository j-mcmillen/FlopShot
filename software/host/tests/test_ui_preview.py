"""Setup preview window (ui/preview_window.py, issue #36). Qt runs offscreen."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from flopshot.cameras.interface import Frame
from flopshot.core import commands
from flopshot.core.outputs import CameraStatus, SessionEnded
from flopshot.ui import preview_window as pw


@dataclass(frozen=True, slots=True)
class SetPreviewStandIn:
    """Stand-in for commands.SetPreview until the m4-core branch is merged."""

    open: bool


class FakeEvents(QObject):
    controller_settings = Signal(object)
    arm_state = Signal(object)
    camera_status = Signal(object)
    message = Signal(object)
    session_ended = Signal(object)


class FakeProxy:
    def __init__(self) -> None:
        self.events = FakeEvents()
        self.commands: list[Any] = []
        self.frames: dict[str, Frame | None] = {}
        self.calls = 0

    def command(self, command: Any) -> None:
        self.commands.append(command)

    def latest_frame(self, camera: str) -> Frame | None:
        self.calls += 1
        return self.frames.get(camera)

    def camera_settings(self, camera: str) -> dict[str, Any]:
        return {}


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture(autouse=True)
def contract(monkeypatch: pytest.MonkeyPatch) -> None:
    if not hasattr(commands, "SetPreview"):
        monkeypatch.setattr(commands, "SetPreview", SetPreviewStandIn, raising=False)


@pytest.fixture
def parent(qapp: QApplication) -> Iterator[QWidget]:
    widget = QWidget()
    yield widget
    for window in widget.findChildren(pw.PreviewWindow):
        window.close()
    widget.deleteLater()
    qapp.processEvents()


def previews(proxy: FakeProxy) -> list[bool]:
    return [c.open for c in proxy.commands if isinstance(c, commands.SetPreview)]


def grey_frame(camera: str, seq: int, image: np.ndarray, t_ns: int | None = None) -> Frame:
    h, w = image.shape
    t = t_ns if t_ns is not None else seq * 8_333_333
    return Frame(camera, seq, t, image, "png-gray8", w, h)


def jpeg_frame(camera: str, seq: int, image: np.ndarray) -> Frame:
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    h, w = image.shape
    return Frame(camera, seq, seq * 8_333_333, data.tobytes(), "jpeg", w, h)


def scene(width: int = 1280, height: int = 800) -> np.ndarray:
    yy, xx = np.mgrid[0:height, 0:width]
    image = (((xx // 16) + (yy // 16)) % 2 * 150 + 50).astype(np.uint8)
    cv2.circle(image, (width // 2, height // 2), height // 8, 255, -1)
    return image


def open_window(parent: QWidget, proxy: FakeProxy) -> pw.PreviewWindow:
    pw.open_preview(parent, proxy)
    window = pw.find_preview(parent)
    assert window is not None
    window.timer.stop()  # the tests call update_frames() themselves
    return window


# ----- open and close -------------------------------------------------------------------------


def test_open_then_close_sends_set_preview_true_then_false(parent: QWidget) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    assert previews(proxy) == [True]
    assert window.isVisible() and not window.isModal()
    window.close_button.click()
    assert previews(proxy) == [True, False]
    assert not window.isVisible()


def test_esc_closes_and_sends_set_preview_false(parent: QWidget, qapp: QApplication) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert previews(proxy) == [True, False]
    assert not shiboken6.isValid(window) or not window.isVisible()  # closed and deleted


def test_window_close_button_and_repeated_close_send_one_false(parent: QWidget) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    window.close()
    window.close()
    window.reject()
    assert previews(proxy) == [True, False]


def test_session_end_and_app_end_close_the_preview(parent: QWidget, qapp: QApplication) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    proxy.events.session_ended.emit(SessionEnded(1, "folder", {}))
    assert previews(proxy) == [True, False]
    assert window.finished_preview

    proxy2 = FakeProxy()
    window2 = open_window(parent, proxy2)
    qapp.aboutToQuit.emit()
    assert previews(proxy2) == [True, False]
    assert window2.finished_preview


def test_open_twice_gives_one_window_and_one_set_preview(parent: QWidget) -> None:
    proxy = FakeProxy()
    pw.open_preview(parent, proxy)
    pw.open_preview(parent, proxy)
    windows = [w for w in parent.findChildren(pw.PreviewWindow) if not w.finished_preview]
    assert len(windows) == 1
    assert previews(proxy) == [True]
    windows[0].close()
    pw.open_preview(parent, proxy)  # a new window after the close
    assert previews(proxy) == [True, False, True]


def test_timer_reads_frames_at_about_15_fps(parent: QWidget) -> None:
    proxy = FakeProxy()
    pw.open_preview(parent, proxy)
    window = pw.find_preview(parent)
    assert window is not None
    assert window.timer.isActive()
    assert 50 <= window.timer.interval() <= 80
    window.close()
    assert not window.timer.isActive()


def test_note_says_the_strobe_is_not_armed() -> None:
    assert "strobe is not armed while this window is open" in pw.NOTE_TEXT


# ----- frames ---------------------------------------------------------------------------------


def test_grey_frames_render_with_aspect_ratio(parent: QWidget) -> None:
    proxy = FakeProxy()
    image = scene()
    proxy.frames = {"a": grey_frame("a", 1, image), "b": grey_frame("b", 1, image)}
    window = open_window(parent, proxy)
    window.resize(1000, 400)
    window.update_frames()
    for camera in ("a", "b"):
        feed = window.feeds[camera]
        assert feed.image is image  # shown without a copy
        assert feed.focus is not None and feed.focus > 0
        view = window.views[camera]
        grab = view.grab().toImage()
        # The centre pixel is the bright ball (the cross is thin and green).
        c = grab.pixelColor(grab.width() // 2 + 6, grab.height() // 2 + 6)
        assert c.red() > 200 and c.blue() > 200
    rect = pw.image_rect(1280, 800, QRectF(0, 0, 400, 400))
    assert rect.width() == pytest.approx(400)
    assert rect.height() == pytest.approx(250)
    assert rect.top() == pytest.approx(75)


def test_jpeg_frames_decode(parent: QWidget) -> None:
    proxy = FakeProxy()
    image = scene(640, 400)
    proxy.frames = {"a": jpeg_frame("a", 4, image)}
    window = open_window(parent, proxy)
    window.update_frames()
    decoded = window.feeds["a"].image
    assert decoded is not None and decoded.shape == (400, 640)
    assert np.mean(np.abs(decoded.astype(int) - image.astype(int))) < 5
    assert window.feeds["b"].image is None


def test_decode_payload_rejects_bad_data() -> None:
    assert pw.decode_payload(b"\xff\xd8garbage", "jpeg") is None
    assert pw.decode_payload(b"", "jpeg") is None
    assert pw.decode_payload(np.zeros((4, 4), np.float32), "png-gray8") is None
    assert pw.decode_payload(np.zeros((4, 4), np.uint8), "raw") is None


def test_bad_jpeg_keeps_running_and_shows_the_error(parent: QWidget) -> None:
    proxy = FakeProxy()
    proxy.frames = {"a": Frame("a", 1, 0, b"\xff\xd8not a jpeg", "jpeg", 640, 400)}
    window = open_window(parent, proxy)
    window.update_frames()
    feed = window.feeds["a"]
    assert feed.image is None and feed.error is not None
    assert "did not decode" in window.views["a"].overlay_lines()[1]


def test_no_frames_shows_no_image_and_the_status(parent: QWidget) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    proxy.events.camera_status.emit(
        CameraStatus(1, "b", False, None, "Camera B did not open: no device.")
    )
    window.update_frames()
    assert window.feeds["b"].image is None
    top, bottom = window.views["b"].overlay_lines()
    assert top.startswith("Camera B")
    assert bottom == "Camera B did not open: no device."
    grab = window.views["b"].grab()
    assert not grab.isNull()  # paints "no image"


def test_camera_disappears_then_no_image(parent: QWidget) -> None:
    proxy = FakeProxy()
    proxy.frames = {"a": grey_frame("a", 1, scene(320, 200))}
    window = open_window(parent, proxy)
    window.update_frames()
    assert window.feeds["a"].image is not None
    proxy.frames = {}
    window.update_frames()
    assert window.feeds["a"].image is None


def test_latest_frame_error_does_not_stop_the_preview(parent: QWidget) -> None:
    proxy = FakeProxy()

    def broken(camera: str) -> Frame | None:
        raise RuntimeError("the app ended")

    proxy.latest_frame = broken  # type: ignore[method-assign]
    window = open_window(parent, proxy)
    window.update_frames()
    assert "the app ended" in (window.feeds["a"].error or "")


def test_same_frame_is_not_decoded_again(parent: QWidget, monkeypatch: pytest.MonkeyPatch) -> None:
    proxy = FakeProxy()
    proxy.frames = {"a": grey_frame("a", 7, scene(320, 200))}
    window = open_window(parent, proxy)
    calls: list[int] = []
    real = pw.focus_value
    monkeypatch.setattr(pw, "focus_value", lambda img: calls.append(1) or real(img))
    window.update_frames()
    window.update_frames()
    assert len(calls) == 1


def test_fps_and_stale_image(parent: QWidget) -> None:
    now = [100.0]
    proxy = FakeProxy()
    window = pw.PreviewWindow(parent, proxy, clock=lambda: now[0])
    window.timer.stop()
    image = scene(320, 200)
    for seq in range(31):  # 30 frames in 0.25 s: 120 fps
        proxy.frames = {"a": grey_frame("a", seq, image, t_ns=seq * 8_333_333)}
        window.update_frames()
    fps = window.feeds["a"].fps.fps
    assert fps == pytest.approx(120.0, rel=0.01)
    assert "120.0 fps" in window.views["a"].overlay_lines()[0]
    now[0] += 3.0
    assert "No new image for 3 s" in window.views["a"].overlay_lines()[1]
    window.close()


def test_fps_meter_window_and_restart() -> None:
    meter = pw.FpsMeter(window_ns=1_000_000_000)
    assert meter.fps is None
    for i in range(300):  # 100 fps for 3 s
        meter.add(i * 10_000_000, i)
    assert meter.fps == pytest.approx(100.0)
    assert len(meter._samples) <= 102
    meter.add(10, 0)  # a new camera service: the sequence starts again
    assert meter.fps is None


def test_best_focus_marker_and_reset(parent: QWidget) -> None:
    proxy = FakeProxy()
    sharp = scene(640, 400)
    blurred = cv2.GaussianBlur(sharp, (0, 0), 3.0)
    window = open_window(parent, proxy)
    proxy.frames = {"a": grey_frame("a", 1, sharp)}
    window.update_frames()
    best_sharp = window.feeds["a"].best.best
    proxy.frames = {"a": grey_frame("a", 2, blurred)}
    window.update_frames()
    feed = window.feeds["a"]
    assert feed.focus is not None and best_sharp is not None
    assert feed.focus < best_sharp
    assert feed.best.best == best_sharp
    assert f"best {best_sharp:.1f}" in window.views["a"].overlay_lines()[0]
    window.reset_button.click()
    assert feed.best.best == pytest.approx(feed.focus)


def test_focus_value_increases_for_a_sharper_image(parent: QWidget) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    sharp = scene(640, 400)
    values = []
    for seq, sigma in enumerate((4.0, 2.0, 1.0)):
        proxy.frames = {"a": grey_frame("a", seq, cv2.GaussianBlur(sharp, (0, 0), sigma))}
        window.update_frames()
        values.append(window.feeds["a"].focus)
    proxy.frames = {"a": grey_frame("a", 9, sharp)}
    window.update_frames()
    values.append(window.feeds["a"].focus)
    assert values == sorted(values)


# ----- timing ---------------------------------------------------------------------------------


def test_one_update_with_two_1280x800_frames_takes_less_than_15_ms(parent: QWidget) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    window.resize(1280, 520)
    window.show()
    images = [scene(), cv2.GaussianBlur(scene(), (0, 0), 1.0)]
    times = []
    for seq in range(12):
        image = images[seq % 2]
        proxy.frames = {"a": grey_frame("a", seq, image), "b": grey_frame("b", seq, image)}
        start = time.perf_counter()
        window.update_frames()
        window.views["a"].repaint()
        window.views["b"].repaint()
        times.append(time.perf_counter() - start)
    best = sorted(times)[len(times) // 2]  # the median, so one slow run does not fail
    assert best < 0.015, f"median update {best * 1000:.1f} ms"
