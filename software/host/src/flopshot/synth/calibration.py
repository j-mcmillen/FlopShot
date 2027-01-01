"""The calibration input of the analysis for synthetic images (owner decision of Vision 4).

Vision 3 (camera calibration V3-T2, fixture solver V3-T4) does not exist yet. The analysis
takes the camera calibration and the session calibration as INPUT VALUES with the types of
vision-design.md sections 6.5 and 6.6 (``flopshot.analysis.calibration``); it never reads
``truth.json`` (section 4.3). This module is the provider for the benchmark and the tests: it
makes those values from what the synthetic model knows (the rig and the session geometry). It
gives the exact values of the model: a synthetic calibration has no error.

Vision 3 later gives real values to the same types. The steps of ``flopshot.analysis`` do not
import this module. Only the command ``flopshot-analyse`` (``flopshot.analysis.cli``, task
V4-T6) imports it at run time, and only for a session with the synthetic mark.
``SyntheticCalibrationProvider`` (task V4-T4) gives these values for each record of
a synthetic session on the disk, through the interface ``CalibrationProvider`` of
``flopshot.analysis.calibration``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from flopshot.analysis import errors
from flopshot.analysis.calibration import (
    CameraCalibration,
    CameraModel,
    RecordCalibration,
    SessionCalibration,
)
from flopshot.storage import names
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import SessionData
from flopshot.synth.camera import CAMERAS, StereoRig
from flopshot.synth.camera import CameraModel as SynthCameraModel
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.scene import Strobe
from flopshot.synth.truth import geometry_from_json, read_truth, rig_from_json

#: The identifiers of a synthetic calibration.
SYNTHETIC_CALIBRATION_ID = "synthetic"
SYNTHETIC_SESSION_CALIBRATION_ID = "synthetic"
SYNTHETIC_FIXTURE_ID = "synthetic"
#: A fixed time (no clock time: the same input gives the same result, section 4.3).
SYNTHETIC_CREATED_UTC = datetime(2026, 1, 1, tzinfo=UTC)


def _lens(model: SynthCameraModel) -> CameraModel:
    return CameraModel(
        fx_px=model.fx_px,
        fy_px=model.fy_px,
        cx_px=model.cx_px,
        cy_px=model.cy_px,
        dist=tuple(float(v) for v in model.dist),  # type: ignore[arg-type]
        width_px=model.width_px,
        height_px=model.height_px,
    )


def synthetic_camera_calibration(
    rig: StereoRig,
    calibration_id: str = SYNTHETIC_CALIBRATION_ID,
    strobe: Strobe | None = None,
) -> CameraCalibration:
    """The camera calibration of section 6.5 from the rig of the synthetic model (exact).
    ``strobe``: the lamp of the rendered scenes, ``None``: the default (``synth.scene.Strobe``), as
    in all the shot sets."""
    return CameraCalibration(
        calibration_id=calibration_id,
        cameras={c: _lens(rig.model(c)) for c in CAMERAS},
        R_unit_cam_b=rig.R_unit_cam_b,
        t_unit_cam_b=rig.t_unit_cam_b,
        rms_px={c: 0.0 for c in CAMERAS},
        strobe_unit_m=(strobe or Strobe()).position_unit_m,
    )


def synthetic_session_calibration(
    geometry: SessionGeometry,
    rig: StereoRig,
    *,
    calibration_id: str = SYNTHETIC_CALIBRATION_ID,
    session_calibration_id: str = SYNTHETIC_SESSION_CALIBRATION_ID,
    fixture_id: str = SYNTHETIC_FIXTURE_ID,
    created_utc: datetime = SYNTHETIC_CREATED_UTC,
    aim_sigma_deg: float = errors.AIM_SIGMA_FIRST_DEG,
    level_sigma_deg: float = errors.AIM_SIGMA_FIRST_DEG,
) -> SessionCalibration:
    """The session calibration of section 6.6 from the session geometry of the synthetic model.

    The aim, the level, the reference point, the distance and the position of camera B are
    exact. The uncertainties are the first values of the vision design (0.1 degree, section
    10.2), as a fixture solver would report them; the status is ``"ok"`` and the level
    reference is ``"mat"`` (the synthetic mat is level). ``scale_error_ratio_sigma`` is 0: the
    scale of the synthetic calibration is exact.
    """
    return SessionCalibration(
        session_calibration_id=session_calibration_id,
        calibration_id=calibration_id,
        fixture_id=fixture_id,
        created_utc=created_utc,
        status="ok",
        R_unit_fixture=geometry.R_unit_fixture,
        t_unit_fixture=geometry.t_unit_fixture,
        t_unit_cam_b=rig.t_unit_cam_b,
        distance_m=geometry.distance_m,
        aim_sigma_deg=aim_sigma_deg,
        level_sigma_deg=level_sigma_deg,
        level_reference="mat",
        scale_error_ratio=0.0,
        # The synthetic calibration is exact: its scale has no uncertainty (0, not "not
        # known"). Thus a synthetic speed has no calibration term in its uncertainty, and a
        # test that changes the lens must not expect the uncertainty to show it (section 8.4).
        scale_error_ratio_sigma=0.0,
    )


class SyntheticCalibrationProvider:
    """The ``CalibrationProvider`` (``flopshot.analysis.calibration``) of a synthetic session
    (task V4-T4). The benchmark gives it to ``flopshot.analysis.record_input``.

    A synthetic session keeps its rig and its geometry only in the objects ``rig`` and
    ``geometry`` of ``truth.json`` (shot record format, section 13). The provider reads ONLY
    these two objects: the values that a perfect camera calibration and a perfect session
    calibration of Vision 3 would give. It never gives the shot data, the times or the ball
    positions of the truth to the analysis.

    - The camera calibration: the rig of the record (one rig for the session).
    - The session calibration: the geometry of the FIRST shot record of the session, as a
      session calibration made before the first shot. A unit that moved later (the moved sets
      of task V2-T4) is thus not hidden: its later records keep the first geometry, as in a
      real session.
    - The movement status: ``"not_run"`` (no movement check for synthetic sessions yet).

    ``aim_sigma_deg`` and ``level_sigma_deg``: the reported uncertainty of the session
    calibration (default: the first value 0.1 degree of vision-design.md section 10.2).
    ``with_session_calibration`` False gives no session calibration (section 11.3).
    """

    def __init__(
        self,
        *,
        aim_sigma_deg: float = errors.AIM_SIGMA_FIRST_DEG,
        level_sigma_deg: float = errors.AIM_SIGMA_FIRST_DEG,
        with_session_calibration: bool = True,
    ) -> None:
        self.aim_sigma_deg = aim_sigma_deg
        self.level_sigma_deg = level_sigma_deg
        self.with_session_calibration = with_session_calibration
        self._sessions: dict[Path, SessionGeometry | None] = {}

    @staticmethod
    def _setup(record_dir: Path) -> tuple[StereoRig, SessionGeometry] | None:
        try:
            truth = read_truth(record_dir)
            return rig_from_json(truth["rig"]), geometry_from_json(truth["geometry"])
        except (OSError, KeyError, TypeError, ValueError):
            return None

    def _first_geometry(self, session: SessionData) -> SessionGeometry | None:
        key = Path(session.folder)
        if key not in self._sessions:
            geometry = None
            for ref in sorted(session.records, key=lambda r: r.number):
                if ref.kind != names.SHOT:
                    continue
                setup = self._setup(ref.path)
                if setup is not None:
                    geometry = setup[1]
                    break
            self._sessions[key] = geometry
        return self._sessions[key]

    def calibration(
        self, session: SessionData, record_dir: Path, record: ShotRecord
    ) -> RecordCalibration:
        setup = self._setup(record_dir)
        if setup is None:
            return RecordCalibration()
        rig, own_geometry = setup
        camera = synthetic_camera_calibration(rig)
        if not self.with_session_calibration:
            return RecordCalibration(camera_calibration=camera)
        geometry = self._first_geometry(session) or own_geometry
        return RecordCalibration(
            camera_calibration=camera,
            session_calibration=synthetic_session_calibration(
                geometry,
                rig,
                aim_sigma_deg=self.aim_sigma_deg,
                level_sigma_deg=self.level_sigma_deg,
            ),
        )
