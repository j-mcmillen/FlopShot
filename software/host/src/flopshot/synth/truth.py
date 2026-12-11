"""``truth.json``: the known values of one synthetic record (shot record format, section 13).

The generator writes this file into each record of a synthetic session (task V2-T2). The
benchmark (task V2-T5) reads it and compares it with the analysis result. The analysis never
reads it (vision-design.md section 4.3).

Definitions, signs, units and key names are those of ``analysis.json`` (shot record format,
section 12; vision-frames.md section 8), so that the benchmark can compare key by key:

- ``shot``: the six shot data keys of section 12.5, as plain numbers (not value objects).
  ``spin_axis_deg`` is null when vision-frames.md section 8.3 does not define it.
  ``club_speed_mps`` is null when the shot has no club speed.
- ``times``: ``flash_us`` (the flash starts of the frame, as in ``shot.json``) and
  ``launch_us`` (section 12.6). ``impact_us``: the start of the contact of the club and the
  ball, for a shot with a contact phase (the club model, issue #166); null without it.
- ``ball_at_rest``: ``position_unit_m`` (``p0_unit``), ``position_fixture_m`` and, for each
  camera, the circle ``x``, ``y``, ``r`` of the ball image (section 12.6), with more truth.

Task V2-T3 adds the truth of other scene objects (club head, legs and shoes, a marked ball, a
background) as a plain JSON-ready dict under ``objects`` (``flopshot.synth.objects``).
``format_version`` increases only for a change that an older reader cannot read (shot record
format, section 10).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.fileio import json_text
from flopshot.storage.names import TRUTH_JSON
from flopshot.synth.camera import CAMERAS, CameraModel, SensorModel, StereoRig
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.projection import BallProjection
from flopshot.synth.render import RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.shot import FlashTruth, ShotTruth

FORMAT_TRUTH = "flopshot-truth"
TRUTH_FORMAT_VERSION = 1
GENERATOR = "flopshot-synth"

__all__ = [
    "FORMAT_TRUTH",
    "GENERATOR",
    "TRUTH_FORMAT_VERSION",
    "TRUTH_JSON",
    "camera_image_json",
    "check_json_ready",
    "geometry_json",
    "geometry_from_json",
    "read_truth",
    "rig_from_json",
    "rig_json",
    "truth_json",
    "truth_text",
]


def _vec(v: np.ndarray | Sequence[float]) -> list[float]:
    return [float(x) for x in np.asarray(v, dtype=np.float64).reshape(-1)]


def _mat(m: np.ndarray) -> list[list[float]]:
    """A rotation matrix as a list of 3 rows (vision-frames.md section 3.1)."""
    return [[float(x) for x in row] for row in np.asarray(m, dtype=np.float64).reshape(3, 3)]


def _num(v: float | None) -> float | None:
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def camera_image_json(p: BallProjection) -> dict[str, Any]:
    """The image of the ball in one camera.

    ``x``, ``y``, ``r``: the circle of the ball image, the names of ``ball_at_rest.cameras``
    of ``analysis.json`` and of the ball circle of ``annotations.json`` (the least-squares
    circle of the exact outline; without lens distortion the centre of the ellipse and
    sqrt(semi-major x semi-minor)). ``centre_x_px``, ``centre_y_px``: the image of the centre
    of the ball (with distortion): the reference of a centre error. The two are different for
    a ball away from the optical axis (vision-design.md section 9.6). ``ellipse``: the exact
    silhouette without distortion. A ball behind the camera gives null values.
    """
    e = p.ellipse
    return {
        "x": _num(p.outline_x_px),
        "y": _num(p.outline_y_px),
        "r": _num(p.outline_r_px),
        "centre_x_px": _num(p.x_px),
        "centre_y_px": _num(p.y_px),
        "ellipse": {
            "x_px": _num(e.x_px),
            "y_px": _num(e.y_px),
            "semi_major_px": _num(e.semi_major_px),
            "semi_minor_px": _num(e.semi_minor_px),
            "angle_deg": _num(e.angle_deg),
        },
        "depth_m": _num(p.depth_m),
        "range_m": _num(p.range_m),
        "visible": bool(p.visible),
    }


def _camera_model_json(m: CameraModel) -> dict[str, Any]:
    """The fields of ``CameraModel`` (vision-design.md section 6.5)."""
    return {
        "fx_px": float(m.fx_px),
        "fy_px": float(m.fy_px),
        "cx_px": float(m.cx_px),
        "cy_px": float(m.cy_px),
        "dist": [float(v) for v in m.dist],
        "width_px": int(m.width_px),
        "height_px": int(m.height_px),
    }


def _sensor_json(s: SensorModel) -> dict[str, Any]:
    return {
        "width_px": int(s.width_px),
        "height_px": int(s.height_px),
        "pixel_pitch_um": float(s.pixel_pitch_um),
        "full_well_e": float(s.full_well_e),
        "gain_dn_per_e": float(s.gain_dn_per_e),
        "read_noise_e": float(s.read_noise_e),
        "black_level_dn": float(s.black_level_dn),
        "bit_depth": int(s.bit_depth),
    }


def rig_json(rig: StereoRig) -> dict[str, Any]:
    """The camera rig: the names of the camera calibration (vision-design.md section 6.5)."""
    return {
        "cameras": {c: _camera_model_json(rig.model(c)) for c in CAMERAS},
        "R_unit_cam_b": _mat(rig.R_unit_cam_b),
        "t_unit_cam_b": _vec(rig.t_unit_cam_b),
        "baseline_m": float(np.linalg.norm(rig.t_unit_cam_b)),
        "sensors": {c: _sensor_json(rig.sensor(c)) for c in CAMERAS},
    }


def rig_from_json(data: Mapping[str, Any]) -> StereoRig:
    """The rig of ``rig_json`` (``truth.json`` ``rig``) again. The session player (task V2-T7)
    renders the frames that a session does not keep with it. ``KeyError``, ``TypeError`` or
    ``ValueError`` for a bad object."""
    cams = data["cameras"]
    sensors = data["sensors"]

    def model(d: Mapping[str, Any]) -> CameraModel:
        return CameraModel(
            fx_px=float(d["fx_px"]),
            fy_px=float(d["fy_px"]),
            cx_px=float(d["cx_px"]),
            cy_px=float(d["cy_px"]),
            dist=tuple(float(v) for v in d["dist"]),  # type: ignore[arg-type]
            width_px=int(d["width_px"]),
            height_px=int(d["height_px"]),
        )

    def sensor(d: Mapping[str, Any]) -> SensorModel:
        return SensorModel(
            width_px=int(d["width_px"]),
            height_px=int(d["height_px"]),
            pixel_pitch_um=float(d["pixel_pitch_um"]),
            full_well_e=float(d["full_well_e"]),
            gain_dn_per_e=float(d["gain_dn_per_e"]),
            read_noise_e=float(d["read_noise_e"]),
            black_level_dn=float(d["black_level_dn"]),
            bit_depth=int(d["bit_depth"]),
        )

    return StereoRig(
        camera_a=model(cams["a"]),
        camera_b=model(cams["b"]),
        R_unit_cam_b=np.asarray(data["R_unit_cam_b"], dtype=np.float64),
        t_unit_cam_b=np.asarray(data["t_unit_cam_b"], dtype=np.float64),
        sensor_a=sensor(sensors["a"]),
        sensor_b=sensor(sensors["b"]),
    )


def geometry_from_json(data: Mapping[str, Any]) -> SessionGeometry:
    """The geometry of ``geometry_json`` (``truth.json`` ``geometry``) again (task V2-T7)."""
    return SessionGeometry(
        np.asarray(data["R_unit_fixture"], dtype=np.float64),
        np.asarray(data["t_unit_fixture"], dtype=np.float64),
    )


def geometry_json(geometry: SessionGeometry) -> dict[str, Any]:
    """The position of the unit: the names of the session calibration (vision-design.md
    section 6.6, vision-frames.md sections 6.2 and 6.3)."""
    return {
        "R_unit_fixture": _mat(geometry.R_unit_fixture),
        "t_unit_fixture": _vec(geometry.t_unit_fixture),
        "distance_m": float(geometry.distance_m),
    }


def _flash_json(f: FlashTruth) -> dict[str, Any]:
    fl = f.flash
    return {
        "frame": int(fl.frame),
        FLASH_KEY: int(fl.flash),
        "start_us": int(fl.start_us),
        "t_us": float(fl.t_us),
        "width_us": int(fl.width_us),
        "at_rest": bool(f.at_rest),
        "in_contact": bool(f.in_contact),
        "p_unit_m": _vec(f.p_unit_m),
        "p_target_m": _vec(f.p_target_m),
        "v_unit_mps": _vec(f.v_unit_mps),
        "cameras": {c: camera_image_json(f.images[c]) for c in CAMERAS},
    }


def impact_json(shot: ShotSpec) -> float | None:
    """``times.impact_us``: the start of the contact phase; null for a shot without one (shot
    record format section 13.2)."""
    return float(shot.impact_us) if shot.contact_time_us > 0.0 else None


def _model_json(shot: ShotSpec) -> dict[str, Any]:
    flight_drag = 0.0 if shot.drag is None else float(shot.drag.k_per_m)
    return {
        "ball_radius_m": float(shot.ball_radius_m),
        "gravity_fixture_mps2": _vec(shot.gravity_fixture_mps2) if shot.gravity else None,
        "drag_k_per_m": flight_drag,
    }


def _scene_json(
    *,
    seed: int | None,
    strobe: Strobe | None,
    tee: bool,
    mat: bool,
    extra_names: Sequence[str],
    settings: RenderSettings | None,
    ball_name: str | None = None,
) -> dict[str, Any]:
    s = strobe or Strobe()
    r = settings or RenderSettings()
    return {
        "noise_seed": seed,
        "tee": bool(tee),
        "mat": bool(mat),
        "ball": ball_name or "ball",
        "extra": list(extra_names),
        "strobe": {
            "position_unit_m": _vec(s.position_unit_m),
            "e_per_us_at_ref": float(s.e_per_us_at_ref),
            "ref_distance_m": float(s.ref_distance_m),
        },
        "render": {
            "supersample": int(r.supersample),
            "blur_samples": int(r.blur_samples),
            "shading": r.shading,
        },
    }


def check_json_ready(value: Any, where: str) -> None:
    """``TypeError`` if ``value`` is not plain JSON (dict with text keys, list, text, number,
    true/false/null). The truth of other objects must be JSON-ready (task V2-T3)."""
    try:
        json.dumps(value, allow_nan=True)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{where} is not JSON-ready: {exc}") from exc


def truth_json(
    truth: ShotTruth,
    *,
    record: int,
    session_id: str,
    generator_version: str,
    seed: int | None,
    strobe: Strobe | None = None,
    tee: bool = True,
    mat: bool = True,
    extra_names: Sequence[str] = (),
    settings: RenderSettings | None = None,
    objects: Mapping[str, Any] | None = None,
    ball_name: str | None = None,
) -> dict[str, Any]:
    """The ``truth.json`` object of one record (shot record format, section 13).

    ``seed``: the seed of the noise of the two frames (None: no noise). ``objects``: the truth
    of other scene objects, object name to a JSON-ready dict (task V2-T3). ``ball_name``: the
    name of the ball object (None: ``"ball"``, the plain ball).
    """
    d = truth.data
    objs = dict(objects or {})
    for name, value in objs.items():
        if not isinstance(name, str):
            raise TypeError("the names of the objects must be text")
        check_json_ready(value, f"objects[{name!r}]")
    return {
        "format": FORMAT_TRUTH,
        "format_version": TRUTH_FORMAT_VERSION,
        "record": int(record),
        "session_id": session_id,
        "generator": {"name": GENERATOR, "version": generator_version},
        "shot": {
            "ball_speed_mps": float(d.ball_speed_mps),
            "vla_deg": float(d.vla_deg),
            "hla_deg": float(d.hla_deg),
            "club_speed_mps": _num(truth.shot.club_speed_mps),
            "spin_rate_rpm": float(d.spin_rate_rpm),
            "spin_axis_deg": _num(d.spin_axis_deg),
        },
        "launch": {
            "v_target_mps": _vec(truth.v_target_mps),
            "omega_target_radps": _vec(truth.omega_target_radps),
            "v_unit_mps": _vec(truth.geometry.dir_to_unit(truth.v_target_mps)),
        },
        "times": {
            "flash_us": [int(v) for v in truth.flash_us],
            "launch_us": float(truth.launch_us),
            "impact_us": impact_json(truth.shot),
        },
        "ball_at_rest": {
            "position_unit_m": _vec(truth.p0_unit_m),
            "position_fixture_m": _vec(truth.p0_fixture_m),
            "cameras": {c: camera_image_json(truth.at_rest_images[c]) for c in CAMERAS},
        },
        "geometry": geometry_json(truth.geometry),
        "rig": rig_json(truth.rig),
        "model": _model_json(truth.shot),
        "scene": _scene_json(
            seed=seed,
            strobe=strobe,
            tee=tee,
            mat=mat,
            extra_names=extra_names,
            settings=settings,
            ball_name=ball_name,
        ),
        "flashes": [_flash_json(f) for f in truth.flashes],
        "objects": objs,
    }


def truth_text(obj: Mapping[str, Any]) -> str:
    """The text of the file: the JSON style of the format files (indent 1, a line end at the
    end, a number that is not finite as null: shot record format, section 3)."""
    return json_text(obj)


def read_truth(record_dir: Any) -> dict[str, Any]:
    """The ``truth.json`` object of a record folder. Only the benchmark and the tests read it:
    the analysis never does (vision-design.md section 4.3). ``ValueError`` for a file of
    another format or of a later format version."""
    from pathlib import Path

    path = Path(record_dir) / TRUTH_JSON
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT_TRUTH:
        raise ValueError(f"{path}: not a {FORMAT_TRUTH} file")
    version = data.get("format_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError(f"{path}: bad format_version {version!r}")
    if version > TRUTH_FORMAT_VERSION:
        raise ValueError(f"{path}: format_version {version} cannot be read by this version")
    return data
