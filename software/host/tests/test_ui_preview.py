"""Setup preview window (ui/preview_window.py, issue #36). Qt runs offscreen."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading
import time
from collections.abc import Iterator
from typing import Any

import cv2
import numpy as np
import pytest
import shiboken6
from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from flopshot.cameras.interface import Frame
from flopshot.core import commands
from flopshot.core.outputs import CameraStatus, SessionEnded
from flopshot.ui import preview_window as pw

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture(autouse=True)
def decode_in_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests run on the path of the product: the decode workers (issue #367, review B3 of
    #384). ``tick`` reads the frames and takes the results of the workers."""
    monkeypatch.setattr(pw, "DECODE_IN_WORKER", True)


class FakeEvents(QObject):
    controller_settings = Signal(object)
    arm_state = Signal(object)
    camera_status = Signal(object)
    message = Signal(object)
    session_ended = Signal(object)
    app_ended = Signal(object)


class FakeProxy:
    def __init__(self) -> None:
        self.events = FakeEvents()
        self.commands: list[Any] = []
        self.frames: dict[str, Frame | None] = {}
        self.calls = 0
        self.result: Any = None  # False: as AppProxy without a session (nothing sent)
        self.statuses: dict[str, CameraStatus] = {}

    def command(self, command: Any) -> Any:
        self.commands.append(command)
        return self.result

    def camera_status(self, camera: str) -> CameraStatus | None:
        return self.statuses.get(camera)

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


def tick(window: pw.PreviewWindow) -> None:
    """One read of the frames, as the timer does. With the decode workers: wait until each
    worker has done its frame, then one more read at the same clock takes the results (the
    image of a new frame shows at the next read, review B3 of #384)."""
    window.update_frames()
    if window.workers:
        for worker in window.workers.values():
            assert worker.wait_idle(10.0)
        window.update_frames()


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
    assert "Close this window before you push R to arm the strobe." in pw.NOTE_TEXT


def test_no_preview_when_the_proxy_does_not_send_set_preview(
    parent: QWidget, qapp: QApplication
) -> None:
    """Review P-1 (inverted): without a session the window stayed open, the core did not
    know it, and the next session could arm with the preview open."""
    proxy = FakeProxy()
    proxy.result = False
    assert pw.open_preview(parent, proxy) is None
    qapp.processEvents()
    assert pw.find_preview(parent) is None
    assert previews(proxy) == [True]  # tried once; no SetPreview(False) for nothing
    assert all(not w.isVisible() for w in parent.findChildren(pw.PreviewWindow))


def test_app_end_closes_the_preview(parent: QWidget) -> None:
    """Review P-1: the preview closes when the app of the session ends (also a failed end,
    which gives no SessionEnded)."""
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    proxy.events.app_ended.emit(object())
    assert window.finished_preview and previews(proxy) == [True, False]


def test_preview_starts_from_the_last_camera_status(parent: QWidget) -> None:
    """Review P-3 (inverted): a preview opened after a disconnect said "Status not known."."""
    proxy = FakeProxy()
    proxy.statuses = {"b": CameraStatus(1, "b", False, None, "Camera B is disconnected.")}
    window = open_window(parent, proxy)
    assert window.views["b"].overlay_lines()[1] == "Camera B is disconnected."
    assert window.feeds["a"].status_text == "Status not known."


# ----- frames ---------------------------------------------------------------------------------


def test_grey_frames_render_with_aspect_ratio(parent: QWidget) -> None:
    proxy = FakeProxy()
    image = scene()
    proxy.frames = {"a": grey_frame("a", 1, image), "b": grey_frame("b", 1, image)}
    window = open_window(parent, proxy)
    window.resize(1000, 400)
    tick(window)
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
    tick(window)
    decoded = window.feeds["a"].image
    assert decoded is not None and decoded.shape == (400, 640)
    assert np.mean(np.abs(decoded.astype(int) - image.astype(int))) < 5
    assert window.feeds["b"].image is None


def jpeg_with_size(image: np.ndarray, width: int, height: int) -> bytes:
    """A JPEG whose frame header (SOF) gives a different size."""
    ok, encoded = cv2.imencode(".jpg", image)
    assert ok
    data = bytearray(encoded.tobytes())
    i = data.find(b"\xff\xc0")
    data[i + 5 : i + 7] = height.to_bytes(2, "big")
    data[i + 7 : i + 9] = width.to_bytes(2, "big")
    return bytes(data)


