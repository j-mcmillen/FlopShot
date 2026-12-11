"""The records of the simulated controller: shot records and the radar and detector chunks.

Pure functions: they make the JSON objects and send nothing. NOT THE FIRMWARE: the values
follow controller-link.md and make_example.py.

A ``stop`` or a ``disarm`` during a shot (issue #167) follows the source of firmware 0.6.0
(``software/firmware/main/shot.c`` ``run_shot``, ``stop_now``, ``shot_on_disarm`` and the task
loop; ``strobe.c`` ``strobe_disarm``, ``strobe_flash`` and ``transmit_locked``):

- The flash sequence is one RMT transmission. ``strobe_flash`` holds the strobe mutex from
  its start to its end, and ``strobe_disarm`` waits for the mutex. Thus a ``stop`` or a
  ``disarm`` that arrives after the start of the first flash does not cut the flashes: all
  flashes of the sequence fire, and the disarm comes after the last flash.
- Before the first flash: no flash fires. After a ``disarm`` the shot task still calls
  ``strobe_flash``, which refuses with "The strobe is not armed." (``flash_error``). A
  ``stop`` ends the wait for the flash time (``wait_until_us``) before the flash, so
  ``flash_error`` stays null, except in the busy wait of the last ``SPIN_US`` before the
  flash, which does not see the ``stop``: then ``strobe_flash`` refuses as after a
  ``disarm``. (The real busy wait starts 2 ms to 3 ms before the flash; the model uses
  ``SPIN_US``.)
- A ``stop`` ends the collection of the shot (``COLLECT``) at once (``aborted`` true): the
  record has the shutter edges, the microphone edge and the radar blocks that arrived before
  the end, and the radar window keeps its length with the samples that did not arrive as
  ``missing`` (zero values, ``radar_ring.c`` ``rring_copy_window``). A ``stop`` during the
  sequence acts at the end of the sequence. The record comes, then ``state`` idle.
- ``run_shot`` does not look at a ``disarm``: the collection is complete, ``aborted`` is
  false, the record comes at its usual time, and then the sequencer goes to IDLE (no
  lock-out).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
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
#: Firmware shot.c ``SPIN_US``: the last part of the wait for the first flash is a busy wait
#: that does not see a ``stop``.
SPIN_US = 2000
#: Firmware strobe.c ``TAIL_US``: the low tail after the last pulse of a flash sequence.
TAIL_US = 1
#: Firmware strobe.c ``check_armed_locked``: ``strobe_flash`` after a disarm.
NOT_ARMED = "The strobe is not armed."


@dataclass(frozen=True, slots=True)
class Halt:
    """A ``stop`` or a ``disarm`` during a shot (controller times, us).

    ``disarm_us``: the first ``stop`` or ``disarm``: the strobe is disarmed from this time.
    ``stop_us``: the time of a ``stop`` (the collection of the shot ends), or None if only a
    ``disarm`` came."""

    disarm_us: int
    stop_us: int | None = None

    def then(self, kind: str, at_us: int) -> Halt:
        """This halt and one more ``stop`` or ``disarm`` at ``at_us``."""
        if kind == "stop" and self.stop_us is None:
            return Halt(self.disarm_us, at_us)
        return self


def add_halt(halt: Halt | None, kind: str, at_us: int) -> Halt:
    """``halt`` and a ``stop`` or ``disarm`` (``kind``) at ``at_us``."""
    if kind not in ("stop", "disarm"):
        raise ValueError("kind must be 'stop' or 'disarm'")
    if halt is None:
        return Halt(at_us, at_us if kind == "stop" else None)
    return halt.then(kind, at_us)


@dataclass(frozen=True, slots=True)
class FlashFate:
    """What a halt does to the planned flashes of a shot (see the module text)."""

    #: True: all planned flashes fire. False: none fires.
    fired: bool
    #: ``flash_error`` when no flash fires (None: null).
    error: str | None
    #: The end of the collection after a ``stop`` (None: the collection is complete).
    cut_us: int | None


def flash_fate(planned: Sequence[int], width_us: int, halt: Halt | None) -> FlashFate:
    """The firmware result of ``halt`` for the planned flash times ``planned``."""
    if halt is None:
        return FlashFate(True, None, None)
    seq_end: int | None = None
    if not planned:
        fired, error = True, None
    elif halt.disarm_us >= planned[0]:
        # The sequence started: strobe_disarm() waits for its end (strobe.c).
        fired, error = True, None
        seq_end = int(planned[-1]) + int(width_us) + TAIL_US
    else:
        # shot.c wait_until_us(): a stop before the busy wait ends the wait, so
        # strobe_flash() is not called. Else strobe_flash() refuses (the strobe is disarmed).
        called = halt.stop_us is None or halt.stop_us >= int(planned[0]) - SPIN_US
        fired, error = False, (NOT_ARMED if called else None)
    cut: int | None = None
    if halt.stop_us is not None:
        cut = halt.stop_us if seq_end is None else max(halt.stop_us, seq_end)
    return FlashFate(fired, error, cut)


def cut_shutter(sh: dict[str, Any], cut_us: int) -> dict[str, Any]:
    """A ``shutter_a`` or ``shutter_b`` object with only the edges up to ``cut_us``."""
    pairs = [
        (t, lv)
        for t, lv in zip(sh.get("edge_us") or [], sh.get("edge_level") or [], strict=False)
        if t <= cut_us
    ]

    def keep(v: Any) -> Any:
        return v if v is not None and v <= cut_us else None

    return {
        "open_us": keep(sh.get("open_us")),
        "close_us": keep(sh.get("close_us")),
        "edges": len(pairs),
        "edge_us": [t for t, _ in pairs],
        "edge_level": [lv for _, lv in pairs],
    }


def in_exposure(flash_us: Sequence[int], width_us: int, shutters: Sequence[dict[str, Any]]) -> bool:
    """The flag ``flashes_in_exposure`` (firmware shot_logic.c
    ``shot_flashes_in_exposure``)."""
    if not flash_us:
        return False
    for sh in shutters:
        o, c = sh.get("open_us"), sh.get("close_us")
        if o is None or c is None:
            return False
        if any(f < o or f + width_us > c for f in flash_us):
            return False
    return True


def available_index(cut_us: int) -> int:
    """The first radar sample that did not arrive at ``cut_us``: the ring of the firmware
    has whole detector blocks only."""
    return sample_index(cut_us) // BLOCK * BLOCK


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
    #: A ``stop`` or ``disarm`` during the shot (issue #167), else None.
    halt: Halt | None = None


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


@dataclass(frozen=True, slots=True)
class FlashPlan:
    """The camera trigger, the shutter open edges and the planned flashes of a shot."""

    camera_us: int
    open_a: int | None
    open_b: int | None
    flash_us: tuple[int, ...]
    error: str | None
    shutter_timeout: bool


def plan_flashes(run: ShotRun, *, cameras: bool) -> FlashPlan:
    """The flashes of a shot without a halt (the model of this simulator)."""
    s = run.settings
    count, period = int(s["flash_count"]), int(s["flash_period_us"])
    camera_us = run.trigger_us + CAMERA_DELAY_US
    error: str | None = None
    timeout = False
    if cameras:
        open_a: int | None = camera_us + SHUTTER_OPEN_US[0]
        open_b: int | None = camera_us + SHUTTER_OPEN_US[1]
    else:
        open_a = open_b = None
    if s["camera_sync"] == "strobe":
        if open_a is None or open_b is None:
            timeout = True
            first_flash = None
            error = "The two shutters did not open within shutter_timeout_us."
        else:
            first_flash = max(open_a, open_b) + int(s["flash_delay_us"]) + 37
    else:
        first_flash = camera_us + int(s["camera_delay_us"])
    flashes = () if first_flash is None else tuple(first_flash + k * period for k in range(count))
    return FlashPlan(camera_us, open_a, open_b, flashes, error, timeout)


def shot_records(
    run: ShotRun,
    radar: SyntheticRadar,
    *,
    now_us: int,
    aborted: bool,
    cameras: bool,
    ignored_triggers: int,
) -> list[dict[str, Any]]:
    """The records of one shot: ``shot``, ``radar``, ``shot_det``, ``shot_end``.

    ``run.halt``: a ``stop`` or ``disarm`` during the shot (the module text). ``aborted``: the
    flag of the record (true after a ``stop``). ``aborted`` without ``run.halt``: a ``stop``
    at ``now_us``."""
    s = run.settings
    if aborted and run.halt is None:
        run.halt = Halt(int(now_us), int(now_us))
    plan = plan_flashes(run, cameras=cameras)
    count, width = int(s["flash_count"]), int(s["flash_width_us"])
    period, level = int(s["flash_period_us"]), int(s["shutter_open_level"])
    camera_us, open_a, open_b = plan.camera_us, plan.open_a, plan.open_b
    flash_error, shutter_timeout = plan.error, plan.shutter_timeout
    fate = flash_fate(plan.flash_us, width, run.halt)
    cut = fate.cut_us
    flash_us = list(plan.flash_us) if fate.fired else []
    if not fate.fired:
        flash_error = fate.error
    stop_us = None if run.halt is None else run.halt.stop_us
    if (
        shutter_timeout
        and stop_us is not None
        and stop_us < camera_us + int(s["shutter_timeout_us"])
    ):
        # shot.c: wait_all() ends at the stop: no time-out, no flash_error.
        shutter_timeout, flash_error = False, None

    trig_idx = sample_index(run.trigger_us)
    first_idx = max(0, trig_idx - int(s["radar_pre_ms"]) * FS // 1000)
    end_idx = trig_idx + int(s["radar_post_ms"]) * FS // 1000
    n = max(0, end_idx - first_idx)
    data = radar.samples(first_idx, n)
    missing = 0
    last_idx = end_idx
    if cut is not None:
        # The window keeps its length; the samples that did not arrive are 0 and missing.
        last_idx = min(end_idx, available_index(cut))
        got = max(0, min(n, last_idx - first_idx))
        if got < n:
            data = np.array(data, copy=True)
            data[got:] = 0
            missing = n - got
    chunks = math.ceil(n / CHUNK)
    b0 = -(-first_idx // BLOCK)
    n_det = max(0, last_idx // BLOCK - b0)
    det = radar.detector(b0, n_det)
    det_chunks = math.ceil(n_det / DET_CHUNK)
    mic_us = run.mic_us
    if cut is not None and run.trigger == "radar" and mic_us is not None and mic_us > cut:
        mic_us = None  # COLLECT ended before the microphone edge
    # The exposure of the model ends after the planned flashes, also when they did not fire
    # (the camera does not know about the flashes).
    planned = plan.flash_us
    end_ref = (planned[-1] if planned else camera_us + 2000) + SHUTTER_CLOSE_AFTER_US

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
    if cut is not None:
        sh_a, sh_b = cut_shutter(sh_a, cut), cut_shutter(sh_b, cut)
    flags_in_exposure = in_exposure(flash_us, width, (sh_a, sh_b))
    out: list[dict[str, Any]] = []
    record: dict[str, Any] = {
        "t": "shot",
        "id": run.id,
        "trigger": run.trigger,
        "trigger_us": run.trigger_us,
        "radar_us": run.radar_us,
        "mic_us": mic_us,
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
            "flashes_in_exposure": flags_in_exposure,
            "shutter_timeout": shutter_timeout,
            "shutter_a_seen": open_a is not None,
            "shutter_b_seen": open_b is not None,
            "mic_seen": mic_us is not None,
            "aborted": aborted,
            "radar_ok": n > 0,
        },
        "ignored_triggers": ignored_triggers,
        "radar": {
            "fs": FS,
            "first_us": sample_us(first_idx) if n else None,
            "n": n,
            "missing": missing,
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
