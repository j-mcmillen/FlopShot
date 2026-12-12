"""Calibration file store, fixture definition loader, and provider (V3-T2, V3-T5).

The camera calibration part (task V3-T1, issue #75; software/docs/calibration.md section 10,
shot-record-format.md section 6.6): the store keeps each camera calibration of
``flopshot.calibration.result`` as one file ``<calibration_id>.json`` in the calibration root,
and ``active.json`` names the active identifier. A file is read with its identifier check
(``read_calibration``). The store does not keep a refused calibration. The values for the
analysis come from ``CalibrationResult.camera_calibration(rotations, sizes)``: it refuses frames
of another rotation or another image size (``CalibrationMismatch``).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from flopshot.analysis.calibration import (
    CameraCalibration,
    MovementStatus,
    RecordCalibration,
    SessionCalibration,
    SessionCalibrationStatus,
)
from flopshot.analysis.types import CAMERAS
from flopshot.calibration.result import (
    FORMAT,
    CalibrationFileError,
    CalibrationMismatch,
    CalibrationResult,
    read_calibration,
    write_calibration,
)
from flopshot.link.clock import format_utc_us, parse_utc
from flopshot.storage.fileio import write_json_atomic
from flopshot.storage.names import CALIBRATIONS_DIR, FIXTURE_JSON, SESSION_JSON
from flopshot.storage.session import default_data_root
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition

if TYPE_CHECKING:
    from flopshot.storage.model import ShotRecord
    from flopshot.storage.reader import SessionData
    from flopshot.storage.session import Session

log = logging.getLogger(__name__)

#: The format name of the camera calibration file (shot-record-format.md section 6.6).
CAMERA_CAL_FORMAT = FORMAT
SESSION_CAL_FORMAT = "flopshot-session-calibration"
SESSION_CAL_VERSION = 1
ACTIVE_FILE = "active.json"
MOVEMENT_FILE_NAME = "movement.json"
#: The identifier of a camera calibration: "cam-" and 16 hexadecimal digits (result.py).
_CAM_ID_RE = re.compile(r"^cam-[0-9a-f]{16}$")
_SC_ID_RE = re.compile(r"^sc-(\d{4}-\d{2}-\d{2})-(\d+)$")


def _dt_to_iso(dt: datetime) -> str:
    utc = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    delta = utc - datetime(1970, 1, 1, tzinfo=UTC)
    return format_utc_us((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds)


def _iso_to_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    text = str(value)
    ns = parse_utc(text)
    return datetime.fromtimestamp(ns / 1e9, tz=UTC)


def default_calibration_root() -> Path:
    """Default directory holding host camera calibration files."""
    return default_data_root().parent / CALIBRATIONS_DIR


def default_fixture_file() -> Path:
    """Default host path for a measured calibration fixture JSON."""
    return default_calibration_root() / FIXTURE_JSON


def _check_camera_id(calibration_id: str) -> str:
    """The identifier, if it has the form of result.py (``cam-`` and 16 hexadecimal digits).
    The store uses it as a file name: another text is refused (ValueError)."""
    text = str(calibration_id)
    if not _CAM_ID_RE.match(text):
        raise CalibrationFileError(
            f"{text!r} is not the identifier of a camera calibration (cam- and 16 hexadecimal "
            "digits)"
        )
    return text


def save_camera_calibration(
    result: CalibrationResult,
    root: Path | None = None,
    *,
    active: bool = True,
) -> Path:
    """Keep a camera calibration in the store as ``<calibration_id>.json`` (atomic) and, if
    ``active``, make it the active calibration. Returns the path.

    A refused calibration is not kept (``CalibrationMismatch``): the analysis must never use it.
    """
    if not isinstance(result, CalibrationResult):
        raise TypeError("the store keeps a CalibrationResult (flopshot.calibration.result)")
    if result.refused:
        raise CalibrationMismatch(
            "a refused camera calibration is not kept in the store: "
            + "; ".join(r.text for r in result.refusals())
        )
    result = result.with_identifier()
    base = Path(root) if root is not None else default_calibration_root()
    base.mkdir(parents=True, exist_ok=True)
    path = write_calibration(result, base / f"{_check_camera_id(result.calibration_id)}.json")
    if active:
        set_active_camera_calibration(result.calibration_id, base)
    return path


def set_active_camera_calibration(calibration_id: str, root: Path | None = None) -> Path:
    """Mark ``calibration_id`` as the active camera calibration (``active.json``). The file of
    the calibration must be in the store and valid."""
    base = Path(root) if root is not None else default_calibration_root()
    load_calibration_result(_check_camera_id(calibration_id), base)
    base.mkdir(parents=True, exist_ok=True)
    path = base / ACTIVE_FILE
    write_json_atomic(path, {"calibration_id": calibration_id})
    return path


def load_calibration_result(path_or_id: Path | str, root: Path | None = None) -> CalibrationResult:
    """Read a camera calibration of the store by its identifier, or a file by its path.

    Raises ``CalibrationFileError`` for a file that is not valid, that was changed, or whose
    identifier is not its file name, and ``OSError`` for a file that is not there.
    """
    if isinstance(path_or_id, Path) or str(path_or_id).endswith(".json"):
        return read_calibration(Path(path_or_id))
    cid = _check_camera_id(str(path_or_id))
    base = Path(root) if root is not None else default_calibration_root()
    result = read_calibration(base / f"{cid}.json")
    if result.calibration_id != cid:
        raise CalibrationFileError(
            f"the file {cid}.json has the identifier {result.calibration_id}"
        )
    return result


def load_camera_calibration(
    path_or_id: Path | str,
    root: Path | None = None,
    *,
    rotations: Mapping[str, int] | None = None,
    sizes: Mapping[str, tuple[int, int]] | None = None,
) -> CameraCalibration:
    """The ``CameraCalibration`` of the analysis of a stored camera calibration.

    ``rotations`` and ``sizes`` (width, height) are those of the frames that the calibration is
    for (None: not checked). Raises ``CalibrationMismatch`` for another rotation, another size
    or a refused calibration (``CalibrationResult.camera_calibration``).
    """
    return load_calibration_result(path_or_id, root).camera_calibration(rotations, sizes)


def list_camera_calibrations(root: Path | None = None) -> list[CalibrationResult]:
    """The camera calibrations of the store, newest first. A file that is not valid is not in
    the list (a warning in the log)."""
    base = Path(root) if root is not None else default_calibration_root()
    if not base.is_dir():
        return []
    items: list[CalibrationResult] = []
    for p in sorted(base.glob("cam-*.json")):
        if not _CAM_ID_RE.match(p.stem):
            continue
        try:
            items.append(load_calibration_result(p.stem, base))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("the camera calibration file %s is not used: %s", p.name, exc)
    items.sort(key=lambda r: (r.created_utc, r.calibration_id), reverse=True)
    return items


def active_camera_calibration_id(root: Path | None = None) -> str | None:
    """The identifier that ``active.json`` names, or None if there is no ``active.json``."""
    base = Path(root) if root is not None else default_calibration_root()
    active_path = base / ACTIVE_FILE
    if not active_path.is_file():
        return None
    try:
        return str(json.loads(active_path.read_text(encoding="utf-8"))["calibration_id"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CalibrationFileError(f"{active_path} is not valid: {exc}") from exc


def get_active_calibration_result(root: Path | None = None) -> CalibrationResult | None:
    """The active camera calibration: the one that ``active.json`` names, else the newest one
    of the store, else None. An active calibration that cannot be read raises an error (the
    app does not use another calibration in its place)."""
    base = Path(root) if root is not None else default_calibration_root()
    cid = active_camera_calibration_id(base)
    if cid is not None:
        return load_calibration_result(cid, base)
    results = list_camera_calibrations(base)
    return results[0] if results else None


def get_active_camera_calibration(
    root: Path | None = None,
    *,
    rotations: Mapping[str, int] | None = None,
    sizes: Mapping[str, tuple[int, int]] | None = None,
) -> CameraCalibration | None:
    """The ``CameraCalibration`` of the active camera calibration, or None (see
    ``get_active_calibration_result`` and ``load_camera_calibration``)."""
    result = get_active_calibration_result(root)
    return None if result is None else result.camera_calibration(rotations, sizes)


def record_frames(record: Any) -> tuple[dict[str, int], dict[str, tuple[int, int]]]:
    """The rotation and the image size ``(width, height)`` of each camera of a record
    (shot-record-format.md section 5.4: ``settings.cameras.<x>.rotation``; no field: 0). A
    camera without settings and without frames is not in the result."""
    rotations: dict[str, int] = {}
    sizes: dict[str, tuple[int, int]] = {}
    settings_all = getattr(record, "camera_settings", None) or {}
    cameras = getattr(record, "cameras", None) or {}
    for cam in CAMERAS:
        settings = settings_all.get(cam)
        cam_rec = cameras.get(cam)
        for frame in getattr(cam_rec, "frames", None) or ():
            w, h = getattr(frame, "width", None), getattr(frame, "height", None)
            if w and h:
                sizes[cam] = (int(w), int(h))
                break
        if isinstance(settings, Mapping) or cam in sizes:
            rotation = settings.get("rotation") if isinstance(settings, Mapping) else None
            rotations[cam] = int(rotation or 0)
    return rotations, sizes


def load_fixture_definition(path: Path | None = None) -> FixtureDefinition:
    """Load a measured fixture definition if present, else ``DEFAULT_FIXTURE_DEFINITION``."""
    target = Path(path) if path is not None else default_fixture_file()
    if target.is_file():
        return FixtureDefinition.from_json(json.loads(target.read_text(encoding="utf-8")))
    return FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)


def session_calibration_to_json(
    scal: SessionCalibration,
    *,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize ``SessionCalibration`` to JSON (calibration-fixture-spec 14.5)."""
    payload: dict[str, Any] = {
        "format": SESSION_CAL_FORMAT,
        "version": SESSION_CAL_VERSION,
        "session_calibration_id": scal.session_calibration_id,
        "calibration_id": scal.calibration_id,
        "fixture_id": scal.fixture_id,
        "created_utc": _dt_to_iso(scal.created_utc),
        "status": scal.status,
        "reasons": list(scal.reasons),
        "R_unit_fixture": scal.R_unit_fixture.tolist(),
        "t_unit_fixture": scal.t_unit_fixture.tolist(),
        "t_unit_cam_b": scal.t_unit_cam_b.tolist(),
        "distance_m": scal.distance_m,
        "aim_sigma_deg": scal.aim_sigma_deg,
        "level_sigma_deg": scal.level_sigma_deg,
        "pointing_sigma_deg": scal.pointing_sigma_deg,
        "level_reference": scal.level_reference,
        "scale_error_ratio": scal.scale_error_ratio,
        "scale_error_ratio_sigma": scal.scale_error_ratio_sigma,
    }
    if extra:
        payload.update(extra)
    return payload


