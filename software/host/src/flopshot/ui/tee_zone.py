"""The tee zone tool of the page "Tee zones" (design 10.1; issues #53 and #54).

- ``ZoneRow``: the numeric edit of the zone of one camera (centre x, centre y, radius, in
  image pixels) and its Clear button.
- ``PreviewDetector``: the ball finder of the tee watcher (``flopshot.teewatch.TeeWatcher``)
  for the live overlay. The import is lazy: if the detector cannot be imported or made, the
  preview shows the zones without the found ball. The preview feeds it the stream frames
  (``lit`` None), at most ``DETECT_INTERVAL_S`` apart for each camera, in the UI thread.
- The conversions between the image coordinates of a zone and the coordinates of the view.
- ``paint_zone``: the zone, the found ball and the state of the camera on the image.
"""

from __future__ import annotations

import importlib
import logging
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from flopshot.teewatch.types import CameraId, TeeView, TeeWatchConfig, TeeZone
from flopshot.ui.setting_editors import prepare_editor

log = logging.getLogger(__name__)

#: The radius of a new zone (image pixels) when the user clicks without a drag.
DEFAULT_ZONE_R_PX = 60.0
MIN_ZONE_R_PX = 5.0
#: A drag shorter than this (view pixels) is a click: it sets only the centre.
CLICK_PX = 4.0
#: The limit of the numeric edit when the image size is not known.
MAX_COORDINATE_PX = 8192.0
#: The preview feeds the detector at most once in this time for each camera.
DETECT_INTERVAL_S = 0.2
#: If the detector takes longer than this for one frame, the interval grows (UI thread).
DETECT_BUDGET_S = 0.04

STATE_WORDS = {
    "no_ball": "no ball",
    "outside": "ball outside the zone",
    "moving": "ball moves",
    "still": "ball still",
    "several": "more than one ball",
    "dark": "too dark",
}

# ---------------------------------------------------------------- coordinates (no widgets)


def to_image(point: QPointF, target: QRectF, width: int, height: int) -> QPointF | None:
    """The image coordinates of a view point, or None outside the image."""
    if target.isEmpty() or width <= 0 or height <= 0 or not target.contains(point):
        return None
    scale = target.width() / width
    return QPointF((point.x() - target.left()) / scale, (point.y() - target.top()) / scale)


def to_view(x: float, y: float, target: QRectF, width: int) -> QPointF:
    scale = target.width() / width
    return QPointF(target.left() + x * scale, target.top() + y * scale)


def clamp_zone(zone: TeeZone, width: int, height: int) -> TeeZone:
    """The centre in the image, the radius from ``MIN_ZONE_R_PX`` to the larger image side."""
    cx = min(max(zone.cx, 0.0), float(max(width - 1, 0)))
    cy = min(max(zone.cy, 0.0), float(max(height - 1, 0)))
    r = min(max(zone.r, MIN_ZONE_R_PX), float(max(width, height, int(MIN_ZONE_R_PX))))
    return TeeZone(round(cx, 1), round(cy, 1), round(r, 1))


# ---------------------------------------------------------------- the detector


def make_detector() -> Any | None:
    """A ``TeeWatcher`` of the detector package, or None if there is none (yet)."""
    try:
        module = importlib.import_module("flopshot.teewatch")
    except Exception:  # the detector package is damaged: no overlay
        log.exception("tee watcher import")
        return None
    factory = getattr(module, "TeeWatcher", None)
    if factory is None:
        return None
    try:
        return factory()
    except TypeError:
        try:
            return factory(TeeWatchConfig())
        except Exception:
            log.exception("tee watcher")
            return None
    except Exception:
        log.exception("tee watcher")
        return None


