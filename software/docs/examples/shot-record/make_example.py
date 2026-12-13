#!/usr/bin/env python3
"""Make the example session of the shot record format (software/docs/shot-record-format.md).

All data is SYNTHETIC: the images and the radar data are generated here. They do
not come from a camera or a radar. The values agree with the format and with the
controller link (protocol version 2 plan), so that the readers and the tests can use them.

Run:  python3 make_example.py
Needs: numpy, Pillow.
"""

from __future__ import annotations

import base64
import json
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
SESSION = HERE / "2026-12-20_143005_example"
RNG = np.random.default_rng(20261220)

FS = 48000
CHUNK = 450
W, H = 1280, 800

# Clock relation: computer time (us since 1970, UTC) = controller time + OFFSET_US
START_UTC = datetime(2026, 12, 20, 19, 30, 5, 123456, tzinfo=timezone.utc)
CTRL_AT_START = 11_150_000   # the session starts 30 s before the shot
OFFSET_US = int(START_UTC.timestamp() * 1_000_000) - CTRL_AT_START


def utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def ctrl_to_utc(c_us: int) -> str:
    return utc(datetime.fromtimestamp((c_us + OFFSET_US) / 1_000_000, tz=timezone.utc))


def dump(obj) -> str:
    return json.dumps(obj, separators=(",", ":"))


def s24_b64(values: np.ndarray) -> str:
    v = values.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3]   # little-endian, low 3 bytes
    return base64.b64encode(v.tobytes()).decode("ascii")


def synthetic_image(camera: str, flash_x: list[int]) -> np.ndarray:
    """Dark frame with a club head (before impact) and ball images (after impact), as with strobe light."""
    y, x = np.mgrid[0:H, 0:W]
    img = 4.0 + 3.0 * (y / H)                                   # dark background with a small gradient
    ball_y = 430 if camera == "a" else 410
    for k, cx in enumerate(flash_x):
        if k == 0:                                              # first flash: club head near the ball
            img += 120.0 * ((np.abs(x - cx) < 30) & (np.abs(y - (ball_y + 25)) < 14))
        r2 = (x - cx - 60 * (k > 0)) ** 2 + (y - ball_y + 12 * k) ** 2
        img += 200.0 * np.exp(-r2 / (2 * 11.0 ** 2))            # ball, approximately 43 mm wide
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


# ---- analysis result (format section 12). INVENTED values: no analysis program made them. ----
# The confidences use the limits and the flag factors of the vision design (first values).
LIMITS = {  # key: (measured limit, estimated limit, relative to the value)
    "ball_speed_mps": (0.005, 0.03, True), "vla_deg": (0.25, 5.0, False), "hla_deg": (0.25, 5.0, False),
    "club_speed_mps": (0.015, 0.06, True), "spin_rate_rpm": (0.05, 0.50, True),
    "spin_axis_deg": (1.5, 10.0, False),
}
FLAG_KEYS = {  # format section 12.6
    "one_camera": ["ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps"],
    "club_overlap": ["ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps", "spin_rate_rpm",
                     "spin_axis_deg"],
    "movement_not_known": ["vla_deg", "hla_deg", "spin_axis_deg"],
    "level_not_confirmed": ["vla_deg", "hla_deg", "spin_axis_deg"],
}
FLAG_FACTORS = {  # flag: {key: factor of the confidence}
    "one_camera": {"ball_speed_mps": 0.8, "vla_deg": 0.8},
    "club_overlap": dict.fromkeys(FLAG_KEYS["club_overlap"], 0.9),
    "movement_not_known": dict.fromkeys(FLAG_KEYS["movement_not_known"], 0.95),
    "level_not_confirmed": dict.fromkeys(FLAG_KEYS["level_not_confirmed"], 0.95),
}
FLAG_TEXT = {
    "one_camera": "Only camera A gave the ball positions. The horizontal launch angle is not measured.",
    "club_overlap": "The club head covers the ball in camera B.",
    "movement_not_known": "The frames show no background. The movement check cannot tell if the unit moved.",
    "level_not_confirmed": "The fixture was on the mat. Nobody confirmed that the mat is level.",
}
# The names of vision-design.md section 10.1, in its sequence (task V4-T5 added the last five).
QUALITY_EXAMINED = ["ball_not_found", "one_camera", "no_camera_calibration", "few_ball_images",
                    "club_overlap", "saturated", "fit_rejected", "no_session_calibration", "unit_moved",
                    "movement_not_known", "calibration_scale_warning", "radar_disagrees",
                    "level_not_confirmed", "radius_contradiction", "launch_outside_window",
                    "mic_disagrees", "calibration_scale_not_known", "club_not_found"]