def session_calibration_from_json(data: Mapping[str, Any]) -> SessionCalibration:
    """Deserialize ``SessionCalibration`` from a JSON mapping."""
    status_raw = str(data["status"])
    if status_raw == "pass":
        status_raw = "ok"
    if status_raw not in ("ok", "warning", "fail"):
        raise ValueError(f"bad session calibration status {status_raw!r}")
    status: SessionCalibrationStatus = status_raw  # type: ignore[assignment]
    sigma_raw = data.get("scale_error_ratio_sigma")
    return SessionCalibration(
        session_calibration_id=str(data["session_calibration_id"]),
        calibration_id=str(data["calibration_id"]),
        fixture_id=str(data["fixture_id"]),
        created_utc=_iso_to_dt(data["created_utc"]),
        status=status,
        reasons=tuple(str(r) for r in data.get("reasons", ())),
        R_unit_fixture=np.asarray(data["R_unit_fixture"], dtype=np.float64),
        t_unit_fixture=np.asarray(data["t_unit_fixture"], dtype=np.float64),
        t_unit_cam_b=np.asarray(data["t_unit_cam_b"], dtype=np.float64),
        distance_m=float(data["distance_m"]),
        aim_sigma_deg=float(data["aim_sigma_deg"]),
        level_sigma_deg=float(data["level_sigma_deg"]),
        pointing_sigma_deg=float(data["pointing_sigma_deg"]),
        level_reference=data.get("level_reference"),
        scale_error_ratio=float(data.get("scale_error_ratio", 0.0)),
        scale_error_ratio_sigma=None if sigma_raw is None else float(sigma_raw),
    )


