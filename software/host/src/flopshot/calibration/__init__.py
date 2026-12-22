"""Vision 3 calibration package: the camera calibration tool (task V3-T1, issue #75;
software/docs/calibration.md), the calibration store, the fixture solver and the movement check.

The public interface of the camera calibration (for the command, the calibration window, the
store and the core):

- ``board``: ``BoardSpec``, ``DEFAULT_BOARD``, ``write_board``, ``read_board``.
- ``detect``: ``detect_board`` (an image to a ``Detection``), ``from_points``.
- ``solve``: ``Picture``, ``calibrate`` (detections to a ``CalibrationResult``),
  ``calibrate_images`` (images to a ``CalibrationResult``), ``CalibrationSettings``.
- ``result``: ``CalibrationResult`` (``camera_calibration()`` gives the ``CameraCalibration`` of
  the analysis), ``Optics``, ``write_calibration``, ``read_calibration``, ``CalibrationMismatch``.
- ``guidance``: ``guidance.guidance`` and ``check_picture`` (no camera, no window).
- ``capture``: ``CaptureSession`` (still pairs from free-running cameras), ``PictureFolder``,
  ``read_folder``.
- ``store``: the calibration store of the app (one file for each camera calibration, named by
  its identifier, and ``active.json``), ``RealCalibrationProvider``.
- ``cli``: the command ``flopshot-calibrate``.

The other modules: ``fixture_solver`` (session calibration with the fixture), ``presence`` (is
a fixture in the image?), ``movement`` (the background movement check), ``benchmark``.

This module imports nothing at its start (no OpenCV): the command must set the OpenCV
environment before the first import of cv2 (``flopshot.cameras.prepare_environment``). The
names above are loaded at their first use. The package imports no Qt.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    # The camera calibration tool (#75).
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
    # The fixture solver.
    "FIXTURE_DISTANCE_MAX_M": "fixture_solver",
    "FIXTURE_DISTANCE_MIN_M": "fixture_solver",
    "SOLVER_VERSION": "fixture_solver",
    "FixtureBallObservation": "fixture_solver",
    "FixtureSolveResult": "fixture_solver",
    "fixture_presence": "presence",
    "solve_fixture": "fixture_solver",
    # The movement check.
    "MovementCheckResult": "movement",
    "check_movement": "movement",
    "evaluate_record_movement": "movement",
    # The calibration store.
    "CAMERA_CAL_FORMAT": "store",
    "MOVEMENT_FILE_NAME": "store",
    "SESSION_CAL_FORMAT": "store",
    "RealCalibrationProvider": "store",
    "allocate_session_calibration_id": "store",
    "calibration_root_for": "store",
    "default_calibration_root": "store",
    "default_fixture_file": "store",
    "get_active_calibration_result": "store",
    "get_active_camera_calibration": "store",
    "link_session_camera_calibration": "store",
    "list_camera_calibrations": "store",
    "load_calibration_result": "store",
    "load_camera_calibration": "store",
    "load_fixture_definition": "store",
    "load_record_movement": "store",
    "load_reference_images": "store",
    "load_session_calibrations": "store",
    "read_session_calibration_id": "store",
    "record_frames": "store",
    "save_camera_calibration": "store",
    "save_fixture_definition": "store",
    "save_record_movement": "store",
    "save_session_calibration": "store",
    "select_session_calibration_for_time": "store",
    "session_calibration_id_for": "store",
    "session_calibration_from_json": "store",
    "session_calibration_to_json": "store",
    "set_active_camera_calibration": "store",
}

__all__ = sorted(_EXPORTS)  # pyright: ignore[reportUnsupportedDunderAll]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
