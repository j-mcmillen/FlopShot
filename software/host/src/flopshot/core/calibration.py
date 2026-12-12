"""Core manager for session calibration, ball gate lock, and movement check (V3-T5..T10)."""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from flopshot.analysis.calibration import (
    CameraCalibration,
    MovementStatus,
    SessionCalibration,
)
from flopshot.calibration.fixture_solver import (
    FixtureSolveResult,
    fixture_presence,
    solve_fixture,
)
from flopshot.calibration.movement import check_movement
from flopshot.calibration.result import CalibrationMismatch, CalibrationResult
from flopshot.calibration.store import (
    allocate_session_calibration_id,
    get_active_calibration_result,
    load_calibration_result,
    load_fixture_definition,
    save_record_movement,
    save_session_calibration,
    session_calibration_to_json,
    update_session_calibration_info,
)
from flopshot.cameras.interface import CameraId
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.jobs import JobDone
from flopshot.storage import names
from flopshot.storage.model import (
    CalibrationRecord,
    CameraDevice,
    CameraRecord,
    FrameRecord,
    ShotRecord,
)

if TYPE_CHECKING:
    from flopshot.core.core import Core

log = logging.getLogger(__name__)

TAG_CAL_SOLVE = "cal_solve"
TAG_CAL_PRESENCE = "cal_presence"
TAG_CAL_MOVE = "cal_move"
TAG_CAL_SHOT_MOVE = "cal_shot_move"
CAL_TAGS = frozenset({TAG_CAL_SOLVE, TAG_CAL_PRESENCE, TAG_CAL_MOVE, TAG_CAL_SHOT_MOVE})

PRESENCE_MIN_FRAMES = 10
PRESENCE_WINDOW_NS = 2_500_000_000
WATCH_FRESH_NS = 3_000_000_000
WATCH_MOVE_INTERVAL_NS = 1_000_000_000


def _decode_payload_u8(payload: Any) -> np.ndarray | None:
    if isinstance(payload, np.ndarray):
        arr = payload[:, :, 0] if payload.ndim == 3 else payload
        return arr.astype(np.uint8, copy=False) if arr.ndim == 2 else None
    if isinstance(payload, (bytes, bytearray, memoryview)):
        raw = np.frombuffer(bytes(payload), dtype=np.uint8)
        if raw.size == 0:
            return None
        img = cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)
        return img if isinstance(img, np.ndarray) and img.ndim == 2 else None
    return None


