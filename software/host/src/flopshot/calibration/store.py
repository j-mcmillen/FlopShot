"""Calibration file store, fixture definition loader, and provider (V3-T2, V3-T5).

The camera calibration part (task V3-T1, issue #75; software/docs/calibration.md section 10,
shot-record-format.md section 6.6): the store keeps each camera calibration of
``flopshot.calibration.result`` as one file ``<calibration_id>.json`` in the calibration root,
and ``active.json`` names the active identifier. A file is read with its identifier check
(``read_calibration``). The store does not keep a refused calibration. The values for the
analysis come from ``CalibrationResult.camera_calibration(rotations, sizes, devices)``: it refuses
frames of another rotation, another image size or another camera (``CalibrationMismatch``).

The store reads a calibration only by its identifier. ``check_camera_id`` is the one check of
an identifier: the provider of the analysis, ``active.json`` and ``session.json`` give their
identifiers to it before the store makes a file name (review I5 of pull request #201). A file
at another path is read with ``flopshot.calibration.result.read_calibration``.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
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
from flopshot.cameras.identity import CameraIdentity, camera_identity
from flopshot.cameras.interface import DeviceIdentity
from flopshot.link.clock import format_utc_us, parse_utc
from flopshot.storage.fileio import write_json_atomic
from flopshot.storage.names import CALIBRATIONS_DIR, FIXTURE_JSON, SESSION_JSON
from flopshot.storage.session import default_data_root
from flopshot.synth.objects.fixture import FixtureDefinition, check_print_scale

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
#: The identifier of a camera calibration: "cam-" and 16 hexadecimal digits in lower case
#: (result.py). Used only with ``fullmatch``: no other character, also no line end.
_CAM_ID_RE = re.compile(r"cam-[0-9a-f]{16}")
#: The longest ``fixture_id`` (calibration-fixture-spec.md section 13.2).
FIXTURE_ID_MAX = 64
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_SC_ID_RE = re.compile(r"^sc-(\d{4}-\d{2}-\d{2})-(\d+)$")


def _dt_to_iso(dt: datetime) -> str:
    utc = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    delta = utc - _EPOCH
    return format_utc_us((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds)


def _iso_to_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return _EPOCH + timedelta(microseconds=parse_utc(str(value)))


def calibration_root_for(data_root: Path | None) -> Path:
    """The calibration store of the app for a data root: the folder ``calibrations`` in the
    data root (calibration.md section 10.1; review F9 of pull request #202). None: the default
    data root. The app (core and calibration window) and the analysis of a session use this
    rule, thus the store follows the data root setting of the app."""
    root = Path(data_root) if data_root is not None else default_data_root()
    return root / CALIBRATIONS_DIR


def default_calibration_root() -> Path:
    """The calibration store of the default data root. Only for a program that does not know
    the data root of the app (``flopshot-calibrate --store`` without ``--store-root``)."""
    return calibration_root_for(None)


def default_fixture_file(root: Path | None = None) -> Path:
    """The place of the fixture definition of the app: ``fixture.json`` in the calibration
    store ``root`` (None: the store of the default data root)."""
    base = Path(root) if root is not None else default_calibration_root()
    return base / FIXTURE_JSON


def check_camera_id(calibration_id: object) -> str:
    """The identifier, if it has the form of result.py: a text, ``cam-`` and 16 hexadecimal
    digits in lower case, and nothing more (no path, no line end, no upper case). The store
    uses it as a file name: another value raises ``CalibrationFileError``."""
    if not isinstance(calibration_id, str) or _CAM_ID_RE.fullmatch(calibration_id) is None:
        raise CalibrationFileError(
            f"{calibration_id!r} is not the identifier of a camera calibration (cam- and 16 "
            "hexadecimal digits in lower case)"
        )
    return calibration_id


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
    path = write_calibration(result, base / f"{check_camera_id(result.calibration_id)}.json")
    if active:
        set_active_camera_calibration(result.calibration_id, base)
    return path


def set_active_camera_calibration(calibration_id: str, root: Path | None = None) -> Path:
    """Mark ``calibration_id`` as the active camera calibration (``active.json``). The file of
    the calibration must be in the store and valid."""
    base = Path(root) if root is not None else default_calibration_root()
    cid = check_camera_id(calibration_id)
    load_calibration_result(cid, base)
    base.mkdir(parents=True, exist_ok=True)
    path = base / ACTIVE_FILE
    write_json_atomic(path, {"calibration_id": cid})
    return path


def camera_calibration_file(calibration_id: object, root: Path | None = None) -> Path:
    """The path of the file of a calibration in the store (the identifier is checked first)."""
    base = Path(root) if root is not None else default_calibration_root()
    return base / f"{check_camera_id(calibration_id)}.json"


def load_calibration_result(calibration_id: str, root: Path | None = None) -> CalibrationResult:
    """Read a camera calibration of the store by its identifier (only an identifier: a path is
    refused; use ``read_calibration`` for a file at a path).

    Raises ``CalibrationFileError`` for an identifier that is not valid, a file that is not in
    the store, a file that is not valid or was changed, or a file whose identifier is not its
    file name. A file that cannot be read gives ``OSError``.
    """
    path = camera_calibration_file(calibration_id, root)
    if not path.is_file():
        raise CalibrationFileError(f"the camera calibration {calibration_id} is not in the store")
    result = read_calibration(path)
    if result.calibration_id != calibration_id:
        raise CalibrationFileError(
            f"the file {path.name} has the identifier {result.calibration_id}"
        )
    return result


def load_camera_calibration(
    calibration_id: str,
    root: Path | None = None,
    *,
    rotations: Mapping[str, int] | None = None,
    sizes: Mapping[str, tuple[int, int]] | None = None,
) -> CameraCalibration:
    """The ``CameraCalibration`` of the analysis of a stored camera calibration (by its
    identifier).

    ``rotations`` and ``sizes`` (width, height) are those of the frames that the calibration is
    for (None: not checked). Raises ``CalibrationMismatch`` for another rotation, another size
    or a refused calibration (``CalibrationResult.camera_calibration``).
    """
    return load_calibration_result(calibration_id, root).camera_calibration(rotations, sizes)


def scan_camera_calibrations(
    root: Path | None = None,
) -> tuple[list[CalibrationResult], list[str]]:
    """The camera calibrations of the store, newest first (by ``created_utc`` in the file),
    and one text for each file ``cam-*.json`` that is not used (not valid, changed, or a name
    that is not an identifier). The texts are for the user (review I7 of pull request #201)."""
    base = Path(root) if root is not None else default_calibration_root()
    if not base.is_dir():
        return [], []
    items: list[CalibrationResult] = []
    skipped: list[str] = []
    for p in sorted(base.glob("cam-*.json")):
        try:
            items.append(load_calibration_result(p.stem, base))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("the camera calibration file %s is not used: %s", p.name, exc)
            skipped.append(f"The camera calibration file {p.name} of the store is not used: {exc}")
    items.sort(key=lambda r: (r.created_utc, r.calibration_id), reverse=True)
    return items, skipped


def list_camera_calibrations(root: Path | None = None) -> list[CalibrationResult]:
    """The camera calibrations of the store, newest first. A file that is not valid is not in
    the list (``scan_camera_calibrations`` gives the texts of these files)."""
    return scan_camera_calibrations(root)[0]


def active_camera_calibration_id(root: Path | None = None) -> str | None:
    """The identifier that ``active.json`` names, or None if there is no ``active.json``.
    An ``active.json`` that is not valid, or that names a text that is not an identifier (for
    example a path), raises ``CalibrationFileError``."""
    base = Path(root) if root is not None else default_calibration_root()
    active_path = base / ACTIVE_FILE
    if not active_path.is_file():
        return None
    try:
        value = json.loads(active_path.read_text(encoding="utf-8"))["calibration_id"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CalibrationFileError(f"{ACTIVE_FILE} of the store is not valid: {exc}") from exc
    try:
        return check_camera_id(value)
    except CalibrationFileError as exc:
        raise CalibrationFileError(f"{ACTIVE_FILE} of the store is not valid: {exc}") from exc


def get_active_calibration_result(
    root: Path | None = None, *, skipped: list[str] | None = None
) -> CalibrationResult | None:
    """The active camera calibration: the one that ``active.json`` names, else the newest one
    of the store (by ``created_utc`` in the file), else None. An active calibration that cannot
    be read raises an error (the app does not use another calibration in its place).

    ``skipped``: without ``active.json``, the texts of the files that are not used are added
    to this list (a changed newest file is not used; the user must see that)."""
    base = Path(root) if root is not None else default_calibration_root()
    cid = active_camera_calibration_id(base)
    if cid is not None:
        return load_calibration_result(cid, base)
    results, texts = scan_camera_calibrations(base)
    if skipped is not None:
        skipped.extend(texts)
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


def record_devices(record: Any) -> dict[str, CameraIdentity | None]:
    """The identity of each camera of a record (``cameras.<x>.device``, shot-record-format.md
    section 5.4). A camera without a device and without frames is not in the result."""
    out: dict[str, CameraIdentity | None] = {}
    cameras = getattr(record, "cameras", None) or {}
    for cam in CAMERAS:
        cam_rec = cameras.get(cam)
        device = getattr(cam_rec, "device", None)
        if device is not None or getattr(cam_rec, "frames", None):
            out[cam] = device_identity(device)
    return out


def device_identity(device: Any) -> CameraIdentity | None:
    """The identity value of a ``CameraDevice`` of the storage (or None). A value of the file
    that is not a text counts as not known."""
    if device is None:
        return None
    name, path, serial = (
        v if isinstance(v, str) else None for v in (device.name, device.path, device.serial)
    )
    return camera_identity(DeviceIdentity(name or "", path, serial))


def load_fixture_definition(
    path: Path | None = None, *, root: Path | None = None
) -> FixtureDefinition | None:
    """The fixture definition of the app (calibration-fixture-spec.md section 13): the file
    ``path``, else ``fixture.json`` in the calibration store ``root`` (``default_fixture_file``).

    None when the file is not there: the session calibration then gives the fail
    ``no_fixture_definition`` (spec section 14.3; review F1 of #202). The example of spec
    section 13.3 (``DEFAULT_FIXTURE_DEFINITION``) is for the tests and the synthetic data only:
    the app never uses it in place of a fixture file. A file that is not valid raises
    ``ValueError`` (or ``OSError``)."""
    target = Path(path) if path is not None else default_fixture_file(root)
    if not target.is_file():
        return None
    return FixtureDefinition.from_json(json.loads(target.read_text(encoding="utf-8")))


def save_fixture_definition(source: Path, root: Path | None = None) -> Path:
    """Copy the fixture definition file ``source`` into the calibration store ``root`` as
    ``fixture.json`` (the place where the app finds it). The file is checked first
    (``FixtureDefinition.from_json``) and copied without change (atomic). A calibration record
    keeps its own copy (shot-record-format.md section 6.5), thus a new file does not change an
    earlier session calibration. Raises ``ValueError`` for a file that is not valid."""
    raw = Path(source).read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"{Path(source).name} is not a JSON file: {exc}") from exc
    if not isinstance(data, Mapping):
        raise ValueError(f"{Path(source).name} is not a fixture definition")
    try:
        FixtureDefinition.from_json(data)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"{Path(source).name} is not a valid fixture definition: {exc}") from exc
    return _write_fixture(raw, root)


def _write_fixture(raw: bytes, root: Path | None) -> Path:
    target = default_fixture_file(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(raw)
    tmp.replace(target)
    return target


def _print_scale_end(factor: float) -> str:
    return f"-ps{factor:.4f}"


def save_print_scale(factor: float, root: Path | None = None) -> Path:
    """Write the scale factor of the print (``print_scale``, spec section 13.2, issue #681) into
    ``fixture.json`` of the calibration store ``root``. The ``fixture_id`` gets the factor at its
    end (``-ps0.9965``, always 4 decimals; none for 1.0): another size is another definition
    (section 13.1). Only the end that this function wrote for the factor in the file is removed: a
    name of the user can look like it. Raises ``ValueError`` for a factor or a file that is not
    valid, for a file with measured positions (they do not use the factor), when there is no file,
    and for an identifier that is too long with the factor: a shorter one could be that of another
    fixture."""
    factor = round(check_print_scale(factor), 4)
    target = default_fixture_file(root)
    definition = load_fixture_definition(target)
    if definition is None:
        raise ValueError("there is no fixture file")
    if definition.measured_positions_m is not None:
        raise ValueError("the fixture has measured positions, which do not use the factor")
    data = dict(definition.data)
    base = definition.fixture_id
    if data.pop("print_scale", None) is not None:
        base = base.removesuffix(_print_scale_end(definition.print_scale)) or base
    if factor != 1.0:
        data["print_scale"] = factor
        base += _print_scale_end(factor)
        if len(base) > FIXTURE_ID_MAX:
            raise ValueError(
                f"the fixture_id is too long for the factor: {base} has {len(base)} characters, "
                f"and {FIXTURE_ID_MAX} are permitted. Make it shorter in the fixture file."
            )
    data["fixture_id"] = base
    FixtureDefinition.from_json(data)
    return _write_fixture((json.dumps(data, indent=2) + "\n").encode("utf-8"), root)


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


def session_calibration_id_for(calibration_number: int, created: datetime) -> str:
    """The ``session_calibration_id`` of the calibration record ``calibration_number``:
    ``sc-YYYY-MM-DD-N`` with the UTC date of ``created`` and N = ``calibration_number``.

    The core makes it on its thread from the number that ``Session.allocate_calibration``
    gave (review F3 of #202). The number is never used again in a session, thus two session
    calibrations of a session never get the same identifier, and the identifier gives the
    record folder (shot-record-format.md section 6.5)."""
    if calibration_number < 1:
        raise ValueError("calibration_number must be 1 or more")
    utc = created.astimezone(UTC) if created.tzinfo is not None else created
    return f"sc-{utc:%Y-%m-%d}-{int(calibration_number)}"


def allocate_session_calibration_id(session_folder: Path, *, now: datetime | None = None) -> str:
    """The next ``sc-YYYY-MM-DD-N`` identifier from the files ``calibrations/sc-*.json`` of a
    session folder. Not for the core: a file that a job writes later is not seen, thus two
    calls can give the same identifier (review F3 of #202). The core uses
    ``session_calibration_id_for``."""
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
        except Exception as exc:
            log.warning(
                "the session calibration file %s is not used: %s: %s",
                p.name,
                type(exc).__name__,
                exc,
            )
            continue
    out.sort(key=lambda s: (s.created_utc, s.session_calibration_id))
    return out


def load_session_calibration_payload(
    session_folder: Path, session_calibration_id: str
) -> dict[str, Any] | None:
    """The JSON object of ``calibrations/<session_calibration_id>.json``, or None (no file, or
    a file that cannot be read)."""
    if not _SC_ID_RE.match(str(session_calibration_id)):
        return None
    path = Path(session_folder) / CALIBRATIONS_DIR / f"{session_calibration_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def reference_geometry_from_json(value: Any) -> dict[str, dict[str, int]]:
    """The record ``reference_geometry`` of a session calibration result (vision-design.md
    section 6.8): ``{camera: {"rotation", "width_px", "height_px"}}``. A camera with a value
    that is not valid is left out. An older result without the record gives ``{}``: the
    movement check then uses rotation 0 for the reference and the size of the image."""
    out: dict[str, dict[str, int]] = {}
    if not isinstance(value, Mapping):
        return out
    for cam in CAMERAS:
        item = value.get(cam)
        if not isinstance(item, Mapping):
            continue
        try:
            rot = int(item["rotation"])
            w = int(item["width_px"])
            h = int(item["height_px"])
        except (KeyError, TypeError, ValueError):
            continue
        out[cam] = {"rotation": rot, "width_px": w, "height_px": h}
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


#: The key of session.json that keeps the state "session calibration" (review F5 b of #202).
SESSION_CAL_STATE_KEY = "session_calibration_state"


def session_calibration_state_from(
    session_info_extra: Mapping[str, Any],
) -> tuple[bool, str | None]:
    """The state "session calibration" of ``session.json``: ``(active, problem)``.

    - No key: ``(False, None)``, the state is not active.
    - ``{"active": true|false, ...}``: that value, ``(active, None)``.
    - A key with a value that is not valid (not an object, or ``active`` not true or false):
      ``(True, <text>)``. The ball gate stays locked (when in doubt, the gate stays closed;
      review R1-N3 of #202) and the app gives the text as a warning."""
    if SESSION_CAL_STATE_KEY not in session_info_extra:
        return False, None
    state = session_info_extra.get(SESSION_CAL_STATE_KEY)
    if isinstance(state, Mapping) and isinstance(state.get("active"), bool):
        return bool(state["active"]), None
    return True, (
        f"session.json has a value of {SESSION_CAL_STATE_KEY} that is not valid "
        f"({state!r:.80}). The ball gate stays locked (session calibration state) until "
        "the fixture is not in the image, or until you leave the state on the page "
        "Session calibration."
    )


def session_calibration_state_active(session_info_extra: Mapping[str, Any]) -> bool:
    """True if ``session.json`` says that the state "session calibration" is active (the
    ball gate stays locked), also for a value that is not valid (``session_calibration_state_
    from``). No key gives False."""
    return session_calibration_state_from(session_info_extra)[0]


def update_session_calibration_state(session: Session, active: bool, utc: str) -> None:
    """Write the state "session calibration" into ``session.json``:
    ``{"active": true|false, "utc": <time of the change>}`` (shot-record-format.md 6.1)."""
    extra = dict(session.info.extra)
    extra[SESSION_CAL_STATE_KEY] = {"active": bool(active), "utc": utc}
    session.update(extra=extra)


def read_session_calibration_id(session_info_extra: Mapping[str, Any]) -> str | None:
    """Return ``calibration_id`` from ``SessionInfo.extra`` if present. The text is not
    checked here: the provider gives it to ``check_camera_id`` before it reads the store, so
    a text that is not an identifier stops the analysis of the record with a message."""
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
    except Exception as exc:
        log.warning(
            "%s of %s is not used: %s: %s", path.name, path.parent.name, type(exc).__name__, exc
        )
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
    """``CalibrationProvider`` for real sessions stored on disk (V3-T2, V3-T5, V3-T7).

    ``cache`` True (``flopshot-analyse``: the session does not change during the run): the
    provider reads the session calibrations of a session and each camera calibration one time,
    and it also keeps "not in the store". ``cache`` False (the live analysis, issue #411: the
    app makes calibrations during the session): the provider keeps nothing. It reads the
    session calibrations and the camera calibration again for each record, thus a new, a
    removed or a changed file applies to the next record (the camera file is some kilobytes).
    """

    def __init__(self, calibration_root: Path | None = None, *, cache: bool = True) -> None:
        #: The store. None: the store of the data root of each session (the folder above the
        #: session folder, ``calibration_root_for``), as the app uses it (review F9 of #202).
        self.calibration_root = Path(calibration_root) if calibration_root is not None else None
        self.cache = cache
        self._cam_cache: dict[tuple[Path, str], CalibrationResult | None] = {}
        # The warnings about the cameras that are in the log already (one time each).
        self._device_warnings: set[tuple[str | None, str, str | None]] = set()
        self._sc_cache: dict[Path, list[SessionCalibration]] = {}

    def store_for(self, session_folder: Path) -> Path:
        """The calibration store for a session folder."""
        if self.calibration_root is not None:
            return self.calibration_root
        return calibration_root_for(Path(session_folder).parent)

    def _camera_result(
        self, calibration_id: str | None, root: Path | None = None
    ) -> CalibrationResult | None:
        """The stored camera calibration, or None if its file is not there (a warning in the
        log). An identifier that is not valid (``check_camera_id``: from ``session.json`` or
        from a session calibration file), a file that is not valid or a changed file raises
        ``CalibrationFileError``: the analysis of the record then fails with this message."""
        if not calibration_id:
            return None
        base = root if root is not None else (self.calibration_root or default_calibration_root())
        key = (base, calibration_id)
        if self.cache and key in self._cam_cache:
            return self._cam_cache[key]
        result: CalibrationResult | None = None
        if camera_calibration_file(calibration_id, base).is_file():
            result = load_calibration_result(calibration_id, base)
        else:
            log.warning("the camera calibration %s is not in the store", calibration_id)
        if self.cache:
            self._cam_cache[key] = result
        return result

    def _camera_calibration(
        self, calibration_id: str | None, record: ShotRecord, root: Path | None = None
    ) -> CameraCalibration | None:
        """The camera calibration for the frames of ``record``: the rotation and the image size
        of each camera must be those of the calibration, and the cameras must be its cameras
        (``flopshot.calibration.devices``), else ``CalibrationMismatch`` (the analysis of the
        record fails with the message; it never uses a calibration of another rotation or of
        exchanged cameras). A warning about the cameras goes into the log."""
        result = self._camera_result(calibration_id, root)
        if result is None:
            return None
        rotations, sizes = record_frames(record)
        devices = record_devices(record)
        values = result.camera_calibration(rotations, sizes, devices)
        for w in result.check_devices(devices).warnings:
            key = (calibration_id, w.code, w.camera)
            if key not in self._device_warnings:
                self._device_warnings.add(key)
                log.warning("camera calibration %s: %s", calibration_id, w.text)
        return values

    def _session_calibrations(self, session: SessionData) -> list[SessionCalibration]:
        key = Path(session.folder)
        if self.cache and key in self._sc_cache:
            return self._sc_cache[key]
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
        if self.cache:
            self._sc_cache[key] = loaded
        return loaded

    @staticmethod
    def _record_utc(record: ShotRecord) -> datetime | None:
        stamp = getattr(record, "created_utc", None) or getattr(record, "start_utc", None)
        if stamp:
            try:
                return _iso_to_dt(stamp)
            except ValueError:
                return None
        return None

    def selection(
        self, session: SessionData, record: ShotRecord | None
    ) -> tuple[SessionCalibration | None, str | None]:
        """The newest session calibration at the time of ``record`` (also one with the status
        ``"fail"``: ``applicable_session_calibration`` decides if it applies), and the
        identifier of the camera calibration: that of the session calibration, else that of
        ``session.json``, else None. ``record`` None: the newest session calibration, as the
        next record gets it."""
        scals = self._session_calibrations(session)
        utc = None if record is None else self._record_utc(record)
        scal = select_session_calibration_for_time(scals, utc)
        if scal is not None:
            return scal, scal.calibration_id
        return None, read_session_calibration_id(session.info.extra)

    def stored_camera_calibration(
        self,
        session: SessionData,
        calibration_id: str | None,
        rotations: Mapping[str, int] | None = None,
        sizes: Mapping[str, tuple[int, int]] | None = None,
    ) -> CameraCalibration | None:
        """The camera calibration without a record, or None if it is not in the store. It raises
        as ``calibration``. ``rotations`` and ``sizes``: what the caller knows about the frames
        (None, or a camera that is not there: not checked)."""
        result = self._camera_result(calibration_id, self.store_for(Path(session.folder)))
        return None if result is None else result.camera_calibration(rotations, sizes)

    def selected_calibration(
        self,
        session: SessionData,
        record_dir: Path,
        record: ShotRecord,
        scal: SessionCalibration | None,
        calibration_id: str | None,
    ) -> RecordCalibration:
        """The calibration values of ``record`` for a result of ``selection``."""
        root = self.store_for(Path(session.folder))
        cam_cal = self._camera_calibration(calibration_id, record, root)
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

    def calibration(
        self, session: SessionData, record_dir: Path, record: ShotRecord
    ) -> RecordCalibration:
        scal, cid = self.selection(session, record)
        return self.selected_calibration(session, record_dir, record, scal, cid)


class SessionCalibrationChoiceError(ValueError):
    """The session calibration that the user gave cannot be used (the reason is in the text)."""


#: The text that selects the newest usable session calibration of the session.
LATEST_SESSION_CALIBRATION = "latest"


#: The largest error of ``R x R^T`` against the unit matrix in ``_value_problem``.
ROTATION_TOL = 1e-4


def _value_problem(scal: SessionCalibration) -> str | None:
    """Why the numbers of a session calibration cannot be used, or None: each number must be
    finite (Python reads ``NaN`` and ``Infinity`` in JSON), and ``R_unit_fixture`` must be a
    rotation."""
    rotation = np.asarray(scal.R_unit_fixture)
    numbers: dict[str, Any] = {
        "R_unit_fixture": rotation,
        "t_unit_fixture": scal.t_unit_fixture,
        "t_unit_cam_b": scal.t_unit_cam_b,
        "distance_m": scal.distance_m,
        "aim_sigma_deg": scal.aim_sigma_deg,
        "level_sigma_deg": scal.level_sigma_deg,
        "pointing_sigma_deg": scal.pointing_sigma_deg,
        "scale_error_ratio": scal.scale_error_ratio,
    }
    if scal.scale_error_ratio_sigma is not None:
        numbers["scale_error_ratio_sigma"] = scal.scale_error_ratio_sigma
    bad = [name for name, value in numbers.items() if not np.all(np.isfinite(value))]
    if bad:
        return f"not a finite number: {', '.join(bad)}"
    error = float(np.max(np.abs(rotation @ rotation.T - np.eye(3))))
    if error > ROTATION_TOL or np.linalg.det(rotation) < 0.0:
        return "R_unit_fixture is not a rotation"
    return None


def chosen_session_calibration(session_folder: Path, choice: str) -> SessionCalibration:
    """The session calibration that the user selects by hand (issue #693; calibration.md, section
    10.2), also one that was made after the shots. ``choice``:

    - ``"latest"``: the newest one of the session that has not the status ``"fail"``;
    - an identifier (``sc-2027-01-01-3``): that one of the session;
    - else the path of a session calibration file, for example of another session.

    ``SessionCalibrationChoiceError`` if there is none, if the file cannot be read, if it has the
    status ``"fail"`` (such a result is never used), or if its numbers cannot be used
    (``_value_problem``)."""
    if choice == LATEST_SESSION_CALIBRATION or _SC_ID_RE.match(choice):
        stored = load_session_calibrations(session_folder)
        if choice == LATEST_SESSION_CALIBRATION:
            stored = [s for s in stored if s.status != "fail"]
        else:
            stored = [s for s in stored if s.session_calibration_id == choice]
        if not stored:
            what = (
                "no session calibration that can be used (each one failed, or there is none)"
                if choice == LATEST_SESSION_CALIBRATION
                else f"no session calibration {choice}"
            )
            raise SessionCalibrationChoiceError(f"{Path(session_folder).name}: {what}")
        found = stored[-1]
    else:
        path = Path(choice)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            found = session_calibration_from_json(data)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise SessionCalibrationChoiceError(
                f"{path.name}: cannot be read as a session calibration ({type(exc).__name__}: "
                f"{exc})"
            ) from exc
    if found.status == "fail":
        raise SessionCalibrationChoiceError(
            f"the session calibration {found.session_calibration_id} failed "
            f"({', '.join(found.reasons)}): it is never used"
        )
    problem = _value_problem(found)
    if problem is not None:
        raise SessionCalibrationChoiceError(
            f"the session calibration {found.session_calibration_id} cannot be used ({problem})"
        )
    return found


class GivenCalibrationProvider(RealCalibrationProvider):
    """``RealCalibrationProvider`` with one session calibration for each record, in place of the
    newest one before the record. The user gives it (``flopshot-analyse
    --session-calibration``): the unit did not move between it and the shots, and only the user
    knows that."""

    def __init__(self, given: SessionCalibration, calibration_root: Path | None = None) -> None:
        super().__init__(calibration_root)
        self.given = given

    def _of_session(self, session: SessionData) -> bool:
        """The given session calibration is one of ``session``. A file of another session can have
        the same identifier, thus the time must be equal too."""
        return any(
            s.session_calibration_id == self.given.session_calibration_id
            and s.created_utc == self.given.created_utc
            for s in self._session_calibrations(session)
        )

    def by_hand(self, session: SessionData, record: ShotRecord) -> dict[str, Any]:
        """``session_calibration_by_hand`` of the result of ``record`` (shot record format,
        section 12.3)."""
        utc = self._record_utc(record)
        return {
            "created_utc": _dt_to_iso(self.given.created_utc),
            "after_record": None if utc is None else self.given.created_utc > utc,
            "other_session": not self._of_session(session),
        }

    def selection(
        self, session: SessionData, record: ShotRecord | None
    ) -> tuple[SessionCalibration | None, str | None]:
        return self.given, self.given.calibration_id

    def selected_calibration(
        self,
        session: SessionData,
        record_dir: Path,
        record: ShotRecord,
        scal: SessionCalibration | None,
        calibration_id: str | None,
    ) -> RecordCalibration:
        """The movement check of the record used the session calibration of its time. Its status
        does not tell about another session calibration."""
        values = super().selected_calibration(session, record_dir, record, scal, calibration_id)
        given = self.given.session_calibration_id
        if self._of_session(session) and values.movement.session_calibration_id == given:
            return values
        return replace(values, movement=MovementStatus("not_run", session_calibration_id=given))