def allocate_session_calibration_id(session_folder: Path, *, now: datetime | None = None) -> str:
    """Return the next ``sc-YYYY-MM-DD-N`` identifier inside a session."""
    cal_dir = Path(session_folder) / CALIBRATIONS_DIR
    day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    max_n = 0
    if cal_dir.is_dir():
        for p in cal_dir.glob("sc-*.json"):
            m = _SC_ID_RE.match(p.stem)
            if m and m.group(1) == day:
                max_n = max(max_n, int(m.group(2)))
    return f"sc-{day}-{max_n + 1}"


def save_session_calibration(
    session_folder: Path,
    scal: SessionCalibration,
    *,
    reference_images: Mapping[str, np.ndarray] | None = None,
    calibration_number: int | None = None,
    extra: Mapping[str, Any] | None = None,
    update_session_json: bool = True,
) -> Path:
    """Persist a session calibration JSON, optional reference frames, and session link."""
    cal_dir = Path(session_folder) / CALIBRATIONS_DIR
    cal_dir.mkdir(parents=True, exist_ok=True)
    meta = dict(extra or {})
    if calibration_number is not None:
        meta["calibration_number"] = calibration_number
    payload = session_calibration_to_json(scal, extra=meta)
    path = cal_dir / f"{scal.session_calibration_id}.json"
    write_json_atomic(path, payload)
    if reference_images:
        for cam, img in reference_images.items():
            if cam in CAMERAS and isinstance(img, np.ndarray) and img.ndim == 2:
                ok, buf = cv2.imencode(".png", img.astype(np.uint8, copy=False))
                if ok:
                    (cal_dir / f"{scal.session_calibration_id}_ref_{cam}.png").write_bytes(
                        buf.tobytes()
                    )
    if update_session_json:
        link_session_camera_calibration(
            session_folder,
            scal.calibration_id,
            scal.session_calibration_id,
            session_calibration_entry=payload,
        )
    return path


