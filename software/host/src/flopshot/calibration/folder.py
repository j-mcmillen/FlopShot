"""The camera calibration of a folder of pictures, as the app does it (task V3-T2, issue #528).

``solve_picture_folder`` calculates the calibration, writes the result into the folder and keeps
a result that is not refused in the calibration store. The calibration window uses it for a folder
that the user selects, and the core for the pictures that the app took with the strobe
(``flopshot.core.board_capture``). No Qt, and no OpenCV import at the start.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flopshot.calibration.store import save_camera_calibration

if TYPE_CHECKING:
    from flopshot.calibration.solve import CalibrationSettings

#: The file name of the result in the picture folder (the identifier is in the name, so a
#: second calculation does not replace the first file).
RESULT_FILE = "camera_calibration_{calibration_id}.json"


def folder_rotations(info: Mapping[str, Any]) -> dict[str, int] | None:
    """The rotation of each camera in ``capture.json`` (its content ``info``), or None if it
    has no valid rotation for both cameras."""
    from flopshot.cameras.rotation import check_rotation

    raw = info.get("rotation")
    if not isinstance(raw, Mapping):
        return None
    try:
        return {c: check_rotation(raw[c]) for c in ("a", "b")}
    except (KeyError, ValueError):
        return None


@dataclasses.dataclass(frozen=True, slots=True)
class FolderSolve:
    """The result of ``solve_picture_folder``: the calibration, the file in the folder, and
    the file in the store (None: not kept, because the calibration is refused)."""

    result: Any
    file: Path
    stored: Path | None


def folder_optics(info: Mapping[str, Any]) -> Any:
    """The optics (``Optics``) of ``capture.json``. Provisional without them, or with a value that
    is not valid: a calibration is final only when the user told it."""
    from flopshot.calibration.result import Optics

    data = info.get("optics")
    try:
        return Optics(str(data["state"]), str(data.get("note", "")))  # type: ignore[index, union-attr]
    except (AttributeError, KeyError, TypeError, ValueError):
        return Optics()


def solve_picture_folder(
    folder: Path,
    *,
    board_file: Path | None = None,
    square_mm: float = 0.0,
    marker_mm: float = 0.0,
    optics: Any = None,
    jackknife: bool = True,
    calibration_root: Path | None = None,
    rotation: Mapping[str, int] | None = None,
    settings: CalibrationSettings | None = None,
) -> FolderSolve:
    """The camera calibration of a folder of pictures, as ``flopshot-calibrate solve FOLDER
    --store`` (a plain function for a worker thread: no Qt).

    The board: ``board_file``, else the board of ``capture.json`` of the folder, else the board
    of the tool; ``square_mm`` and ``marker_mm`` (when > 0) replace its sizes (the measured
    sizes of the printed board). The rotation of each camera (0 or 180): ``rotation``, else
    ``capture.json``; a folder without the rotation in ``capture.json`` needs ``rotation``
    (ValueError: never a silent 0). ``settings``: the limits and the expected distance between
    the cameras, else the default values. ``optics``: else those of ``capture.json``
    (``folder_optics``). Writes ``camera_calibration_<calibration_id>.json`` into
    the folder, and keeps a result that is not refused in the store as the active camera
    calibration. Raises ValueError for a folder that is not valid.
    """
    from flopshot.calibration.board import DEFAULT_BOARD, BoardSpec, read_board
    from flopshot.calibration.capture import capture_devices, read_capture_info, read_folder
    from flopshot.calibration.result import write_calibration
    from flopshot.calibration.solve import DEFAULT_SETTINGS, calibrate_images
    from flopshot.cameras.rotation import check_rotation

    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    info = read_capture_info(folder)
    if board_file is not None:
        spec = read_board(board_file)
    elif "board" in info:
        spec = BoardSpec.from_json(info["board"])
    else:
        spec = DEFAULT_BOARD
    changes: dict[str, float] = {}
    if square_mm > 0:
        changes["square_m"] = square_mm / 1000.0
    if marker_mm > 0:
        changes["marker_m"] = marker_mm / 1000.0
    if changes:
        spec = dataclasses.replace(spec, **changes)
    if rotation is not None:
        rotations = {c: check_rotation(rotation[c]) for c in ("a", "b")}
    else:
        found = folder_rotations(info)
        if found is None:
            raise ValueError(
                f"{folder} has no rotation of the cameras (capture.json): give the rotation of "
                "each camera"
            )
        rotations = found
    images = read_folder(folder)
    if not images:
        raise ValueError(f"no pictures in {folder} (file names <name>_a.png and <name>_b.png)")
    capture = {
        k: info[k] for k in ("camera_mode", "camera_settings", "note", "created_utc") if k in info
    }
    capture["folder_pictures"] = len(images)
    result = calibrate_images(
        images,
        spec,
        rotation=rotations,
        optics=optics if optics is not None else folder_optics(info),
        capture=capture,
        devices=capture_devices(info),
        jackknife=jackknife,
        settings=DEFAULT_SETTINGS if settings is None else settings,
    )
    result = result.with_identifier()
    file = write_calibration(
        result, folder / RESULT_FILE.format(calibration_id=result.calibration_id)
    )
    stored = None if result.refused else save_camera_calibration(result, calibration_root)
    return FolderSolve(result, file, stored)
