"""The part "What the cameras see now" of the page Setup (design 10.1, issue #593).

It shows the newest frame of each camera that ``AppProxy.latest_frame`` gives, with the circle of
the tee zone. Safety: it only reads. It sends no command, thus it never stops the strobe, never
blocks the arm and never changes the mode of a camera. (The light of the step pages does all of
that: ``ui/setup_light.py``.)

Thus a picture is not always possible, and the part tells it:

- Trigger mode: the camera gives a frame only with a flash of a shot or with a watch frame, and
  the tee watcher and the shot take these frames out of the ring at once. Thus this part has a
  picture only by accident. It tells this and it names the steps with the light.
- Stream mode: the camera gives frames all the time. With the 850 nm filters, a frame without a
  flash is black. While the strobe is armed, some of the frames have a watch flash. The part keeps
  the last picture with light for ``HOLD_S``, then it tells "no light".

- While the ball gate is open, the controller makes no watch frames, thus no watch flashes. The text
  tells it, and how the user gets a picture again.

The light: with a tee zone in use, the part measures the light in the zone, not in all of the image.
A ball on a dark mat has only a small part of the pixels of the image.

The ball of the last tee status is in the picture and in the drawing while it is fresh: the rule of
the tee panel (``tee_panel.ball_views``). An old status draws no ball, also not the ball of the
moment when the gate opened, which the tee panel shows with dashes.

The step page "Camera pictures" is different while its light is on (``CameraPictures.set_live``):
there the user sets the exposure, thus the newest frame always shows, also a dark one, with a text
that tells it. No frame that is older than ``LIVE_S`` shows there.

Without a picture, the part draws the zone at its place in an empty image: a drawing, not a camera
picture. It never shows an old picture as a present one.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPaintEvent
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QVBoxLayout, QWidget

from flopshot.cameras.jpeg import Reduce
from flopshot.teewatch.types import TeeView, TeeZone
from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel, wrap_words
from flopshot.ui.live_view import decode_payload
from flopshot.ui.shot_panel import pixel_font
from flopshot.ui.tee_panel import ball_views
from flopshot.ui.tee_status import tee_indicator
from flopshot.ui.tee_zone import STATE_WORDS, paint_zone

log = logging.getLogger(__name__)

#: The time between two looks at the newest frames, only while the page shows. In stream mode only
#: some of the frames have a watch flash: with a longer time the part finds them too seldom.
INTERVAL_MS = 100
#: A frame that is older than this is not "now". A picture with light stays for this time while
#: darker frames come (s).
HOLD_S = 3.0
#: With the light of the step page on, no frame that is older than this shows (s).
LIVE_S = 1.0
S_NS = 1_000_000_000
#: An image has light when 0.5 % of its pixels (with a tee zone in use: of the pixels of the zone)
#: are brighter than this grey value (0 to 255).
LIGHT_LEVEL = 24
LIGHT_PERCENTILE = 99.5
#: The largest side of the picture that the part keeps (px).
KEEP_PX = 960
#: The step of the pixels that the part keeps -> the size of a JPEG decode (issue #603).
JPEG_STEPS: dict[int, Reduce] = {2: 2, 3: 2, 4: 4}
DEFAULT_SIZE = (1280, 800)

TITLE_TEXT = "WHAT THE CAMERAS SEE NOW"
NO_SESSION_TEXT = "No session: the cameras are not open."
NO_LIGHT_TEXT = (
    "No light: the cameras see the tee only during a flash, thus only while the strobe is armed "
    "and the tee watcher operates."
)
GATE_OPEN_TEXT = (
    "The ball gate is open: no watch flashes now. To see the picture, push Stop (Esc), then R: it "
    "shows until the gate opens again."
)
TRIGGER_TEXT = (
    "Drawing, no picture: in trigger mode this page gets no pictures. The pages of the steps "
    "2 and 5 show them, with their light."
)
NO_FRAME_TEXT = "No picture came from the camera in the last seconds."
DARK_NOW_TEXT = "The picture is dark: make the exposure time longer."
NOT_NEW_TEXT = "No new picture came from the camera in the last second."
NOT_CONNECTED_TEXT = "The camera is not connected."
UNREADABLE_TEXT = "The picture of the camera cannot be read."
NO_ZONE_TEXT = "no tee zone"


def zone_pixels(image: np.ndarray, zone: TeeZone) -> np.ndarray:
    """The pixels in the circle of the zone (in the pixels of the image). For a large zone not each
    pixel. Empty when the zone is not in the image."""
    height, width = image.shape
    x0, x1 = max(int(zone.cx - zone.r), 0), min(int(zone.cx + zone.r) + 1, width)
    y0, y1 = max(int(zone.cy - zone.r), 0), min(int(zone.cy + zone.r) + 1, height)
    if x0 >= x1 or y0 >= y1:
        return image[:0, :0].ravel()
    step = max(1, int(zone.r) // 40)
    ys, xs = np.ogrid[y0:y1:step, x0:x1:step]
    inside = (xs - zone.cx) ** 2 + (ys - zone.cy) ** 2 <= zone.r**2
    return image[y0:y1:step, x0:x1:step][inside]


def has_light(image: np.ndarray, zone: TeeZone | None = None) -> bool:
    """True when a person can see something in the image (each 4th pixel is sufficient). ``zone``:
    the tee zone in use: something in the zone."""
    look = image[::4, ::4] if zone is None else zone_pixels(image, zone)
    if not look.size:
        look = image[::4, ::4]
    return bool(np.percentile(look, LIGHT_PERCENTILE) >= LIGHT_LEVEL)


def _smaller(zone: TeeZone | None, factor: float) -> TeeZone | None:
    """The zone in the pixels of an image that is ``factor`` times smaller than the frame."""
    if zone is None or factor == 1:
        return zone
    return TeeZone(zone.cx / factor, zone.cy / factor, zone.r / factor)


@dataclass(slots=True)
class Look:
    """The last picture with light of one camera, and why there is none now. ``live``: the newest
    picture, also a dark one."""

    image: np.ndarray | None = None
    t_ns: int = 0
    full_width: int = 0  # the width of the frame: the zone is in its pixels
    sequence: int | None = None
    text: str = NO_SESSION_TEXT
    live: bool = False
    note: str = ""  # a text that shows with the picture

    def take(
        self,
        frame: Any | None,
        now_ns: int,
        *,
        trigger: bool = False,
        gate_open: bool = False,
        zone: TeeZone | None = None,
        trigger_text: str = TRIGGER_TEXT,
        dark_text: str = NO_LIGHT_TEXT,
    ) -> bool:
        """Take the newest frame. ``trigger``: the camera is in trigger mode. ``gate_open``: the
        open ball gate is the cause of a dark frame. ``zone``: the tee zone in use. True: the view
        must paint again."""
        before = (self.t_ns if self.image is not None else None, self.text)
        old = HOLD_S * S_NS
        if frame is None or now_ns - frame.t_ns > old:
            self.text = trigger_text if trigger else NO_FRAME_TEXT
        elif frame.sequence != self.sequence:
            self.sequence = frame.sequence
            step = max(1, -(-max(frame.width, frame.height) // KEEP_PX))
            image = decode_payload(
                frame.payload, frame.encoding, (frame.width, frame.height), JPEG_STEPS.get(step, 1)
            )
            if image is None:
                self.text = UNREADABLE_TEXT
            elif has_light(image, _smaller(zone, frame.width / image.shape[1])):
                self._keep(image, frame.t_ns, frame.width)
            else:
                dark = GATE_OPEN_TEXT if gate_open else dark_text
                self.text = trigger_text if trigger else dark
        if self.image is not None and now_ns - self.t_ns > old:
            self.image = None
        return before != (self.t_ns if self.image is not None else None, self.text)

    def take_newest(self, frame: Any | None, now_ns: int, zone: TeeZone | None = None) -> bool:
        """``live``: take the newest frame, dark or not. A picture is dark when there is no light in
        all of it (``has_light``) and none in the tee zone in use: a ball on a dark mat is enough.
        True: the view must paint again."""
        before = (self.t_ns if self.image is not None else None, self.text, self.note)
        if frame is None or now_ns - frame.t_ns > LIVE_S * S_NS:
            self.image, self.sequence, self.text, self.note = None, None, NOT_NEW_TEXT, ""
        elif (frame.sequence, frame.t_ns) != (self.sequence, self.t_ns):
            # The frames with light have a sequence of their own: the time is a part of the key.
            self.sequence, self.t_ns = frame.sequence, frame.t_ns
            step = max(1, -(-max(frame.width, frame.height) // KEEP_PX))
            image = decode_payload(
                frame.payload, frame.encoding, (frame.width, frame.height), JPEG_STEPS.get(step, 1)
            )
            if image is None:
                self.image, self.text, self.note = None, UNREADABLE_TEXT, ""
            else:
                self._keep(image, frame.t_ns, frame.width)
                small = _smaller(zone, frame.width / image.shape[1])
                light = has_light(image) or (small is not None and has_light(image, small))
                self.note = "" if light else DARK_NOW_TEXT
        return before != (self.t_ns if self.image is not None else None, self.text, self.note)

    def set_live(self, live: bool) -> bool:
        """The rule changes: no picture of the other rule stays."""
        return live is not self.live and self.clear(self.text, live=live)

    def _keep(self, image: np.ndarray, t_ns: int, full_width: int) -> None:
        """``full_width``: the width of the frame. The decoder can give a smaller image, and the
        zone is in the pixels of the frame."""
        step = max(1, -(-max(image.shape) // KEEP_PX))
        # A copy: the ring of the camera can use the memory again.
        self.image = np.ascontiguousarray(image[::step, ::step]).copy()
        self.t_ns, self.full_width = t_ns, full_width

    def clear(self, text: str, *, live: bool | None = None) -> bool:
        changed = self.image is not None or self.text != text
        self.image, self.sequence, self.text, self.note = None, None, text, ""
        self.live = self.live if live is None else live
        return changed


class PictureView(QWidget):
    """One camera: the picture or the drawing, with its zone. It takes no mouse and no key."""

    def __init__(self, camera: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.camera = camera
        self.look = Look()
        self.zone: TeeZone | None = None
        self.in_use = True
        #: The usual height (px). The step page has a smaller one: its values must show too.
        self.usual_height = 250
        #: The view of the last tee status with a ball of now, or None.
        self.ball: TeeView | None = None
        self.size_px = DEFAULT_SIZE
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    @property
    def shows_picture(self) -> bool:
        return self.look.image is not None

    def set_zone(self, zone: TeeZone | None, in_use: bool, size: tuple[int, int] | None) -> None:
        new = (zone, in_use, size or DEFAULT_SIZE)
        if new != (self.zone, self.in_use, self.size_px):
            self.zone, self.in_use, self.size_px = new
            self.update()

    def set_ball(self, view: TeeView | None) -> None:
        old, self.ball = self.ball, view
        if (old and (old.ball, old.state)) != (view and (view.ball, view.state)):
            self.update()

    def caption(self) -> str:
        """The zone, and the state of the ball in words: it is not only a colour."""
        zone = "tee zone" if self.in_use else "tee zone not in use"
        if self.ball is not None:
            zone += f", {STATE_WORDS.get(self.ball.state, self.ball.state)}"
        return f"Camera {self.camera.upper()}: {NO_ZONE_TEXT if self.zone is None else zone}"

    def text(self) -> str:
        """The reason why there is no picture, or the note of the picture, or ``""``."""
        return self.look.note if self.shows_picture else self.look.text

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(120, 60)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(400, self.usual_height)

    def _target(self, width: int, height: int) -> QRectF:
        scale = min(self.width() / width, self.height() / height)
        w, h = width * scale, height * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        image = self.look.image
        if image is not None:
            height, width = image.shape
            target = self._target(width, height)
            painter.fillRect(self.rect(), QColor("#000000"))
            # No copy: ``image`` lives longer than ``shown``, and no thread changes it (``Look``).
            shown = QImage(
                image.data, width, height, image.strides[0], QImage.Format.Format_Grayscale8
            )
            painter.drawImage(target, shown)
            full = self.look.full_width
        else:
            full = self.size_px[0]
            target = self._target(*self.size_px)
            painter.fillRect(target, QColor("#101216"))
            painter.setPen(QColor(style.NEUTRAL))
            painter.drawRect(target.adjusted(0, 0, -1, -1))
        paint_zone(painter, target, full, self.zone, self.in_use, self.ball, words=False)
        painter.setFont(pixel_font(self, 12, bold=True))
        fm = painter.fontMetrics()
        self._line(painter, target.left() + 6, target.top() + 4, self.caption())
        lines = (
            wrap_words(fm, self.text(), max(int(target.width()) - 12, 40)) if self.text() else []
        )
        room = max(int(target.height() - 8) // fm.height() - 1, 0)
        lines = lines[:room]
        y = target.bottom() - 4 - len(lines) * fm.height()
        for text in lines:
            self._line(painter, target.left() + 6, y, text)
            y += fm.height()
        painter.end()

    @staticmethod
    def _line(painter: QPainter, x: float, top: float, text: str) -> None:
        """One line on a dark box: it can be read on a bright picture."""
        fm = painter.fontMetrics()
        box = QRectF(x - 3, top, fm.horizontalAdvance(text) + 6, fm.height())
        painter.fillRect(box, QColor(16, 18, 22, 190))
        painter.setPen(QColor(style.TEXT))
        painter.drawText(
            box.adjusted(3, 0, 40, 0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text,
        )


class CameraPictures(QWidget):
    """The pictures of the two cameras, one above the other. The timer runs only while the part
    shows: it takes no time from the page Play.

    ``below``: a widget for each camera, for the step page "Camera pictures". Then the cameras are
    side by side, each with its widget below its picture, and there is no title."""

    def __init__(
        self,
        proxy: Any,
        parent: QWidget | None = None,
        *,
        below: Mapping[str, QWidget] | None = None,
        trigger_text: str = TRIGGER_TEXT,
        dark_text: str = NO_LIGHT_TEXT,
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self._texts = {"trigger_text": trigger_text, "dark_text": dark_text}
        self._tee: Any | None = None
        self._armed = False
        self._live = False
        self.views = {camera: PictureView(camera) for camera in ("a", "b")}
        self.title_label = ElidedLabel(TITLE_TEXT)
        style.set_font(self.title_label, 10, bold=True)
        self.title_label.setStyleSheet("color: #a4a9b2;")
        self._below = below
        if below is None:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4)
            layout.addWidget(self.title_label)
            for view in self.views.values():
                layout.addWidget(view, 1)
        else:
            self.grid = QGridLayout(self)
            self.grid.setContentsMargins(0, 0, 0, 0)
            self.grid.setHorizontalSpacing(8)
            self.grid.setVerticalSpacing(4)
            self.set_side_by_side(True)
        self.timer = QTimer(self)
        self.timer.setInterval(INTERVAL_MS)
        self.timer.timeout.connect(self.look)

    def set_side_by_side(self, on: bool) -> None:
        """Only with ``below``: the cameras side by side (the two pictures have the same height), or
        one below the other in a narrow page."""
        assert self._below is not None
        for number, (camera, view) in enumerate(self.views.items()):
            row, column = (0, number) if on else (2 * number, 0)
            self.grid.addWidget(view, row, column)
            self.grid.addWidget(self._below[camera], row + 1, column)
        for row in (0, 2):
            self.grid.setRowStretch(row, 1 if row == 0 or not on else 0)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1 if on else 0)

    def showEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
        super().showEvent(event)
        self.look()
        self.timer.start()

    def hideEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
        super().hideEvent(event)
        self.timer.stop()

    def set_tee(self, event: Any | None, armed: bool = False) -> None:
        """The last ``TeeEvent``: its zones, also a zone that the core does not use now, its ball
        and its gate. ``armed``: the strobe is or can be armed (an old gate does not count)."""
        self._tee, self._armed = event, armed
        used = getattr(event, "config", None)
        saved = getattr(event, "saved_config", None) or used
        for camera, view in self.views.items():
            zone = None if saved is None else saved.zones.get(camera)
            in_use = used is not None and camera in used.zones
            size = None if saved is None else saved.image_sizes.get(camera)
            view.set_zone(zone, in_use, size)
        self._show_balls()

    def set_live(self, live: bool) -> None:
        """The light of the step page is on: each camera shows its newest frame, also a dark one."""
        if live is not self._live:
            self._live = live
            if self.isVisible():
                self.look()

    def _show_balls(self) -> None:
        """The balls of a fresh status. ``look`` calls this too: a status gets old without a new
        event."""
        event = self._tee
        balls = ball_views(event, tee_indicator(event, self._armed), self.proxy.now_ns())
        for camera, view in self.views.items():
            view.set_ball(balls.get(camera))

    def _gate_open(self) -> bool:
        """No watch flash comes, because the ball gate is open."""
        event = self._tee
        return bool(
            self._armed
            and event is not None
            and event.gate == "open"
            and event.gate_known
            and event.config is not None
            and event.config.lit
        )

    def look(self) -> None:
        """Read the newest frames. A failure of one camera does not stop the page."""
        self._show_balls()
        for camera, view in self.views.items():
            try:
                changed = self._look_at(camera, view)
            except Exception:
                log.exception("the picture of camera %s", camera)
                changed = view.look.clear(UNREADABLE_TEXT)
            if changed:
                view.setToolTip(view.text())
                view.update()

    def _look_at(self, camera: str, view: PictureView) -> bool:
        ruled = view.look.set_live(self._live)
        return self._take(camera, view) or ruled

    def _take(self, camera: str, view: PictureView) -> bool:
        if self.proxy.state != "running":
            return view.look.clear(NO_SESSION_TEXT)
        status = self.proxy.camera_status(camera)
        if status is not None and not status.connected:
            return view.look.clear(NOT_CONNECTED_TEXT)
        trigger = getattr(status, "mode", None) == "trigger"
        frame = self.proxy.latest_frame(camera)
        zone = view.zone if view.in_use else None
        if self._live:
            return view.look.take_newest(frame, self.proxy.now_ns(), zone)
        return view.look.take(
            frame,
            self.proxy.now_ns(),
            trigger=trigger,
            gate_open=self._gate_open(),
            zone=zone,
            **self._texts,
        )