NONE_VALUE = {"value": None, "uncertainty": None, "status": "none", "confidence": None, "method": None}

# Nominal lens (vision design): focal length 4 mm / 3 um = 1333.3 px, centre of the 1280 x 800 image.
F_PX, CX, CY = 4.0 / 0.003, 639.5, 399.5
BALL_R_M = 0.042670 / 2


def confidence(key: str, value: float, sigma: float, flags: list[str]) -> float:
    """Vision design: c_u from the two limits, times the factors of the flags that are set."""
    m, e, relative = LIMITS[key]
    if relative:
        m, e = m * value, e * value
    c = 1.0 if sigma <= m else (1 - 0.5 * (sigma - m) / (e - m) if sigma <= e else 0.0)
    for f in flags:
        c *= FLAG_FACTORS.get(f, {}).get(key, 1.0)
    return round(c, 2)


def shot_value(key: str, value, sigma, status: str, method: str, flags: list[str]) -> dict:
    """One value object (format section 12.4)."""
    return {"value": value, "uncertainty": sigma, "status": status,
            "confidence": confidence(key, value, sigma, flags), "method": method}


def radar_value(value: float, sigma: float) -> dict:
    """A radar value: "measured" or "none", confidence null (format section 12.7)."""
    return {"value": value, "uncertainty": sigma, "status": "measured", "confidence": None, "method": "radar"}


def circle(x: float, y: float, z_m: float) -> dict:
    return {"x": x, "y": y, "r": round(F_PX * BALL_R_M / z_m, 1)}


def analysis_result(record: int, session_id: str, app: dict, created_utc: str, cams: dict,
                    cameras_used: list[str], times: dict, ball_at_rest: dict, shot: dict, radar: dict,
                    flags: dict[str, object]) -> dict:
    """``flags``: the name and the ``value`` of each flag that is set (vision design, 10.1)."""

    def diff(a: dict, b: dict):
        if a["status"] == "none" or b["status"] == "none":
            return None
        return round((a["value"] - b["value"]) / b["value"], 4)

    return {
        "format": "flopshot-analysis", "format_version": 1, "record": record, "session_id": session_id,
        "run": 1, "origin": "live", "created_utc": created_utc, "app": app,
        "analysis_version": "0.6.0", "settings_version": "0.8.0", "detector": "classic",
        "detector_version": "0.1.0",
        "calibration_id": "cam-5f1c2e7a9b3d4c60", "session_calibration_id": "sc-2026-12-20-1",
        "level_reference": "mat", "pointing_sigma_deg": 0.4,
        "result": "ok" if all(shot[k]["status"] == "measured" for k in ("ball_speed_mps", "vla_deg")) else "partial",
        "error": None, "cameras_used": cameras_used, "cameras": cams, "times": times,
        "ball_at_rest": ball_at_rest, "shot": shot, "radar": radar,
        "comparison": {"radar_ball_difference": diff(shot["ball_speed_mps"], radar["ball_speed_mps"]),
                       "radar_club_difference": diff(shot["club_speed_mps"], radar["club_speed_mps"])},
        "quality": {"examined": QUALITY_EXAMINED,
                    "flags": [{"name": f, "keys": FLAG_KEYS[f], "value": flags[f], "text": FLAG_TEXT[f]}
                              for f in QUALITY_EXAMINED if f in flags]},
    }


