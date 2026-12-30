"""Setup preview window (design 10.2, issue #36).

The live image of camera A and camera B side by side, with a centre cross, a focus value (and
the best value since the last reset), the frames per second and the camera status. While the
window is open, the core keeps the cameras in stream mode and does not arm the strobe: the
window sends ``SetPreview(open=True)`` when it opens and ``SetPreview(open=False)`` when it
closes (Close button, Esc, window close button, end of the session, end of the app).

The window needs a running session: if the proxy does not send ``SetPreview(open=True)``
(no session), the window closes at once. It also closes when the app of the session ends
(``app_ended``), also after a failed end.

The tee zone tool (tee watcher, issues #53 and #54; ui/tee_zone.py): on each camera image,
click the centre of the tee zone and drag the radius, or type the values below the image.
Clear removes the zone of a camera. "Save tee zones" sends ``SetTeeWatch`` with the zones
(ui/tee_settings.py ``with_zones``). The overlay shows the zone (dashed until it is saved) and,
if the detector package can be imported, the ball that it finds in the stream frames.

Save also sends, for each camera with a zone, the image size and the radius of the ball image
(the median of the last radii of a ball in the zone, review finding M2): the detector then
accepts only a ball of about that size. A camera without a measured ball gets no reference
radius (the global range applies) and the window says "Put a ball on the tee to measure it".
The preview detector itself uses the global range, so it can measure a new ball size. When
the image size of a camera differs from the size of its saved zone, the window says so; a
zone outside the image is clamped to the image and shown as not saved (review finding m3).
Save also sends the rotation of each camera (0 or 180 degrees, cameras/rotation.py). When a
camera now turns its frames by another angle than when its zone was saved, the window tells
the user to set the zone again; the core does not use that zone (review F6).

The window reads the frames with ``latest_frame(camera)`` from a QTimer in the UI thread. It
never touches the link, the camera services or the storage. It decodes and paints a camera
view only when the camera gives a new frame (or the view changes its size). A JPEG frame
whose header gives a size other than the size of the frame is not decoded.

The decode is not in the UI thread (issue #367): one worker thread for each camera
(``FrameWorker``) decodes the JPEG, calculates the focus value and scales the image to the
size of the view (a ``QImage``; a ``QPixmap`` is only for the UI thread). The worker keeps only
the newest frame: a frame that waits is replaced by a newer frame. The UI thread counts the
frames (the frames per second and the time without a new image) when it reads them, as
before, and takes the result of the worker at the next tick. The workers stop, and the window
waits for them (``WORKER_JOIN_S`` for all the workers together), when the window closes or is
deleted. ``DECODE_IN_WORKER`` False does the same work in the
UI thread (for the tests that read the result of a tick at once).
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.cameras.focus import BestFocus, focus_value
from flopshot.cameras.jpeg import Reduce, decode_grey
from flopshot.cameras.payload import jpeg_info
from flopshot.cameras.rotation import zone_rotation_text
from flopshot.core import commands as cmd
from flopshot.core.frame_pictures import grey_picture
from flopshot.teewatch.limits import checked_rotation
from flopshot.teewatch.types import CameraId, TeeView, TeeWatchConfig, TeeZone
from flopshot.ui import tee_settings as tee
from flopshot.ui.status import can_be_armed
from flopshot.ui.tee_zone import (
    CLICK_PX,
    DEFAULT_ZONE_R_PX,
    PreviewDetector,
    ZoneRow,
    clamp_zone,
    make_detector,
    paint_zone,
    to_image,
)

if TYPE_CHECKING:
    from flopshot.cameras.interface import Frame
    from flopshot.core.outputs import CameraStatus

CAMERAS: tuple[CameraId, ...] = ("a", "b")
# About 15 updates in one second.
UPDATE_INTERVAL_MS = 66
# The frames per second are measured over this time.
FPS_WINDOW_NS = 1_000_000_000
# After this time without a new frame, the view says that the image does not change.
STALE_S = 1.0
# The largest image that the preview decodes (a corrupt JPEG header can give any size).
MAX_PIXELS = 4096 * 4096
#: Decode, focus value and scale in one worker thread for each camera (issue #367). False:
#: in the UI thread at each tick (the tests that read the result of a tick at once).
DECODE_IN_WORKER = True
#: The time that the window waits for all its workers together when it closes (review B2 of
#: #384). A decode takes approximately 10 ms; a worker that is still in a decode after this
#: time stores nothing and ends by itself after the decode.
WORKER_JOIN_S = 0.25
#: The format of a scaled image (the format of the screen: a paint without a conversion).
PAINT_FORMAT = QImage.Format.Format_RGB32

NOTE_TEXT = (
    "The strobe is not armed while this window is open. The cameras are in stream mode. "
    "Close this window before you push R to arm the strobe."
)
TEE_HELP_TEXT = (
    "Tee zone: click the centre of the tee on the image and drag to set the radius, or type "
    "the values. Then push Save tee zones."
)
NO_DETECTOR_TEXT = "The ball finder is not available: the images show the zones only."
REMEMBERED_TEXT = "These are the tee zones of an earlier session. Check them, then push Save."
MEASURE_TEXT = "Put a ball on the tee to measure it"
#: The ball radius of a camera is the median of its last radii (a ball in the zone) from the
#: last ``RADIUS_MAX_AGE_S``; Save needs ``RADIUS_MIN_SAMPLES`` of them.
RADIUS_SAMPLES = 10
RADIUS_MIN_SAMPLES = 3
RADIUS_MAX_AGE_S = 3.0
#: A zone value that changes by more than this (px) when it is clamped to the image changed.
ZONE_CHANGE_PX = 0.05


def size_text(camera: str, got: tuple[int, int], saved: tuple[int, int]) -> str:
    return (
        f"Camera {camera.upper()} gives {got[0]} x {got[1]} images, but its tee zone is for "
        f"{saved[0]} x {saved[1]}. Check the zone, then push Save tee zones."
    )


def zone_moved(a: TeeZone | None, b: TeeZone | None) -> bool:
    if a is None or b is None:
        return a is not b
    return any(abs(x - y) > ZONE_CHANGE_PX for x, y in ((a.cx, b.cx), (a.cy, b.cy), (a.r, b.r)))


class PreviewEvents(Protocol):
    """The signals of the UI event hub (ui/bridge.py UiEvents) that this window uses."""

    camera_status: Any  # Signal(object): CameraStatus
    session_ended: Any  # Signal(object): SessionEnded
    # Optional: app_ended (Signal(object): AppEnded, ui/bridge.py). The window closes on it.
    # Optional: tee_watch_sent (Signal(object): SetTeeWatch, ui/bridge.py). The tee overlay
    # follows the settings of the settings window.
    # Optional: tee_event (Signal(object): TeeEvent). The zones follow the settings that the
    # core reports (``AppProxy.tee_watch``) while the user has not changed them.


class PreviewProxy(Protocol):
    """The part of the app proxy (ui/bridge.py) that this window uses."""

    events: PreviewEvents

    def command(self, command: object) -> object: ...

    def latest_frame(self, camera: str) -> Frame | None: ...

    # Optional: camera_status(camera) -> the last CameraStatus (ui/bridge.py AppProxy).


# ----- frame data (no Qt) ---------------------------------------------------------------------


def jpeg_size(data: bytes | bytearray | memoryview) -> tuple[int, int] | None:
    """(width, height) from the frame header of a JPEG, or None if there is no valid one."""
    info = jpeg_info(memoryview(data))
    return None if info is None else (info.width, info.height)


def decode_payload(
    payload: np.ndarray | bytes,
    encoding: str,
    expected: tuple[int, int] | None = None,
    reduce: Reduce = 1,
) -> np.ndarray | None:
    """A 2-D uint8 image from a frame payload, or None if it cannot be decoded.

    A "png-gray8" payload is shown as it is (no copy). A "jpeg" payload is decoded to grey
    and turned:
    the cameras are monochrome, and the focus value needs grey. A JPEG is decoded only if its
    header gives ``expected`` (width, height), when given, and not more than ``MAX_PIXELS``:
    a corrupt header could make the decoder take seconds and gigabytes. ``reduce``: a JPEG
    comes in 1/2, 1/4 or 1/8 of its width and height, for a small view.
    """
    if encoding == "png-gray8" and isinstance(payload, np.ndarray):
        return payload if payload.ndim == 2 and payload.dtype == np.uint8 else None
    if encoding == "jpeg" and isinstance(payload, bytes | bytearray | memoryview):
        size = jpeg_size(payload)
        if size is None or size[0] * size[1] > MAX_PIXELS or size[0] * size[1] == 0:
            return None
        if expected is not None and size != expected:
            return None
        return grey_picture(payload) if reduce == 1 else decode_grey(payload, reduce)
    return None


class FpsMeter:
    """Frames per second from the sequence numbers and the times of the frames."""

    def __init__(self, window_ns: int = FPS_WINDOW_NS) -> None:
        self.window_ns = window_ns
        self._samples: deque[tuple[int, int]] = deque()

    def add(self, t_ns: int, sequence: int) -> None:
        if self._samples and (sequence < self._samples[-1][1] or t_ns < self._samples[-1][0]):
            self._samples.clear()  # a new camera service or a new clock: start again
        self._samples.append((t_ns, sequence))
        while len(self._samples) > 2 and self._samples[1][0] <= t_ns - self.window_ns:
            self._samples.popleft()

    @property
    def fps(self) -> float | None:
        if len(self._samples) < 2:
            return None
        (t0, s0), (t1, s1) = self._samples[0], self._samples[-1]
        if t1 <= t0:
            return None
        return (s1 - s0) * 1e9 / (t1 - t0)

    def reset(self) -> None:
        self._samples.clear()


@dataclass(frozen=True, slots=True)
class DecodedFrame:
    """The work of one frame (``process_frame``): the grey image and its focus value, or the
    error text. ``scaled``: the image scaled to the view size ``scaled_for`` (width, height),
    or None. A ``QImage``, not a ``QPixmap``: the worker thread makes it."""

    sequence: int
    image: np.ndarray | None = None
    focus: float | None = None
    scaled: QImage | None = None
    scaled_for: tuple[int, int] | None = None
    error: str | None = None


def scale_image(image: np.ndarray, view_size: tuple[int, int]) -> QImage | None:
    """The image scaled (smooth) to its rectangle in a view of ``view_size``, or None.
    No ``QPixmap``: a worker thread can call this."""
    height, width = image.shape
    target = image_rect(width, height, QRectF(0, 0, view_size[0], view_size[1]))
    w, h = round(target.width()), round(target.height())
    if w <= 0 or h <= 0:
        return None
    array = image if image.flags.c_contiguous else np.ascontiguousarray(image)
    scaled = to_qimage(array).scaled(
        w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    # The format of the screen: the paint only copies it (no conversion at each paint).
    return scaled.convertToFormat(PAINT_FORMAT)


def process_frame(frame: Frame, view_size: tuple[int, int] | None = None) -> DecodedFrame:
    """Decode a frame, calculate its focus value and, with ``view_size``, scale it (no Qt
    object of the UI thread: the worker thread calls this). An exception goes to the caller."""
    image = decode_payload(frame.payload, frame.encoding, (frame.width, frame.height))
    if image is None:
        error = f"frame {frame.sequence}: the {frame.encoding} image did not decode"
        return DecodedFrame(frame.sequence, error=error)
    focus = focus_value(image)
    scaled = scale_image(image, view_size) if view_size is not None else None
    return DecodedFrame(frame.sequence, image, focus, scaled, view_size if scaled else None)


def error_text(exc: BaseException) -> str:
    """The text of a frame that raised (the feed shows it)."""
    return f"no frame: {type(exc).__name__}: {exc}"


@dataclass
class CameraFeed:
    """The preview state of one camera: last frame, image, focus, fps and status."""

    camera: str
    image: np.ndarray | None = None
    sequence: int | None = None
    focus: float | None = None
    best: BestFocus = field(default_factory=BestFocus)
    fps: FpsMeter = field(default_factory=FpsMeter)
    last_new_s: float | None = None
    status_text: str = "Status not known."
    error: str | None = None
    #: Changes when the camera gives no frame: a result of the worker for an older frame is
    #: then not shown.
    generation: int = 0

    def take(self, frame: Frame | None, now_s: float) -> str:
        """Take the newest frame of the camera: "new" (a new frame to decode), "cleared"
        (no frame now: the image is removed) or "same" (nothing to do). The frame counter
        (fps) and the time of the last new frame change here, in the UI thread."""
        if frame is None:
            self.generation += 1
            if self.image is not None:
                self.image = None
                self.sequence = None
                self.focus = None
                self.fps.reset()
                return "cleared"
            return "same"
        if frame.sequence == self.sequence:
            return "same"  # the same frame (also one that did not decode): no second decode
        # The sequence first: a frame that raises or does not decode is not tried again.
        self.sequence = frame.sequence
        self.last_new_s = now_s
        self.fps.add(frame.t_ns, frame.sequence)
        return "new"

    def apply(self, done: DecodedFrame) -> None:
        """Show the result of a decoded frame: the image and its focus value, or its error."""
        if done.image is None:
            self.error = done.error
            return
        self.error = None
        self.image = done.image
        self.focus = done.focus
        if done.focus is not None:
            self.best.add(done.focus)

    def update(self, frame: Frame | None, now_s: float) -> bool:
        """Take the newest frame and decode it in this thread. Returns True if the view must
        paint again (a new image, or a frame that did not decode: its error text)."""
        state = self.take(frame, now_s)
        if state == "new":
            assert frame is not None
            self.apply(process_frame(frame))
            return True
        return state == "cleared"

    def stale_s(self, now_s: float) -> float | None:
        """Seconds since the last new frame, if more than STALE_S."""
        if self.image is None or self.last_new_s is None:
            return None
        age = now_s - self.last_new_s
        return age if age > STALE_S else None


class FrameWorker:
    """One worker thread of one camera (issue #367): it runs ``process_frame`` for the newest
    frame that the UI thread gives it. A frame that waits is replaced by a newer frame, and a
    result that the UI thread did not take is replaced by a newer result. The thread starts at
    the first frame. ``stop`` ends it and waits for it. No Qt object of the UI thread here."""

    def __init__(self, camera: str) -> None:
        self.camera = camera
        self._cond = threading.Condition()
        self._job: tuple[int, Frame, tuple[int, int] | None] | None = None
        self._result: tuple[int, DecodedFrame] | None = None
        self._stopped = False
        self._busy = False  # a frame is in work
        self._thread: threading.Thread | None = None
        #: The number of frames that the worker did (for the tests).
        self.done_count = 0

    @property
    def thread(self) -> threading.Thread | None:
        return self._thread

    def submit(self, generation: int, frame: Frame, view_size: tuple[int, int] | None) -> bool:
        """Give the newest frame to the worker (it replaces a frame that waits). False after
        ``stop``."""
        with self._cond:
            if self._stopped:
                return False
            self._job = (generation, frame, view_size)
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name=f"preview-decode-{self.camera}", daemon=True
                )
                self._thread.start()
            self._cond.notify()
        return True

    def take(self) -> tuple[int, DecodedFrame] | None:
        """The newest result (generation, result) that the UI thread did not take, or None."""
        with self._cond:
            result, self._result = self._result, None
        return result

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """For the tests: wait until the worker has no frame. False after ``timeout``."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._job is not None or self._busy:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(left)
        return True

    def request_stop(self) -> None:
        """Set the stop mark: a frame that waits is dropped, a frame in work completes but its
        result is not stored, and the thread then ends. Does not wait."""
        with self._cond:
            self._stopped = True
            self._job = None
            self._result = None
            self._cond.notify_all()

    def join(self, deadline: float) -> bool:
        """Wait for the thread until ``deadline`` (``time.monotonic``). True if it ended."""
        thread = self._thread
        if thread is None or thread is threading.current_thread():
            return True
        thread.join(max(0.0, deadline - time.monotonic()))
        return not thread.is_alive()

    def stop(self, timeout: float = WORKER_JOIN_S) -> bool:
        """End the thread (a frame that waits is dropped) and wait for it. True if it ended.
        A frame in work completes first (its result is not used)."""
        self.request_stop()
        return self.join(time.monotonic() + timeout)

    def _run(self) -> None:
        while True:
            with self._cond:
                while self._job is None and not self._stopped:
                    self._cond.wait()
                if self._stopped:
                    return
                assert self._job is not None
                generation, frame, view_size = self._job
                self._job = None
                self._busy = True
            try:
                result = process_frame(frame, view_size)
            except Exception as exc:  # a bad frame must not end the worker
                result = DecodedFrame(frame.sequence, error=error_text(exc))
            with self._cond:
                self._busy = False
                self.done_count += 1
                if not self._stopped:
                    self._result = (generation, result)
                self._cond.notify_all()


# ----- Qt -------------------------------------------------------------------------------------


def image_rect(width: int, height: int, area: QRectF) -> QRectF:
    """The largest rectangle with the aspect ratio of the image, centred in ``area``."""
    if width <= 0 or height <= 0 or area.width() <= 0 or area.height() <= 0:
        return QRectF()
    scale = min(area.width() / width, area.height() / height)
    w, h = width * scale, height * scale
    return QRectF(area.x() + (area.width() - w) / 2, area.y() + (area.height() - h) / 2, w, h)


def to_qimage(image: np.ndarray) -> QImage:
    """A QImage that shares the memory of a 2-D uint8 array. Keep the array while it is used."""
    if not image.flags.c_contiguous:
        image = np.ascontiguousarray(image)
    height, width = image.shape
    return QImage(image.data, width, height, image.strides[0], QImage.Format.Format_Grayscale8)


class CameraView(QWidget):
    """One camera: the image with its aspect ratio, the centre cross and the overlay texts."""

    def __init__(self, feed: CameraFeed, clock: Callable[[], float], parent: QWidget) -> None:
        super().__init__(parent)
        self.feed = feed
        self._clock = clock
        self._qimage: QImage | None = None
        self._array: np.ndarray | None = None  # keeps the memory of _qimage
        #: The image at the size of the view (of the worker, or scaled here after a resize).
        self._scaled: QImage | None = None
        self._painted_lines: tuple[str, str] | None = None
        # Tee zone tool: the zone (image pixels), saved or not, the detector result, and the
        # callback for a zone that the user draws (camera, zone).
        self.zone: TeeZone | None = None
        self.zone_saved = False
        self.tee_view: TeeView | None = None
        self.zone_drawn: Callable[[str, TeeZone], None] | None = None
        self._press: QPointF | None = None
        self.setMinimumSize(320, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def view_size(self) -> tuple[int, int]:
        """The size of the view (width, height): the worker scales the image for it."""
        return self.width(), self.height()

    def image_changed(self, scaled: QImage | None = None) -> None:
        """The feed has a new image (or none). ``scaled``: the image already scaled to its
        rectangle in this view (by the worker), or None (scaled at the paint)."""
        image = self.feed.image
        if image is None:
            self._qimage = self._array = None
        else:
            self._array = image if image.flags.c_contiguous else np.ascontiguousarray(image)
            self._qimage = to_qimage(self._array)
        self._scaled = scaled if image is not None else None
        self.update()

    def texts_changed(self) -> bool:
        """True if the overlay texts differ from the texts of the last paint."""
        return self.overlay_lines() != self._painted_lines

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        self._scaled = None
        super().resizeEvent(event)

    def image_target(self) -> QRectF:
        """The rectangle of the image in the view (empty without an image)."""
        if self._qimage is None:
            return QRectF()
        return image_rect(self._qimage.width(), self._qimage.height(), QRectF(self.rect()))

    def _image_point(self, point: QPointF) -> QPointF | None:
        if self._qimage is None:
            return None
        return to_image(point, self.image_target(), self._qimage.width(), self._qimage.height())

    def _set_drawn_zone(self, zone: TeeZone) -> None:
        if self._qimage is None:
            return
        self.zone = clamp_zone(zone, self._qimage.width(), self._qimage.height())
        self.zone_saved = False
        self.update()
        if self.zone_drawn is not None:
            self.zone_drawn(self.feed.camera, self.zone)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Click: the centre of the tee zone (the radius stays, or the default radius)."""
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        point = self._image_point(event.position())
        if point is None:
            return
        self._press = event.position()
        r = self.zone.r if self.zone is not None else DEFAULT_ZONE_R_PX
        self._set_drawn_zone(TeeZone(point.x(), point.y(), r))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        """Drag: the radius is the distance from the centre."""
        press = self._press
        if press is None or self.zone is None or self._qimage is None:
            return
        moved = event.position() - press
        if math.hypot(moved.x(), moved.y()) < CLICK_PX:
            return
        target = self.image_target()
        scale = target.width() / self._qimage.width() if not target.isEmpty() else 1.0
        r = math.hypot(moved.x(), moved.y()) / scale
        self._set_drawn_zone(TeeZone(self.zone.cx, self.zone.cy, r))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        self._press = None
        super().mouseReleaseEvent(event)

    def _scaled_image(self, target: QRectF) -> QImage | None:
        """The image scaled to ``target`` once for each new frame or size (smooth). The worker
        gives it for a new frame; after a change of the size of the view, it is scaled here."""
        if self._qimage is None:
            return None
        width, height = round(target.width()), round(target.height())
        if width <= 0 or height <= 0:
            return None
        cached = self._scaled
        if cached is None or (cached.width(), cached.height()) != (width, height):
            cached = self._qimage.scaled(
                width,
                height,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ).convertToFormat(PAINT_FORMAT)
            self._scaled = cached
        return cached

    def overlay_lines(self) -> tuple[str, str]:
        """The top line (camera, fps, focus) and the bottom line (status) of the overlay."""
        feed = self.feed
        parts = [f"Camera {feed.camera.upper()}"]
        fps = feed.fps.fps
        stale = feed.stale_s(self._clock())
        # No frames for a time: the last measured rate is not true now.
        parts.append(f"{fps:.1f} fps" if fps is not None and stale is None else "-- fps")
        if feed.focus is not None:
            best = feed.best.best
            parts.append(f"focus {feed.focus:.1f}")
            if best is not None:
                parts.append(f"best {best:.1f}")
        bottom = feed.status_text
        if stale is not None:
            bottom = f"No new image for {stale:.0f} s. {bottom}"
        if feed.error:
            bottom = f"{bottom} ({feed.error})"
        return "   ".join(parts), bottom

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor(16, 16, 16))
            area = QRectF(self.rect())
            top, bottom = self.overlay_lines()
            self._painted_lines = (top, bottom)
            scaled = None
            target = QRectF()
            if self._qimage is not None:
                target = image_rect(self._qimage.width(), self._qimage.height(), area)
                scaled = self._scaled_image(target)
            if scaled is None:
                self._paint_no_image(painter, area)
            else:
                painter.drawImage(target.topLeft(), scaled)
                self._paint_cross(painter, target)
                self._paint_focus_bar(painter, target)
                assert self._qimage is not None
                paint_zone(
                    painter, target, self._qimage.width(), self.zone, self.zone_saved, self.tee_view
                )
            self._paint_text(painter, area, top, Qt.AlignmentFlag.AlignTop)
            self._paint_text(painter, area, bottom, Qt.AlignmentFlag.AlignBottom)
        finally:
            painter.end()

    def _paint_no_image(self, painter: QPainter, area: QRectF) -> None:
        font = QFont(self.font())
        font.setPointSizeF(max(font.pointSizeF(), 10.0) * 2)
        painter.setFont(font)
        painter.setPen(QColor(230, 230, 230))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "no image")
        painter.setFont(self.font())

    @staticmethod
    def _paint_cross(painter: QPainter, target: QRectF) -> None:
        c = target.center()
        arm = max(10.0, min(target.width(), target.height()) * 0.06)
        for colour, width in ((QColor(0, 0, 0), 3.0), (QColor(0, 255, 0), 1.0)):
            painter.setPen(QPen(colour, width))
            painter.drawLine(QPointF(c.x() - arm, c.y()), QPointF(c.x() + arm, c.y()))
            painter.drawLine(QPointF(c.x(), c.y() - arm), QPointF(c.x(), c.y() + arm))
        # The focus region (the centre quarter of the image).
        painter.setPen(QPen(QColor(0, 255, 0, 120), 1.0, Qt.PenStyle.DashLine))
        painter.drawRect(
            QRectF(
                c.x() - target.width() * 0.125,
                c.y() - target.height() * 0.125,
                target.width() * 0.25,
                target.height() * 0.25,
            )
        )

    def _paint_focus_bar(self, painter: QPainter, target: QRectF) -> None:
        focus, best = self.feed.focus, self.feed.best.best
        if focus is None or best is None or best <= 0:
            return
        full = best * 1.25
        bar = QRectF(target.left() + 8, target.bottom() - 40, target.width() * 0.4, 10)
        painter.fillRect(bar, QColor(0, 0, 0, 160))
        filled = QRectF(bar.left(), bar.top(), bar.width() * min(focus / full, 1.0), bar.height())
        painter.fillRect(filled, QColor(0, 200, 255))
        x = bar.left() + bar.width() * (best / full)
        painter.setPen(QPen(QColor(255, 200, 0), 2.0))
        painter.drawLine(QPointF(x, bar.top() - 3), QPointF(x, bar.bottom() + 3))

    def _paint_text(
        self, painter: QPainter, area: QRectF, text: str, align: Qt.AlignmentFlag
    ) -> None:
        box = area.adjusted(6, 4, -6, -4)
        flags = align | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap
        painter.setPen(QColor(0, 0, 0))
        painter.drawText(box.translated(1, 1), flags, text)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(box, flags, text)


class PreviewWindow(QDialog):
    """The setup preview. Use open_preview() to open it."""

    def __init__(
        self,
        parent: QWidget | None,
        proxy: PreviewProxy,
        *,
        interval_ms: int = UPDATE_INTERVAL_MS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self._clock = clock
        self._finished = False
        self.setWindowTitle("FlopShot: setup preview")
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1280, 520)

        self.feeds = {c: CameraFeed(c) for c in CAMERAS}
        self.views = {c: CameraView(self.feeds[c], clock, self) for c in CAMERAS}
        #: One decode worker for each camera (issue #367); empty: decode in the UI thread.
        self.workers: dict[CameraId, FrameWorker] = (
            {c: FrameWorker(c) for c in CAMERAS} if DECODE_IN_WORKER else {}
        )
        if self.workers:
            # A window that is deleted with its parent gets no done() and no closeEvent: stop
            # its workers when it is destroyed (review B7 of #384). The slot keeps only the
            # workers, not the window (the Qt object is deleted then).
            workers = tuple(self.workers.values())
            self.destroyed.connect(lambda *_: stop_workers(workers))
        self.zone_rows = {c: ZoneRow(c, self) for c in CAMERAS}
        self._image_sizes: dict[CameraId, tuple[int, int]] = {}
        #: (time, radius) of the last balls in the zone of each camera (review finding M2).
        self._radii: dict[CameraId, deque[tuple[float, float]]] = {
            c: deque(maxlen=RADIUS_SAMPLES) for c in CAMERAS
        }
        #: The user changed a zone and did not save it.
        self.zones_edited = False

        note = QLabel(NOTE_TEXT, self)
        note.setWordWrap(True)
        note.setStyleSheet("font-weight: bold; color: #b06000;")
        images = QHBoxLayout()
        for c in CAMERAS:
            column = QVBoxLayout()
            column.addWidget(self.views[c], 1)
            column.addWidget(self.zone_rows[c])
            images.addLayout(column, 1)
            self.views[c].zone_drawn = self.on_zone_drawn
            self.zone_rows[c].changed.connect(self.on_zone_typed)
        self.reset_button = QPushButton("Reset best focus", self)
        self.reset_button.setAutoDefault(False)
        self.reset_button.clicked.connect(self.reset_best)
        self.close_button = QPushButton("Close", self)
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.close)
        self.save_zones_button = QPushButton("Save tee zones", self)
        self.save_zones_button.setObjectName("tee_save")
        self.save_zones_button.setAutoDefault(False)
        self.save_zones_button.clicked.connect(self.save_zones)
        self.tee_label = QLabel(TEE_HELP_TEXT, self)
        self.tee_label.setObjectName("tee_status")
        self.tee_label.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.addWidget(self.reset_button)
        buttons.addWidget(self.save_zones_button)
        buttons.addWidget(self.tee_label, 1)
        buttons.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addLayout(images, 1)
        layout.addLayout(buttons)

        # Tee zones: start from the settings of this session (or of an earlier session).
        self.detector = PreviewDetector(make_detector())
        self._tee_base = tee.base_tee_watch(proxy)[0].config
        #: The cameras whose zone the core does not use (``tee.unused_zones``), as shown.
        self._unused: tuple[CameraId, ...] = ()
        self.zones_saved = False
        self._show_base()
        if not self.detector.available and self.tee_label.text() == TEE_HELP_TEXT:
            self.tee_label.setText(f"{TEE_HELP_TEXT} {NO_DETECTOR_TEXT}")

        self._connections: list[tuple[Any, Callable[..., None]]] = [
            (proxy.events.camera_status, self.on_camera_status),
            (proxy.events.session_ended, self.on_session_ended),
        ]
        app_ended = getattr(proxy.events, "app_ended", None)
        if app_ended is not None:
            self._connections.append((app_ended, self.on_session_ended))
        tee_sent = getattr(proxy.events, "tee_watch_sent", None)
        if tee_sent is not None:
            self._connections.append((tee_sent, self.on_tee_watch_sent))
        tee_event = getattr(proxy.events, "tee_event", None)
        if tee_event is not None:
            self._connections.append((tee_event, self.on_tee_event))
        app = QCoreApplication.instance()
        if app is not None:
            self._connections.append((app.aboutToQuit, self._finish))
        for signal, slot in self._connections:
            signal.connect(slot)

        # The last status of each camera: the core sends a CameraStatus only on a change.
        last_status = getattr(proxy, "camera_status", None)
        if callable(last_status):
            for camera in CAMERAS:
                status = last_status(camera)
                if status is not None:
                    self.on_camera_status(status)

        self.timer = QTimer(self)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self.update_frames)
        # The core puts the cameras in stream mode and refuses to arm from now on.
        self.refused = self.proxy.command(cmd.SetPreview(open=True)) is False
        if self.refused:
            # No session: the core cannot block the arm, thus no preview. Nothing to undo.
            self._finished = True
            self._disconnect()
            self.deleteLater()
            return
        self.timer.start()

    @property
    def finished_preview(self) -> bool:
        """True after the window sent SetPreview(open=False)."""
        return self._finished

    def update_frames(self) -> None:
        """Read the newest frame of each camera (the QTimer calls this). An error of one
        camera does not stop the other. A view paints again only for a new frame, or once
        each second for the texts (fps, the time without a new image)."""
        now = self._clock()
        for camera in CAMERAS:
            feed = self.feeds[camera]
            view = self.views[camera]
            worker = self.workers.get(camera)
            scaled: QImage | None = None
            raised = False
            try:
                frame = self.proxy.latest_frame(camera)
                if worker is None:
                    changed = feed.update(frame, now)
                else:
                    state = feed.take(frame, now)
                    if state == "new":
                        assert frame is not None
                        worker.submit(feed.generation, frame, view.view_size())
                    changed = state == "cleared"
            except Exception as exc:  # the app ended, the camera service is gone, a bad frame
                feed.error = error_text(exc)
                changed = True
                raised = True
            if worker is not None and not raised:
                # (After an error of ``latest_frame`` the result waits for the next tick: the
                # error text stays for this tick, review B5 of #384.)
                # The newest result of the worker (an older frame of this generation is OK:
                # the worker gives the frames in their order).
                taken = worker.take()
                if taken is not None and taken[0] == feed.generation:
                    feed.apply(taken[1])
                    if taken[1].image is not None:
                        scaled = taken[1].scaled
                    changed = True
            if changed:
                self._feed_detector(camera, now)
                view.image_changed(scaled)
            elif view.texts_changed():
                view.update()

    # ----- tee zones

    def zones(self) -> dict[CameraId, TeeZone | None]:
        return {c: self.views[c].zone for c in CAMERAS}

    def _show_base(self) -> None:
        """Show the zones of the base settings (this session, else an earlier session)."""
        base, source = tee.base_tee_watch(self.proxy)
        self._tee_base = base.config
        self.zones_saved = source == "session"
        self.zones_edited = False
        self._unused = tee.unused_zones(self.proxy)
        for c in CAMERAS:
            zone = base.config.zones.get(c)
            self.views[c].zone = zone
            self.views[c].zone_saved = self.zones_saved and c not in self._unused
            self.views[c].update()
            self.zone_rows[c].set_zone(zone)
        texts = [REMEMBERED_TEXT] if source in ("remembered", "kept") and base.config.zones else []
        if unused := tee.unused_zones_text(self.proxy):
            texts.append(unused)
        if texts:
            self.tee_label.setText(" ".join(texts))
        for c, size in self._image_sizes.items():
            self._check_size(c, size)
        self._check_rotations(base.config)
        self._configure_detector()

    def camera_rotation(self, camera: CameraId) -> int | None:
        """The rotation of the frames of an open camera (its settings), or None."""
        settings_of = getattr(self.proxy, "camera_settings", None)
        if not callable(settings_of):
            return None
        try:
            settings = settings_of(camera)
        except Exception:
            return None
        if not isinstance(settings, Mapping):
            return None
        return checked_rotation(settings.get("rotation"))

    def _check_rotations(self, config: TeeWatchConfig) -> None:
        """Review F6: a zone that was saved with another rotation of the camera is at the
        wrong place. Tell the user to set it again (the core does not use it)."""
        texts: list[str] = []
        for c in CAMERAS:
            saved = config.rotations.get(c)
            now = self.camera_rotation(c)
            if c in config.zones and saved is not None and now is not None and saved != now:
                texts.append(zone_rotation_text(c, saved, now))
        if texts:
            self.tee_label.setText(" ".join(texts))

    def _feed_detector(self, camera: CameraId, now: float) -> None:
        image = self.feeds[camera].image
        if image is None:
            self.views[camera].tee_view = None
            return
        size = (int(image.shape[1]), int(image.shape[0]))
        if self._image_sizes.get(camera) != size:
            self._image_sizes[camera] = size
            self.zone_rows[camera].set_limits(*size)
            self._check_size(camera, size)
        view = self.detector.feed(camera, now, image)
        if view is not None:
            self.views[camera].tee_view = view
            ball = view.ball
            if ball is not None and view.state in ("moving", "still") and ball.r > 0:
                self._radii[camera].append((now, float(ball.r)))
        if self.detector.error and self.views[camera].tee_view is not None:
            self.views[camera].tee_view = None
            self.tee_label.setText(self.detector.error)

    def _check_size(self, camera: CameraId, size: tuple[int, int]) -> None:
        """A new image size of a camera: warn if its zone is for another size, and clamp the
        zone to the image (the clamped zone is shown, and is not saved)."""
        zone = self.views[camera].zone
        if zone is None:
            return
        texts: list[str] = []
        saved = self._tee_base.image_sizes.get(camera)
        if saved is not None and saved != size:
            texts.append(size_text(camera, size, saved))
        clamped = clamp_zone(zone, *size)
        if zone_moved(zone, clamped):
            self.zone_rows[camera].set_zone(clamped)
            self._zone_changed(camera, clamped)
            texts.append(
                f"The tee zone of camera {camera.upper()} was outside the image: it is moved "
                "into the image. Check it, then push Save tee zones."
            )
        if texts:
            self.tee_label.setText(" ".join(texts))

    def measured_radius(self, camera: CameraId, now: float) -> float | None:
        """The median radius of the recent balls in the zone of a camera, or None."""
        radii = [r for t, r in self._radii[camera] if now - t <= RADIUS_MAX_AGE_S]
        if len(radii) < RADIUS_MIN_SAMPLES:
            return None
        return round(float(np.median(radii)), 2)

    def _configure_detector(self) -> None:
        # The preview measures the ball: the global radius range, no image size check.
        base = replace(self._tee_base, ball_r_ref_px={}, image_sizes={})
        self.detector.configure(base, self.zones())
        for c in CAMERAS:
            self.views[c].tee_view = None
            self._radii[c].clear()

    def _zone_changed(self, camera: str, zone: TeeZone | None) -> None:
        if camera not in self.views:
            return
        self.views[camera].zone = zone
        self.zones_saved = False
        self.zones_edited = True
        for c in CAMERAS:
            self.views[c].zone_saved = False
            self.views[c].update()
        self.tee_label.setText("The tee zones are changed. Push Save tee zones to use them.")
        self._configure_detector()

    def on_zone_drawn(self, camera: str, zone: TeeZone) -> None:
        """A click or a drag on the image of a camera."""
        self.zone_rows[camera].set_zone(zone)  # type: ignore[index]
        self._zone_changed(camera, zone)

    def on_zone_typed(self, camera: str, zone: TeeZone | None) -> None:
        """An edit of the numbers, or Clear. A zone outside the image is clamped, and the
        numbers show the clamped zone."""
        cam: CameraId = "a" if camera == "a" else "b"
        size = self._image_sizes.get(cam)
        if zone is not None and size is not None:
            clamped = clamp_zone(zone, *size)
            if zone_moved(zone, clamped):
                self.zone_rows[cam].set_zone(clamped)
            zone = clamped
        self._zone_changed(camera, zone)

    def on_tee_watch_sent(self, command: object) -> None:
        """The settings window sent other tee settings: the detector uses them too."""
        config = getattr(command, "config", None)
        if config is not None:
            self._tee_base = config
            self._configure_detector()

    def on_tee_event(self, _event: object) -> None:
        """The core reports the settings of the session (``AppProxy.tee_watch``): show its
        zones if they are new and the user did not change the zones here."""
        base, source = tee.base_tee_watch(self.proxy)
        if source not in ("session", "kept") or self.zones_edited:
            return
        same = base.config == self._tee_base and self.zones_saved == (source == "session")
        if same and tee.unused_zones(self.proxy) == self._unused:
            return
        self._show_base()

    def save_zones(self) -> None:
        """Send ``SetTeeWatch`` with the zones, the image sizes and the measured ball radii
        (ui/tee_settings.py ``with_zones``)."""
        zones = self.zones()
        now = self._clock()
        refs: dict[CameraId, float] = {}
        missing: list[str] = []
        for c in CAMERAS:
            if zones.get(c) is None:
                continue
            r = self.measured_radius(c, now)
            if r is None:
                missing.append(c.upper())
            else:
                refs[c] = r
        sizes = {c: self._image_sizes[c] for c in CAMERAS if c in self._image_sizes}
        rotations = {c: r for c in CAMERAS if (r := self.camera_rotation(c)) is not None}
        command = tee.with_zones(self.proxy, zones, refs, sizes, rotations)
        if self.proxy.command(command) is False:
            self.tee_label.setText("No session: not sent.")
            return
        self.zones_saved = True
        self.zones_edited = False
        self._tee_base = command.config
        self._configure_detector()
        for c in CAMERAS:
            self.views[c].zone_saved = True
            self.views[c].update()
        if not command.config.zones:
            text = "Saved: no tee zone. The tee watcher is off."
        elif command.enabled:
            text = "Saved. The tee watcher is on."
        else:
            text = "Saved. The tee watcher stays off (settings window, Session tab)."
        if missing:
            cams = " and ".join(missing)
            text += (
                f" No ball measured for camera {cams}: the zone is saved without a ball size. "
                f"{MEASURE_TEXT}, then push Save tee zones again."
            )
        if can_be_armed(getattr(self.proxy, "arm_state", None)):
            text += f" {tee.NEXT_ARM_TEXT}"
        self.tee_label.setText(text)

    def on_camera_status(self, status: CameraStatus) -> None:
        feed = self.feeds.get(status.camera)
        if feed is None:
            return
        if status.text:
            feed.status_text = status.text
        else:
            state = "Connected" if status.connected else "Not connected"
            feed.status_text = f"{state}, {status.mode} mode." if status.mode else f"{state}."
        self.views[status.camera].update()

    def on_session_ended(self, _event: object) -> None:
        self.close()

    def reset_best(self) -> None:
        for feed in self.feeds.values():
            feed.best.reset()
            if feed.focus is not None:
                feed.best.add(feed.focus)
        for view in self.views.values():
            view.update()

    def _disconnect(self) -> None:
        for signal, slot in self._connections:
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect(slot)
        self._connections.clear()
        _open_windows.discard(self)

    def _finish(self) -> None:
        """Stop the timer and send SetPreview(open=False). Only one time."""
        if self._finished:
            return
        self._finished = True
        self.timer.stop()
        self._disconnect()
        try:
            self.proxy.command(cmd.SetPreview(open=False))
        finally:
            self.stop_workers()

    def stop_workers(self) -> bool:
        """End the decode workers and wait for them (``WORKER_JOIN_S`` for all together at
        most). True if each ended. A frame in work completes first; its result is not used."""
        return stop_workers(self.workers.values())

    def done(self, result: int) -> None:
        # Esc, the Close button and the window close button all come here (QDialog.reject).
        self._finish()
        super().done(result)

    def closeEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
        self._finish()
        super().closeEvent(event)


def stop_workers(workers: Iterable[FrameWorker], timeout: float = WORKER_JOIN_S) -> bool:
    """Set the stop mark of each worker first, then wait for all of them against one shared
    limit ``timeout`` (review B2 of #384). True if each ended. A worker that is still in a
    decode after the limit stores nothing and ends by itself after the decode."""
    workers = tuple(workers)
    for worker in workers:
        worker.request_stop()
    deadline = time.monotonic() + timeout
    ended = True
    for worker in workers:
        ended = worker.join(deadline) and ended
    return ended


# Windows without a parent stay referenced here until they close.
_open_windows: set[PreviewWindow] = set()


def find_preview(parent: QWidget | None) -> PreviewWindow | None:
    """The open preview window of ``parent``, if there is one."""
    candidates: list[PreviewWindow] = list(_open_windows)
    if parent is not None:
        candidates += parent.findChildren(PreviewWindow)
    for window in candidates:
        if not window.finished_preview:
            return window
    return None


def open_preview(parent: QWidget | None, app_proxy: PreviewProxy) -> PreviewWindow | None:
    """Open the setup preview, or bring the open one to the front (one window only).

    Returns None if the proxy did not send ``SetPreview(open=True)`` (no session)."""
    window = find_preview(parent)
    if window is None:
        window = PreviewWindow(parent, app_proxy)
        if window.refused:
            return None
        if parent is None:
            _open_windows.add(window)
    window.show()
    window.raise_()
    window.activateWindow()
    return window
