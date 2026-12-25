"""The result of the camera calibration and its file (task V3-T1, issue #75;
software/docs/calibration.md section 8, shot-record-format.md section 6.6).

``CalibrationResult`` keeps everything that the calculation gives: the lens of each camera,
the position of camera B, the quality numbers, the status with its reasons, the board, the
rotation of each camera, the state of the optics and the settings. One JSON file keeps one
result (``write_calibration``, ``read_calibration``); its fields are in shot-record-format.md
section 6.6.

The identifier ``calibration_id`` is ``"cam-"`` and the first 16 hexadecimal digits of the
SHA-256 of the canonical JSON of the file without the field ``calibration_id`` (keys sorted, no
spaces, ASCII). A program that reads the file calculates it again: a file that was changed
gives a different value and ``read_calibration`` refuses it.

``CalibrationResult.camera_calibration`` gives the values that the analysis uses
(``flopshot.analysis.calibration.CameraCalibration``, vision-design.md section 6.5). It refuses
a result with the status ``"refused"``, and a use with a rotation or an image size that is not
the rotation or the size of the calibration (shot-record-format.md section 5.4: the frames of
a camera with the rotation 180 are turned images; the lens data of the turned image is not the
lens data of the image that is not turned). It also refuses cameras that are not the cameras of
the calibration (``devices``, issue #422; the rules are in ``flopshot.calibration.devices``).

``devices`` is an optional field of version 1: a file without it (made before issue #422) keeps
its identifier, also when it is written again.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.budget import StereoModel
from flopshot.calibration.devices import (
    DeviceCheck,
    compare_devices,
    devices_from_json,
    devices_json,
)
from flopshot.cameras.identity import CameraIdentity

FORMAT = "flopshot-camera-calibration"
FORMAT_VERSION = 1
#: The file name of one result in a folder before review finding U8 of pull request #201. The
#: tool now writes ``camera_calibration_<calibration_id>.json`` (``calibration_file_name``);
#: ``read_calibration`` of a folder still reads a file with this name.
FILE_NAME = "camera_calibration.json"
#: The start of the file name of a result in a folder: ``camera_calibration_<calibration_id>.json``.
FILE_PREFIX = "camera_calibration_"
TOOL_NAME = "flopshot-calibrate"
TOOL_VERSION = "1.0.0"

Status = Literal["ok", "warning", "refused"]
STATUSES: tuple[str, ...] = ("ok", "warning", "refused")
OPTICS_STATES: tuple[str, ...] = ("final", "provisional")
CAMERAS: tuple[str, str] = ("a", "b")


class CalibrationMismatch(ValueError):
    """A calibration was given for frames that it does not apply to (rotation, image size,
    another camera), or a result that was refused."""


class CalibrationFileError(ValueError):
    """The file is not a valid calibration file (format, version, identifier, content), or it
    cannot be read."""


class CalibrationFileMissing(CalibrationFileError, FileNotFoundError):
    """The calibration file is not there. It is also a ``FileNotFoundError`` (an ``OSError``):
    a caller that catches ``OSError`` for a missing file still gets it."""


@dataclass(frozen=True, slots=True)
class Optics:
    """The state of the optics at the calibration (owner decision 1 of 11 December 2026).

    ``"final"``: the infrared filters are installed and the focus is locked. ``"provisional"``:
    any other state; the calibration must be done again with the final optics.
    """

    state: str = "provisional"
    note: str = ""

    def __post_init__(self) -> None:
        if self.state not in OPTICS_STATES:
            raise ValueError(f"optics must be one of {', '.join(OPTICS_STATES)}")

    def json(self) -> dict[str, str]:
        return {"state": self.state, "note": self.note}


@dataclass(frozen=True, slots=True)
class Reason:
    """One reason of a status: ``level`` "refuse" or "warning", a code, a text in plain words,
    and the picture or the camera that it is about (or None)."""

    level: Literal["refuse", "warning"]
    code: str
    text: str
    picture: str | None = None
    camera: str | None = None

    def json(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "text": self.text,
            "picture": self.picture,
            "camera": self.camera,
        }


@dataclass(frozen=True, slots=True, eq=False)
class LensResult:
    """The lens of one camera (vision-design.md section 6.5 ``CameraModel``) and its quality."""

    camera: str
    fx_px: float
    fy_px: float
    cx_px: float
    cy_px: float
    #: k1, k2, p1, p2, k3 (the order of OpenCV).
    dist: tuple[float, float, float, float, float]
    width_px: int
    height_px: int
    #: RMS and largest reprojection error of the corners (px).
    rms_px: float
    max_px: float
    #: RMS of the corners near the centre and near the edge of the image (px): a lens model
    #: that does not fit gives a larger error at the edge.
    rms_inner_px: float
    rms_outer_px: float
    #: Standard deviations of the solver (``calibrateCameraExtended``): fx_px, fy_px, cx_px,
    #: cy_px, k1, k2, p1, p2, k3.
    sigma: dict[str, float]
    views: int
    corners: int
    #: Corners in each cell of the coverage grid (rows of cells, top row first).
    coverage: tuple[tuple[int, ...], ...]
    coverage_fraction: float

    def camera_matrix(self) -> np.ndarray:
        return np.array(
            [[self.fx_px, 0.0, self.cx_px], [0.0, self.fy_px, self.cy_px], [0.0, 0.0, 1.0]]
        )

    def dist_array(self) -> np.ndarray:
        return np.asarray(self.dist, dtype=np.float64)

    def json(self) -> dict[str, Any]:
        return {
            "fx_px": self.fx_px,
            "fy_px": self.fy_px,
            "cx_px": self.cx_px,
            "cy_px": self.cy_px,
            "dist": list(self.dist),
            "width_px": self.width_px,
            "height_px": self.height_px,
            "rms_px": self.rms_px,
            "max_px": self.max_px,
            "rms_inner_px": self.rms_inner_px,
            "rms_outer_px": self.rms_outer_px,
            "sigma": dict(self.sigma),
            "views": self.views,
            "corners": self.corners,
            "coverage": [list(r) for r in self.coverage],
            "coverage_fraction": self.coverage_fraction,
        }

    @classmethod
    def from_json(cls, camera: str, d: Mapping[str, Any]) -> LensResult:
        dist = tuple(float(v) for v in d["dist"])
        if len(dist) != 5:
            raise CalibrationFileError("dist must have 5 values: k1, k2, p1, p2, k3")
        return cls(
            camera=camera,
            fx_px=float(d["fx_px"]),
            fy_px=float(d["fy_px"]),
            cx_px=float(d["cx_px"]),
            cy_px=float(d["cy_px"]),
            dist=dist,  # type: ignore[arg-type]
            width_px=int(d["width_px"]),
            height_px=int(d["height_px"]),
            rms_px=_f(d.get("rms_px")),
            max_px=_f(d.get("max_px")),
            rms_inner_px=_f(d.get("rms_inner_px")),
            rms_outer_px=_f(d.get("rms_outer_px")),
            sigma={str(k): _f(v) for k, v in dict(d.get("sigma") or {}).items()},
            views=int(d.get("views", 0)),
            corners=int(d.get("corners", 0)),
            coverage=tuple(tuple(int(v) for v in r) for r in d.get("coverage", [])),
            coverage_fraction=_f(d.get("coverage_fraction")),
        )


@dataclass(frozen=True, slots=True, eq=False)
class StereoResult:
    """The position of camera B in the unit frame (camera frame A, vision-frames.md 5.2)."""

    R_unit_cam_b: np.ndarray
    t_unit_cam_b: np.ndarray
    #: RMS reprojection error of the stereo calculation (px), from the pairs.
    rms_px: float
    #: RMS and largest distance of a corner from its epipolar line (px, the two images).
    epipolar_rms_px: float
    epipolar_max_px: float
    pairs: int
    corners: int
    #: Standard deviations from the jackknife over the pictures: baseline_mm, t_x_mm, t_y_mm,
    #: t_z_mm, rotation_deg (the angle of the rotation between the estimates). Empty when the
    #: jackknife was not done.
    sigma: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "R_unit_cam_b", np.asarray(self.R_unit_cam_b, dtype=np.float64).reshape(3, 3)
        )
        object.__setattr__(
            self, "t_unit_cam_b", np.asarray(self.t_unit_cam_b, dtype=np.float64).reshape(3)
        )

    @property
    def baseline_m(self) -> float:
        return float(np.linalg.norm(self.t_unit_cam_b))

    @property
    def angles_deg(self) -> dict[str, float]:
        """The turn of camera B relative to camera A: ``toe`` about the y axis of camera A,
        ``pitch`` about its x axis, ``roll`` about its z axis (small angles, from the matrix)."""
        r = self.R_unit_cam_b
        return {
            "toe_deg": math.degrees(math.atan2(r[0, 2], r[2, 2])),
            "pitch_deg": math.degrees(math.atan2(-r[1, 2], math.hypot(r[0, 2], r[2, 2]))),
            "roll_deg": math.degrees(math.atan2(r[1, 0], r[1, 1])),
        }

    def json(self) -> dict[str, Any]:
        return {
            "R_unit_cam_b": [[float(v) for v in row] for row in self.R_unit_cam_b],
            "t_unit_cam_b": [float(v) for v in self.t_unit_cam_b],
            "baseline_m": self.baseline_m,
            **self.angles_deg,
            "rms_px": self.rms_px,
            "epipolar_rms_px": self.epipolar_rms_px,
            "epipolar_max_px": self.epipolar_max_px,
            "pairs": self.pairs,
            "corners": self.corners,
            "sigma": dict(self.sigma),
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> StereoResult:
        r = np.asarray(d["R_unit_cam_b"], dtype=np.float64).reshape(3, 3)
        if not np.allclose(r.T @ r, np.eye(3), atol=1e-6) or np.linalg.det(r) < 0:
            raise CalibrationFileError("R_unit_cam_b is not a rotation matrix")
        return cls(
            R_unit_cam_b=r,
            t_unit_cam_b=np.asarray(d["t_unit_cam_b"], dtype=np.float64).reshape(3),
            rms_px=_f(d.get("rms_px")),
            epipolar_rms_px=_f(d.get("epipolar_rms_px")),
            epipolar_max_px=_f(d.get("epipolar_max_px")),
            pairs=int(d.get("pairs", 0)),
            corners=int(d.get("corners", 0)),
            sigma={str(k): _f(v) for k, v in dict(d.get("sigma") or {}).items()},
        )


@dataclass(frozen=True, slots=True)
class PictureQuality:
    """The numbers of one picture of one camera."""

    name: str
    camera: str
    corners: int
    #: None: used. Else the reason why the calculation did not use it (a detection code, or
    #: "excluded").
    rejected: str | None
    rms_px: float = math.nan
    distance_m: float = math.nan
    tilt_deg: float = math.nan
    tilt_x_deg: float = math.nan
    tilt_y_deg: float = math.nan
    sharpness: float = math.nan

    def json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "camera": self.camera,
            "corners": self.corners,
            "rejected": self.rejected,
            "rms_px": self.rms_px,
            "distance_m": self.distance_m,
            "tilt_deg": self.tilt_deg,
            "tilt_x_deg": self.tilt_x_deg,
            "tilt_y_deg": self.tilt_y_deg,
            "sharpness": self.sharpness,
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> PictureQuality:
        return cls(
            name=str(d["name"]),
            camera=str(d["camera"]),
            corners=int(d.get("corners", 0)),
            rejected=d.get("rejected"),
            rms_px=_f(d.get("rms_px")),
            distance_m=_f(d.get("distance_m")),
            tilt_deg=_f(d.get("tilt_deg")),
            tilt_x_deg=_f(d.get("tilt_x_deg")),
            tilt_y_deg=_f(d.get("tilt_y_deg")),
            sharpness=_f(d.get("sharpness")),
        )


@dataclass(frozen=True, slots=True, eq=False)
class CalibrationResult:
    """One camera calibration (see the module text and shot-record-format.md section 6.6)."""

    status: Status
    reasons: tuple[Reason, ...]
    board: BoardSpec
    distortion_model: str
    optics: Optics
    #: The rotation (0 or 180) of the camera layer for each camera at the calibration.
    rotation: dict[str, int]
    cameras: dict[str, LensResult]
    stereo: StereoResult | None
    pictures: tuple[PictureQuality, ...]
    #: The effect of the uncertainty of the calibration on the shot values (one standard
    #: deviation, ``flopshot.calibration.budget``), or None.
    budget_sigma: dict[str, float] | None
    #: The mechanical baseline and the difference of the calibrated baseline, or None.
    baseline_check: dict[str, float] | None
    #: The limits and the options of the calculation.
    settings: dict[str, Any]
    created_utc: str
    #: Free information about the pictures (for example the capture mode of the cameras).
    capture: dict[str, Any] = field(default_factory=dict)
    calibration_id: str = ""
    #: The identity of camera A and of camera B at the pictures (None for a camera: it is not
    #: known). None: the file has no such field (a file from before issue #422).
    devices: dict[str, CameraIdentity | None] | None = None

    # ------------------------------------------------------------------ properties

    @property
    def refused(self) -> bool:
        return self.status == "refused"

    def refusals(self) -> list[Reason]:
        return [r for r in self.reasons if r.level == "refuse"]

    def warnings(self) -> list[Reason]:
        return [r for r in self.reasons if r.level == "warning"]

    def stereo_model(self) -> StereoModel:
        if self.stereo is None or set(self.cameras) != set(CAMERAS):
            raise CalibrationMismatch("the result has no position of camera B")
        a, b = self.cameras["a"], self.cameras["b"]
        return StereoModel(
            a.camera_matrix(),
            a.dist_array(),
            b.camera_matrix(),
            b.dist_array(),
            self.stereo.R_unit_cam_b,
            self.stereo.t_unit_cam_b,
        )

    # ------------------------------------------------------------------ the analysis

    def check_frames(
        self,
        rotations: Mapping[str, int] | None = None,
        sizes: Mapping[str, tuple[int, int]] | None = None,
        devices: Mapping[str, CameraIdentity | None] | None = None,
    ) -> None:
        """Raise ``CalibrationMismatch`` if the calibration does not apply to frames with these
        rotations and sizes ``(width, height)`` from these cameras (None: not checked).
        ``check_devices`` also gives the warnings about the cameras."""
        problem = None if devices is None else self.check_devices(devices).problem
        if problem is not None:
            raise CalibrationMismatch(problem)
        for cam, value in (rotations or {}).items():
            if cam not in self.rotation:
                continue
            if int(value) != int(self.rotation[cam]):
                raise CalibrationMismatch(
                    f"camera {cam.upper()}: the calibration was made with the rotation "
                    f"{self.rotation[cam]} degrees, the frames have the rotation {value} "
                    "degrees. Do the calibration again with this rotation."
                )
        for cam, (w, h) in (sizes or {}).items():
            lens = self.cameras.get(cam)
            if lens is not None and (int(w), int(h)) != (lens.width_px, lens.height_px):
                raise CalibrationMismatch(
                    f"camera {cam.upper()}: the calibration is for {lens.width_px} x "
                    f"{lens.height_px} px, the frames are {w} x {h} px."
                )

    def check_devices(self, devices: Mapping[str, CameraIdentity | None]) -> DeviceCheck:
        """Compare the cameras of the calibration with the present cameras
        (``flopshot.calibration.devices.compare_devices``)."""
        return compare_devices(self.devices, devices)

    def camera_calibration(
        self,
        rotations: Mapping[str, int] | None = None,
        sizes: Mapping[str, tuple[int, int]] | None = None,
        devices: Mapping[str, CameraIdentity | None] | None = None,
    ) -> Any:
        """The ``CameraCalibration`` of the analysis (vision-design.md section 6.5).

        Raises ``CalibrationMismatch`` for a refused result, a result without the position of
        camera B, or frames of another rotation, size or camera (``check_frames``).
        """
        from flopshot.analysis.calibration import CameraCalibration, CameraModel

        if self.refused:
            raise CalibrationMismatch("the calibration was refused: " + _texts(self.refusals()))
        if self.stereo is None or set(self.cameras) != set(CAMERAS):
            raise CalibrationMismatch("the calibration has no position of camera B")
        self.check_frames(rotations, sizes, devices)
        models = {
            cam: CameraModel(
                fx_px=lens.fx_px,
                fy_px=lens.fy_px,
                cx_px=lens.cx_px,
                cy_px=lens.cy_px,
                dist=tuple(float(v) for v in lens.dist),  # type: ignore[arg-type]
                width_px=lens.width_px,
                height_px=lens.height_px,
            )
            for cam, lens in self.cameras.items()
        }
        return CameraCalibration(
            calibration_id=self.calibration_id,
            cameras=models,  # type: ignore[arg-type]
            R_unit_cam_b=self.stereo.R_unit_cam_b,
            t_unit_cam_b=self.stereo.t_unit_cam_b,
            rms_px={cam: lens.rms_px for cam, lens in self.cameras.items()},  # type: ignore[misc]
        )

    # ------------------------------------------------------------------ file

    def document(self) -> dict[str, Any]:
        """The content of the file without ``calibration_id``."""
        doc: dict[str, Any] = {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
            "created_utc": self.created_utc,
            "status": self.status,
            "reasons": [r.json() for r in self.reasons],
            "optics": self.optics.json(),
            "rotation": {cam: int(v) for cam, v in sorted(self.rotation.items())},
            "board": self.board.json(),
            "distortion_model": self.distortion_model,
            "cameras": {cam: lens.json() for cam, lens in sorted(self.cameras.items())},
            "stereo": None if self.stereo is None else self.stereo.json(),
            "budget_sigma": None if self.budget_sigma is None else dict(self.budget_sigma),
            "baseline_check": None if self.baseline_check is None else dict(self.baseline_check),
            "pictures": [p.json() for p in self.pictures],
            "settings": dict(self.settings),
            "capture": dict(self.capture),
        }
        if self.devices is not None:  # no field: an old file keeps its identifier
            doc["devices"] = devices_json(self.devices)
        return doc

    def json(self) -> dict[str, Any]:
        doc = self.document()
        return {"calibration_id": self.calibration_id or identifier(doc), **doc}

    def with_identifier(self) -> CalibrationResult:
        return replace(self, calibration_id=identifier(self.document()))

    @classmethod
    def from_json(cls, data: Mapping[str, Any], *, verify: bool = True) -> CalibrationResult:
        if data.get("format") != FORMAT:
            raise CalibrationFileError(f"not a camera calibration file: {data.get('format')!r}")
        if data.get("format_version") != FORMAT_VERSION:
            raise CalibrationFileError(
                f"format_version {data.get('format_version')!r} is not known (this program "
                f"reads {FORMAT_VERSION})"
            )
        doc = {k: v for k, v in data.items() if k != "calibration_id"}
        cal_id = str(data.get("calibration_id", ""))
        if verify and cal_id != identifier(doc):
            raise CalibrationFileError(
                "the identifier does not agree with the content: the file was changed"
            )
        try:
            if data.get("status") not in STATUSES:
                raise CalibrationFileError(
                    f"status {data.get('status')!r} is not one of {', '.join(STATUSES)}"
                )
            stereo = data.get("stereo")
            return cls(
                status=data["status"],
                reasons=tuple(
                    Reason(r["level"], r["code"], r["text"], r.get("picture"), r.get("camera"))
                    for r in data.get("reasons", [])
                ),
                board=BoardSpec.from_json(data["board"]),
                distortion_model=str(data["distortion_model"]),
                optics=Optics(**data["optics"]),
                rotation=rotation_from_json(data["rotation"]),
                cameras={
                    str(c): LensResult.from_json(str(c), v) for c, v in data["cameras"].items()
                },
                stereo=None if stereo is None else StereoResult.from_json(stereo),
                pictures=tuple(PictureQuality.from_json(p) for p in data.get("pictures", [])),
                budget_sigma=data.get("budget_sigma"),
                baseline_check=data.get("baseline_check"),
                settings=dict(data.get("settings") or {}),
                created_utc=str(data["created_utc"]),
                capture=dict(data.get("capture") or {}),
                calibration_id=cal_id,
                devices=devices_from_json(data["devices"]) if "devices" in data else None,
            )
        except CalibrationFileError:
            raise
        except KeyError as exc:
            raise CalibrationFileError(f"the field {exc.args[0]!r} is missing") from exc
        except (TypeError, ValueError, AttributeError, IndexError) as exc:
            raise CalibrationFileError(f"a value is not valid: {exc}") from exc


#: The rotations of the camera layer (degrees, shot-record-format.md section 5.4).
ROTATIONS: tuple[int, int] = (0, 180)


def rotation_from_json(data: Any) -> dict[str, int]:
    """The rotation of each camera from a file (``capture.json`` or the result file). Raises
    ``ValueError`` unless it is an object with the cameras "a" and "b" (or fewer) and the
    values 0 or 180 (whole numbers, not text)."""
    if not isinstance(data, Mapping):
        raise ValueError(f"rotation must be an object such as {{'a': 0, 'b': 180}}, not {data!r}")
    out: dict[str, int] = {}
    for cam, value in data.items():
        if cam not in CAMERAS:
            raise ValueError(f"rotation: unknown camera {cam!r} (the cameras are a and b)")
        if isinstance(value, bool) or not isinstance(value, int) or value not in ROTATIONS:
            raise ValueError(
                f"rotation of camera {str(cam).upper()} is {value!r}: it must be 0 or 180"
            )
        out[str(cam)] = int(value)
    return out


def _f(value: Any) -> float:
    return math.nan if value is None else float(value)


def _texts(reasons: list[Reason]) -> str:
    return "; ".join(r.text for r in reasons)


def canonical(doc: Mapping[str, Any]) -> str:
    """The canonical JSON text of a document: the values as the file keeps them (not finite
    numbers are null), keys sorted, no spaces, ASCII."""
    from flopshot.storage.fileio import json_safe

    return json.dumps(
        json_safe(doc), sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def identifier(doc: Mapping[str, Any]) -> str:
    """``"cam-"`` and the first 16 hexadecimal digits of the SHA-256 of ``canonical(doc)``."""
    digest = hashlib.sha256(canonical(doc).encode("ascii")).hexdigest()
    return "cam-" + digest[:16]


def calibration_file_name(result: CalibrationResult) -> str:
    """The file name of a result in a folder: ``camera_calibration_<calibration_id>.json``. A
    second calculation of the same folder with another result gives another file: it does not
    replace the first one (review finding U8 of pull request #201)."""
    return f"{FILE_PREFIX}{result.with_identifier().calibration_id}.json"


def write_calibration(
    result: CalibrationResult, path: Path, *, name_by_identifier: bool = False
) -> Path:
    """Write the result as one JSON file (atomic: a temporary file, then a rename). Returns the
    path.

    ``path`` is a file, or a folder. A folder gives ``<folder>/camera_calibration.json``, or
    with ``name_by_identifier`` ``<folder>/camera_calibration_<calibration_id>.json``
    (``calibration_file_name``; the command ``flopshot-calibrate`` uses this form)."""
    from flopshot.storage.fileio import write_json_atomic

    path = Path(path)
    if path.is_dir():
        path = path / (calibration_file_name(result) if name_by_identifier else FILE_NAME)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = result.with_identifier().json()
    write_json_atomic(path, data)
    return path


def folder_calibration_files(folder: Path) -> list[Path]:
    """The result files in a folder: ``camera_calibration.json`` and
    ``camera_calibration_<calibration_id>.json``, sorted by name."""
    folder = Path(folder)
    files = sorted(folder.glob(f"{FILE_PREFIX}cam-*.json"))
    if (folder / FILE_NAME).is_file():
        files.insert(0, folder / FILE_NAME)
    return [f for f in files if f.is_file()]


def read_calibration(path: Path, *, verify: bool = True) -> CalibrationResult:
    """Read a file of ``write_calibration``.

    A folder: the one result file of the folder (``folder_calibration_files``). A folder with
    two or more result files is an error: give the file.

    Raises ``CalibrationFileError`` for a file that is not valid, was changed or cannot be
    read, and ``CalibrationFileMissing`` (a ``CalibrationFileError`` and a
    ``FileNotFoundError``) for a file that is not there."""
    path = Path(path)
    if path.is_dir():
        files = folder_calibration_files(path)
        if not files:
            raise CalibrationFileMissing(f"{path} has no camera calibration file")
        if len(files) > 1:
            names = ", ".join(f.name for f in files)
            raise CalibrationFileError(
                f"{path} has {len(files)} camera calibration files ({names}): give the file"
            )
        path = files[0]
    try:
        text = path.read_bytes().decode("utf-8")
    except FileNotFoundError as exc:
        raise CalibrationFileMissing(f"{path} is not there") from exc
    except UnicodeDecodeError as exc:
        raise CalibrationFileError(f"{path} is not a text file in UTF-8") from exc
    except OSError as exc:
        raise CalibrationFileError(f"{path} cannot be read: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CalibrationFileError(f"{path} is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise CalibrationFileError(f"{path} is not a calibration file")
    try:
        return CalibrationResult.from_json(data, verify=verify)
    except CalibrationFileError as exc:
        raise type(exc)(f"{path}: {exc}") from exc