def two_camera_example(session_id: str, app: dict, end_us: int, trigger_us: int,
                       flash_us: list[int]) -> dict:
    flags = {"movement_not_known": "not_known", "level_not_confirmed": "mat"}
    launch_us = trigger_us + 2875        # between flash 0 (ball at rest) and flash 1 (ball moves)
    impact_us = launch_us - 225          # vision design: half the contact time
    z = 0.598                            # distance along the optical axis of camera A
    xa, ya = 600.0, 430.0                # the ball at rest in the example image of camera A
    shot = {
        "ball_speed_mps": shot_value("ball_speed_mps", 52.3, 0.20, "measured", "stereo", flags),
        "vla_deg": shot_value("vla_deg", 17.8, 0.20, "measured", "stereo", flags),
        "hla_deg": shot_value("hla_deg", -1.6, 0.62, "estimated", "stereo", flags),
        "club_speed_mps": shot_value("club_speed_mps", 38.1, 0.50, "measured", "stereo", flags),
        # The spin model gives an uncertainty of 30 % (MODEL_SIGMA_RATIO).
        "spin_rate_rpm": shot_value("spin_rate_rpm", 7100, 2130, "estimated", "model", flags),
        "spin_axis_deg": NONE_VALUE,
    }
    result = analysis_result(
        1, session_id, app, ctrl_to_utc(end_us + 180_000 + 412_000),
        {"a": {"frames": [0], "ball_images": 3, "club_images": 1, "text": ""},
         "b": {"frames": [0], "ball_images": 3, "club_images": 1, "text": ""}},
        ["a", "b"],
        {"flash_us": flash_us, "launch_us": launch_us, "impact_us": impact_us,
         "impact_utc": ctrl_to_utc(impact_us), "mic_difference_us": None, "duration_ms": 412},
        {"position_unit_m": [round((xa - CX) / F_PX * z, 4), round((ya - CY) / F_PX * z, 4), z],
         "position_fixture_m": [0.004, -0.003, 0.0215], "uncertainty_m": 0.0008, "status": "measured",
         "method": "stereo", "cameras": {"a": circle(xa, ya, z), "b": circle(640.0, 410.0, 0.606)}},
        shot,
        {"club_speed_mps": radar_value(37.5, 0.8), "ball_speed_mps": radar_value(51.6, 0.9)},
        flags)
    result["_example"] = "INVENTED VALUES. No analysis program made this file."
    return result


def write_analysis(rec_dir: Path, session_id: str, app: dict, end_us: int, trigger_us: int,
                   flash_us: list[int]) -> None:
    result = two_camera_example(session_id, app, end_us, trigger_us, flash_us)
    (rec_dir / "analysis.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8",
                                           newline="\n")


