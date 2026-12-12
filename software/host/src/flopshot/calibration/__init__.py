"""The camera calibration tool (task V3-T1, issue #75; software/docs/calibration.md).

The public interface (for the command and for the calibration window of task V3-T2, #76):

- ``board``: ``BoardSpec``, ``DEFAULT_BOARD``, ``write_board``, ``read_board``.
- ``detect``: ``detect_board`` (an image to a ``Detection``), ``from_points``.
- ``solve``: ``Picture``, ``calibrate`` (detections to a ``CalibrationResult``),
  ``calibrate_images`` (images to a ``CalibrationResult``), ``CalibrationSettings``.
- ``result``: ``CalibrationResult`` (``camera_calibration()`` gives the ``CameraCalibration`` of
  the analysis), ``Optics``, ``write_calibration``, ``read_calibration``, ``CalibrationMismatch``.
- ``guidance``: ``guidance.guidance`` and ``check_picture`` (no camera, no window).
- ``capture``: ``CaptureSession`` (still pairs from free-running cameras), ``PictureFolder``,
  ``read_folder``.
- ``cli``: the command ``flopshot-calibrate``.

This module imports nothing at its start (no OpenCV): the command must set the OpenCV
environment before the first import of cv2 (``flopshot.cameras.prepare_environment``). The
names above are loaded at their first use.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    "BoardSpec": "board",
    "DEFAULT_BOARD": "board",
    "write_board": "board",
    "read_board": "board",
    "Detection": "detect",
    "DetectSettings": "detect",
    "detect_board": "detect",
    "from_points": "detect",
    "Picture": "solve",
    "CalibrationSettings": "solve",
    "calibrate": "solve",
    "calibrate_images": "solve",
    "CalibrationResult": "result",
    "CalibrationMismatch": "result",
    "CalibrationFileError": "result",
    "Optics": "result",
    "write_calibration": "result",
    "read_calibration": "result",
    "Guidance": "guidance",
    "check_picture": "guidance",
    "CaptureSession": "capture",
    "PictureFolder": "capture",
    "read_folder": "capture",
}

__all__ = sorted(_EXPORTS)  # pyright: ignore[reportUnsupportedDunderAll]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
