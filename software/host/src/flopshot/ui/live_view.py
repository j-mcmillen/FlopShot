"""The live pictures of the two cameras for a step page (design 10.1; issues #36, #367, #623).

``CameraFeed`` is the state of one camera (image, focus value and its best value, frames per second,
status), ``FrameWorker`` decodes its frames, and ``CameraView`` shows it with the centre cross, the
focus region, the tee zone and the ball that the detector finds. In ``CameraView`` a click sets the
centre of the tee zone and a drag sets its radius; this operates only on a picture that shows.

Nothing here sends a command, and nothing touches the link, the camera services or the storage. The
owner (``ui/tee_step.py``) reads the frames with ``latest_frame(camera)`` from a QTimer. A view
decodes and paints only for a new frame, a new size or a new text. A JPEG frame whose header gives a
size other than the size of the frame is not decoded.

The decode is not in the UI thread (issue #367): one worker thread for each camera decodes the JPEG
in its full size (the detector measures the ball in these pixels), calculates the focus value and
scales the image to the size of the view (a ``QImage``; a ``QPixmap`` is only for the UI thread).
The worker keeps only the newest frame. The UI thread counts the frames when it reads them, and
takes the result of the worker at the next tick. The workers stop when the owner hides or is
deleted (``WORKER_JOIN_S`` for all the workers together). ``DECODE_IN_WORKER`` False does the same
work in the UI thread (for the tests that read the result of a tick at once).
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from flopshot.cameras.focus import BestFocus, focus_value
from flopshot.cameras.jpeg import Reduce, decode_grey
from flopshot.cameras.payload import jpeg_info
from flopshot.core.frame_pictures import grey_picture
from flopshot.teewatch.types import CameraId, TeeView, TeeZone
from flopshot.ui import style
from flopshot.ui.shot_panel import pixel_font
from flopshot.ui.tee_zone import CLICK_PX, DEFAULT_ZONE_R_PX, clamp_zone, paint_zone, to_image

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
#: The time that the owner waits for all its workers together when it hides (review B2 of
#: #384). A decode takes approximately 10 ms; a worker that is still in a decode after this
#: time stores nothing and ends by itself after the decode.
WORKER_JOIN_S = 0.25
#: The format of a scaled image (the format of the screen: a paint without a conversion).
PAINT_FORMAT = QImage.Format.Format_RGB32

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
    t_ns: int = 0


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
        return DecodedFrame(frame.sequence, error=error, t_ns=frame.t_ns)
    focus = focus_value(image)
    scaled = scale_image(image, view_size) if view_size is not None else None
    return DecodedFrame(
        frame.sequence, image, focus, scaled, view_size if scaled else None, t_ns=frame.t_ns
    )


def error_text(exc: BaseException) -> str:
    """The text of a frame that raised (the feed shows it)."""
    return f"no frame: {type(exc).__name__}: {exc}"


@dataclass
class CameraFeed:
    """The state of one camera: last frame, image, focus, fps and status."""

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
    #: The time of the last frame (it is a part of the key of a frame), and of the image.
    frame_ns: int = 0
    image_ns: int = 0
    #: The rate comes from the frames that the page got, not from their sequence numbers: the frames
    #: of the setup light have one sequence for the two cameras (``core/watch_light.py``).
    counted: bool = False
    seen: int = 0

    def restart(self, counted: bool) -> None:
        """Another source of the frames: no picture, no rate and no late result of the old one."""
        self.generation += 1
        self.image = self.sequence = self.focus = self.last_new_s = self.error = None
        self.frame_ns, self.seen, self.counted = 0, 0, counted
        self.fps.reset()

    def show_status(self, status: CameraStatus) -> None:
        if status.text:
            self.status_text = status.text
            return
        state = "Connected" if status.connected else "Not connected"
        self.status_text = f"{state}, {status.mode} mode." if status.mode else f"{state}."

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
        if (frame.sequence, frame.t_ns) == (self.sequence, self.frame_ns):
            return "same"  # the same frame (also one that did not decode): no second decode
        # The sequence first: a frame that raises or does not decode is not tried again.
        self.sequence, self.frame_ns = frame.sequence, frame.t_ns
        self.last_new_s = now_s
        self.seen += 1
        self.fps.add(frame.t_ns, self.seen if self.counted else frame.sequence)
        return "new"

    def apply(self, done: DecodedFrame) -> None:
        """Show the result of a decoded frame: the image and its focus value, or its error."""
        if done.image is None:
            self.error = done.error
            return
        self.error = None
        self.image, self.image_ns = done.image, done.t_ns
        self.focus = done.focus
        if done.focus is not None:
            self.best.add(done.focus)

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
    """One camera: the image with its aspect ratio, the centre cross and the overlay texts. Without
    an image: the zone at its place in an empty frame (a drawing, no camera picture), and
    ``reason``."""

    #: The smallest height (px): the page scrolls before a picture gets lower.
    MIN_PX = 150

    def __init__(
        self, feed: CameraFeed, clock: Callable[[], float], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.reason = ""  # why there is no picture
        self.note = ""  # a text about the picture that shows
        #: The size of the frames of the camera, for the drawing without a picture.
        self.size_px: tuple[int, int] = (1280, 800)
        self.feed = feed
        self._clock = clock
        self._qimage: QImage | None = None
        self._array: np.ndarray | None = None  # keeps the memory of _qimage
        #: The image at the size of the view (of the worker, or scaled here after a resize).
        self._scaled: QImage | None = None
        self._painted: tuple[str, str, str] | None = None
        # Tee zone tool: the zone (image pixels), saved or not, the detector result, and the
        # callback for a zone that the user draws (camera, zone).
        self.zone: TeeZone | None = None
        self.zone_saved = False
        self.tee_view: TeeView | None = None
        self.zone_drawn: Callable[[str, TeeZone], None] | None = None
        self._press: QPointF | None = None
        self.setMinimumSize(160, self.MIN_PX)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(400, self.MIN_PX)  # the rest of the height goes to it

    @property
    def shows_picture(self) -> bool:
        return self._qimage is not None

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
        return (*self.overlay_lines(), self.reason) != self._painted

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
        bottom = f"{self.note} {feed.status_text}" if self.note else feed.status_text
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
            self._painted = (top, bottom, self.reason)
            painter.setFont(pixel_font(self, 12, bold=True))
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
        target = image_rect(*self.size_px, area)
        painter.setPen(QColor(style.NEUTRAL))
        painter.drawRect(target.adjusted(0, 0, -1, -1))
        paint_zone(painter, target, self.size_px[0], self.zone, self.zone_saved, None)
        flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
        place = area.adjusted(24, 24, -24, -24)
        if self.zone is not None:  # the text is in the half without the circle
            half = place.height() / 2
            low = self.zone.cy >= self.size_px[1] / 2
            place = place.adjusted(0, 0, 0, -half) if low else place.adjusted(0, half, 0, 0)
        box = painter.boundingRect(place, int(flags), self.reason)
        painter.fillRect(box.adjusted(-6, -3, 6, 3), QColor(16, 18, 22, 210))
        painter.setPen(QColor(style.TEXT))
        painter.drawText(box, int(flags), self.reason)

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
