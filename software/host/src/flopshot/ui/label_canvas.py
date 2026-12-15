"""The image of the labelling view (task V9-T2): one frame with its image labels.

The canvas shows the frame (``ImageView``: wheel zoom) and draws the current items: ball
circles, club boxes with their club point, and the number of each item. The colour gives the
source: a person green, the finder orange, a VLM violet. The selected item is yellow and
thicker; an item with a change that is not written has a dashed line.

Mouse (all in image coordinates: the centre of pixel i is i, section 5.9.3):

- Left click on an item: select it. Left drag of the selected item: move it. Left drag of the
  edge of a selected ball circle: change the radius. Left drag of a corner of a selected club
  box: change the box. Left drag of the club point: move the point.
- Left drag on the image outside the items: a new ball circle (centre at the press, radius to
  the release) or a new club box (two corners), as the add mode tells (keys B and K).
- Left click outside the items: no selection.
- Right or middle drag: pan. Wheel: zoom.

The canvas does not change the labels. It tells the panel (``LabelPanel``) through callbacks.
The keys go to the panel (``on_key``); Tab does not move the keyboard focus here.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QKeyEvent, QMouseEvent, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsSimpleTextItem, QGraphicsView, QWidget

from flopshot.storage.annotations import Item, NewBall, NewClub
from flopshot.ui import label_model as lm
from flopshot.ui.images import ImageView

SOURCE_COLOURS = {"human": "#3ddc84", "finder": "#ffa53d", "vlm": "#c08cff"}
OTHER_COLOUR = "#9ec5ff"
SELECTED_COLOUR = "#ffe14d"
NEW_COLOUR = "#ffffff"
#: Distance (screen pixels) in which the press takes a handle (edge, corner, point).
HANDLE_PX = 7.0
#: A drag shorter than this (screen pixels) is a click.
CLICK_PX = 4.0

Callback = Callable[..., None]


def _pen(colour: str, width: float, dashed: bool = False) -> QPen:
    pen = QPen(QColor(colour))
    pen.setCosmetic(True)  # the same width at each zoom
    pen.setWidthF(width)
    if dashed:
        pen.setStyle(Qt.PenStyle.DashLine)
    return pen


class LabelCanvas(ImageView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Frame", parent)
        # The centre of pixel i is the image coordinate i (section 5.9.3): pixel i covers
        # i - 0.5 to i + 0.5. Thus the pixmap starts at (-0.5, -0.5), and the scene rect (from
        # the bounding rect of the pixmap) is (-0.5, -0.5, width, height). The scene coordinates
        # are then the image coordinates, for the drawing and for the hit tests.
        self._pixmap.setOffset(-0.5, -0.5)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(False)
        self.frame: lm.FrameRef | None = None
        self.add_kind = "ball"
        self._overlay: list[QGraphicsItem] = []
        self._shown: list[tuple[Item, lm.Geometry]] = []  # (item, geometry shown)
        self.selected: int | None = None
        # The callbacks of the panel.
        self.on_key: Callable[[QKeyEvent], bool] = lambda _event: False
        self.on_select: Callback = lambda _item_id: None
        self.on_drag: Callback = lambda _item_id, _geometry: None
        self.on_add: Callback = lambda _geometry: None
        self._press: dict[str, Any] | None = None
        self._pan: QPointF | None = None
        self._rubber: QGraphicsItem | None = None

    # ------------------------------------------------------------------ drawing

    def show_items(
        self,
        items: Sequence[Item],
        drafts: dict[int, lm.Draft],
        selected: int | None,
    ) -> None:
        """Draw the items. ``drafts``: the geometry to show for an item with a change."""
        for graphic in self._overlay:
            self.scene().removeItem(graphic)
        self._overlay = []
        self._shown = []
        self.selected = selected
        for item in items:
            draft = drafts.get(item.id)
            geometry = draft.geometry if draft is not None else lm.geometry_of(item)
            self._shown.append((item, geometry))
            is_selected = item.id == selected
            colour = (
                SELECTED_COLOUR if is_selected else SOURCE_COLOURS.get(item.source, OTHER_COLOUR)
            )
            pen = _pen(colour, 2.5 if is_selected else 1.5, dashed=draft is not None)
            self._draw(item, geometry, pen, colour, is_selected)

    def _draw(self, item: Item, geometry: lm.Geometry, pen: QPen, colour: str, sel: bool) -> None:
        scene = self.scene()
        if isinstance(geometry, NewBall):
            r = geometry.r
            rect = QRectF(geometry.x - r, geometry.y - r, 2 * r, 2 * r)
            self._overlay.append(scene.addEllipse(rect, pen))
            self._overlay.append(
                scene.addLine(geometry.x - 2, geometry.y, geometry.x + 2, geometry.y, pen)
            )
            self._overlay.append(
                scene.addLine(geometry.x, geometry.y - 2, geometry.x, geometry.y + 2, pen)
            )
            anchor = QPointF(geometry.x + r * 0.72, geometry.y - r * 0.72)
        else:
            rect = QRectF(
                QPointF(geometry.box_x_min, geometry.box_y_min),
                QPointF(geometry.box_x_max, geometry.box_y_max),
            )
            self._overlay.append(scene.addRect(rect, pen))
            size = 4.0
            point = scene.addEllipse(
                QRectF(geometry.x - size / 2, geometry.y - size / 2, size, size),
                pen,
                QBrush(QColor(colour)),
            )
            self._overlay.append(point)
            anchor = QPointF(geometry.box_x_max, geometry.box_y_min)
        text = QGraphicsSimpleTextItem(f"{item.id}")
        text.setBrush(QBrush(QColor(colour)))
        text.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        text.setPos(anchor)
        scene.addItem(text)
        self._overlay.append(text)
        for graphic in self._overlay:
            graphic.setZValue(2 if sel else 1)

    def show_frame(self, payload: Any, frame: lm.FrameRef | None, caption: str = "") -> bool:
        self.frame = frame
        self._press = None
        return self.show_image(payload, caption)

    # ------------------------------------------------------------------ keys

    def focusNextPrevChild(self, next: bool) -> bool:  # noqa: N802, A002 (Qt names)
        return False  # Tab selects an item (panel), it does not move the focus

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        if self.on_key(event):
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ mouse

    def _scale(self) -> float:
        """Image pixels for one screen pixel."""
        zoom = self.transform().m11()
        return 1.0 / zoom if zoom > 0 else 1.0

    def hit(self, point: QPointF) -> tuple[int | None, str]:
        """The item and the part under a point (image pixels): ("move", "radius", "corner:N",
        "point"). The handles of the selected item first, then the smallest item."""
        tolerance = HANDLE_PX * self._scale()
        x, y = point.x(), point.y()
        for item, geometry in self._shown:
            if item.id != self.selected:
                continue
            if isinstance(geometry, NewBall):
                if abs(math.hypot(x - geometry.x, y - geometry.y) - geometry.r) <= tolerance:
                    return item.id, "radius"
            else:
                if math.hypot(x - geometry.x, y - geometry.y) <= tolerance:
                    return item.id, "point"
                for n, (cx, cy) in enumerate(_corners(geometry)):
                    if math.hypot(x - cx, y - cy) <= tolerance:
                        return item.id, f"corner:{n}"
        inside: list[tuple[float, int]] = []
        for item, geometry in self._shown:
            if isinstance(geometry, NewBall):
                if math.hypot(x - geometry.x, y - geometry.y) <= geometry.r:
                    inside.append((math.pi * geometry.r**2, item.id))
            elif (
                geometry.box_x_min <= x <= geometry.box_x_max
                and geometry.box_y_min <= y <= geometry.box_y_max
            ):
                area = (geometry.box_x_max - geometry.box_x_min) * (
                    geometry.box_y_max - geometry.box_y_min
                )
                inside.append((area, item.id))
        if inside:
            return min(inside)[1], "move"
        return None, ""

    def _geometry(self, item_id: int) -> lm.Geometry | None:
        for item, geometry in self._shown:
            if item.id == item_id:
                return geometry
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        self.setFocus()
        if event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self._pan = event.position()
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton or not self.has_image:
            return
        point = self.mapToScene(event.position().toPoint())
        item_id, part = self.hit(point)
        start = None if item_id is None else self._geometry(item_id)
        self._press = {
            "screen": event.position(),
            "scene": point,
            "item": item_id,
            "part": part,
            "start": start,
            "moved": False,
        }
        if item_id is not None and item_id != self.selected:
            self.on_select(item_id)
            self._press["part"] = "move"  # a new selection: no handle
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        if self._pan is not None:
            delta = event.position() - self._pan
            self._pan = event.position()
            self.fit_mode = False
            horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
            horizontal.setValue(horizontal.value() - int(delta.x()))
            vertical.setValue(vertical.value() - int(delta.y()))
            event.accept()
            return
        press = self._press
        if press is None:
            return
        distance = (event.position() - press["screen"]).manhattanLength()
        if not press["moved"] and distance < CLICK_PX:
            return
        press["moved"] = True
        point = self.mapToScene(event.position().toPoint())
        if press["item"] is None:
            self._draw_rubber(press["scene"], point)
        else:
            geometry = drag_geometry(
                press["start"], press["part"], press["scene"], point, self.frame
            )
            if geometry is not None:
                self.on_drag(press["item"], geometry)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt name)
        if self._pan is not None:
            self._pan = None
            event.accept()
            return
        press, self._press = self._press, None
        self._clear_rubber()
        if press is None:
            return
        point = self.mapToScene(event.position().toPoint())
        if press["item"] is None:
            if press["moved"]:
                self.on_add(new_geometry(self.add_kind, press["scene"], point, self.frame))
            else:
                self.on_select(None)
        event.accept()

    def _draw_rubber(self, start: QPointF, end: QPointF) -> None:
        self._clear_rubber()
        pen = _pen(NEW_COLOUR, 1.5, dashed=True)
        if self.add_kind == "ball":
            r = math.hypot(end.x() - start.x(), end.y() - start.y())
            rect = QRectF(start.x() - r, start.y() - r, 2 * r, 2 * r)
            self._rubber = self.scene().addEllipse(rect, pen)
        else:
            self._rubber = self.scene().addRect(QRectF(start, end).normalized(), pen)
        self._rubber.setZValue(3)

    def _clear_rubber(self) -> None:
        if self._rubber is not None:
            self.scene().removeItem(self._rubber)
            self._rubber = None


def _corners(club: NewClub) -> list[tuple[float, float]]:
    return [
        (club.box_x_min, club.box_y_min),
        (club.box_x_max, club.box_y_min),
        (club.box_x_max, club.box_y_max),
        (club.box_x_min, club.box_y_max),
    ]


def new_geometry(kind: str, start: QPointF, end: QPointF, frame: lm.FrameRef | None) -> lm.Geometry:
    """The item of a drag on the image outside the items."""
    if kind == "ball":
        r = math.hypot(end.x() - start.x(), end.y() - start.y())
        return lm.ball_circle(start.x(), start.y(), r)
    return lm.club_box(start.x(), start.y(), end.x(), end.y(), frame)


def drag_geometry(
    start: lm.Geometry | None,
    part: str,
    press: QPointF,
    point: QPointF,
    frame: lm.FrameRef | None,
) -> lm.Geometry | None:
    """The geometry of an item after a drag from ``press`` to ``point`` (image pixels)."""
    if start is None:
        return None
    dx, dy = point.x() - press.x(), point.y() - press.y()
    if part == "move":
        return lm.move(start, dx, dy, frame)
    if part == "radius" and isinstance(start, NewBall):
        return lm.with_attributes(
            lm.ball_circle(start.x, start.y, math.hypot(point.x() - start.x, point.y() - start.y)),
            flash=start.flash,
            at_rest=start.at_rest,
            partial=start.partial,
        )
    if part == "point" and isinstance(start, NewClub):
        return lm.move_point(start, dx, dy)
    if part.startswith("corner:") and isinstance(start, NewClub):
        corners = _corners(start)
        n = int(part.split(":")[1])
        opposite = corners[(n + 2) % 4]
        return lm.club_box(opposite[0], opposite[1], point.x(), point.y(), frame, start)
    return None
