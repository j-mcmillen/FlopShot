"""Camera images in the windows: conversion to QImage, and a view with zoom and pan."""

from __future__ import annotations

from typing import Any

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPixmap, QWheelEvent
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QWidget

from flopshot.cameras.jpeg import rotation_of
from flopshot.core.frame_pictures import grey_picture
from flopshot.ui import style

ZOOM_STEP = 1.25
ZOOM_MAX = 40.0


def to_qimage(payload: Any) -> QImage | None:
    """A grey QImage of a frame payload: a uint8 array (grey or BGR) or JPEG bytes.

    The QImage owns a copy of the pixels. None if the payload cannot be shown.
    """
    if payload is None:
        return None
    if isinstance(payload, bytes | bytearray | memoryview):
        return _decode_jpeg(payload)
    if not isinstance(payload, np.ndarray) or payload.dtype != np.uint8:
        return None
    array = payload
    if array.ndim == 3 and array.shape[2] in (3, 4):
        import cv2  # the entry point has set the OpenCV environment before

        code = cv2.COLOR_BGR2GRAY if array.shape[2] == 3 else cv2.COLOR_BGRA2GRAY
        array = cv2.cvtColor(np.ascontiguousarray(array), code)  # for the view only (fast)
    if array.ndim != 2 or array.size == 0:
        return None
    array = np.ascontiguousarray(array)
    height, width = array.shape
    image = QImage(array.data, width, height, array.strides[0], QImage.Format.Format_Grayscale8)
    return image.copy()


def _decode_jpeg(data: bytes | bytearray | memoryview) -> QImage | None:
    try:
        decoded = grey_picture(data)
    except Exception:
        decoded = None
    if decoded is not None:
        return to_qimage(decoded)
    if rotation_of(data):
        return None  # Qt would show it upside down
    image = QImage.fromData(bytes(data))
    return None if image.isNull() else image.convertToFormat(QImage.Format.Format_Grayscale8)


class ImageView(QGraphicsView):
    """One camera image. Mouse wheel: zoom at the pointer. Drag: pan. ``fit()``: all."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.title = title
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._pixmap = QGraphicsPixmapItem()
        self._pixmap.setTransformationMode(Qt.TransformationMode.FastTransformation)
        self._scene.addItem(self._pixmap)
        self._text = self._scene.addText("")
        self._text.setDefaultTextColor(QColor(style.MUTED))
        self.setBackgroundBrush(QBrush(QColor("#000000")))
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # The main window fits a 1366 x 768 screen, with the shot data panel (issue #576).
        self.setMinimumSize(200, 84)
        self.fit_mode = True
        self.zoom = 1.0
        self.has_image = False
        self.show_text(f"{title}: no image")

    def show_image(self, payload: Any, caption: str = "") -> bool:
        """Show a frame payload. False (and a text) if it cannot be shown."""
        image = to_qimage(payload)
        if image is None:
            self.show_text(f"{self.title}: {caption or 'no image'}")
            return False
        self._pixmap.setPixmap(QPixmap.fromImage(image))
        self._pixmap.setVisible(True)
        self._text.setVisible(False)
        self._scene.setSceneRect(QRectF(self._pixmap.boundingRect()))
        self.has_image = True
        self.setToolTip(caption)
        self.fit()
        return True

    def show_text(self, text: str) -> None:
        self._pixmap.setVisible(False)
        self._pixmap.setPixmap(QPixmap())
        self._text.setPlainText(text)
        self._text.setVisible(True)
        self._scene.setSceneRect(self._text.boundingRect())
        self.has_image = False
        self.setToolTip("")
        self.fit()

    def set_opacity(self, opacity: float) -> None:
        """Below 1: the image and the text are dim (the main window: an older shot)."""
        self._pixmap.setOpacity(opacity)
        self._text.setOpacity(opacity)

    def fit(self) -> None:
        """Show the whole image (the fit button and each new image)."""
        self.fit_mode = True
        self.resetTransform()
        rect = self._scene.sceneRect()
        if rect.width() > 0 and rect.height() > 0:
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.zoom = self.transform().m11()

    def zoom_by(self, factor: float) -> None:
        new = self.zoom * factor
        if self.has_image and new > ZOOM_MAX:
            factor = ZOOM_MAX / self.zoom
        self.fit_mode = False
        self.scale(factor, factor)
        self.zoom = self.transform().m11()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 (Qt name)
        steps = event.angleDelta().y() / 120.0
        if steps and self.has_image:
            self.zoom_by(ZOOM_STEP**steps)
        event.accept()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        if self.fit_mode:
            self.fit()
