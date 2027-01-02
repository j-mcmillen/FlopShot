"""The records of the simulated controller: shot records and the radar and detector chunks.

Pure functions: they make the JSON objects and send nothing. NOT THE FIRMWARE: the values
follow controller-link.md and make_example.py.

A halt during a shot (issue #167): a ``stop``, a ``disarm``, a fault of the strobe monitor or
the end of the arm time. ``halt_fate`` and ``apply_halt`` copy firmware 0.6.0
(``software/firmware/main``; the line numbers are those of the source of 0.6.0):

- The flash sequence is one RMT transmission. ``strobe_flash`` holds the strobe mutex from its
  start to its end (strobe.c 655-692), ``strobe_disarm`` (643-653) and the monitor task
  (456-458) wait for it. Thus a halt after the start of the first flash does not cut the
  flashes: all the flashes fire. A ``stop`` or a ``disarm`` acts, and a fault is found, only at
  the end of the sequence. The console waits there too: its ``ack`` and the next commands
  come after the sequence (``Fate.seq_end_us``).
- WAIT_SHUTTER (``camera_sync`` ``strobe``, shot.c 826-834): ``wait_all`` (223-230) ends at
  a ``stop``: no flash, ``flash_error`` null, no time-out.
- FLASH (839-856), only if no ``stop`` came: ``wait_until_us`` (233-249) ends at a ``stop``,
  but its last part is a busy wait that does not see it. The busy wait starts when 3000 us
  or less remain (``BUSY_WAIT_US``): at once after the shutters open (the flash delay is
  less), or after the camera trigger with ``camera_sync`` ``delay`` and ``camera_delay_us``
  3000 or less. In the busy wait, ``strobe_flash`` is called and refuses, with the text of
  the first halt (strobe.c 362-375): "The strobe is not armed." after ``stop`` or
  ``disarm``, "A fault is latched, so restart the controller." after a fault, "The arm time
  ended, so the strobe is now disarmed." at the end of the arm time. A ``disarm``, a fault
  and the end of the arm time do not end a wait: ``strobe_flash`` refuses at the flash time.
- COLLECT (860-897): only a ``stop`` ends it, and only there ``aborted`` becomes true (874).
  The record then has the edges, the microphone edge and the radar blocks before the end;
  the radar window keeps its length and counts the other samples as ``missing``
  (radar_ring.c 103-135). The collection ends by itself when the radar window, the
  microphone wait and the close edges are complete (``collect_end_us``): a ``stop`` after
  that time gives the complete record with ``aborted`` false.
- After the shot (task loop 1118-1127): a ``stop`` gives ``state`` idle "The command 'stop'
  was given during a shot.", a ``disarm`` gives IDLE at once (no lock-out). A fault or the
  end of the arm time is found in the lock-out, at the first poll (``LOCKOUT_POLL_US``,
  1129-1158): then ``go_idle`` (707-748) with the fault text and ``fault`` true, or the
  disarm reason.

The club flashes (firmware 0.12.0, protocol 8, issue #504, controller-link.md section 13): a shot
that the radar started has them if ``club_flash_count`` is not 0 (``plan_flashes``). They are
single flashes: a halt keeps those before it and drops the others. A ``stop`` ends the wait for the
microphone edge at once. After another halt, the next club flash is refused (``club_flash_error``),
and the wait continues: at the edge, ``strobe_flash`` refuses the ball flashes. With no edge until
``ball_predict_us``, the ball flashes start at that time (``ball_start`` ``"predicted"``).
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from flopshot.link.protocol import decode_s24le_b64, encode_s24le_b64
from flopshot.sim.radar import BLOCK, FS, SyntheticRadar, sample_index, sample_us
from flopshot.sim.settings import (
    CLUB_GAP_US,
    club_applies,
    club_auto_applies,
    club_curve_applies,
    club_predicts,
)
from flopshot.sim.stream import StreamShutters

CHUNK = 450  # radar samples for each record (section 4.4)
DET_CHUNK = 200  # detector values for each record (section 7.7)
CAMERA_DELAY_US = 31  # trigger to camera trigger
SHUTTER_OPEN_US = (1840, 1852)  # camera trigger to the open edge of camera A and B
SHUTTER_CLOSE_AFTER_US = 900  # last flash to the close edge
#: Firmware shot.c ``SPIN_US`` (64): the busy wait of ``wait_until_us`` starts when
#: ``SPIN_US`` + 1000 us or less remain (shot.c 242).
SPIN_US = 2000
BUSY_WAIT_US = SPIN_US + 1000
#: Firmware strobe.c ``TAIL_US``: the low tail after the last pulse of a flash sequence.
TAIL_US = 1
#: Firmware shot.c ``CLOSE_EXTRA_US``: the wait for the close edges after the time-out.
CLOSE_EXTRA_US = 5000
#: Firmware shot.c ``READY_POLL_MS``: the lock-out finds a disarmed strobe at its first poll.
LOCKOUT_POLL_US = 50_000
#: The refusals of ``strobe_flash`` (strobe.c 362-375).
NOT_ARMED = "The strobe is not armed."
FAULT_LATCHED = "A fault is latched, so restart the controller."
ARM_ENDED = "The arm time ended, so the strobe is now disarmed."
#: Firmware shot.c 832: no shutter signal in ``shutter_timeout_us``.
SHUTTER_TIMEOUT_TEXT = (
    "The two shutters were not open within shutter_timeout_us. No flash was given."
)
#: Rule R15 (firmware 0.10.0, issue #506): the flashes of the shots in each interval of 500 ms.
SHOT_WINDOW_US = 500_000  # STROBE_SHOT_WINDOW_US
SHOT_WINDOW_MAX = 32  # STROBE_SHOT_WINDOW_MAX
SHOT_BUDGET = "More than 32 shot flashes in 500 ms are not permitted. Wait, then try again."
#: Protocol 8 (club_logic.h): ``flash_error`` with no ball flashes.
CLUB_NO_EDGE = "No microphone edge came within mic_wait_ms. No ball flash was given."
CLUB_MIC_OFF = (
    "mic_enable is 0, so no microphone edge can start the ball flashes. No ball flash was given."
)
#: Protocol 9 (``club_auto``). club_logic.h ``CLUB_SPEED_WAIT_US``: the longest wait for the club
#: speed. A model value: the speed is known this time after the detection (30 ms and the time of
#: the detector).
CLUB_SPEED_WAIT_US = 40_000
SPEED_KNOWN_US = 31_000
#: Protocol 10 (``club_auto`` 2). club_logic.h ``CLUB_CURVE_WAIT_US``: the longest wait for the
#: first estimate of the radar curve, and ``CLUB_EARLY_HOLDOFF_US``: after an early edge, the
#: microphone listens again after this time. In the simulator, the first estimate is known at
#: ``SPEED_KNOWN_US``, if a test does not give other estimates (``ShotRun.club_estimates``).
CLUB_CURVE_WAIT_US = 140_000
CLUB_EARLY_HOLDOFF_US = 2000
#: radar_speed.c ``radar_impact_defaults``: a_ms, b, min_mps, max_mps, min_ms, max_ms.
IMPACT = (7.0, 676.0, 4.0, 60.0, 30.0, 180.0)
#: radar_speed.h ``RADAR_CLUB_RATIO``: the speed for the table / the speed of the radar.
CLUB_RATIO = 1.53
#: club_logic.h (firmware 0.16.0, issue #690). An estimate with this speed or more (cm/s) is at the
#: end of the table of the curve fit. A prediction older than ``CLUB_CURVE_STALE_US`` refuses none.
CLUB_CURVE_FAST_CMPS = 3127
CLUB_CURVE_STALE_US = 8000
#: The ball flashes started much before such a prediction: the speed for the table is this distance
#: / the time from the detection.
CLUB_FAST_PATH_MM = 1000
#: radar_speed.c ``radar_flash_table``: below_mps, ball_count, ball_period_us, club_period_us.
#: Firmware 0.16.0 (issues #690 and #643) has these rows. The simulator uses them for each protocol
#: version; older firmware had other rows, limits and periods, and a ratio of 1.7.
FLASH_TABLE = (
    (8.0, 8, 8500, 5000),
    (10.0, 7, 4400, 5000),
    (25.0, 8, 3500, 3500),
    (30.0, 8, 2000, 1750),
    (60.0, 8, 1500, 1500),
)
#: The causes of a halt and the text of ``strobe_flash`` after them.
CAUSES = {"stop": NOT_ARMED, "disarm": NOT_ARMED, "fault": FAULT_LATCHED, "arm_end": ARM_ENDED}


@dataclass(frozen=True, slots=True)
class Halt:
    """A halt during a shot (controller times, us).

    ``cause``: the first halt (a key of ``CAUSES``); ``at_us``: its time (not before the
    camera trigger). ``stop_us``: the time of a ``stop`` (it can end the collection), or
    None."""

    cause: str
    at_us: int
    stop_us: int | None = None

    def then(self, cause: str, at_us: int) -> Halt:
        """This halt and one more halt ``cause`` at ``at_us``."""
        if cause == "stop" and self.stop_us is None:
            return Halt(self.cause, self.at_us, at_us)
        return self


def add_halt(halt: Halt | None, cause: str, at_us: int) -> Halt:
    """``halt`` and a halt ``cause`` at ``at_us``."""
    if cause not in CAUSES:
        raise ValueError(f"cause must be one of {sorted(CAUSES)}")
    if halt is None:
        return Halt(cause, at_us, at_us if cause == "stop" else None)
    return halt.then(cause, at_us)


@dataclass(frozen=True, slots=True)
class Fate:
    """What a halt does to a shot (the module text)."""

    #: True: all the planned flashes fire. False: none fires.
    fired: bool
    #: ``flash_error`` and the flag ``shutter_timeout`` of the record.
    flash_error: str | None
    shutter_timeout: bool
    #: The end of the flash sequence if it fires, else None.
    seq_end_us: int | None
    #: The end of the collection without a ``stop``.
    collect_end_us: int
    #: The end of the collection after a ``stop`` (``aborted``), else None.
    cut_us: int | None

    @property
    def aborted(self) -> bool:
        return self.cut_us is not None


def _width(head: Mapping[str, Any]) -> int:
    return int((head.get("flash") or {}).get("width_us") or 0)


def has_club_phase(head: Mapping[str, Any]) -> bool:
    """True if the shot waited for the microphone edge with club flashes (``club_applies``)."""
    return (
        "club_flash_us" in head
        and head.get("trigger") == "radar"
        and club_applies(head.get("settings") or {})
        and not (head.get("flags") or {}).get("shutter_timeout")
    )


def start_edge_us(head: Mapping[str, Any]) -> int | None:
    """``mic_us``, if this edge can start the ball flashes. Protocol 10: an edge that came too early
    (``mic_early_us``) stays in the record but starts nothing."""
    mic = head.get("mic_us")
    if mic is None:
        return None
    impact = head.get("impact_pred_us")
    if head.get("mic_early_ignored") and impact is not None:
        if head.get("ball_start") is not None:
            return int(mic) if head["ball_start"] == "mic" else None
        early = mic < int(impact) - int(head["settings"]["mic_early_us"])
        return None if early else int(mic)
    return int(mic)


def predicted_us(head: Mapping[str, Any]) -> int | None:
    """The predicted time, if the ball flashes started then: no microphone edge came until it
    (a later edge is in ``mic_us``). Else None."""
    if not has_club_phase(head):
        return None
    s, trigger = head["settings"], int(head["trigger_us"])
    flashes = head.get("flash_us")
    if club_curve_applies(s) and flashes and head.get("ball_start") is not None:
        # An estimate can move the start into the past: only the first flash tells the start.
        if head["ball_start"] == "mic":
            return None
        club_end = max((int(t) + _width(head) for t in head["club_flash_us"]), default=None)
        first = int(flashes[0])
        return first if club_end is None or first > club_end + CLUB_GAP_US else club_end
    deadline = trigger + int(s["mic_wait_ms"]) * 1000
    impact = head.get("impact_pred_us")
    if impact is None and club_predicts(s):
        at = trigger + int(s["ball_predict_us"])
    elif impact is not None and s["ball_predict_us"]:
        at = int(impact) + int(s.get("impact_margin_us", 0))
        if at > deadline:
            return None
    else:
        return None
    if club_auto_applies(s):  # no predicted start before the end of the wait for the speed
        no_curve = impact is None and club_curve_applies(s)
        wait = CLUB_CURVE_WAIT_US if no_curve else SPEED_KNOWN_US
        at = max(at, min(trigger + wait, deadline + 1))
    mic = start_edge_us(head)
    return at if mic is None or mic > at else None


def club_end_us(head: Mapping[str, Any]) -> int:
    """The end of the club flashes: the microphone edge, the predicted time, the end of
    ``mic_wait_ms``, or with ``mic_enable`` 0 the last club flash. Protocol 10: with the radar
    curve, a later estimate can give a predicted start until the end of ``mic_wait_ms``."""
    s = head["settings"]
    predicted = predicted_us(head)
    if predicted is not None:
        return predicted
    if (edge := start_edge_us(head)) is not None:
        return edge
    if s.get("mic_enable") or (club_curve_applies(s) and s["ball_predict_us"]):
        return int(head["trigger_us"]) + int(s["mic_wait_ms"]) * 1000
    club = head["club_flash_us"]
    return int(club[-1]) + _width(head) if club else int(head["camera_us"])


def busy_wait_us(head: Mapping[str, Any]) -> int | None:
    """The start of the busy wait before the first flash (shot.c 233-249), or None if the
    record has no flash."""
    planned = head.get("flash_us") or []
    if not planned:
        return None
    first = int(planned[0])
    if has_club_phase(head):
        # The edge or the predicted time: less than 500 us before the first flash.
        return club_end_us(head)
    if head.get("camera_sync") == "strobe":
        opens = [(head.get(n) or {}).get("open_us") for n in ("shutter_a", "shutter_b")]
        entry = max(int(v) for v in opens) if None not in opens else first
    else:
        entry = int(head["camera_us"])
    return max(entry, first - BUSY_WAIT_US)


def collect_end_us(head: Mapping[str, Any]) -> int:
    """The time when COLLECT ends without a ``stop`` (shot.c 860-897): the radar block that
    ends at or after the window end, the microphone edge or the end of ``mic_wait_ms`` (a
    radar trigger with the microphone on), and the two close edges or the time-out."""
    s = head.get("settings") or {}
    trigger = int(head["trigger_us"])
    radar_end = trigger + int(s.get("radar_post_ms", 0)) * 1000
    idx = sample_index(radar_end)
    radar_done = sample_us(-(-idx // BLOCK) * BLOCK)
    mic_done = trigger
    if head.get("trigger") == "radar" and s.get("mic_enable"):
        mic_end = trigger + int(s.get("mic_wait_ms", 0)) * 1000
        mic = head.get("mic_us")
        mic_done = int(mic) if mic is not None and mic <= mic_end else mic_end
    if has_club_phase(head) and predicted_us(head) is None:
        mic_done = club_end_us(head)  # with the predicted start, the wait for the edge continues
    closes = [(head.get(n) or {}).get("close_us") for n in ("shutter_a", "shutter_b")]
    if None not in closes:
        close_done = max(int(v) for v in closes)
    else:
        flashes = head.get("flash_us") or []
        last = int(flashes[-1]) + _width(head) if flashes else trigger
        limit = int(head["camera_us"]) + int(s.get("shutter_timeout_us", 0))
        close_done = max(last, limit) + CLOSE_EXTRA_US
    return max(radar_done, mic_done, close_done)


def halt_fate(head: Mapping[str, Any], halt: Halt | None) -> Fate:
    """The firmware result of ``halt`` for the ``shot`` record ``head`` of the shot without
    the halt (the module text)."""
    planned = [int(v) for v in head.get("flash_us") or []]
    width = _width(head)
    flags = head.get("flags") or {}
    error = head.get("flash_error")
    timeout = bool(flags.get("shutter_timeout"))
    end = collect_end_us(head)
    seq_end = planned[-1] + width + TAIL_US if planned else None
    if halt is None:
        return Fate(True, error, timeout, seq_end, end, None)
    stop = halt.stop_us
    fired = True
    if planned and halt.at_us < planned[0]:
        fired, seq_end = False, None
        busy = busy_wait_us(head)
        assert busy is not None
        # strobe_flash() is called only if no stop came before the busy wait.
        error = CAUSES[halt.cause] if stop is None or stop >= busy else None
    elif not planned and timeout and stop is not None:
        limit = int(head["camera_us"]) + int((head.get("settings") or {})["shutter_timeout_us"])
        if stop < limit:
            timeout, error = False, None  # wait_all() ended at the stop (shot.c 831)
    elif not planned and stop is not None and has_club_phase(head) and stop <= club_end_us(head):
        error = None  # club_next(): CLUB_STOP
    cut: int | None = None
    if stop is not None and stop < end:
        cut = stop if seq_end is None else max(stop, seq_end)
    return Fate(fired, error, timeout, seq_end, end, cut)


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
    """The flag ``flashes_in_exposure`` (firmware shot_logic.c 6-25)."""
    if not flash_us:
        return False
    for sh in shutters:
        o, c = sh.get("open_us"), sh.get("close_us")
        if o is None or c is None:
            return False
        if any(f < o or f + width_us > c for f in flash_us):
            return False
    return True


def exposure_flag(
    head: Mapping[str, Any],
    flash_us: Sequence[int],
    width_us: int,
    shutters: Sequence[dict[str, Any]],
) -> bool | None:
    """``flashes_in_exposure`` of the record ``head``. Protocol 8 (section 13.3): None with
    ``camera_sync`` ``delay``, because the controller does not know the exposures."""
    if "club_flash_us" in head and head.get("camera_sync") == "delay":
        return None
    return in_exposure(flash_us, width_us, shutters)


def available_index(cut_us: int) -> int:
    """The first radar sample that did not arrive at ``cut_us``: the ring of the firmware
    has whole detector blocks only."""
    return sample_index(cut_us) // BLOCK * BLOCK


def apply_halt(records: Sequence[Mapping[str, Any]], halt: Halt) -> list[dict[str, Any]]:
    """The lines of one shot (``shot``, ``radar``, ``shot_det``, ``shot_end``, without the
    halt) as the firmware sends them after ``halt`` (the module text)."""
    out = [copy.deepcopy(dict(r)) for r in records]
    head = out[0]
    fate = halt_fate(head, halt)
    width = _width(head)
    flags = head.setdefault("flags", {})
    if not fate.fired:
        head["flash_us"] = []
        if "ball_start" in head:
            head["ball_start"] = None
        if head.get("frame_flash_us") is not None:
            head["frame_flash_us"] = [[] for _ in head["frame_flash_us"]]
    head["flash_error"] = fate.flash_error
    lost = [t for t in head.get("club_flash_us") or [] if t >= halt.at_us]
    if lost:
        head["club_flash_us"] = [t for t in head["club_flash_us"] if t < halt.at_us]
        stopped = halt.stop_us is not None and halt.stop_us <= lost[0]
        head["club_flash_error"] = None if stopped else CAUSES[halt.cause]
    flags["shutter_timeout"] = fate.shutter_timeout
    known_us = int(head["trigger_us"]) + SPEED_KNOWN_US
    curve = club_curve_applies(head["settings"])  # shot_records() drops the later estimates
    known = halt.stop_us is None or halt.stop_us >= known_us
    if "club_speed_mps" in head and not curve and not known:
        head["club_speed_mps"] = head["impact_pred_us"] = None
        for key in ("count", "period_us"):
            head["flash"][key] = int(head["settings"][f"flash_{key}"])
    cut = fate.cut_us
    if cut is not None:
        for name in ("shutter_a", "shutter_b"):
            if isinstance(head.get(name), dict):
                head[name] = cut_shutter(head[name], cut)
        mic = head.get("mic_us")
        if head.get("trigger") == "radar" and mic is not None and mic > cut:
            head["mic_us"] = None
        blank = head.get("mic_blank_us")
        if blank is not None and blank > cut:
            head["mic_blank_us"] = None
            head["mic_blanked"] = 0
        _cut_radar(out, available_index(cut))
    # link_fmt.c 225-227: the flags come from the record values.
    for name, seen in (("shutter_a", "shutter_a_seen"), ("shutter_b", "shutter_b_seen")):
        if isinstance(head.get(name), dict):
            flags[seen] = head[name].get("open_us") is not None
    flags["mic_seen"] = head.get("mic_us") is not None
    shutters = [head[n] for n in ("shutter_a", "shutter_b") if isinstance(head.get(n), dict)]
    flags["flashes_in_exposure"] = exposure_flag(head, head["flash_us"], width, shutters)
    flags["aborted"] = fate.aborted
    return out


def _cut_radar(out: list[dict[str, Any]], avail: int) -> None:
    """Radar samples from index ``avail`` did not arrive: 0 and ``missing``. The detector
    values of the blocks that did not arrive are not in the record (radar_ring.c 94)."""
    head = out[0]
    missing = 0
    det_first: int | None = None
    det_values: list[float] = []
    keep: list[dict[str, Any]] = [head]
    end: dict[str, Any] | None = None
    for r in out[1:]:
        t = r.get("t")
        if t == "radar":
            first = sample_index(int(r["first_us"]))
            got = max(0, min(int(r["n"]), avail - first))
            if got < int(r["n"]):
                q, i = decode_s24le_b64(r["q"]), decode_s24le_b64(r["i"])
                q[got:] = 0
                i[got:] = 0
                r["q"], r["i"] = encode_s24le_b64(q), encode_s24le_b64(i)
                missing += int(r["n"]) - got
            keep.append(r)
        elif t == "shot_det":
            block = sample_index(int(r["first_us"])) // BLOCK
            if det_first is None:
                det_first = block
            det_values.extend(list(r["v"])[: max(0, avail // BLOCK - block)])
        elif t == "shot_end":
            end = r
    dets: list[dict[str, Any]] = []
    if det_first is not None and det_values:
        of = math.ceil(len(det_values) / DET_CHUNK)
        for k in range(of):
            a = k * DET_CHUNK
            dets.append(
                det_record(
                    "shot_det",
                    "id",
                    int(head["id"]),
                    k,
                    of,
                    det_first + a,
                    det_values[a : a + DET_CHUNK],
                )
            )
    radar = head.get("radar")
    if isinstance(radar, dict):
        radar["missing"] = int(radar.get("missing") or 0) + missing
        radar["det_chunks"] = len(dets)
    if end is not None:
        end["det_chunks"] = len(dets)
    out[:] = keep + dets + ([end] if end is not None else [])


@dataclass(frozen=True, slots=True)
class Estimate:
    """Protocol 10: an estimate of the radar curve. The times are after the radar detection."""

    known_us: int  # the controller has the estimate at this time
    pass_us: int
    speed_mps: float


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
    #: A halt during the shot (issue #167), else None.
    halt: Halt | None = None
    #: Rule R15: the refusal of the flash sequence (``shot_budget_refusal``), else None.
    flash_refused: str | None = None
    #: Rule R15: the number of club flashes before the first refusal, None: no refusal.
    club_budget: int | None = None
    #: Protocol 9, ``club_auto`` 1 or 2: the club speed that the radar measures, None: no value.
    club_speed_mps: float | None = None
    #: Protocol 10, ``club_auto`` 2: the pass time after the trigger (None: no estimate), and the
    #: microphone edges before ``mic_us`` (controller us).
    club_pass_after_us: int | None = None
    early_edges_us: tuple[int, ...] = ()
    #: Protocol 10: the estimates of the curve in place of the one that ``club_speed_mps`` and
    #: ``club_pass_after_us`` give, None: that one, known at ``SPEED_KNOWN_US``.
    club_estimates: tuple[Estimate, ...] | None = None
    #: Cameras in stream mode (``flopshot.sim.stream``). None: one exposure for the trigger.
    stream: StreamShutters | None = None

    @property
    def has_club(self) -> bool:
        """Protocol 8: the shot waits for the microphone edge (``club_applies``)."""
        return self.proto >= 8 and self.trigger == "radar" and club_applies(self.settings)

    def estimates(self) -> list[Estimate]:
        """The estimates of the curve, in the order in which the controller gets them."""
        if self.club_estimates is not None:
            return sorted(self.club_estimates, key=lambda e: e.known_us)
        if self.club_pass_after_us is None or self.club_speed_mps is None:
            return []
        # The fit gives the same estimate each 5 ms, until 10 ms after the pass.
        passed, mps = self.club_pass_after_us, self.club_speed_mps
        last = max(SPEED_KNOWN_US, passed + 10_000)
        return [Estimate(t, passed, mps) for t in range(SPEED_KNOWN_US, last + 1, 5000)]


def shot_flashes_in_window(starts: Sequence[int], now_us: int) -> int:
    """The shot flashes that started in the last 500 ms (``strobe_shot_in_window``)."""
    return sum(1 for t in starts if now_us - t < SHOT_WINDOW_US)


def shot_budget_refusal(starts: Sequence[int], flash_us: Sequence[int]) -> str | None:
    """Rule R15 (``strobe_check_shot_flash``) for a sequence with the start times ``flash_us``.
    ``starts``: the start times of the earlier shot flashes. None, or the refusal."""
    for k, at in enumerate(flash_us):
        if shot_flashes_in_window(starts, at) + k + 1 > SHOT_WINDOW_MAX:
            return SHOT_BUDGET
    return None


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
    club_us: tuple[int, ...] = ()
    club_error: str | None = None
    ball_start: str | None = None  # "mic" or "predicted", only with club flashes
    count: int = 0  # the ball flashes of the plan: the settings, or the table of club_auto
    period_us: int = 0
    club_speed_mps: float | None = None
    impact_us: int | None = None
    pass_us: int | None = None  # protocol 10
    mic_us: int | None = None  # the microphone edge of the record
    mic_early: int = 0  # the edges that came too early
    fast: bool = False  # firmware 0.16.0: the swing was possibly faster


@dataclass(slots=True)
class _Auto:
    """What the club speed (``club_speed`` in club_logic.c, protocol 9) or the estimate in use of
    the radar curve (``club_curve``, protocol 10) gives to a shot."""

    speed_mps: float | None = None
    impact_us: int | None = None
    row: tuple[float, int, int, int] | None = None
    pass_us: int | None = None  # protocol 10: ``club_auto`` 2
    mic_us: int | None = None
    mic_early: int = 0
    fast: bool = False


def impact_time_us(mps: float) -> int | None:
    """``radar_impact_time`` with its default values."""
    a_ms, b, min_mps, max_mps, min_ms, max_ms = IMPACT
    if not min_mps <= mps <= max_mps:
        return None
    # The firmware calculates with 32-bit numbers.
    ms = np.float32(a_ms) + np.float32(b) / np.float32(mps)
    return int(ms * np.float32(1000) + np.float32(0.5)) if min_ms <= ms <= max_ms else None


def _flash_row(mps: float) -> tuple[float, int, int, int] | None:
    """``radar_flash_select``. The limits of the settings permit each row (test_host.c examines
    them), so the row needs no check here."""
    return next((r for r in FLASH_TABLE if 0 < CLUB_RATIO * mps < r[0]), None)


def _auto_values(run: ShotRun) -> _Auto:
    """Protocol 9: the speed, the predicted impact and the row of the table."""
    mps = run.club_speed_mps
    if mps is None or not mps > 0:
        return _Auto()
    impact, row = impact_time_us(mps), _flash_row(mps)
    if impact is None or row is None:
        return _Auto(mps)
    return _Auto(mps, run.trigger_us + impact, row)


def _curve_values(run: ShotRun, estimate: Estimate) -> _Auto | None:
    """``club_curve`` for one estimate. None: the estimate changes nothing."""
    mps, row = estimate.speed_mps, _flash_row(estimate.speed_mps)
    if row is None:
        return None
    # The firmware calculates with 32-bit numbers.
    way_us = np.float32(int(run.settings["impact_offset_mm"]) * 1000) / np.float32(mps)
    passed = run.trigger_us + estimate.pass_us
    half = np.float32(-0.5 if way_us < 0 else 0.5)
    fast = bool(np.float32(mps) >= np.float32(CLUB_CURVE_FAST_CMPS / 100))
    return _Auto(mps, passed + int(way_us + half), row, passed, fast=fast)


def _curve_flash_us(
    impact_us: int, period: int, left: int, now: int, earliest: int, last: int | None, width: int
) -> int | None:
    """``curve_flash_us``: the next club flash, whole periods before the predicted impact. ``left``:
    the flashes that remain. ``last``: the start of the last one. None: no more."""
    start = max(now - period // 4, earliest)
    if last is not None:
        start = max(start, last + width + CLUB_GAP_US, last + period // 2)
    times = (impact_us - k * period for k in range(left, 0, -1))
    return next((t for t in times if t >= start), None)


def _curve_plan(
    run: ShotRun, earliest: int
) -> tuple[tuple[int, ...], int | None, str | None, _Auto]:
    """``_club_plan`` for ``club_auto`` 2: the loop of ``club_flashes`` (shot.c) with the decisions
    of club_logic.c. The task of the model is never late. The start of the ball flashes freezes the
    estimate: later estimates change nothing."""
    s = run.settings
    width, count = int(s["flash_width_us"]), int(s["club_flash_count"])
    mic, margin = bool(s["mic_enable"]), int(s["impact_margin_us"])
    deadline = run.trigger_us + int(s["mic_wait_ms"]) * 1000
    wait_end = run.trigger_us + CLUB_CURVE_WAIT_US
    edges = sorted(t for t in (*run.early_edges_us, run.mic_us) if t is not None) if mic else []
    estimates = run.estimates()
    predicted = run.trigger_us + int(s["ball_predict_us"]) if club_predicts(s) else None
    first = max(run.trigger_us + int(s["club_delay_us"]), earliest)
    auto, waiting, now = _Auto(), True, earliest
    club: list[int] = []
    early_us: list[int] = []  # the edges that came too early
    start: str | None = None
    came = 0  # the time of the estimate in use
    passed = False  # firmware 0.15.0: a predicted impact is in the past, no more club flashes
    while True:
        over = auto.impact_us is not None and now >= auto.impact_us
        while estimates and run.trigger_us + estimates[0].known_us <= now:
            values = _curve_values(run, estimates.pop(0))
            if values is not None:
                auto, waiting, passed, came = values, False, passed or over, now
        impact = auto.impact_us
        if impact is not None:
            at = impact + margin
            predicted = at if s["ball_predict_us"] and at <= deadline else None
        edge = edges[0] if edges and edges[0] <= now else None
        window = None if impact is None or auto.fast else impact - int(s["mic_early_us"])
        if (
            edge is not None
            and window is not None
            and edge < window
            and edge <= came + CLUB_CURVE_STALE_US
        ):
            early_us.append(edge)
            edges = [t for t in edges if t >= now + CLUB_EARLY_HOLDOFF_US]
            continue
        if waiting and edge is None and now >= wait_end:  # no estimate: the settings
            waiting, first = False, max(first, now)
        # club_next()
        if edge is not None and edge <= (deadline if predicted is None or waiting else predicted):
            start = "mic"
            break
        if waiting and now <= deadline:
            until = min(wait_end, deadline + 1)
        elif predicted is not None and now >= predicted:
            start = "predicted"
            break
        elif now > deadline:
            break
        else:
            flash: int | None = None
            given = len(club)
            if (
                not passed
                and given < count
                and (run.club_budget is None or given < run.club_budget)
            ):
                last = club[-1] if club else None
                if impact is not None and auto.row is not None:
                    left = count - given
                    period = auto.row[3]
                    flash = _curve_flash_us(impact, period, left, now, earliest, last, width)
                else:
                    flash = first + given * int(s["club_flash_period_us"])
                    if last is not None:
                        flash = max(flash, last + width + CLUB_GAP_US)
            ends = [t for t in (predicted, impact, deadline + 1) if t is not None]
            if flash is not None and flash < min(ends):
                if now >= flash:
                    club.append(now)
                    now += width
                    continue
                until = flash
            elif predicted is not None:
                until = predicted
            elif not mic and not s["ball_predict_us"]:
                break  # no edge and no predicted start can come
            else:
                until = deadline + 1
        coming = [t for t in edges if t > now][:1]
        coming += [run.trigger_us + e.known_us for e in estimates[:1]]
        now = min([until, *coming])
    auto.mic_early = len(early_us)
    if start == "predicted":  # COLLECT: a later edge of this shot
        edge = next((t for t in edges if t <= deadline), None)
    auto.mic_us = edge if start is not None and edge is not None else next(iter(early_us), None)
    if start is None:
        return tuple(club), None, None, auto
    early = int(s["mic_early_us"])
    if auto.impact_us is not None and run.trigger_us < now < auto.impact_us - early:
        # club_ball_start(): the fit did not confirm the prediction, and the club was faster.
        mps = float(np.float32(CLUB_FAST_PATH_MM * 1000) / np.float32(now - run.trigger_us))
        # A start soon after the detection gives a speed above the table: then the last row.
        auto.fast, row = True, _flash_row(mps) or FLASH_TABLE[-1]
        if row is not None and auto.speed_mps is not None and mps > auto.speed_mps:
            auto.row = row
    ball = max(now, earliest)
    if club:
        ball = max(ball, club[-1] + width + CLUB_GAP_US)
    return tuple(club), ball, start, auto


def _club_plan(
    run: ShotRun, earliest: int
) -> tuple[tuple[int, ...], int | None, str | None, _Auto]:
    """The club flashes, the start of the ball flashes or None, what starts them, and the values
    of the club speed (``club_logic.c``). ``earliest``: no flash before this time."""
    s = run.settings
    if club_curve_applies(s):
        return _curve_plan(run, earliest)
    width, period = int(s["flash_width_us"]), int(s["club_flash_period_us"])
    count = int(s["club_flash_count"])
    deadline = run.trigger_us + int(s["mic_wait_ms"]) * 1000
    edge = run.mic_us if s["mic_enable"] else None
    predicted = run.trigger_us + int(s["ball_predict_us"]) if club_predicts(s) else None
    first = max(run.trigger_us + int(s["club_delay_us"]), earliest)
    auto = _Auto()
    if club_auto_applies(s):
        known = min(run.trigger_us + SPEED_KNOWN_US, deadline + 1)
        if edge is not None and edge <= min(known, deadline):
            return (), max(edge, earliest), "mic", auto  # an edge before the speed is known
        earliest = max(earliest, known)
        first = max(first, earliest)
        if known <= deadline:
            auto = _auto_values(run)
        if auto.row is not None and auto.impact_us is not None:
            period = auto.row[3]
            first = max(auto.impact_us - count * period, earliest)
            start = auto.impact_us + int(s["impact_margin_us"])  # not for the club flashes
            predicted = start if s["ball_predict_us"] and start <= deadline else None
    if edge is not None and edge > (deadline if predicted is None else predicted):
        edge = None
    end = predicted if edge is None else edge
    times = (first + k * period for k in range(count))
    ends = [t for t in (end, auto.impact_us) if t is not None]
    club = tuple(t for t in times if t <= deadline and all(t < e for e in ends))
    if run.club_budget is not None:
        club = club[: run.club_budget]
    if end is None:
        return club, None, None, auto
    ball = max(end, earliest)
    if club:
        ball = max(ball, club[-1] + width + CLUB_GAP_US)
    return club, ball, "mic" if edge is not None else "predicted", auto


def plan_flashes(run: ShotRun, *, cameras: bool) -> FlashPlan:
    """The flashes of a shot without a halt (the model of this simulator)."""
    s = run.settings
    count, period = int(s["flash_count"]), int(s["flash_period_us"])
    if run.stream is not None and s["camera_sync"] == "strobe":
        cameras = False  # stream mode: no shutter signal that the controller can wait for (#527)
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
            error = SHUTTER_TIMEOUT_TEXT
        else:
            first_flash = max(open_a, open_b) + int(s["flash_delay_us"]) + 37
    else:
        first_flash = camera_us + int(s["camera_delay_us"])
    club: tuple[int, ...] = ()
    ball_start: str | None = None
    mic_us = run.mic_us
    auto = _Auto()
    if run.has_club and first_flash is not None:
        # camera_delay_us has no effect (shot.c club_flashes()).
        earliest = first_flash if s["camera_sync"] == "strobe" else camera_us
        club, first_flash, ball_start, auto = _club_plan(run, earliest)
        if club_curve_applies(s) and s["mic_enable"]:
            mic_us = auto.mic_us
        if auto.row is not None:  # flash_count is the largest number
            count, period = min(count, auto.row[1]), auto.row[2]
        if first_flash is None:
            error = CLUB_NO_EDGE if s["mic_enable"] else CLUB_MIC_OFF
    flashes = () if first_flash is None else tuple(first_flash + k * period for k in range(count))
    if flashes and run.flash_refused is not None:  # the strobe module refused the sequence
        flashes, error, ball_start = (), run.flash_refused, None
    club_error = None if run.club_budget is None else SHOT_BUDGET
    return FlashPlan(
        camera_us,
        open_a,
        open_b,
        flashes,
        error,
        timeout,
        club,
        club_error,
        ball_start,
        count,
        period,
        auto.speed_mps,
        auto.impact_us,
        auto.pass_us,
        mic_us,
        auto.mic_early,
        auto.fast,
    )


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

    ``run.halt``: a halt during the shot (the module text): ``apply_halt`` changes the
    records. ``aborted`` true without ``run.halt``: a ``stop`` at ``now_us``."""
    if aborted and run.halt is None:
        run.halt = add_halt(None, "stop", int(now_us))
    if run.halt is not None and run.halt.stop_us is not None:
        stop = run.halt.stop_us - run.trigger_us  # no estimate counts after a stop
        run = replace(run, club_estimates=tuple(e for e in run.estimates() if e.known_us <= stop))
    out = _full_records(run, radar, cameras=cameras, ignored_triggers=ignored_triggers)
    return out if run.halt is None else apply_halt(out, run.halt)


