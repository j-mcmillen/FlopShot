"""Calibration file store, fixture definition loader, and provider (V3-T2, V3-T5)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from flopshot.analysis.calibration import (
    CameraCalibration,
    CameraModel,
    MovementStatus,
    RecordCalibration,
    SessionCalibration,
    SessionCalibrationStatus,
)
from flopshot.analysis.types import CAMERAS
from flopshot.link.clock import format_utc_us, parse_utc
from flopshot.storage.fileio import write_json_atomic
from flopshot.storage.names import CALIBRATIONS_DIR, FIXTURE_JSON, SESSION_JSON
from flopshot.storage.session import default_data_root
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition

if TYPE_CHECKING:
    from flopshot.storage.model import ShotRecord
    from flopshot.storage.reader import SessionData
    from flopshot.storage.session import Session

CAMERA_CAL_FORMAT = "flopshot-camera-calibration"
CAMERA_CAL_VERSION = 1
SESSION_CAL_FORMAT = "flopshot-session-calibration"
SESSION_CAL_VERSION = 1
ACTIVE_FILE = "active.json"
MOVEMENT_FILE_NAME = "movement.json"
_CAM_ID_RE = re.compile(r"^cam-(\d{4}-\d{2}-\d{2})-(\d+)$")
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


def camera_calibration_to_json(
    cal: CameraCalibration, *, created_utc: str | None = None
) -> dict[str, Any]:
    """Serialize ``CameraCalibration`` to a JSON dict (V3-T2)."""
    cams: dict[str, Any] = {}
    for c in CAMERAS:
        if c not in cal.cameras:
            continue
        m = cal.cameras[c]
        cams[c] = {
            "fx_px": m.fx_px,
            "fy_px": m.fy_px,
            "cx_px": m.cx_px,
            "cy_px": m.cy_px,
            "dist": list(m.dist),
            "width_px": m.width_px,
            "height_px": m.height_px,
        }
    return {
        "format": CAMERA_CAL_FORMAT,
        "version": CAMERA_CAL_VERSION,
        "calibration_id": cal.calibration_id,
        "created_utc": created_utc or _dt_to_iso(datetime.now(UTC)),
        "cameras": cams,
        "R_unit_cam_b": cal.R_unit_cam_b.tolist(),
        "t_unit_cam_b": cal.t_unit_cam_b.tolist(),
        "rms_px": dict(cal.rms_px),
    }


def camera_calibration_from_json(data: Mapping[str, Any]) -> CameraCalibration:
    """Deserialize ``CameraCalibration`` from a JSON mapping."""
    if data.get("format") not in (None, CAMERA_CAL_FORMAT):
        raise ValueError(f"unexpected camera calibration format: {data.get('format')!r}")
    cams: dict[str, CameraModel] = {}
    cams_raw = data["cameras"]
    for c in CAMERAS:
        if c not in cams_raw:
            continue
        cd = cams_raw[c]
        dist = tuple(float(v) for v in cd.get("dist", (0.0, 0.0, 0.0, 0.0, 0.0)))
        while len(dist) < 5:
            dist = dist + (0.0,)
        cams[c] = CameraModel(
            fx_px=float(cd["fx_px"]),
            fy_px=float(cd["fy_px"]),
            cx_px=float(cd["cx_px"]),
            cy_px=float(cd["cy_px"]),
            dist=dist[:5],  # type: ignore[arg-type]
            width_px=int(cd["width_px"]),
            height_px=int(cd["height_px"]),
        )
    rms_raw = data.get("rms_px") or {}
    return CameraCalibration(
        calibration_id=str(data["calibration_id"]),
        cameras=cams,  # type: ignore[arg-type]
        R_unit_cam_b=np.asarray(data["R_unit_cam_b"], dtype=np.float64),
        t_unit_cam_b=np.asarray(data["t_unit_cam_b"], dtype=np.float64),
        rms_px={c: float(rms_raw[c]) for c in cams if c in rms_raw},  # type: ignore[misc]
    )


def allocate_calibration_id(root: Path | None = None, *, now: datetime | None = None) -> str:
    """Return a unique ``cam-YYYY-MM-DD-N`` calibration identifier."""
    base = Path(root) if root is not None else default_calibration_root()
    day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    max_n = 0
    if base.is_dir():
        for p in base.glob("cam-*.json"):
            m = _CAM_ID_RE.match(p.stem)
            if m and m.group(1) == day:
                max_n = max(max_n, int(m.group(2)))
    return f"cam-{day}-{max_n + 1}"


def save_camera_calibration(
    cal: CameraCalibration,
    root: Path | None = None,
    *,
    active: bool = True,
    created_utc: str | None = None,
) -> Path:
    """Write a camera calibration JSON atomically and optionally mark it active."""
    base = Path(root) if root is not None else default_calibration_root()
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{cal.calibration_id}.json"
    write_json_atomic(path, camera_calibration_to_json(cal, created_utc=created_utc))
    if active:
        set_active_camera_calibration(cal.calibration_id, base)
    return path


def set_active_camera_calibration(calibration_id: str, root: Path | None = None) -> Path:
    """Mark ``calibration_id`` as the active camera calibration."""
    base = Path(root) if root is not None else default_calibration_root()
    base.mkdir(parents=True, exist_ok=True)
    path = base / ACTIVE_FILE
    write_json_atomic(path, {"calibration_id": calibration_id})
    return path


def load_camera_calibration(path_or_id: Path | str, root: Path | None = None) -> CameraCalibration:
    """Load a camera calibration by path or identifier."""
    candidate = Path(path_or_id)
    if candidate.is_file():
        return camera_calibration_from_json(json.loads(candidate.read_text(encoding="utf-8")))
    base = Path(root) if root is not None else default_calibration_root()
    name = str(path_or_id)
    if not name.endswith(".json"):
        name = f"{name}.json"
    file_path = base / name
    return camera_calibration_from_json(json.loads(file_path.read_text(encoding="utf-8")))


def list_camera_calibrations(root: Path | None = None) -> list[CameraCalibration]:
    """List saved camera calibrations in ``root``, newest first."""
    base = Path(root) if root is not None else default_calibration_root()
    if not base.is_dir():
        return []
    items: list[tuple[str, CameraCalibration]] = []
    for p in sorted(base.glob("*.json")):
        if p.name in (ACTIVE_FILE, FIXTURE_JSON):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if data.get("format") == CAMERA_CAL_FORMAT or "R_unit_cam_b" in data:
                cal = camera_calibration_from_json(data)
                items.append((str(data.get("created_utc") or ""), cal))
        except Exception:
            continue
    items.sort(key=lambda pair: (pair[0], pair[1].calibration_id), reverse=True)
    return [cal for _, cal in items]


def get_active_camera_calibration(root: Path | None = None) -> CameraCalibration | None:
    """Return the active camera calibration, or newest saved one if active marker is absent."""
    base = Path(root) if root is not None else default_calibration_root()
    active_path = base / ACTIVE_FILE
    if active_path.is_file():
        try:
            cid = str(json.loads(active_path.read_text(encoding="utf-8"))["calibration_id"])
            return load_camera_calibration(cid, base)
        except Exception:
            pass
    cals = list_camera_calibrations(base)
    return cals[0] if cals else None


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
        self._cam_cache: dict[str, CameraCalibration | None] = {}
        self._sc_cache: dict[Path, list[SessionCalibration]] = {}

    def _camera_calibration(self, calibration_id: str | None) -> CameraCalibration | None:
        if not calibration_id:
            return None
        if calibration_id not in self._cam_cache:
            try:
                self._cam_cache[calibration_id] = load_camera_calibration(
                    calibration_id, self.calibration_root
                )
            except (OSError, ValueError, KeyError):
                self._cam_cache[calibration_id] = None
        return self._cam_cache[calibration_id]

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
        cam_cal = self._camera_calibration(cid)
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