def main() -> None:
    if SESSION.exists():
        shutil.rmtree(SESSION)
    rec_dir = SESSION / "records" / "0001_shot"
    rec_dir.mkdir(parents=True)
    (SESSION / "orphans").mkdir()
    (SESSION / "orphans" / ".gitkeep").write_text("", newline="\n")

    session_id = str(uuid.UUID(int=int(RNG.integers(0, 2**63)) << 64 | int(RNG.integers(0, 2**63)), version=4))
    boot_id = int(RNG.integers(0, 2**32))
    hello = {"t": "hello", "fw": "0.4.0", "proto": 2, "now_us": CTRL_AT_START + 2_000, "boot": boot_id,
             "ring_s": 16}
    app = {"version": "0.1.0", "commit": None}
    cam_ids = {
        "a": {"name": "U20CAM-9281M", "path": "USB#VID_0000&PID_0000#example-a", "serial": None},
        "b": {"name": "U20CAM-9281M", "path": "USB#VID_0000&PID_0000#example-b", "serial": None},
    }
    settings_ctrl = {
        "flash_count": 3, "flash_width_us": 12, "flash_period_us": 1500, "flash_delay_us": 200,
        "camera_sync": "strobe", "camera_delay_us": 2000, "shutter_timeout_us": 20000,
        "shutter_open_level": 0, "trigger_high_us": 1000, "radar_enable": 1, "radar_threshold": 6.0,
        "radar_blocks": 3, "mic_enable": 1, "mic_wait_ms": 50, "radar_pre_ms": 50, "radar_post_ms": 100,
        "lockout_ms": 500, "auto_limit_s": 3600,
    }
    settings_cam = {"mode": "trigger", "width": W, "height": H, "format": "example", "exposure": None, "gain": None}

    # ---- the shot, in controller time ----
    trigger_us = 41_203_311
    radar_us = trigger_us
    camera_us = trigger_us + 31
    open_a, open_b = camera_us + 1840, camera_us + 1852
    flash_first = max(open_a, open_b) + 200 + 37
    flash_us = [flash_first + k * 1500 for k in range(3)]
    close_a, close_b = flash_us[-1] + 900, flash_us[-1] + 912
    mic_us = trigger_us + 6420
    first_us = trigger_us - 50_000
    n = int(0.150 * FS)

    t = np.arange(n) / FS
    noise = RNG.normal(0, 900, size=(n, 2))
    club = np.where((t > 0.035) & (t < 0.0515), 1.0, 0.0)          # club approaches: Doppler near 6 kHz
    ball = np.where(t > 0.0565, np.exp(-(t - 0.0565) / 0.04), 0.0)  # ball leaves: Doppler near 11 kHz
    phase_c, phase_b = 2 * np.pi * 6000 * t, 2 * np.pi * 11000 * t
    q = noise[:, 0] + 60000 * club * np.cos(phase_c) + 90000 * ball * np.cos(phase_b)
    i = noise[:, 1] + 60000 * club * np.sin(phase_c) + 90000 * ball * np.sin(phase_b)
    radar = np.stack([q, i], axis=1)
    radar = np.clip(np.rint(radar), -8388608, 8388607).astype("<i4")
    chunks = (n + CHUNK - 1) // CHUNK

    det_first_us = first_us
    blocks = n // 240
    det = []
    for b in range(blocks):
        seg = radar[b * 240:(b + 1) * 240].astype(np.float64)
        det.append(round(float((seg ** 2).sum(axis=1).mean() / (2 * 900.0 ** 2)), 2))

    def shutter(open_us, close_us):
        return {"open_us": open_us, "close_us": close_us, "edges": 2, "edge_us": [open_us, close_us], "edge_level": [0, 1]}

    shot_rec = {
        "t": "shot", "id": 1, "trigger": "radar", "trigger_us": trigger_us, "radar_us": radar_us, "mic_us": mic_us,
        "camera_us": camera_us, "shutter_a": shutter(open_a, close_a), "shutter_b": shutter(open_b, close_b),
        "flash_us": flash_us, "flash_error": None,
        "flash": {"count": 3, "width_us": 12, "period_us": 1500, "delay_us": 200},
        "camera_sync": "strobe", "camera_delay_us": 2000, "trigger_high_us": 1000, "shutter_open_level": 0,
        "bank_mv": 14980, "bank_t_us": trigger_us - 61_000,
        "flags": {"flashes_in_exposure": True, "shutter_timeout": False, "shutter_a_seen": True, "shutter_b_seen": True,
                  "mic_seen": True, "aborted": False, "radar_ok": True},
        "ignored_triggers": 0,
        "radar": {"fs": FS, "first_us": first_us, "n": n, "missing": 0, "chunks": chunks, "det_chunks": 1},
        "settings": settings_ctrl,
        "camera_trigger_us": [camera_us],
        "frame_flash_us": [flash_us],
    }
    lines = [dump(shot_rec)]
    for k in range(chunks):
        a, b = k * CHUNK, min(n, (k + 1) * CHUNK)
        lines.append(dump({"t": "radar", "id": 1, "seq": k, "of": chunks, "fs": FS,
                           "first_us": first_us + round(a * 1_000_000 / FS), "n": b - a, "fmt": "s24le_b64",
                           "q": s24_b64(radar[a:b, 0]), "i": s24_b64(radar[a:b, 1])}))
    lines.append(dump({"t": "shot_det", "id": 1, "seq": 0, "of": 1, "first_us": det_first_us,
                       "v": [min(v, 9999.99) for v in det]}))
    end_us = trigger_us + 470_000
    lines.append(dump({"t": "shot_end", "id": 1, "chunks": chunks, "det_chunks": 1}))
    (rec_dir / "link.txt").write_text("".join("@" + ln + "\n" for ln in lines), encoding="utf-8",
                                      newline="\n")
    np.save(rec_dir / "radar.npy", radar)

    # ---- images ----
    for cam, xs in (("a", [600, 680, 760]), ("b", [640, 715, 790])):
        Image.fromarray(synthetic_image(cam, xs), mode="L").save(rec_dir / f"cam_{cam}_0.png", optimize=True)

    received_utc = ctrl_to_utc(end_us)
    clock = {"offset_us": OFFSET_US, "rtt_us": 1400, "measured_utc": ctrl_to_utc(trigger_us - 3_200_000)}

    def cam_block(cam, delay_ms):
        frame = {"frame": 0, "status": "ok", "file": f"cam_{cam}_0.png", "width": W, "height": H,
                 "encoding": "png-gray8", "trigger_us": camera_us, "trigger_utc": ctrl_to_utc(camera_us),
                 "flash_us": flash_us, "frame_utc": ctrl_to_utc(camera_us + int(delay_ms * 1000)),
                 "frame_delay_ms": delay_ms, "error": None}
        return {"status": "ok", "device": cam_ids[cam], "frames": [frame], "error": None}

    checks = {"version": 1, "verdict": "pass", "results": [
        {"name": "frame_a", "pass": True, "required": True, "value": None, "text": "Camera A gave a frame."},
        {"name": "frame_b", "pass": True, "required": True, "value": None, "text": "Camera B gave a frame."},
        {"name": "flash_count", "pass": True, "required": True, "value": 3, "text": "3 flashes of 3."},
        {"name": "flashes_in_exposure", "pass": True, "required": True, "value": None, "text": "All flashes were in the exposure of the two cameras."},
        {"name": "radar_data", "pass": True, "required": True, "value": chunks, "text": f"{chunks} of {chunks} radar records."},
        {"name": "trigger_source", "pass": True, "required": False, "value": "radar", "text": "The radar started the shot."},
        {"name": "ball_seen_a", "pass": True, "required": False, "value": 3, "text": "3 bright objects in camera A."},
        {"name": "ball_seen_b", "pass": True, "required": False, "value": 3, "text": "3 bright objects in camera B."},
    ]}

    shot_json = {
        "format": "flopshot-record", "format_version": 1, "kind": "shot", "record": 1, "session_id": session_id,
        "created_utc": ctrl_to_utc(end_us + 180_000), "app": app,
        "controller": {"fw": hello["fw"], "proto": hello["proto"], "boot": 1, "boot_id": boot_id,
                       "shot_id": 1},
        "trigger": "radar", "clock": clock,
        "pc_times": {"record_received_utc": received_utc, "camera_trigger_utc": ctrl_to_utc(camera_us)},
        "controller_record": shot_rec,
        "settings": {"controller": settings_ctrl, "cameras": {"a": settings_cam, "b": settings_cam}},
        "cameras": {"a": cam_block("a", 38.4), "b": cam_block("b", 41.9)},
        "radar": {"status": "ok", "file": "radar.npy", "fs": FS, "first_us": first_us, "n": n, "missing": 0,
                  "chunks_expected": chunks, "chunks_received": chunks, "det_first_us": det_first_us, "det": det},
        "checks": checks,
        "_example": "SYNTHETIC DATA. Not from a camera or a radar.",
    }
    (rec_dir / "shot.json").write_text(json.dumps(shot_json, indent=1) + "\n", encoding="utf-8",
                                       newline="\n")

    cap = ctrl_to_utc(end_us + 170_000)
    labels = {"format": "flopshot-labels", "format_version": 1, "club": "7i", "ball": "normal", "player": "Justin",
              "reports": {"false_trigger": False, "bad_capture": False}, "note": "",
              "history": [{"utc": cap, "field": f, "old": None, "new": v, "source": "capture"}
                          for f, v in (("club", "7i"), ("ball", "normal"), ("player", "Justin"))]}
    (rec_dir / "labels.json").write_text(json.dumps(labels, indent=1) + "\n", encoding="utf-8",
                                         newline="\n")

    write_analysis(rec_dir, session_id, app, end_us, trigger_us, flash_us)

    session = {
        "format": "flopshot-session", "format_version": 1, "session_id": session_id, "name": "example",
        "start_utc": utc(START_UTC), "end_utc": utc(START_UTC + timedelta(minutes=2)), "computer": "CAPTURE-PC",
        "app": app, "controller": hello, "cameras": cam_ids, "players": ["Justin"],
        "notes": {"location": "Garage bay", "light": "LED ceiling lights", "setup": "Unit 0.6 m from the ball",
                  "text": "SYNTHETIC EXAMPLE"},
        "counts": {"shots": 1, "missed": 0, "pass": 1, "fail": 0, "false_trigger": 0, "bad_capture": 0,
                   "restarts": 0},
    }
    (SESSION / "session.json").write_text(json.dumps(session, indent=1) + "\n", encoding="utf-8",
                                          newline="\n")

    ready = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
    events = [
        {"utc": utc(START_UTC), "type": "session_start"},
        {"utc": utc(START_UTC), "type": "controller", "event": "connect", "boot": 1, "hello": hello},
        {"utc": ctrl_to_utc(trigger_us - 20_000_000), "type": "state", "record": ready},
        {"utc": shot_json["created_utc"], "type": "record", "record": 1, "kind": "shot", "verdict": "pass"},
        {"utc": utc(START_UTC + timedelta(minutes=2)), "type": "session_end"},
    ]
    (SESSION / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8",
                                          newline="\n")

    # link.log: time, direction (< received, > sent), line. Section 6.3 of the format.
    t_clock = trigger_us - 3_200_000
    t_ready = trigger_us - 20_000_000
    ack_clock = {"t": "ack", "req": 2, "cmd": "clock", "ok": True, "text": "", "now_us": t_clock + 700}
    ack_ready = {"t": "ack", "req": 1, "cmd": "ready", "ok": True, "text": "Normal arm for 300 s."}
    log = [
        (utc(START_UTC), "<", "@" + dump(hello)),
        (ctrl_to_utc(t_ready), ">", "@1 ready 300"),
        (ctrl_to_utc(t_ready + 9_000), "<", "@" + dump(ready)),
        (ctrl_to_utc(t_ready + 9_500), "<", "@" + dump(ack_ready)),
        (ctrl_to_utc(t_clock), ">", "@2 clock"),
        (ctrl_to_utc(t_clock + 1_400), "<", "@" + dump(ack_clock)),
    ]
    log += [(received_utc, "<", "@" + ln) for ln in lines]
    (SESSION / "link.log").write_text("".join(f"{t}\t{d}\t{ln}\n" for t, d, ln in log),
                                      encoding="utf-8", newline="\n")

    total = sum(p.stat().st_size for p in SESSION.rglob("*") if p.is_file())
    print(f"wrote {SESSION.name}: {total / 1024:.0f} KiB")


if __name__ == "__main__":
    main()