def shot_head(run: ShotRun, *, cameras: bool, ignored_triggers: int = 0) -> dict[str, Any]:
    """The ``shot`` record of the shot without a halt (no radar data is made)."""
    return _head(run, cameras=cameras, ignored_triggers=ignored_triggers)[0]


def _head(
    run: ShotRun, *, cameras: bool, ignored_triggers: int
) -> tuple[dict[str, Any], int, int, int, int]:
    s = run.settings
    plan = plan_flashes(run, cameras=cameras)
    width, level = int(s["flash_width_us"]), int(s["shutter_open_level"])
    camera_us, open_a, open_b = plan.camera_us, plan.open_a, plan.open_b
    flash_us = list(plan.flash_us)
    trig_idx = sample_index(run.trigger_us)
    first_idx = max(0, trig_idx - int(s["radar_pre_ms"]) * FS // 1000)
    end_idx = trig_idx + int(s["radar_post_ms"]) * FS // 1000
    n = max(0, end_idx - first_idx)
    chunks = math.ceil(n / CHUNK)
    b0 = -(-first_idx // BLOCK)
    n_det = max(0, end_idx // BLOCK - b0)
    det_chunks = math.ceil(n_det / DET_CHUNK)
    end_ref = (flash_us[-1] if flash_us else camera_us + 2000) + SHUTTER_CLOSE_AFTER_US

    def shutter(open_us: int | None, delta: int) -> dict[str, Any]:
        if open_us is None:
            return {"open_us": None, "close_us": None, "edges": 0, "edge_us": [], "edge_level": []}
        close_us = end_ref + delta
        return {
            "open_us": open_us,
            "close_us": close_us,
            "edges": 2,
            "edge_us": [open_us, close_us],
            "edge_level": [level, 1 - level],
        }

    sh_a, sh_b = shutter(open_a, 0), shutter(open_b, 12)
    if run.stream is not None and cameras and s["camera_sync"] != "strobe":
        # The flash times of the plan do not change: only the edges are those of the stream.
        edges_end = run.trigger_us + int(s["radar_post_ms"]) * 1000
        sh_a = run.stream.edges("a", camera_us, edges_end, level)
        sh_b = run.stream.edges("b", camera_us, edges_end, level)
    record: dict[str, Any] = {
        "t": "shot",
        "id": run.id,
        "trigger": run.trigger,
        "trigger_us": run.trigger_us,
        "radar_us": run.radar_us,
        "mic_us": plan.mic_us,
        "camera_us": camera_us,
        "shutter_a": sh_a,
        "shutter_b": sh_b,
        "flash_us": flash_us,
        "flash_error": plan.error,
        "flash": {
            "count": plan.count,
            "width_us": width,
            "period_us": plan.period_us,
            "delay_us": int(s["flash_delay_us"]),
        },
        "camera_sync": s["camera_sync"],
        "camera_delay_us": int(s["camera_delay_us"]),
        "trigger_high_us": int(s["trigger_high_us"]),
        "shutter_open_level": level,
        "bank_mv": run.bank_mv,
        "bank_t_us": run.trigger_us - run.trigger_us % 200_000,
        "flags": {
            "flashes_in_exposure": in_exposure(flash_us, width, (sh_a, sh_b)),
            "shutter_timeout": plan.shutter_timeout,
            "shutter_a_seen": sh_a["open_us"] is not None,
            "shutter_b_seen": sh_b["open_us"] is not None,
            "mic_seen": plan.mic_us is not None,
            "aborted": False,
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
    if run.proto >= 8:
        record["club_flash_us"] = list(plan.club_us)
        record["club_flash_error"] = plan.club_error
        record["ball_start"] = plan.ball_start
        flag = exposure_flag(record, flash_us, width, (sh_a, sh_b))
        record["flags"]["flashes_in_exposure"] = flag
    if run.proto >= 9:
        mps = plan.club_speed_mps
        record["club_speed_mps"] = None if mps is None else round(mps, 2)
        record["impact_pred_us"] = plan.impact_us
    if run.proto >= 10 and plan.pass_us is not None:  # optional: absent with no value
        record["club_pass_us"] = plan.pass_us
        record["mic_early_ignored"] = plan.mic_early
        if plan.fast:  # firmware 0.16.0: optional, only with the value true
            record["club_fast"] = True
    return record, first_idx, n, b0, n_det


def _full_records(
    run: ShotRun, radar: SyntheticRadar, *, cameras: bool, ignored_triggers: int
) -> list[dict[str, Any]]:
    record, first_idx, n, b0, n_det = _head(run, cameras=cameras, ignored_triggers=ignored_triggers)
    chunks, det_chunks = record["radar"]["chunks"], record["radar"]["det_chunks"]
    data = radar.samples(first_idx, n)
    det = radar.detector(b0, n_det)
    out: list[dict[str, Any]] = [record]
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