def test_jpeg_size_from_the_frame_header() -> None:
    image = scene(320, 200)
    ok, encoded = cv2.imencode(".jpg", image)
    assert ok and pw.jpeg_size(encoded.tobytes()) == (320, 200)
    assert pw.jpeg_size(jpeg_with_size(image, 30000, 30000)) == (30000, 30000)
    assert pw.jpeg_size(b"") is None and pw.jpeg_size(b"\xff\xd8\xff\xd9") is None
    assert pw.jpeg_size(b"not a jpeg") is None
    ok, progressive = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_PROGRESSIVE, 1])
    assert ok and pw.jpeg_size(progressive.tobytes()) == (320, 200)


def test_a_corrupt_jpeg_header_is_not_decoded(
    parent: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review P-5 (inverted): a JPEG with a huge size in its header took 1.5 s and 1.8 GB in
    the UI thread at each tick, and its exception stopped camera B too."""
    decodes: list[int] = []
    real = cv2.imdecode
    monkeypatch.setattr(pw.cv2, "imdecode", lambda d, f: decodes.append(1) or real(d, f))
    image = scene(320, 200)
    huge = jpeg_with_size(image, 30000, 30000)
    assert pw.decode_payload(huge, "jpeg") is None  # more than MAX_PIXELS
    assert pw.decode_payload(jpeg_with_size(image, 640, 400), "jpeg", (320, 200)) is None
    assert decodes == []
    proxy = FakeProxy()
    proxy.frames = {
        "a": Frame("a", 1, 0, huge, "jpeg", 320, 200),
        "b": jpeg_frame("b", 1, image),
    }
    window = open_window(parent, proxy)
    for _ in range(3):
        tick(window)
    assert window.feeds["a"].image is None and "did not decode" in (window.feeds["a"].error or "")
    assert window.feeds["b"].image is not None
    assert decodes == [1]  # camera B only, one time


def test_an_exception_of_one_camera_does_not_stop_the_other(
    parent: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review P-5: the sequence is kept before the decode, thus a frame that raises is not
    tried again at each tick."""
    calls: list[str] = []
    real = pw.decode_payload

    def decode(payload: Any, encoding: str, expected: Any = None) -> Any:
        calls.append(encoding)
        if encoding == "jpeg":
            raise MemoryError("decoder")
        return real(payload, encoding, expected)

    monkeypatch.setattr(pw, "decode_payload", decode)
    proxy = FakeProxy()
    proxy.frames = {
        "a": jpeg_frame("a", 1, scene(320, 200)),
        "b": grey_frame("b", 1, scene(320, 200)),
    }
    window = open_window(parent, proxy)
    tick(window)
    tick(window)
    assert "MemoryError" in (window.feeds["a"].error or "")
    assert window.feeds["b"].image is not None
    assert calls.count("jpeg") == 1


def test_decode_payload_rejects_bad_data() -> None:
    assert pw.decode_payload(b"\xff\xd8garbage", "jpeg") is None
    assert pw.decode_payload(b"", "jpeg") is None
    assert pw.decode_payload(np.zeros((4, 4), np.float32), "png-gray8") is None
    assert pw.decode_payload(np.zeros((4, 4), np.uint8), "raw") is None


def test_bad_jpeg_keeps_running_and_shows_the_error(parent: QWidget) -> None:
    proxy = FakeProxy()
    proxy.frames = {"a": Frame("a", 1, 0, b"\xff\xd8not a jpeg", "jpeg", 640, 400)}
    window = open_window(parent, proxy)
    tick(window)
    feed = window.feeds["a"]
    assert feed.image is None and feed.error is not None
    assert "did not decode" in window.views["a"].overlay_lines()[1]


def test_no_frames_shows_no_image_and_the_status(parent: QWidget) -> None:
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    proxy.events.camera_status.emit(
        CameraStatus(1, "b", False, None, "Camera B did not open: no device.")
    )
    tick(window)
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
    tick(window)
    assert window.feeds["a"].image is not None
    proxy.frames = {}
    tick(window)
    assert window.feeds["a"].image is None


def test_latest_frame_error_does_not_stop_the_preview(parent: QWidget) -> None:
    proxy = FakeProxy()

    def broken(camera: str) -> Frame | None:
        raise RuntimeError("the app ended")

    proxy.latest_frame = broken  # type: ignore[method-assign]
    window = open_window(parent, proxy)
    tick(window)
    assert "the app ended" in (window.feeds["a"].error or "")


def test_same_frame_is_not_decoded_again(parent: QWidget, monkeypatch: pytest.MonkeyPatch) -> None:
    proxy = FakeProxy()
    proxy.frames = {"a": grey_frame("a", 7, scene(320, 200))}
    window = open_window(parent, proxy)
    calls: list[int] = []
    real = pw.focus_value
    monkeypatch.setattr(pw, "focus_value", lambda img: calls.append(1) or real(img))
    tick(window)
    tick(window)
    assert len(calls) == 1


def test_fps_and_stale_image(parent: QWidget) -> None:
    now = [100.0]
    proxy = FakeProxy()
    window = pw.PreviewWindow(parent, proxy, clock=lambda: now[0])
    window.timer.stop()
    image = scene(320, 200)
    for seq in range(31):  # 30 frames in 0.25 s: 120 fps
        proxy.frames = {"a": grey_frame("a", seq, image, t_ns=seq * 8_333_333)}
        tick(window)
    fps = window.feeds["a"].fps.fps
    assert fps == pytest.approx(120.0, rel=0.01)
    assert "120.0 fps" in window.views["a"].overlay_lines()[0]
    now[0] += 3.0
    top, bottom = window.views["a"].overlay_lines()
    assert "No new image for 3 s" in bottom
    assert "-- fps" in top  # review P-6: no rate while no frames arrive
    window.close()


def test_views_paint_only_for_a_new_frame_or_a_new_text(parent: QWidget) -> None:
    """Review P-8: both views painted at each tick (4-5 ms each) without a new frame."""
    now = [100.0]
    proxy = FakeProxy()
    window = pw.PreviewWindow(parent, proxy, clock=lambda: now[0])
    window.timer.stop()
    window.show()
    painted: list[str] = []
    for camera, view in window.views.items():
        view.update = lambda c=camera: painted.append(c)  # type: ignore[method-assign]
    image = scene(320, 200)
    proxy.frames = {"a": grey_frame("a", 1, image)}
    # The decode workers (review B3 of #384): the first read gives the frame to the worker
    # and paints the first texts of the views (a real paint keeps them); the read after the
    # worker is done takes the result and paints "a".
    window.update_frames()
    assert painted == ["a", "b"]
    window.views["a"].grab()
    window.views["b"].grab()
    painted.clear()
    assert window.workers["a"].wait_idle(10.0)
    window.update_frames()
    assert painted.count("a") == 1
    window.views["a"].grab()  # a real paint: it keeps the texts of the overlay
    window.views["b"].grab()
    painted.clear()
    for _ in range(5):
        window.update_frames()  # no new frame, the same texts
    assert painted == []
    now[0] += 2.0  # the image is stale now: the texts change
    window.update_frames()
    assert painted == ["a"]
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
    tick(window)
    best_sharp = window.feeds["a"].best.best
    proxy.frames = {"a": grey_frame("a", 2, blurred)}
    tick(window)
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
        tick(window)
        values.append(window.feeds["a"].focus)
    proxy.frames = {"a": grey_frame("a", 9, sharp)}
    tick(window)
    values.append(window.feeds["a"].focus)
    assert values == sorted(values)


# ----- timing ---------------------------------------------------------------------------------


def slowest_best_update(times: list[float], images: int) -> float:
    """The time limit value of the timing tests: the best update of each image of the cycle
    (update i shows image i % ``images``), then the slowest of these values.

    It finds: an update that is slow for one of the images, or for each n-th update with n
    a divisor of ``images`` (for example each second update); then all the updates of that
    image are slow. It does not find: a slowdown that comes only from time to time or in
    another pattern (for example each third update of a cycle of 2 or 4 images): one fast
    update of each image is sufficient. That is the price of a check that a busy computer
    does not fail (other processes make single updates slow, not the code: the median of
    the JPEG test was 126 ms on a busy computer)."""
    return max(min(times[i::images]) for i in range(images))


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
        tick(window)
        window.views["a"].repaint()
        window.views["b"].repaint()
        times.append(time.perf_counter() - start)
    slowest = slowest_best_update(times, len(images))
    assert slowest < 0.015, f"best update of the slowest image {slowest * 1000:.1f} ms"


def test_one_update_with_two_noisy_1280x800_jpeg_frames(parent: QWidget) -> None:
    """Review P-7: a realistic case (camera noise, JPEG quality 85, ~280 KB a frame)."""
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    window.resize(1280, 520)
    window.show()
    rng = np.random.default_rng(5)
    frames = []
    for k in range(4):
        noisy = scene().astype(np.float32) + rng.normal(0, 8, (800, 1280))
        image = np.clip(cv2.GaussianBlur(noisy, (0, 0), 0.5 + k * 0.3), 0, 255).astype(np.uint8)
        ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
        assert ok
        frames.append(data.tobytes())
    assert len(frames[0]) > 150_000
    times = []
    for seq in range(48):  # 12 updates of each frame
        data = frames[seq % len(frames)]
        proxy.frames = {
            c: Frame(c, seq, seq * 8_333_333, data, "jpeg", 1280, 800) for c in ("a", "b")
        }
        start = time.perf_counter()
        tick(window)
        window.views["a"].grab()  # grab() paints (repaint() can skip offscreen)
        window.views["b"].grab()
        times.append(time.perf_counter() - start)
    # About 15 updates in one second: an update must take much less than 66 ms.
    slowest = slowest_best_update(times, len(frames))
    assert slowest < 0.040, f"best update of the slowest frame {slowest * 1000:.1f} ms"


# ----- the decode workers (issue #367) --------------------------------------------------------


@pytest.fixture
def in_workers(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(pw, "DECODE_IN_WORKER", True)
    yield
    # No decode thread stays after a test (each window of the test is closed).
    left = [t.name for t in threading.enumerate() if t.name.startswith("preview-decode-")]
    assert left == []


def settle(window: pw.PreviewWindow) -> None:
    """Wait until each worker has done its frame, then take the results (one tick)."""
    for worker in window.workers.values():
        assert worker.wait_idle(10.0)
    window.update_frames()


@pytest.mark.usefixtures("in_workers")
def test_the_workers_decode_scale_and_give_the_focus_value(
    parent: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads: list[str] = []
    real = pw.focus_value
    monkeypatch.setattr(
        pw, "focus_value", lambda img: threads.append(threading.current_thread().name) or real(img)
    )
    proxy = FakeProxy()
    grey, jpeg_image = scene(), scene(640, 400)
    proxy.frames = {"a": grey_frame("a", 1, grey), "b": jpeg_frame("b", 1, jpeg_image)}
    window = open_window(parent, proxy)
    window.resize(1000, 400)
    window.show()
    assert set(window.workers) == {"a", "b"}
    window.update_frames()  # the frames go to the workers
    settle(window)
    assert sorted(threads) == ["preview-decode-a", "preview-decode-b"]  # not the UI thread
    feed_a, feed_b = window.feeds["a"], window.feeds["b"]
    assert feed_a.image is grey  # shown without a copy
    assert feed_a.focus == pytest.approx(real(grey))
    assert feed_b.image is not None and feed_b.image.shape == (400, 640)
    assert np.mean(np.abs(feed_b.image.astype(int) - jpeg_image.astype(int))) < 5
    # The worker scaled the image for the view: the paint uses it.
    view = window.views["a"]
    target = view.image_target()
    scaled = view._scaled
    assert isinstance(scaled, QImage)
    assert (scaled.width(), scaled.height()) == (round(target.width()), round(target.height()))
    grab = view.grab().toImage()
    c = grab.pixelColor(grab.width() // 2 + 6, grab.height() // 2 + 6)
    assert c.red() > 200 and c.blue() > 200
    window.close()
    assert previews(proxy) == [True, False]
    assert all(w.thread is not None and not w.thread.is_alive() for w in window.workers.values())


@pytest.mark.usefixtures("in_workers")
def test_a_worker_keeps_only_the_newest_frame_and_the_counter_counts_each_frame(
    parent: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    go = threading.Event()
    started = threading.Event()
    real = pw.decode_payload
    decoded: list[int] = []

    def slow(payload: Any, encoding: str, expected: Any = None) -> Any:
        started.set()
        go.wait(10.0)
        decoded.append(int(payload[0, 0]))
        return real(payload, encoding, expected)

    monkeypatch.setattr(pw, "decode_payload", slow)
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    try:
        for seq in range(1, 31):  # 30 frames in 0.25 s while the worker waits
            image = np.full((200, 320), seq, np.uint8)
            proxy.frames = {"a": grey_frame("a", seq, image, t_ns=seq * 8_333_333)}
            window.update_frames()
            if seq == 1:
                # The worker thread can start late (issue #395): the other frames come only
                # when frame 1 is in work, else a newer frame replaces frame 1.
                assert started.wait(10.0), "the worker did not start the decode of frame 1"
        assert window.feeds["a"].image is None  # no result yet
        # The frame counter counts each frame that the UI thread read (as before).
        assert window.feeds["a"].fps.fps == pytest.approx(120.0, rel=0.01)
        go.set()
        settle(window)
        # Frame 1 (in work when the others came) and the newest frame only.
        assert decoded == [1, 30]
        assert window.workers["a"].done_count == 2
        assert window.feeds["a"].image is not None and window.feeds["a"].image[0, 0] == 30
    finally:
        go.set()
        window.close()


@pytest.mark.usefixtures("in_workers")
def test_with_workers_the_old_frame_rule_and_the_errors_do_not_change(
    parent: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    go_event = threading.Event()
    proxy = FakeProxy()
    window = pw.PreviewWindow(parent, proxy, clock=lambda: now[0])
    window.timer.stop()
    try:
        proxy.frames = {
            "a": grey_frame("a", 1, scene(320, 200)),
            "b": Frame("b", 1, 0, b"\xff\xd8not a jpeg", "jpeg", 640, 400),
        }
        window.update_frames()
        settle(window)
        assert window.feeds["a"].image is not None
        assert "did not decode" in (window.feeds["b"].error or "")
        now[0] += 3.0
        top, bottom = window.views["a"].overlay_lines()
        assert "No new image for 3 s" in bottom and "-- fps" in top

        # An exception in the worker: its text, and the worker does the next frame.
        real = pw.decode_payload

        def broken(payload: Any, encoding: str, expected: Any = None) -> Any:
            if encoding == "jpeg":
                raise MemoryError("decoder")
            return real(payload, encoding, expected)

        monkeypatch.setattr(pw, "decode_payload", broken)
        proxy.frames["b"] = jpeg_frame("b", 2, scene(320, 200))
        window.update_frames()
        settle(window)
        assert window.feeds["b"].error == "no frame: MemoryError: decoder"
        monkeypatch.setattr(pw, "decode_payload", real)
        proxy.frames["b"] = jpeg_frame("b", 3, scene(320, 200))
        window.update_frames()
        settle(window)
        assert window.feeds["b"].image is not None and window.feeds["b"].error is None

        # The camera disappears while a frame is in work: its result is not shown.
        started = threading.Event()

        def held(payload: Any, encoding: str, expected: Any = None) -> Any:
            started.set()
            go_event.wait(10.0)
            return real(payload, encoding, expected)

        monkeypatch.setattr(pw, "decode_payload", held)
        proxy.frames["a"] = grey_frame("a", 2, scene(320, 200))
        window.update_frames()
        assert started.wait(10.0), "the worker did not start the decode of frame 2"
        proxy.frames = {}
        window.update_frames()
        assert window.feeds["a"].image is None
        go_event.set()
        settle(window)
        assert window.feeds["a"].image is None
    finally:
        go_event.set()
        window.close()


@pytest.mark.usefixtures("in_workers")
def test_the_ui_thread_of_one_update_with_two_noisy_jpeg_frames_in_workers(
    parent: QWidget,
) -> None:
    """Issue #367: with the workers, the UI thread only reads the frames, takes the results
    and paints the scaled images. The same frames as the test of review P-7 (UI thread)."""
    proxy = FakeProxy()
    window = open_window(parent, proxy)
    window.resize(1280, 520)
    window.show()
    try:
        rng = np.random.default_rng(5)
        frames = []
        for k in range(4):
            noisy = scene().astype(np.float32) + rng.normal(0, 8, (800, 1280))
            image = np.clip(cv2.GaussianBlur(noisy, (0, 0), 0.5 + k * 0.3), 0, 255)
            ok, data = cv2.imencode(".jpg", image.astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 85])
            assert ok
            frames.append(data.tobytes())
        times = []
        for seq in range(48):
            data = frames[seq % len(frames)]
            proxy.frames = {
                c: Frame(c, seq, seq * 8_333_333, data, "jpeg", 1280, 800) for c in ("a", "b")
            }
            for worker in window.workers.values():
                assert worker.wait_idle(10.0)  # the result of the last frame waits
            start = time.perf_counter()
            window.update_frames()  # the new frames go out, the last results come in
            window.views["a"].grab()
            window.views["b"].grab()
            times.append(time.perf_counter() - start)
        assert window.feeds["a"].image is not None
        slowest = slowest_best_update(times, len(frames))
        assert slowest < 0.020, f"best update of the slowest frame {slowest * 1000:.1f} ms"
    finally:
        window.close()


@pytest.mark.usefixtures("in_workers")
def test_esc_with_running_workers_closes_and_ends_the_workers(
    parent: QWidget, qapp: QApplication
) -> None:
    """Review A10 and B3 of #384: Esc closes a preview whose workers run, sends
    ``SetPreview(open=False)`` one time and ends the decode threads."""
    proxy = FakeProxy()
    proxy.frames = {"a": grey_frame("a", 1, scene(320, 200)), "b": grey_frame("b", 1, scene())}
    window = open_window(parent, proxy)
    tick(window)
    workers = list(window.workers.values())
    assert all(w.thread is not None and w.thread.is_alive() for w in workers)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert previews(proxy) == [True, False]
    assert all(w.thread is not None and not w.thread.is_alive() for w in workers)


@pytest.mark.usefixtures("in_workers")
def test_the_close_waits_for_all_workers_against_one_shared_limit(
    parent: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review B2 of #384: with a decode that hangs in each worker, the close waits
    ``WORKER_JOIN_S`` for all the workers together (not for each worker). A worker that is
    still in its decode after the limit stores nothing and ends by itself."""
    go = threading.Event()
    started = threading.Semaphore(0)
    real = pw.decode_payload

    def held(payload: Any, encoding: str, expected: Any = None) -> Any:
        started.release()
        go.wait(10.0)
        return real(payload, encoding, expected)

    monkeypatch.setattr(pw, "decode_payload", held)
    proxy = FakeProxy()
    proxy.frames = {c: grey_frame(c, 1, scene(320, 200)) for c in ("a", "b")}
    window = open_window(parent, proxy)
    workers = list(window.workers.values())
    try:
        window.update_frames()  # the frames go to the workers
        assert started.acquire(timeout=10.0) and started.acquire(timeout=10.0)
        start = time.perf_counter()
        window.close()
        elapsed = time.perf_counter() - start
        assert previews(proxy) == [True, False]
        assert all(w.thread is not None and w.thread.is_alive() for w in workers)
        assert elapsed < 2 * pw.WORKER_JOIN_S, f"close took {elapsed:.2f} s"
    finally:
        go.set()
    for worker in workers:
        assert worker.thread is not None
        worker.thread.join(10.0)
        assert not worker.thread.is_alive()
        assert worker.take() is None  # the result after the stop mark is not stored


@pytest.mark.usefixtures("in_workers")
def test_an_error_of_latest_frame_is_not_hidden_by_a_result_of_the_worker(
    parent: QWidget,
) -> None:
    """Review B5 of #384: in a read in which ``latest_frame`` raises, the result of the worker
    is not shown: the error text stays. The result shows at the next read."""
    proxy = FakeProxy()
    proxy.frames = {"a": grey_frame("a", 1, scene(320, 200))}
    window = open_window(parent, proxy)
    window.update_frames()  # the frame goes to the worker
    assert window.workers["a"].wait_idle(10.0)
    real = proxy.latest_frame

    def broken(camera: str) -> Frame | None:
        raise RuntimeError("the app ended")

    proxy.latest_frame = broken  # type: ignore[method-assign]
    window.update_frames()
    assert "the app ended" in (window.feeds["a"].error or "")
    assert window.feeds["a"].image is None
    proxy.latest_frame = real  # type: ignore[method-assign]
    window.update_frames()
    assert window.feeds["a"].image is not None and window.feeds["a"].error is None
    window.close()


@pytest.mark.usefixtures("in_workers")
def test_a_preview_deleted_with_its_parent_ends_its_decode_threads(qapp: QApplication) -> None:
    """Review B7 of #384: a preview window that is deleted with its parent (no ``done()`` and
    no ``closeEvent``) does not leave a decode thread."""
    owner = QWidget()
    proxy = FakeProxy()
    proxy.frames = {c: grey_frame(c, 1, scene(320, 200)) for c in ("a", "b")}
    window = open_window(owner, proxy)
    tick(window)
    threads = [w.thread for w in window.workers.values()]
    assert all(t is not None and t.is_alive() for t in threads)
    shiboken6.delete(owner)
    assert not shiboken6.isValid(window)
    for thread in threads:
        assert thread is not None
        thread.join(5.0)
        assert not thread.is_alive()
