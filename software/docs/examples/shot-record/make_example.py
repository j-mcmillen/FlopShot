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


MPH = 0.44704   # 1 mph = 0.44704 m/s exactly (vision frames, section 10.1)


def shot_value(value, uncertainty, status, confidence, method) -> dict:
    """One value object of analysis.json (format section 12.3). Status "none": all null."""
    if status == "none":
        return {"value": None, "uncertainty": None, "status": "none", "confidence": None, "method": None}
    return {"value": value, "uncertainty": uncertainty, "status": status, "confidence": confidence,
            "method": method}


QUALITY_EXAMINED = ["one_camera", "few_ball_images", "club_overlap", "ball_not_found", "saturated",
                    "no_session_calibration", "unit_moved", "movement_not_known",
                    "calibration_scale_warning"]


def write_analysis(rec_dir: Path, session_id: str, app: dict, end_us: int, trigger_us: int,
                   flash_us: list[int]) -> None:
    """analysis.json and output.json (format section 12). INVENTED values: no analysis program
    made them, and they do not come from the example images or the example radar data."""
    started_us = end_us + 180_000            # the record is complete (created_utc of shot.json)
    done_us = started_us + 412_000           # the analysis took 412 ms
    shot = {
        "ball_speed_mps": shot_value(52.3, 0.25, "measured", 0.97, "two_cameras"),
        "vla_deg": shot_value(17.8, 0.2, "measured", 0.95, "two_cameras"),
        "hla_deg": shot_value(-1.6, 0.35, "measured", 0.9, "two_cameras"),
        "club_speed_mps": shot_value(38.1, 0.6, "measured", 0.85, "two_cameras"),
        "spin_rate_rpm": shot_value(7100, 1500, "estimated", 0.4, "model"),
        "spin_axis_deg": shot_value(None, None, "none", None, None),
    }
    analysis = {
        "format": "flopshot-analysis", "format_version": 1, "record": 1, "session_id": session_id,
        "run": 1, "origin": "live", "created_utc": ctrl_to_utc(done_us), "app": app,
        "analysis_version": "0.1.0", "detector": "classic",
        "calibration_id": "cam-2026-12-14-1", "session_calibration_id": "sess-2026-12-20-1",
        "result": "ok", "error": None,
        "cameras_used": ["a", "b"],
        "cameras": {
            "a": {"frames": [0], "ball_images": 3, "club_images": 1, "text": ""},
            "b": {"frames": [0], "ball_images": 3, "club_images": 1, "text": ""},
        },
        "times": {"flash_us": flash_us, "impact_us": trigger_us + 2650,
                  "impact_utc": ctrl_to_utc(trigger_us + 2650), "duration_ms": 412},
        "shot": shot,
        "radar": {
            "club_speed_mps": shot_value(37.5, 0.8, "measured", 0.8, "radar"),
            "ball_speed_mps": shot_value(51.6, 1.0, "measured", 0.75, "radar"),
        },
        "quality": {"examined": QUALITY_EXAMINED, "flags": [
            {"name": "movement_not_known", "camera": None, "keys": ["vla_deg", "hla_deg"], "value": None,
             "text": "The frames show no background. The movement check cannot tell if the unit moved."},
        ]},
        "_example": "INVENTED VALUES. No analysis program made this file.",
    }
    (rec_dir / "analysis.json").write_text(json.dumps(analysis, indent=1) + "\n", encoding="utf-8",
                                           newline="\n")

    # The OpenGolfSim output (format section 12.8): spin axis "none" -> 0.
    message = {"type": "shot", "unit": "imperial", "shot": {
        "ballSpeed": shot["ball_speed_mps"]["value"] / MPH,
        "verticalLaunchAngle": shot["vla_deg"]["value"],
        "horizontalLaunchAngle": shot["hla_deg"]["value"],
        "spinSpeed": float(shot["spin_rate_rpm"]["value"]),
        "totalSpin": float(shot["spin_rate_rpm"]["value"]),
        "spinAxis": 0.0,
    }}
    output = {
        "format": "flopshot-output", "format_version": 1, "record": 1, "session_id": session_id,
        "target": "opengolfsim", "analysis_file": "analysis.json", "analysis_run": 1,
        "decision": "sent", "reason": None,
        "replaced": [{"key": "spin_axis_deg", "status": "none", "field": "spinAxis", "sent": 0.0}],
        "host": "127.0.0.1", "port": 3111, "message": message,
        "sent_utc": ctrl_to_utc(done_us + 3_000), "outcome": "acknowledged",
        "response": {"status": 200, "message": "Shot received"}, "error": None,
        "created_utc": ctrl_to_utc(done_us + 41_000),
        "_example": "INVENTED VALUES. No output program made this file.",
    }
    (rec_dir / "output.json").write_text(json.dumps(output, indent=1) + "\n", encoding="utf-8",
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