def load_session_calibrations(session_folder: Path) -> list[SessionCalibration]:
    """Load ``SessionCalibration`` items under ``<session_folder>/calibrations/``."""
    cal_dir = Path(session_folder) / CALIBRATIONS_DIR
    if not cal_dir.is_dir():
        return []
    out: list[SessionCalibration] = []
    for p in sorted(cal_dir.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if "session_calibration_id" in data:
                out.append(session_calibration_from_json(data))
        except Exception:
            continue
    out.sort(key=lambda s: (s.created_utc, s.session_calibration_id))
    return out


def load_reference_images(
    session_folder: Path, session_calibration_id: str
) -> dict[str, np.ndarray]:
    """Load saved reference images ``{cam: gray_u8}`` for one session calibration."""
    cal_dir = Path(session_folder) / CALIBRATIONS_DIR
    refs: dict[str, np.ndarray] = {}
    for cam in CAMERAS:
        p = cal_dir / f"{session_calibration_id}_ref_{cam}.png"
        if p.is_file():
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if isinstance(img, np.ndarray) and img.ndim == 2:
                refs[cam] = img
    return refs


def link_session_camera_calibration(
    session_folder: Path,
    calibration_id: str,
    session_calibration_id: str | None = None,
    *,
    session_calibration_entry: Mapping[str, Any] | None = None,
) -> None:
    """Update ``session.json`` with ``calibration_id`` and session calibration values."""
    session_file = Path(session_folder) / SESSION_JSON
    if not session_file.is_file():
        return
    data = json.loads(session_file.read_text(encoding="utf-8"))
    data["calibration_id"] = calibration_id
    ids = list(data.get("calibration_ids") or [])
    if calibration_id not in ids:
        ids.append(calibration_id)
    data["calibration_ids"] = ids
    if session_calibration_id is not None:
        sc_ids = list(data.get("session_calibration_ids") or [])
        if session_calibration_id not in sc_ids:
            sc_ids.append(session_calibration_id)
        data["session_calibration_ids"] = sc_ids
    if session_calibration_entry is not None:
        entries = list(data.get("session_calibrations") or [])
        sid = session_calibration_entry.get("session_calibration_id")
        entries = [e for e in entries if e.get("session_calibration_id") != sid]
        entries.append(dict(session_calibration_entry))
        data["session_calibrations"] = entries
    write_json_atomic(session_file, data)


def update_session_calibration_info(
    session: Session,
    calibration_id: str,
    session_calibration_id: str | None = None,
    *,
    session_calibration_entry: Mapping[str, Any] | None = None,
) -> None:
    """Update ``session.json`` via ``Session.update`` so ``Session._info`` stays synchronized."""
    extra = dict(session.info.extra)
    extra["calibration_id"] = calibration_id
    ids = list(extra.get("calibration_ids") or [])
    if calibration_id not in ids:
        ids.append(calibration_id)
    extra["calibration_ids"] = ids
    if session_calibration_id is not None:
        sc_ids = list(extra.get("session_calibration_ids") or [])
        if session_calibration_id not in sc_ids:
            sc_ids.append(session_calibration_id)
        extra["session_calibration_ids"] = sc_ids
    if session_calibration_entry is not None:
        entries = list(extra.get("session_calibrations") or [])
        sid = session_calibration_entry.get("session_calibration_id")
        entries = [e for e in entries if e.get("session_calibration_id") != sid]
        entries.append(dict(session_calibration_entry))
        extra["session_calibrations"] = entries
    session.update(extra=extra)


def read_session_calibration_id(session_info_extra: Mapping[str, Any]) -> str | None:
    """Return ``calibration_id`` from ``SessionInfo.extra`` if present."""
    cid = session_info_extra.get("calibration_id")
    return str(cid) if isinstance(cid, str) and cid else None


def save_record_movement(
    record_dir: Path,
    status: MovementStatus,
    detail: Mapping[str, Any] | None = None,
) -> Path:
    """Write ``movement.json`` inside a record folder."""
    payload: dict[str, Any] = {
        "movement": status.movement,
        "session_calibration_id": status.session_calibration_id,
    }
    if detail:
        payload.update(detail)
    path = Path(record_dir) / MOVEMENT_FILE_NAME
    write_json_atomic(path, payload)
    return path


def load_record_movement(record_dir: Path | None) -> MovementStatus | None:
    """Load ``movement.json`` from a record folder if present."""
    if record_dir is None:
        return None
    path = Path(record_dir) / MOVEMENT_FILE_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        mv = str(data.get("movement", "not_run"))
        return MovementStatus(
            movement=mv,  # type: ignore[arg-type]
            session_calibration_id=data.get("session_calibration_id"),
        )
    except Exception:
        return None


def select_session_calibration_for_time(
    calibrations: list[SessionCalibration],
    record_utc: datetime | None,
) -> SessionCalibration | None:
    """Return the newest session calibration made at or before ``record_utc``."""
    eligible = [sc for sc in calibrations if record_utc is None or sc.created_utc <= record_utc]
    if not eligible:
        return None
    eligible.sort(key=lambda s: (s.created_utc, s.session_calibration_id))
    return eligible[-1]


class RealCalibrationProvider:
    """``CalibrationProvider`` for real sessions stored on disk (V3-T2, V3-T5, V3-T7)."""

    def __init__(self, calibration_root: Path | None = None) -> None:
        self.calibration_root = (
            Path(calibration_root) if calibration_root is not None else default_calibration_root()
        )
        self._cam_cache: dict[str, CalibrationResult | None] = {}
        self._sc_cache: dict[Path, list[SessionCalibration]] = {}

    def _camera_result(self, calibration_id: str | None) -> CalibrationResult | None:
        """The stored camera calibration, or None if its file is not there (a warning in the
        log). A file that is not valid or was changed raises ``CalibrationFileError``: the
        analysis of the record then fails with this message."""
        if not calibration_id:
            return None
        if calibration_id not in self._cam_cache:
            try:
                self._cam_cache[calibration_id] = load_calibration_result(
                    calibration_id, self.calibration_root
                )
            except OSError as exc:
                log.warning(
                    "the camera calibration %s is not in the store: %s", calibration_id, exc
                )
                self._cam_cache[calibration_id] = None
        return self._cam_cache[calibration_id]

    def _camera_calibration(
        self, calibration_id: str | None, record: ShotRecord
    ) -> CameraCalibration | None:
        """The camera calibration for the frames of ``record``: the rotation and the image size
        of each camera must be those of the calibration, else ``CalibrationMismatch`` (the
        analysis of the record fails with the message; it never uses a calibration of another
        rotation)."""
        result = self._camera_result(calibration_id)
        if result is None:
            return None
        rotations, sizes = record_frames(record)
        return result.camera_calibration(rotations, sizes)

    def _session_calibrations(self, session: SessionData) -> list[SessionCalibration]:
        key = Path(session.folder)
        if key not in self._sc_cache:
            loaded = load_session_calibrations(key)
            if not loaded:
                raw = session.info.extra.get("session_calibrations")
                if isinstance(raw, list):
                    for item in raw:
                        if isinstance(item, Mapping):
                            try:
                                loaded.append(session_calibration_from_json(item))
                            except Exception:
                                continue
            loaded.sort(key=lambda s: (s.created_utc, s.session_calibration_id))
            self._sc_cache[key] = loaded
        return self._sc_cache[key]

    @staticmethod
    def _record_utc(record: ShotRecord) -> datetime | None:
        stamp = getattr(record, "created_utc", None) or getattr(record, "start_utc", None)
        if stamp:
            try:
                return _iso_to_dt(stamp)
            except ValueError:
                return None
        return None

    def calibration(
        self, session: SessionData, record_dir: Path, record: ShotRecord
    ) -> RecordCalibration:
        scals = self._session_calibrations(session)
        scal = select_session_calibration_for_time(scals, self._record_utc(record))
        cid = (
            scal.calibration_id
            if scal is not None
            else read_session_calibration_id(session.info.extra)
        )
        cam_cal = self._camera_calibration(cid, record)
        mv = load_record_movement(record_dir)
        if mv is None and scal is not None:
            mv = MovementStatus("not_run", session_calibration_id=scal.session_calibration_id)
        elif mv is None:
            mv = MovementStatus("not_run")
        return RecordCalibration(
            camera_calibration=cam_cal,
            session_calibration=scal,
            movement=mv,
        )
