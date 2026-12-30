"""Frames of the camera reader for the tests (issue #603): a picture that is not symmetric, as JPEG
data with a turn that is not done yet, and as the turned grey array."""

from __future__ import annotations

import cv2
import numpy as np

from flopshot.cameras.jpeg import JpegImage

WIDTH, HEIGHT = 640, 400
#: The balls in the turned picture (x, y, radius), all in the upper left part.
BALLS = ((150, 90, 14), (240, 120, 14), (330, 60, 14))


def scene(width: int = WIDTH, height: int = HEIGHT, balls: int = len(BALLS)) -> np.ndarray:
    """The turned picture, as the user sees it."""
    image = np.full((height, width), 12, dtype=np.uint8)
    image[:, : width // 16] = 30
    for x, y, r in BALLS[:balls]:
        cv2.circle(image, (x, y), r, 235, thickness=-1, lineType=cv2.LINE_AA)
    return image


def pair(image: np.ndarray, rotation: int = 180, quality: int = 95) -> tuple[JpegImage, np.ndarray]:
    """(the data as the camera sends it, the turned grey picture of the same data)."""
    sensor = image[::-1, ::-1] if rotation == 180 else image
    ok, data = cv2.imencode(".jpg", sensor, [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    grey = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    turned = grey[::-1, ::-1] if rotation == 180 else grey
    return JpegImage(data.tobytes(), rotation), np.ascontiguousarray(turned)
