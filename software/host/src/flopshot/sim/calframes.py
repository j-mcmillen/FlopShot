"""The calibration frames of the simulated controller (issue #132, protocol 6, controller link
section 11): the limits, the refusals and the ``calframe`` record.

Pure functions: they send nothing and keep no state (``controller.py`` keeps the state). NOT
THE FIRMWARE: the names and the texts are those of ``strobe_check_cal_flash`` and
``strobe_cal_in_window`` (strobe_logic.c) and of ``cal_check_request``, ``cal_start_us``,
``cal_watch_start_us``, ``cal_frame_due_us``, ``cal_frame_too_late`` and ``cal_flash_plan``
(cal_logic.c).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from flopshot.sim import settings as cfg
from flopshot.sim.records import (
    CAMERA_DELAY_US,
    NOT_ARMED,
    SHUTTER_TIMEOUT_TEXT,
    TAIL_US,
    ShotRun,
    cut_shutter,
    exposure_flag,
    shot_head,
)

#: Rule R14 (strobe_logic.h): 250 ms or more from the start of one calibration sequence to the
#: start of the next, and a maximum of 16 calibration sequences in each 60 s.
CAL_PERIOD_MIN_US = 250_000  # STROBE_CAL_PERIOD_MIN_US
CAL_WINDOW_US = 60_000_000  # STROBE_CAL_WINDOW_US
CAL_WINDOW_MAX = 16  # STROBE_CAL_WINDOW_MAX
CAL_FRAMES_MAX = 8  # CAL_FRAMES_MAX (cal_logic.h): the most frames of one command
#: Frame 0 is triggered 5 ms after the ``cal`` start record, and not before
#: ``CAL_FRAME_PERIOD_US`` after the last calibration frame of an earlier command.
CAL_START_DELAY_US = 5000
#: Two calibration camera triggers are 255 ms apart or more (cal_logic.h): 5 ms more than the
#: limit of rule R14. The flash follows the shutters, so a flash that is a little earlier than in
#: the frame before it must not be nearer than 250 ms.
CAL_FRAME_PERIOD_US = 255_000  # CAL_FRAME_PERIOD_US
#: A frame that is later than its due time by more than this is not triggered: the frames end.
#: Not for frame 0 (``cal_frame_too_late``).
CAL_FRAME_LATE_MAX_US = 62_500  # CAL_FRAME_LATE_MAX_US
#: A calibration sequence starts ``CAL_PERIOD_MIN_US`` plus this margin after the start of the
#: last one, or later. The sequencer moves the start by ``CAL_FLASH_WAIT_MAX_US`` or less for this.
CAL_FLASH_MARGIN_US = 1000  # CAL_FLASH_MARGIN_US
CAL_FLASH_WAIT_MAX_US = 5000  # CAL_FLASH_WAIT_MAX_US

#: The refusals of a calibration sequence (``strobe_check_cal_flash``), in their sequence. The
#: text of ``cfg.check_flash_pattern`` comes after ``FLASH_BUSY``.
FLASH_NOT_ARMED = NOT_ARMED
FLASH_MODE = "A calibration frame is permitted only in a normal arm."
FLASH_BUSY = "A flash sequence is in progress."
FLASH_GAP = "Less than 400 us passed since the end of the last flash."
FLASH_PERIOD = "Less than 250 ms passed since the start of the last calibration frame."
FLASH_WINDOW = "16 calibration frames were given in the last 60 s. Wait, then try again."

#: The refusals of the command ``calframes`` (``cal_check_request``), without "Refused: ".
REQUEST_NUMBER = "The number of calibration frames must be a whole number from 1 to 8."
REQUEST_USAGE = "Too many arguments. Use: calframes [frames]."
REQUEST_IDLE = "The sequencer is IDLE. A calibration frame is only in a normal arm."
REQUEST_BENCH = "A bench arm has no calibration frames."
REQUEST_MODE = "The arm mode of the session is not known."
REQUEST_NO_GATE = (
    "The ball gate is off (ball_gate 0). A calibration frame needs the closed ball gate."
)
REQUEST_GATE_OPEN = "The ball gate is open. A calibration frame needs the closed ball gate."
REQUEST_SHOT = "A shot or the lock-out is in progress."
#: Also the refusal of ``ball present`` during the frames.
REQUEST_BUSY = "Calibration frames are in progress."
REQUEST_LEFT = "Only %u more calibration frames are permitted in this 60 s (16 in each 60 s)."
REQUEST_NONE_LEFT = "No more calibration frames are permitted in this 60 s (16 in each 60 s)."
REQUEST_SETTINGS = "The calibration flash settings are not correct: "

#: The answer of the command, and the reasons of the ``cal`` end record (the reasons of a
#: ``stop``, a disarm and a fault are those of the ``state`` record ``idle``).
ANSWER = "Calibration frames: %u, %u flashes of %u us, %u us apart."
END_LATE = "A calibration frame was more than 62500 us late."
END_REFUSED = "The strobe module refused the calibration flashes."
END_NOT_READY = "The sequencer was not in READY with the closed ball gate."
#: The ``flash_error`` of a frame whose sequence ``flash_plan`` does not permit.
FLASH_NEAR = (
    "The calibration flashes would start less than 250 ms after the last calibration frame."
)


def used_in_window(starts: Sequence[int], now_us: int) -> int:
    """The calibration sequences that started in the last 60 s (``strobe_cal_in_window``)."""
    return sum(1 for t in starts if now_us - t < CAL_WINDOW_US)


def start_us(
    earliest_us: int, last_camera_us: int | None, last_watch_us: int | None, watch_period_us: int
) -> int:
    """The planned camera trigger of frame 0 (``cal_start_us``): ``earliest_us``, a full period
    after the last calibration frame of any earlier command, or one watch period after the
    last watch frame, the latest one."""
    start = frame_due_us(earliest_us, 0, last_camera_us)
    return start if last_watch_us is None else max(start, last_watch_us + watch_period_us)


def watch_start_us(earliest_us: int, last_camera_us: int | None, watch_period_us: int) -> int:
    """The first watch frame of a new start (``cal_watch_start_us``): ``earliest_us``, or one
    watch period after the last calibration frame, the later one."""
    return (
        earliest_us
        if last_camera_us is None
        else max(earliest_us, last_camera_us + watch_period_us)
    )


def too_late(k: int, due_us: int, now_us: int) -> bool:
    """``cal_frame_too_late``: frame ``k`` is not triggered, and the frames end. Never frame 0:
    the frames after it follow its real camera trigger."""
    return k > 0 and now_us - due_us > CAL_FRAME_LATE_MAX_US


def frame_due_us(start_us: int, k: int, last_camera_us: int | None) -> int:
    """The due time of the camera trigger of frame ``k`` (``cal_frame_due_us``): its planned
    time, or a full period after the last real camera trigger of any command, the later one."""
    due = start_us + k * CAL_FRAME_PERIOD_US
    return due if last_camera_us is None else max(due, last_camera_us + CAL_FRAME_PERIOD_US)


def flash_plan(nominal_us: int, last_start_us: int | None) -> int | None:
    """The start of a calibration sequence (``cal_flash_plan``): ``nominal_us``, or later by
    ``CAL_FLASH_WAIT_MAX_US`` or less. None: too near the last sequence, no flash."""
    if last_start_us is None:
        return nominal_us
    at = max(nominal_us, last_start_us + CAL_PERIOD_MIN_US + CAL_FLASH_MARGIN_US)
    return None if at - nominal_us > CAL_FLASH_WAIT_MAX_US else at


def flash_refusal(
    *,
    armed: bool,
    mode: str | None,
    seq_running: bool,
    count: int,
    width_us: int,
    period_us: int,
    now_us: int,
    last_end_us: int | None,
    starts: Sequence[int],
) -> str | None:
    """Rule R14 for one calibration sequence (``strobe_check_cal_flash``): None or the
    reason. ``last_end_us``: the end of the last flash of any kind. ``starts``: the start times
    of the last calibration sequences, the newest last."""
    if not armed:
        return FLASH_NOT_ARMED
    if mode != "normal":
        return FLASH_MODE
    if seq_running:
        return FLASH_BUSY
    try:
        cfg.check_flash_pattern(count, width_us, period_us)
    except ValueError as exc:
        return str(exc)
    # A time that goes back is refused, as in the firmware.
    if last_end_us is not None and (now_us < last_end_us or now_us - last_end_us < cfg.MIN_GAP_US):
        return FLASH_GAP
    if starts and (now_us < starts[-1] or now_us - starts[-1] < CAL_PERIOD_MIN_US):
        return FLASH_PERIOD
    if used_in_window(starts, now_us) >= CAL_WINDOW_MAX:
        return FLASH_WINDOW
    return None


def request_refusal(
    *,
    seq_idle: bool,
    seq_ready: bool,
    mode: str | None,
    ball_gate: int,
    gate: str | None,
    cal_running: bool,
    frames: int,
    used: int,
) -> str | None:
    """The decision of the command ``calframes`` (``cal_check_request``): None or the reason
    without "Refused: "."""
    if not 1 <= frames <= CAL_FRAMES_MAX:
        return REQUEST_NUMBER
    if seq_idle:
        return REQUEST_IDLE
    if mode == "bench":
        return REQUEST_BENCH
    if mode != "normal":
        return REQUEST_MODE
    if ball_gate != 1:
        return REQUEST_NO_GATE
    if gate == "open":
        return REQUEST_GATE_OPEN
    if not seq_ready:
        return REQUEST_SHOT
    if gate != "closed":
        return END_NOT_READY
    if cal_running:
        return REQUEST_BUSY
    left = max(0, CAL_WINDOW_MAX - used)
    if frames > left:
        return REQUEST_LEFT % left if left else REQUEST_NONE_LEFT
    return None


@dataclass
class CalFrame:
    """One calibration frame from the camera trigger to its record."""

    index: int
    head: dict[str, Any]  # the fields of a ``shot`` record without a halt
    #: The planned start of the first flash (None: no shutter signal, no flash) and the end of
    #: the frame if it gets no flash.
    flash_at_us: int | None
    dark_end_us: int
    near: bool = False  # ``flash_plan`` gives no flash; ``flash_at_us`` is the nominal time
    #: The decision on the sequence is made (``fired``, or ``error``).
    decided: bool = False
    fired: bool = False
    error: str | None = None

    @property
    def seq_end_us(self) -> int | None:
        """The end of the flash sequence if it fired."""
        if not self.fired:
            return None
        return int(self.head["flash_us"][-1]) + int(self.head["flash"]["width_us"]) + TAIL_US

    @property
    def end_us(self) -> int:
        """The end of the frame: not before the end of its flash sequence."""
        return max(self.dark_end_us, self.seq_end_us or 0)


@dataclass
class CalRun:
    """One command ``calframes``: from the request to the ``cal`` end record."""

    number: int  # the field ``cal``
    frames: int
    count: int
    width_us: int
    period_us: int
    #: request (the task did not take it), wait (the end of the last watch frame), run
    phase: str = "request"
    wait_until_us: int = 0
    start_us: int = 0
    free_us: int = 0  # the end of the last frame: the next camera trigger is not before it
    triggered: int = 0
    flashes: int = 0
    complete: bool = True  # each frame up to now got its flashes
    frame: CalFrame | None = None
    #: A halt during the frames: the ``flash_error`` of a frame that got no flash because of
    #: it, and its time.
    halt: tuple[str, int] | None = None
    #: ``stop`` and ``disarm`` end the frame at once. A fault and the end of the arm time do
    #: not: the firmware finds them after the end of the frame, with all its shutter edges.
    halt_cuts: bool = False

    @property
    def flash(self) -> dict[str, int]:
        return {"count": self.count, "width_us": self.width_us, "period_us": self.period_us}


def begin_frame(
    run: CalRun,
    camera_us: int,
    settings: Mapping[str, Any],
    bank_mv: int,
    *,
    cameras: bool,
    proto: int,
    last_start_us: int | None,
) -> CalFrame:
    """The next frame of ``run`` with its camera trigger at ``camera_us``. The shutters and the
    flash times are those of the shot model (``records.plan_flashes``), with the start of
    ``flash_plan``. ``last_start_us``: the start of the last calibration sequence."""
    s = dict(settings)
    s |= {"flash_count": run.count, "flash_width_us": run.width_us}
    s["flash_period_us"] = run.period_us
    t = camera_us - CAMERA_DELAY_US
    shot = ShotRun(0, "manual", t, None, None, t, s, bank_mv, proto=proto)
    head = shot_head(shot, cameras=cameras)
    planned = head["flash_us"]
    near = False
    if planned:
        at = flash_plan(planned[0], last_start_us)
        near = at is None
        if at is not None:
            planned = head["flash_us"] = [t_us + at - planned[0] for t_us in planned]
    # The end of the frame, as a watch frame: the trigger low, and the shutters closed or
    # shutter_timeout_us.
    closes = [head[n]["close_us"] for n in ("shutter_a", "shutter_b")]
    shut = camera_us + int(s["shutter_timeout_us"]) if None in closes else max(closes)
    end = max(shut, camera_us + int(s["trigger_high_us"]))
    return CalFrame(run.triggered, head, planned[0] if planned else None, end, near)


def frame_record(run: CalRun, frame: CalFrame) -> dict[str, Any]:
    """The ``calframe`` record. After a ``stop`` or a ``disarm`` it has only the shutter edges
    before it (or before the end of the flash sequence)."""
    head = frame.head
    shutters = [head["shutter_a"], head["shutter_b"]]
    error, timeout = frame.error, frame.flash_at_us is None
    if timeout:
        error = SHUTTER_TIMEOUT_TEXT
    if run.halt is not None:
        halt_error, at = run.halt
        if run.halt_cuts:
            cut = max(at, frame.seq_end_us or at)
            shutters = [cut_shutter(sh, cut) for sh in shutters]
            limit = int(head["camera_us"]) + int(head["settings"]["shutter_timeout_us"])
            timeout = timeout and cut >= limit
        elif frame.near:  # cal_flash_plan() comes before the refusal of the strobe module
            halt_error = FLASH_NEAR
        if not frame.decided and not timeout:
            error = halt_error
    flash_us = list(head["flash_us"]) if frame.fired else []
    flash = {**run.flash, "delay_us": head["flash"]["delay_us"]}
    return {
        "t": "calframe",
        "cal": run.number,
        "frame": frame.index,
        "of": run.frames,
        "camera_us": head["camera_us"],
        "shutter_a": shutters[0],
        "shutter_b": shutters[1],
        "flash_us": flash_us,
        "flash_error": error,
        "flash": flash,
        "camera_sync": head["camera_sync"],
        "flags": {
            "flashes_in_exposure": exposure_flag(head, flash_us, run.width_us, shutters),
            "shutter_timeout": timeout,
            "shutter_a_seen": shutters[0]["open_us"] is not None,
            "shutter_b_seen": shutters[1]["open_us"] is not None,
        },
        "bank_mv": head["bank_mv"],
        "bank_t_us": head["bank_t_us"],
    }