def _iso_utc(dt: datetime) -> str:
    utc = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class CalibrationManager:
    """Tracks calibration state and runs background fixture / movement checks for Core."""

    def __init__(self, core: Core, *, calibration_root: Path | None = None) -> None:
        self.core = core
        self.calibration_root = calibration_root
        #: The stored camera calibration (task V3-T1) and its values for the analysis (not
        #: yet checked against the frames: ``checked_camera_calibration`` does that).
        self.camera_result: CalibrationResult | None = None
        self.camera_calibration: CameraCalibration | None = None
        self.session_cal_active = False
        self.solve_result: FixtureSolveResult | None = None
        self.session_calibration: SessionCalibration | None = None
        self.reference_images: dict[str, np.ndarray] = {}
        self.movement_status: MovementStatus = MovementStatus("not_run")
        self._lit_watch: dict[CameraId, deque[tuple[int, np.ndarray]]] = {
            "a": deque(maxlen=16),
            "b": deque(maxlen=16),
        }
        self._presence_in_flight = False
        self._move_in_flight = False
        self._last_move_check_ns = 0
        self._load_initial_camera_calibration()

    def _load_initial_camera_calibration(self) -> None:
        try:
            self._set_camera_result(get_active_calibration_result(self.calibration_root))
        except Exception:
            log.debug(
                "calibration: failed to load initial active camera calibration", exc_info=True
            )
            self._set_camera_result(None)
        if self.camera_calibration is not None:
            cid = self.camera_calibration.calibration_id
            session = self.core.session
            self.core.write_task(
                "session.json calibration_id",
                lambda: update_session_calibration_info(session, cid),
            )

    def publish(self, text: str = "") -> None:
        sc = self.session_calibration
        cid = (
            self.camera_calibration.calibration_id if self.camera_calibration is not None else None
        )
        self.core.emit(
            out.CalibrationStatusEvent(
                t_ns=self.core.clock.now_ns(),
                camera_calibration_id=cid,
                session_cal_active=self.session_cal_active,
                session_calibration_id=None if sc is None else sc.session_calibration_id,
                status=None if sc is None else sc.status,
                distance_m=None if sc is None else sc.distance_m,
                aim_sigma_deg=None if sc is None else sc.aim_sigma_deg,
                level_sigma_deg=None if sc is None else sc.level_sigma_deg,
                level_reference=None if sc is None else sc.level_reference,
                scale_error_ratio=None if sc is None else sc.scale_error_ratio,
                reasons=() if sc is None else sc.reasons,
                movement=self.movement_status.movement,
                text=text,
            )
        )

    def set_state(self, active: bool) -> None:
        self.session_cal_active = bool(active)
        if active and (self.core.tee.gate == "open" or self.core.arm.gate_open_out):
            self.core.arm.ball_absent("session calibration")
        elif not active:
            self.core.tee._gate_decision()
        self.publish(
            "Session calibration active: ball gate locked."
            if self.session_cal_active
            else "Session calibration idle."
        )

    def _set_camera_result(self, result: CalibrationResult | None) -> None:
        """Keep the stored camera calibration and its values (a refused one raises
        ``CalibrationMismatch``; the store does not keep a refused one)."""
        cal = None if result is None else result.camera_calibration()
        self.camera_result = result
        self.camera_calibration = cal

    def frame_rotations(self) -> dict[str, int]:
        """The rotation of each camera that the camera layer reported (shot-record-format.md
        section 5.4; settings without the field: 0). A camera without settings is not here."""
        return {
            c: int(s.get("rotation") or 0)
            for c, s in self.core._camera_settings.items()
            if isinstance(s, Mapping)
        }

    def checked_camera_calibration(
        self, sizes: Mapping[str, tuple[int, int]]
    ) -> CameraCalibration | None:
        """The camera calibration for frames of these sizes ``(width, height)`` and of the
        present rotation of each camera. Raises ``CalibrationMismatch`` if the calibration was
        made with another rotation or image size."""
        if self.camera_result is None:
            return None
        return self.camera_result.camera_calibration(self.frame_rotations(), sizes)

    def reload_camera_calibration(self, calibration_id: str | None = None) -> None:
        try:
            if calibration_id:
                result = load_calibration_result(calibration_id, self.calibration_root)
            else:
                result = get_active_calibration_result(self.calibration_root)
            self._set_camera_result(result)
        except Exception as exc:
            self.core.warn("calibration", f"Camera calibration could not be read: {exc}")
            return
        cal = self.camera_calibration
        if cal is not None:
            session = self.core.session
            cid = cal.calibration_id
            self.core.write_task(
                "session.json calibration_id",
                lambda: update_session_calibration_info(session, cid),
            )
            self.publish(f"Camera calibration {cid} selected.")
        else:
            self.publish("No camera calibration stored.")

    def run_session_calibration(self, command: cmd.RunSessionCalibration) -> None:
        self.set_state(True)
        if command.camera_calibration_id:
            self.reload_camera_calibration(command.camera_calibration_id)
        cam_cal = self.camera_calibration
        if cam_cal is None:
            self.core.warn(
                "calibration",
                "No camera calibration exists. Do camera calibration first.",
            )
            self.publish("No camera calibration exists.")
            return

        now_ns = self.core.clock.now_ns()
        fa: list[np.ndarray] = []
        fb: list[np.ndarray] = []
        if command.frames_a is not None and command.frames_b is not None:
            for item in command.frames_a:
                img = _decode_payload_u8(item)
                if img is not None:
                    fa.append(img)
            for item in command.frames_b:
                img = _decode_payload_u8(item)
                if img is not None:
                    fb.append(img)
        else:
            cutoff = now_ns - WATCH_FRESH_NS
            fa = [im for t, im in self._lit_watch["a"] if t >= cutoff]
            fb = [im for t, im in self._lit_watch["b"] if t >= cutoff]

        if not fa or not fb:
            self.core.warn(
                "calibration",
                "No calibration frames available yet. "
                "Wait for lit frames with the fixture on the mat.",
            )
            self.publish("Waiting for lit fixture frames.")
            return

        try:
            sizes = {"a": fa[0].shape[1::-1], "b": fb[0].shape[1::-1]}
            cam_cal = self.checked_camera_calibration(sizes) or cam_cal
        except CalibrationMismatch as exc:
            text = (
                f"The camera calibration {cam_cal.calibration_id} does not apply to these "
                f"frames: {exc}"
            )
            self.core.warn("calibration", text)
            self.publish(text)
            return

        fixture_path = Path(command.fixture_path) if command.fixture_path else None
        try:
            fdef = load_fixture_definition(fixture_path)
        except Exception as exc:
            self.core.error("calibration", f"Fixture definition error: {exc}")
            self.publish(f"Fixture definition error: {exc}")
            return

        sc_id = allocate_session_calibration_id(self.core.session.folder)
        created_dt = datetime.now(UTC)
        start_iso = _iso_utc(created_dt)
        cal_num = self.core.session.allocate_calibration()

        cam_records: dict[str, CameraRecord] = {}
        for cam_name, imgs in (("a", fa), ("b", fb)):
            frame_recs: list[FrameRecord] = []
            for idx, img in enumerate(imgs):
                h, w = img.shape[:2]
                frame_recs.append(
                    FrameRecord(
                        frame=idx,
                        status="ok",
                        encoding=names.PNG_GRAY8,
                        width=w,
                        height=h,
                        trigger_utc=start_iso,
                        frame_utc=start_iso,
                        image=img,
                    )
                )
            cam_records[cam_name] = CameraRecord(
                status="ok",
                device=self.core._camera_devices.get(cam_name) or CameraDevice(None, None, None),
                frames=frame_recs,
            )

        cal_record = CalibrationRecord(
            number=cal_num,
            session_calibration_id=sc_id,
            session_id=self.core.session_id,
            start_utc=start_iso,
            created_utc=start_iso,
            app=self.core.app,
            controller=self.core.session.info.controller,
            clock=None,
            calibration_id=cam_cal.calibration_id,
            fixture_id=fdef.fixture_id,
            level_reference=command.level_reference,
            cameras=cam_records,
            controller_settings=dict(self.core.controller_settings)
            if self.core.controller_settings
            else None,
            camera_settings=dict(self.core._camera_settings),
            status="ok",
            fixture_data=fdef.data,
            link_lines=[],
        )
        try:
            self.core._writer.submit(cal_record)
        except Exception as exc:
            self.core.error("storage", f"calibration {cal_num} not given to the writer: {exc}")

        session_folder = self.core.session.folder

        def job() -> tuple[FixtureSolveResult, int]:
            res = solve_fixture(
                fa,
                fb,
                cam_cal,
                fdef,
                session_calibration_id=sc_id,
                created_utc=created_dt,
                level_reference=command.level_reference,
            )
            save_session_calibration(
                session_folder,
                res.calibration,
                reference_images=res.reference_images,
                calibration_number=cal_num,
                update_session_json=False,
            )
            return res, cal_num

        self.core._disk_jobs.submit(TAG_CAL_SOLVE, job)

    def on_lit_watch_images(self, lit_images: tuple[tuple[CameraId, int, Any], ...]) -> None:
        latest_ns = 0
        for cam, t_ns, img in lit_images:
            if cam in ("a", "b") and isinstance(img, np.ndarray) and img.ndim == 2:
                self._lit_watch[cam].append((t_ns, img))
                latest_ns = max(latest_ns, t_ns)
        if latest_ns == 0:
            return

        if self.session_cal_active and not self._presence_in_flight:
            cutoff = latest_ns - PRESENCE_WINDOW_NS
            fa = [im for t, im in self._lit_watch["a"] if t >= cutoff]
            fb = [im for t, im in self._lit_watch["b"] if t >= cutoff]
            if len(fa) >= PRESENCE_MIN_FRAMES and len(fb) >= PRESENCE_MIN_FRAMES:
                self._presence_in_flight = True
                fa_use = list(fa[-PRESENCE_MIN_FRAMES:])
                fb_use = list(fb[-PRESENCE_MIN_FRAMES:])
                last_scal = self.session_calibration
                cam_cal = self.camera_calibration
                self.core._disk_jobs.submit(
                    TAG_CAL_PRESENCE,
                    lambda: fixture_presence(
                        fa_use,
                        fb_use,
                        last_scal,
                        camera_calibration=cam_cal,
                        min_frames=PRESENCE_MIN_FRAMES,
                    ),
                )
            return

        if (
            not self.session_cal_active
            and self.session_calibration is not None
            and self.session_calibration.status != "fail"
            and self.reference_images
            and self.movement_status.movement != "moved"
            and not self._move_in_flight
            and latest_ns - self._last_move_check_ns >= WATCH_MOVE_INTERVAL_NS
        ):
            la = self._lit_watch["a"][-1][1] if self._lit_watch["a"] else None
            lb = self._lit_watch["b"][-1][1] if self._lit_watch["b"] else None
            if la is not None and lb is not None:
                self._last_move_check_ns = latest_ns
                self._move_in_flight = True
                refs = dict(self.reference_images)
                sc_id = self.session_calibration.session_calibration_id
                cur = {"a": la, "b": lb}
                self.core._disk_jobs.submit(
                    TAG_CAL_MOVE,
                    lambda: check_movement(refs, cur, session_calibration_id=sc_id),
                )

    def on_shot_record(self, record: ShotRecord) -> None:
        scal = self.session_calibration
        if scal is None or scal.status == "fail" or not self.reference_images:
            return
        if self.movement_status.movement == "moved":
            mv = MovementStatus("moved", session_calibration_id=scal.session_calibration_id)
            self._queue_write_movement(record.number, record.kind, mv, {"reason": "latched"})
            return

        payloads: dict[str, Any] = {}
        for cam_name in ("a", "b"):
            cam_rec = record.cameras.get(cam_name)
            if cam_rec and cam_rec.frames:
                payloads[cam_name] = cam_rec.frames[0].image
        refs = dict(self.reference_images)
        sc_id = scal.session_calibration_id

        def job() -> tuple[int, str, Any]:
            cur: dict[str, np.ndarray] = {}
            for c, p in payloads.items():
                im = _decode_payload_u8(p)
                if im is not None:
                    cur[c] = im
            res = check_movement(refs, cur, session_calibration_id=sc_id)
            return record.number, record.kind, res

        self.core._disk_jobs.submit(TAG_CAL_SHOT_MOVE, job)

    def _queue_write_movement(
        self,
        number: int,
        kind: str,
        status: MovementStatus,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        session_folder = self.core.session.folder

        def write() -> None:
            final = names.record_path(session_folder, number, kind)
            target = (
                final
                if final.is_dir()
                else names.record_path(session_folder, number, kind, partial=True)
            )
            if target.is_dir():
                save_record_movement(target, status, detail)

        self.core.write_task(f"movement.json of record {number}", write)

    def on_job(self, done: JobDone) -> None:
        if done.tag == TAG_CAL_SOLVE:
            if done.error is not None:
                self.core.error("calibration", f"Session calibration failed: {done.error}")
                self.publish(f"Session calibration error: {done.error}")
                return
            res, cal_num = done.result
            self.solve_result = res
            self.session_calibration = res.calibration
            self.reference_images = dict(res.reference_images)
            sc = res.calibration
            session = self.core.session
            entry = session_calibration_to_json(sc, extra={"calibration_number": cal_num})
            self.core.write_task(
                "session.json session_calibration",
                lambda: update_session_calibration_info(
                    session,
                    sc.calibration_id,
                    sc.session_calibration_id,
                    session_calibration_entry=entry,
                ),
            )
            if sc.status == "fail":
                self.core.warn(
                    "calibration",
                    f"Session calibration #{cal_num} failed ({', '.join(sc.reasons)}).",
                )
            else:
                self.movement_status = MovementStatus(
                    "not_moved", session_calibration_id=sc.session_calibration_id
                )
                msg = (
                    f"Session calibration #{cal_num} {sc.status}: "
                    f"distance {sc.distance_m:.3f} m, aim sigma {sc.aim_sigma_deg:.3f} deg, "
                    f"level sigma {sc.level_sigma_deg:.3f} deg."
                )
                if sc.status == "warning":
                    self.core.warn("calibration", f"{msg} ({', '.join(sc.reasons)})")
                else:
                    self.core.info("calibration", msg)
            self.publish(f"Session calibration {sc.status} ({sc.distance_m:.3f} m)")
        elif done.tag == TAG_CAL_PRESENCE:
            self._presence_in_flight = False
            if done.error is not None:
                return
            if done.result == "absent" and self.session_cal_active:
                self.session_cal_active = False
                self.core.tee._gate_decision()
                self.core.info(
                    "calibration",
                    "Calibration fixture removed: ball gate may open again.",
                )
                self.publish("Fixture absent: ball gate active.")
        elif done.tag == TAG_CAL_MOVE:
            self._move_in_flight = False
            if done.error is not None or done.result is None:
                return
            if done.result.status.movement == "moved" and self.movement_status.movement != "moved":
                self.movement_status = done.result.status
                self.core.warn(
                    "calibration",
                    "Unit movement detected after session calibration. "
                    "Run session calibration again.",
                )
                self.publish("Unit moved: run session calibration again.")
        elif done.tag == TAG_CAL_SHOT_MOVE:
            if done.error is not None or done.result is None:
                return
            number, kind, res = done.result
            mv = res.status
            if self.movement_status.movement == "moved":
                mv = MovementStatus("moved", session_calibration_id=mv.session_calibration_id)
            elif mv.movement == "moved":
                self.movement_status = mv
                self.core.warn(
                    "calibration",
                    "Unit movement detected on shot frames. Run session calibration again.",
                )
                self.publish("Unit moved: run session calibration again.")
            self._queue_write_movement(
                number,
                kind,
                mv,
                {
                    "shift_px_by_cam": {k: list(v) for k, v in res.shift_px_by_cam.items()},
                    "matched_patches_by_cam": dict(res.matched_patches_by_cam),
                    "textured_patches_by_cam": dict(res.textured_patches_by_cam),
                },
            )
            self.publish()