class PreviewDetector:
    """The detector of the preview overlay. ``error`` stops it after the first exception."""

    def __init__(
        self,
        detector: Any | None,
        *,
        interval_s: float = DETECT_INTERVAL_S,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.detector = detector
        self.interval_s = interval_s
        self.error = ""
        self._timer = timer
        self._last: dict[str, float] = {}
        self.views: dict[str, TeeView] = {}

    @property
    def available(self) -> bool:
        return self.detector is not None and not self.error

    def configure(self, base: TeeWatchConfig, zones: Mapping[CameraId, TeeZone | None]) -> None:
        if not self.available:
            return
        clean = {cam: zone for cam, zone in zones.items() if zone is not None}
        try:
            self.detector.configure(replace(base, zones=clean))
            self.detector.reset()
        except Exception as exc:
            self._fail(exc)
        self.views.clear()
        self._last.clear()

    def feed(self, camera: CameraId, t: float, image: np.ndarray) -> TeeView | None:
        """Feed one stream frame (``lit`` None) if it is time for this camera. Returns the new
        view of the camera, or None (no detector, not time yet, an error)."""
        if not self.available:
            return None
        last = self._last.get(camera)
        if last is not None and t - last < self.interval_s:
            return None
        self._last[camera] = t
        start = self._timer()
        try:
            view = self.detector.feed(camera, t, image, None)
        except Exception as exc:
            self._fail(exc)
            return None
        spent = self._timer() - start
        if spent > DETECT_BUDGET_S:
            # The UI thread must stay fast: feed less often.
            self.interval_s = max(self.interval_s, 5 * spent)
        if isinstance(view, TeeView):
            self.views[camera] = view
            return view
        return None

    def _fail(self, exc: Exception) -> None:
        log.exception("tee watcher on the page Tee zones")
        self.error = f"The ball finder stopped: {type(exc).__name__}: {exc}"
        self.views.clear()


# ---------------------------------------------------------------- painting


def view_colour(state: str) -> QColor:
    if state == "still":
        return QColor(60, 220, 90)
    if state in ("moving", "outside"):
        return QColor(255, 200, 0)
    return QColor(255, 120, 60)


def paint_zone(
    painter: QPainter,
    target: QRectF,
    width: int,
    zone: TeeZone | None,
    saved: bool,
    view: TeeView | None,
    words: bool = True,
) -> None:
    """The zone (solid when saved, dashed when not), the found ball and the camera state.
    ``words`` False: without the text of the state (the caller shows it)."""
    if target.isEmpty() or width <= 0:
        return
    scale = target.width() / width
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if zone is not None:
            centre = to_view(zone.cx, zone.cy, target, width)
            radius = zone.r * scale
            style = Qt.PenStyle.SolidLine if saved else Qt.PenStyle.DashLine
            painter.setPen(QPen(QColor(0, 0, 0), 4.0))
            painter.drawEllipse(centre, radius, radius)
            painter.setPen(QPen(QColor(0, 200, 255), 2.0, style))
            painter.drawEllipse(centre, radius, radius)
            arm = 6.0
            painter.drawLine(centre - QPointF(arm, 0), centre + QPointF(arm, 0))
            painter.drawLine(centre - QPointF(0, arm), centre + QPointF(0, arm))
        if view is not None:
            colour = view_colour(view.state)
            ball = view.ball
            if ball is not None and math.isfinite(ball.x) and math.isfinite(ball.y):
                centre = to_view(ball.x, ball.y, target, width)
                radius = max(ball.r * scale, 3.0)
                painter.setPen(QPen(colour, 2.0))
                painter.drawEllipse(centre, radius, radius)
        if view is not None and words:
            text = view_text(view)
            anchor = target.topLeft() + QPointF(8, 40)
            if zone is not None:
                anchor = to_view(zone.cx - zone.r, zone.cy + zone.r, target, width) + QPointF(0, 18)
            painter.setPen(QColor(0, 0, 0))
            painter.drawText(anchor + QPointF(1, 1), text)
            painter.setPen(colour)
            painter.drawText(anchor, text)
    finally:
        painter.restore()


def view_text(view: TeeView) -> str:
    """``ball still 1.2 s, +3 mm x, -1 mm y`` for the overlay."""
    parts = [STATE_WORDS.get(view.state, view.state)]
    if view.state in ("moving", "still"):
        parts[0] += f" {view.still_for_s:.1f} s"
    ball = view.ball
    if ball is not None:
        parts.append(f"{ball.dx_mm:+.0f} mm x, {ball.dy_mm:+.0f} mm y")
    return ", ".join(parts)


# ---------------------------------------------------------------- the numeric edit


class ZoneRow(QWidget):
    """``Zone A (px) x [..] y [..] radius [..] [Clear]``. ``changed`` gives the camera and the zone
    (None after Clear) for each edit of the user. ``left`` gives the camera when the user completed
    a number or left its field."""

    changed = Signal(str, object)
    left = Signal(str)

    def __init__(self, camera: CameraId, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.camera = camera
        self._setting = False
        self._has_zone = False
        self._limits = dict.fromkeys(("cx", "cy", "r"), MAX_COORDINATE_PX)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.name_label = QLabel(self)
        layout.addWidget(self.name_label)
        self.spins: dict[str, QDoubleSpinBox] = {}
        for key, text in (("cx", "x"), ("cy", "y"), ("r", "radius")):
            spin = QDoubleSpinBox(self)
            spin.setObjectName(f"tee_zone_{camera}_{key}")
            spin.setDecimals(1)
            spin.setRange(MIN_ZONE_R_PX if key == "r" else 0.0, MAX_COORDINATE_PX)
            spin.setKeyboardTracking(False)  # one change at the end of the typing
            spin.valueChanged.connect(self._edited)
            spin.editingFinished.connect(lambda: self.left.emit(self.camera))
            layout.addWidget(QLabel(text, self))
            layout.addWidget(spin)
            self.spins[key] = spin
            # The size hint is of the longest number: the full number always shows.
            spin.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            prepare_editor(spin)  # no change by the wheel: the page scrolls
        self.clear_button = QPushButton("Clear", self)
        self.clear_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space and Enter clear nothing
        self.clear_button.setObjectName(f"tee_zone_{camera}_clear")
        self.clear_button.clicked.connect(self._clear)
        layout.addWidget(self.clear_button)
        layout.addStretch(1)
        self.set_zone(None)

    def set_limits(self, width: int, height: int) -> None:
        """The image size: the centre must be in the image. This never changes a number: a larger
        number stays until the page or the user changes it."""
        self._limits = {
            "cx": float(max(width - 1, 0)),
            "cy": float(max(height - 1, 0)),
            "r": float(max(width, height, int(MIN_ZONE_R_PX))),
        }
        for key, spin in self.spins.items():
            spin.setMaximum(max(self._limits[key], spin.value()))

    @property
    def busy(self) -> bool:
        """A field has the keyboard focus: the numbers belong to the user."""
        return any(spin.hasFocus() for spin in self.spins.values())

    def shows(self, zone: TeeZone | None) -> bool:
        """The fields show this zone (with their one decimal)."""
        now = self.zone()
        if now is None or zone is None:
            return now is zone
        return all(
            round(a, 1) == round(b, 1)
            for a, b in ((now.cx, zone.cx), (now.cy, zone.cy), (now.r, zone.r))
        )

    def set_zone(self, zone: TeeZone | None) -> None:
        """Show a zone (no ``changed`` signal)."""
        self._setting = True
        try:
            self._has_zone = zone is not None
            if zone is not None:
                for key, value in (("cx", zone.cx), ("cy", zone.cy), ("r", zone.r)):
                    self.spins[key].setMaximum(max(self._limits[key], value))
                    self.spins[key].setValue(value)
            self._show_name()
        finally:
            self._setting = False

    def zone(self) -> TeeZone | None:
        if not self._has_zone:
            return None
        return TeeZone(*(float(self.spins[k].value()) for k in ("cx", "cy", "r")))

    def _edited(self, *_args: object) -> None:
        if self._setting:
            return
        self._has_zone = True
        self._show_name()
        self.changed.emit(self.camera, self.zone())

    def _show_name(self) -> None:
        name = self.camera.upper()
        self.name_label.setText(f"Zone {name} (px)" if self._has_zone else f"No zone {name}")
        self.clear_button.setEnabled(self._has_zone)

    def _clear(self) -> None:
        self.set_zone(None)
        self.changed.emit(self.camera, None)
