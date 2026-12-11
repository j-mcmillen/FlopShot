"""The records of the simulated controller: shot records and the radar and detector chunks.

Pure functions: they make the JSON objects and send nothing. NOT THE FIRMWARE: the values
follow controller-link.md and make_example.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from flopshot.link.protocol import encode_s24le_b64
from flopshot.sim.radar import BLOCK, FS, SyntheticRadar, sample_index, sample_us

CHUNK = 450  # radar samples for each record (section 4.4)
DET_CHUNK = 200  # detector values for each record (section 7.7)
CAMERA_DELAY_US = 31  # trigger to camera trigger
SHUTTER_OPEN_US = (1840, 1852)  # camera trigger to the open edge of camera A and B
SHUTTER_CLOSE_AFTER_US = 900  # last flash to the close edge


@dataclass
class ShotRun:
    """A shot from the trigger to the records."""

    id: int
    trigger: str
    trigger_us: int
    radar_us: int | None
    mic_us: int | None
    send_at_us: int
    settings: dict[str, Any]
    bank_mv: int
    gate: str | None = None  # protocol 3: "open" if the ball gate opened this shot
    proto: int = 2
    #: The session player (task V2-T7): the played record (``flopshot.sim.play.PlayedShot``).
    played: Any = None


def radar_record(
    t: str, key: str, number: int, seq: int, of: int, first_index: int, data: np.ndarray
) -> dict[str, Any]:
    """A ``radar`` (key ``id``) or ``dump_radar`` (key ``dump``) record."""
    return {
        "t": t,
        key: number,
        "seq": seq,
        "of": of,
        "fs": FS,
        "first_us": sample_us(first_index),
        "n": len(data),
        "fmt": "s24le_b64",
        "q": encode_s24le_b64(data[:, 0]),
        "i": encode_s24le_b64(data[:, 1]),
    }


def det_record(
    t: str, key: str, number: int, seq: int, of: int, first_block: int, values: list[float]
) -> dict[str, Any]:
    """A ``shot_det`` (key ``id``) or ``dump_det`` (key ``dump``) record."""
    return {
        "t": t,
        key: number,
        "seq": seq,
        "of": of,
        "first_us": sample_us(first_block * BLOCK),
        "v": values,
    }


def shot_records(
    run: ShotRun,
    radar: SyntheticRadar,
    *,
    now_us: int,
    aborted: bool,
    cameras: bool,
    ignored_triggers: int,
) -> list[dict[str, Any]]:
    """The records of one shot: ``shot``, ``radar``, ``shot_det``, ``shot_end``."""
    s = run.settings
    now = now_us
    trig_idx = sample_index(run.trigger_us)
    first_idx = max(0, trig_idx - int(s["radar_pre_ms"]) * FS // 1000)
    end_idx = trig_idx + int(s["radar_post_ms"]) * FS // 1000
    if aborted:
        end_idx = min(end_idx, sample_index(now))
    n = max(0, end_idx - first_idx)
    data = radar.samples(first_idx, n)
    chunks = math.ceil(n / CHUNK)
    b0 = -(-first_idx // BLOCK)
    n_det = max(0, end_idx // BLOCK - b0)
    det = radar.detector(b0, n_det)
    det_chunks = math.ceil(n_det / DET_CHUNK)

    count, width = int(s["flash_count"]), int(s["flash_width_us"])
    period, level = int(s["flash_period_us"]), int(s["shutter_open_level"])
    camera_us = run.trigger_us + CAMERA_DELAY_US
    flash_error: str | None = None
    shutter_timeout = False
    if cameras:
        open_a, open_b = camera_us + SHUTTER_OPEN_US[0], camera_us + SHUTTER_OPEN_US[1]
    else:
        open_a = open_b = None
    if s["camera_sync"] == "strobe":
        if open_a is None or open_b is None:
            shutter_timeout = True
            first_flash = None
            flash_error = "The two shutters did not open within shutter_timeout_us."
        else:
            first_flash = max(open_a, open_b) + int(s["flash_delay_us"]) + 37
    else:
        first_flash = camera_us + int(s["camera_delay_us"])
    flash_us = [] if first_flash is None else [first_flash + k * period for k in range(count)]
    if aborted:
        flash_us = [f for f in flash_us if f <= now]
        if not flash_us and flash_error is None:
            flash_error = "The command 'stop' ended the shot before the flashes."
    end_ref = (flash_us[-1] if flash_us else camera_us + 2000) + SHUTTER_CLOSE_AFTER_US

    def shutter(open_us: int | None, delta: int) -> dict[str, Any]:
        if open_us is None:
            return {
                "open_us": None,
                "close_us": None,
                "edges": 0,
                "edge_us": [],
                "edge_level": [],
            }
        close_us = end_ref + delta
        return {
            "open_us": open_us,
            "close_us": close_us,
            "edges": 2,
            "edge_us": [open_us, close_us],
            "edge_level": [level, 1 - level],
        }

    sh_a, sh_b = shutter(open_a, 0), shutter(open_b, 12)
    in_exposure = bool(flash_us) and all(
        sh["open_us"] is not None and sh["open_us"] <= f and f + width <= sh["close_us"]
        for sh in (sh_a, sh_b)
        for f in flash_us
    )
    out: list[dict[str, Any]] = []
    record: dict[str, Any] = {
        "t": "shot",
        "id": run.id,
        "trigger": run.trigger,
        "trigger_us": run.trigger_us,
        "radar_us": run.radar_us,
        "mic_us": run.mic_us,
        "camera_us": camera_us,
        "shutter_a": sh_a,
        "shutter_b": sh_b,
        "flash_us": flash_us,
        "flash_error": flash_error,
        "flash": {
            "count": count,
            "width_us": width,
            "period_us": period,
            "delay_us": int(s["flash_delay_us"]),
        },
        "camera_sync": s["camera_sync"],
        "camera_delay_us": int(s["camera_delay_us"]),
        "trigger_high_us": int(s["trigger_high_us"]),
        "shutter_open_level": level,
        "bank_mv": run.bank_mv,
        "bank_t_us": run.trigger_us - run.trigger_us % 200_000,
        "flags": {
            "flashes_in_exposure": in_exposure,
            "shutter_timeout": shutter_timeout,
            "shutter_a_seen": open_a is not None,
            "shutter_b_seen": open_b is not None,
            "mic_seen": run.mic_us is not None,
            "aborted": aborted,
            "radar_ok": n > 0,
        },
        "ignored_triggers": ignored_triggers,
        "radar": {
            "fs": FS,
            "first_us": sample_us(first_idx) if n else None,
            "n": n,
            "missing": 0,
            "chunks": chunks,
            "det_chunks": det_chunks,
        },
        "settings": dict(s),
        "camera_trigger_us": [camera_us],
        "frame_flash_us": [flash_us],
    }
    if run.proto >= 3:
        record["gate"] = run.gate
    if run.proto >= 4:
        # Controller link 9: the simulator has no strobe and no flash disturbance, so no
        # microphone edge is blanked.
        record["mic_blank_us"] = None
        record["mic_blanked"] = 0
    out.append(record)
    for k in range(chunks):
        a, b = k * CHUNK, min(n, (k + 1) * CHUNK)
        out.append(radar_record("radar", "id", run.id, k, chunks, first_idx + a, data[a:b]))
    for k in range(det_chunks):
        a = k * DET_CHUNK
        out.append(
            det_record("shot_det", "id", run.id, k, det_chunks, b0 + a, det[a : a + DET_CHUNK])
        )
    out.append({"t": "shot_end", "id": run.id, "chunks": chunks, "det_chunks": det_chunks})
    return out
