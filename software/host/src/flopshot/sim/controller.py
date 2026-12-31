"""The simulated controller: a model of firmware 0.15.0 (protocol version 11), of firmware 0.14.0
(protocol version 10) with ``proto=10``, of firmware 0.13.0
(protocol version 9) with ``proto=9``, of firmware 0.12.0
(protocol version 8) with ``proto=8``, of firmware 0.11.0 (protocol version 7) with ``proto=7``,
of firmware 0.8.0 (protocol version 6) with
``proto=6``, of firmware 0.7.0 (protocol version 5) with
``proto=5``, of firmware 0.6.1 (protocol version 4) with ``proto=4``, of firmware 0.5.0
(protocol version 3) with ``proto=3``, or of firmware 0.4.0 (protocol version 2) with
``proto=2``.

THIS IS NOT THE FIRMWARE. It follows software/docs/controller-link.md (section 7) and the
firmware README as written, and for protocol 3 the tee watcher contract (issues #53 and #54:
the watch settings, the rules R11 to R13, the watch frames, ``ball present``, ``ball absent``,
``ball``, the ``watch`` records and the new fields). Where the firmware and the documents
differ, the firmware is correct and this module is wrong. Use it for tests and for
development without hardware.

What it has:

- The sequencer states IDLE, READY, shot and lock-out, and the arm with its end time.
- The commands ``info``, ``ready`` (with the extension rules of section 7.4), ``stop``,
  ``disarm``, ``trig``, ``get``, ``set``, ``clock``, ``dump``, ``status``, ``shot`` (it only
  shows the state and the last shot) and ``help``, with and without request numbers (section
  7.1). It refuses the other firmware commands (``FIRMWARE_COMMANDS``). The answers are those
  of the firmware: ``tests/test_firmware_contract.py`` compares the acks and the fields of the
  records with the firmware. ``tests/test_sim_firmware_agree.py`` compares
  the settings, the limits, the constants and the texts of ``status`` and ``shot`` with the
  firmware source.
- ``hello`` with ``boot``, ``state`` records, shot records with synthetic radar data,
  detector values and times that agree with the settings, the missed-shot dump in a
  separate thread, and ``fault`` records on request.

Protocol 4 (firmware 0.6.0, issue #162, controller link section 9) adds the setting
``mic_blank_after_us``, the fields ``mic_blank_us`` and ``mic_blanked`` of the ``shot`` record
and the list ``mic_blank_us`` of the ``dump`` record. The simulator has no strobe and no flash
disturbance: no microphone edge is blanked, so these fields are always ``null``, 0 and an
empty list.

Protocol 5 (firmware 0.7.0, issue #50, controller link section 10) adds the command
``ready extend [seconds]``: a user extension that never starts an arm. The simulators of
protocol 4, 3 and 2 refuse this text, as the old firmware does: it changes nothing.

Protocol 6 (firmware 0.8.0, issue #132, controller link section 11) adds the command
``calframes [frames]``: calibration frames, each with a sequence of calibration flashes, with
the ball gate closed (``flopshot.sim.calframes``: the limits, the texts, the record). Rule R14
is in one place, ``_cal_flash``: each calibration sequence passes it. The command never arms,
never changes the end of the arm time and never opens the ball gate. The simulators of the
older protocols do not know the command and do not have its settings and records.

Protocol 7 (from firmware 0.9.0, issue #429, controller link section 12) adds the health to
``hello``: ``reset`` and ``failed``. The attributes ``reset_reason`` and ``health_failed`` give
the values. They change only the record: a part in ``health_failed`` still operates here.
Firmware 0.10.0 has the same protocol and adds rule R15 (issue #506): 32 shot flashes or less in
each 500 ms. ``_start_shot`` refuses the flashes of a shot that would break it: the shot has no
flash, and ``flash_error`` tells it. A played shot (``player``) keeps the flashes of its record.
Firmware 0.11.0 (issue #413, section 12.4) keeps protocol 7 and adds the six settings of the
radar club detector. They change only in IDLE. The simulator keeps the values only: its detector
values are always those of detection v0, and its shots do not depend on the detector.

Protocol 8 (firmware 0.12.0, issue #504, controller link section 13) adds the club flashes of a shot
that the radar started: four settings (only in IDLE), and the fields ``club_flash_us``,
``club_flash_error`` and ``ball_start`` of the ``shot`` record (``flopshot.sim.records``). The
default is off.
With club flashes, the simulated microphone edge comes ``CLUB_MIC_DELAY_US`` after the radar
detection, as on the bench: with the ``mic_wait_ms`` of 50 (the
default until protocol 10) it comes too late. The attribute
``club_mic_delay_us`` changes this time; None: a shot with no microphone edge. The flag
``flashes_in_exposure`` is ``null`` with ``camera_sync`` ``delay``.

Protocol 9 (firmware 0.13.0, issue #286, controller link section 14) adds ``club_auto`` and
``impact_margin_us`` and the fields ``club_speed_mps`` and ``impact_pred_us`` of the
``shot`` record. The simulator does not measure a speed: the attribute ``club_speed_mps`` gives it
(None: no value), and it is known ``records.SPEED_KNOWN_US`` after the detection.

Protocol 10 (firmware 0.14.0, issue #546, radar-impact-prediction.md) adds the value 2 of
``club_auto``, the settings ``impact_offset_mm`` and ``mic_early_us``, and the optional fields
``club_pass_us`` and ``mic_early_ignored`` of the ``shot`` record. The simulator does not fit a
curve: the attribute ``club_pass_after_us`` gives the pass time (None: no estimate), and
``club_early_edges_us`` gives more microphone edges before the impact sound. ``club_estimates``
gives more than one estimate for each shot: the plan follows them until the ball flashes start, and
the record has the estimate that the ball flashes used.

Protocol 11 (firmware 0.15.0, issue #625): ``set impact_offset_mm`` is also permitted while the
strobe is armed, but not during a shot. A shot uses the settings that it copied at its start.

The test methods (``inject_shot``, ``inject_swing``, ``inject_fault``, ``restart``,
``test_ready``), the hooks ``on_camera_trigger``, ``on_watch_frame``, ``on_cal_frame``,
``watch_late_us`` and ``cal_late_us``, and the session player (``player``,
``flopshot.sim.play``, task V2-T7) are not functions of the firmware. The simulator has no
strobe: a watch flash is only a count and the ``lit`` argument of ``on_watch_frame``.

Protocol 3 follows the order of firmware 0.5.0 (controller link 8.6): at the start of an arm,
after the lock-out, ``ball absent`` and the end of ``ball_hold_s`` the ``state`` record comes
before the ``watch`` start record; ``ball present`` sends the ``watch`` stop record, then the
``state`` record with the gate open, then opens the gate, then the ack; at ``stop`` and
``disarm`` the ack comes first and the sequencer sends its last records some ms later
(``stop_records_delay_s``); a watch ``set`` in that time waits for IDLE (at most 2.5 s); the
``dump_gated`` record only with a complete dump; one ``tick`` record each second (no catch-up);
the radar detector listens again 250 ms after a gated detection while the gate is closed.
A halt during a shot (a ``stop``, a ``disarm``, a fault of the strobe monitor or the end of
the arm time) follows the firmware source (issue #167, ``flopshot.sim.records``, module
text), for normal and played shots (``flopshot.sim.play.halt_played_records``). The console
waits for the end of a running flash sequence: the ``ack`` of a ``stop`` or ``disarm`` in the
sequence, and the lines after it, come at the end of the sequence (``_console``). A fault in
the sequence is found at its end. With ``stop_shot_before_ack=False`` (the default), the
simulator sends the ``ack`` of a ``stop`` before the shot lines and the ``state`` record
``idle``; with ``stop_shot_before_ack=True``, it sends the shot lines and the ``state``
record ``idle`` before the ``ack``, to model the race of the firmware (where the shot task
has a higher priority than the console). The edges of the shutters stay those of
the model (a real shutter closes at the end of its exposure, also without a flash).

Not modelled: the refusal "The last watch frame did not end in time", a ``stop`` that arrives
during the wait of ``ball present`` (the simulator handles the lines one after the other), the
second decision of ``trig``, the ``late`` watch flashes and the jitter of the frames (also of
the calibration frames: the shutters always open after the same time), and the count ``gated``
of a radar or microphone trigger during the calibration frames (the firmware counts it after
the frames, in the new ``watch`` records).
"""

from __future__ import annotations

import contextlib
import math
import random
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from flopshot.link.protocol import dumps_record
from flopshot.sim import calframes as cal
from flopshot.sim import console
from flopshot.sim import settings as cfg
from flopshot.sim.output import SimOutput
from flopshot.sim.play import halt_played_records
from flopshot.sim.radar import BLOCK, FS, SyntheticRadar, sample_index, sample_us
from flopshot.sim.records import (
    CAMERA_DELAY_US,
    CAUSES,
    CHUNK,
    DET_CHUNK,
    LOCKOUT_POLL_US,
    NOT_ARMED,
    SHOT_WINDOW_MAX,
    Estimate,
    ShotRun,
    add_halt,
    collect_end_us,
    det_record,
    halt_fate,
    plan_flashes,
    radar_record,
    shot_budget_refusal,
    shot_flashes_in_window,
    shot_head,
    shot_records,
)
from flopshot.sim.stream import StreamShutters

if TYPE_CHECKING:
    from flopshot.sim.play import SessionPlayer

FW_VERSION = "0.15.0-sim"
PROTO = 11
#: The firmware version of the protocol 10 simulator (``proto=10``: firmware 0.14.0).
FW_VERSION_10 = "0.14.0-sim"
#: The firmware version of the protocol 9 simulator (``proto=9``: firmware 0.13.0).
FW_VERSION_9 = "0.13.0-sim"
#: The firmware version of the protocol 8 simulator (``proto=8``: firmware 0.12.0).
FW_VERSION_8 = "0.12.0-sim"
#: The firmware version of the protocol 7 simulator (``proto=7``: firmware 0.11.0).
FW_VERSION_7 = "0.11.0-sim"
#: The firmware version of the protocol 6 simulator (``proto=6``: firmware 0.8.0).
FW_VERSION_6 = "0.8.0-sim"
#: The firmware version of the protocol 5 simulator (``proto=5``: firmware 0.7.0).
FW_VERSION_5 = "0.7.0-sim"
#: The firmware version of the protocol 4 simulator (``proto=4``: firmware 0.6.1).
FW_VERSION_4 = "0.6.1-sim"
#: The firmware version of the protocol 3 simulator (``proto=3``: firmware 0.5.0).
FW_VERSION_3 = "0.5.0-sim"
#: The firmware version of the protocol 2 simulator (``proto=2``: old firmware).
FW_VERSION_2 = "0.4.0-sim"
#: The protocol versions that the simulator has.
PROTOS = (2, 3, 4, 5, 6, 7, 8, 9, 10, 11)


def fw_version(proto: int) -> str:
    """The simulated firmware version of a protocol version."""
    old = {
        2: FW_VERSION_2,
        3: FW_VERSION_3,
        4: FW_VERSION_4,
        5: FW_VERSION_5,
        6: FW_VERSION_6,
        7: FW_VERSION_7,
        8: FW_VERSION_8,
        9: FW_VERSION_9,
        10: FW_VERSION_10,
    }
    return old.get(proto, FW_VERSION)


#: Watch frames: the time from the camera trigger to the end of the frame (the shutters
#: close), as the shot model of records.py: open edge, flash delay, flash, close edge.
WATCH_FRAME_END_US = 4000
REASON_GATE = "Refused: The ball gate is closed. The trigger is gated and counted."
#: Firmware 0.5.0: frame 0 of the watch frames is triggered 5 ms after the start record.
WATCH_START_DELAY_US = 5000
#: Firmware 0.5.0: the radar detector listens again 250 ms after a gated detection (only
#: while the gate is closed).
RADAR_GATED_HOLDOFF_US = 250_000
#: Controller link 8.1: the longest wait (s) of a watch ``set`` for IDLE while the strobe is
#: disarmed (after ``stop``, ``disarm``, a fault or the end of the arm time).
SET_IDLE_WAIT_S = 2.5
#: The time from the ack of ``stop`` (or ``disarm``) to the last records of the sequencer.
STOP_RECORDS_DELAY_S = 0.005
RING_S = 16
BOOT_START_US = 250_000  # controller time when the simulated start-up is complete
DEFAULT_ARM_S = 30
MIN_ARM_S = 1
MAX_ARM_S = 600
REASON_ARM_TIME = "Refused: The arm time must be a whole number of seconds from 1 to 600."
#: Protocol 5 (controller link section 10): ``ready extend`` in IDLE.
REASON_EXTEND_ONLY = "Refused: An extend-only command cannot start an arm. Use 'ready [seconds]'."
SEND_DELAY_US = 30_000  # from the end of the radar window to the records
MAX_ACK_TEXT = console.MAX_ACK_TEXT
MAX_LINE = console.MAX_LINE
DUMP_MAX_S = 10
DUMP_DEFAULT_S = 10
REASON_DUMP_TIME = "Refused: The time must be a whole number of seconds from 1 to 10."
REASON_DUMP_BUSY = "Refused: A dump is in progress. Wait for its dump_end record."
#: The answer of ``dump``, and the reasons of the ``dump_end`` record of a dump that stopped
#: (dump.c).
DUMP_OK = "Dump %u: the last %u s. The records follow."
DUMP_FAULT = "The strobe monitor found a fault."
DUMP_OVERWRITTEN = "New radar data overwrote data that the firmware did not send."
#: The events that the firmware keeps for a dump (evring.h): when the ring is full, the oldest
#: event is lost.
EVENT_RING = 64
#: The limits of the lists of the ``dump`` and ``dump_gated`` records (link_fmt.h): with more
#: events in the window, the firmware sends the newest. ``DUMP_IGNORED_MAX`` is the value of
#: firmware 0.11.0 and later; firmware 0.8.0 to 0.10.0 have ``DUMP_IGNORED_MAX_6``, firmware
#: 0.7.0 and 0.6.1 have ``DUMP_IGNORED_MAX_4``, firmware 0.5.0 and 0.4.0 have
#: ``DUMP_IGNORED_MAX_OLD`` (controller link 7.6).
DUMP_MIC_MAX = 64
DUMP_IGNORED_MAX = 24
DUMP_IGNORED_MAX_6 = 28  # protocol 6
DUMP_IGNORED_MAX_4 = 30  # protocol 4 and 5
DUMP_IGNORED_MAX_OLD = 32
DUMP_SHOTS_MAX = 24
DUMP_GATED_MAX = 64
#: The commands that only the firmware has. The simulator refuses them with ``FIRMWARE_ONLY``.
FIRMWARE_COMMANDS = ("pins", "bank", "arm", "flash", "hold", "flashtest", "selftest", "radar")
FIRMWARE_ONLY = (
    "Refused: Only the firmware has the command '%s'. The simulated controller does not have it."
)
MIC_DELAY_US = 6420  # radar trigger to the impact sound, as in make_example.py
#: With club flashes: the impact sound after the radar detection (bench of 27 December 2026: 47 ms
#: to 106 ms).
CLUB_MIC_DELAY_US = 60_000
#: Protocol 9: the club speed of the radar with ``club_auto`` 1 (typical on that bench). The
#: predicted time of the impact is then 60.2 ms after the detection.
CLUB_SPEED_MPS = 12.7
#: Protocol 10: the pass time after the radar detection with ``club_auto`` 2. The impact sound comes
#: 4 ms later: 51 mm at ``CLUB_SPEED_MPS``, the normal case (radar-impact-prediction.md 1.1).
CLUB_PASS_AFTER_US = CLUB_MIC_DELAY_US - 4000
NORMAL_BANK_MV = (13_000, 15_800)

#: The answers and the refusals of ``ready``, ``stop``, ``disarm`` and ``trig`` (shot.c, main.c,
#: strobe_logic.c). The app reads "for N s" and "extension" in them (``core/arm.py``).
READY_USAGE = (
    "Refused: Too many arguments. Use: ready [seconds], ready bench [seconds], ready auto "
    "[seconds] or ready extend [seconds]."
)
#: Firmware 0.6.1 and earlier (protocol 4): no ``ready extend``.
READY_USAGE_4 = (
    "Refused: Too many arguments. Use: ready [seconds], ready bench [seconds] or "
    "ready auto [seconds]."
)
REASON_AUTO_ONLY = "Refused: An automatic extension cannot start an arm. Use 'ready [seconds]'."
REASON_BENCH = "Refused: A bench arm cannot be extended."
REASON_MODE = "Refused: The arm mode cannot change. Type 'stop' first."
REASON_BANK_HIGH = (
    "Refused: The bank voltage is above 15.8 V, so arming is not permitted in any mode."
)
REASON_BANK_LOW = "Refused: The bank voltage is below 13.0 V, so normal arm is not permitted."
REASON_AUTO_OFF = "Refused: The automatic extension is off (auto_limit_s is 0)."
REASON_AUTO_LATE = (
    "Refused: The last user extension is more than auto_limit_s ago. Push a key, or type "
    "'ready [seconds]'."
)
REASON_AUTO_SHORT = (
    "Refused: The automatic extension ends less than 1 s from now (auto_limit_s after the last "
    "user extension). Push a key, or type 'ready [seconds]'."
)
ARMED = "ARMED (%s arm) for %u s. The sequencer waits for a trigger. Type 'stop' to stop."
ARMED_BENCH = (
    "BENCH ARM: THE LOWER LIMIT OF 13.0 V IS NOT APPLICABLE. The upper limit of 15.8 V is "
    "applicable."
)
EXTENDED = "%s extension: the strobe stays armed for %u s from now."
EXTENDED_SHORT = "The automatic extension ends at auto_limit_s after the last user extension."
EXTENDED_AUTO_OFF = "The automatic extension is off (auto_limit_s 0)."
EXTENDED_AUTO_LEFT = "Automatic extensions are permitted for %u s more."
STOPPED = "Disarmed. The flash command and ARM are low. The sequencer goes to IDLE."
DISARMED = "Disarmed. The flash command and ARM are low."
ARGUMENTS_IGNORED = "The command '%s' has no arguments. The arguments were ignored."
NO_ARGUMENTS = "Refused: The command '%s' has no arguments."
TRIG_IDLE = "Refused: The sequencer is IDLE. Type 'ready bench 60' or 'ready' first."
TRIG_BUSY = "Refused: A shot or the lock-out is in progress. The trigger is ignored and counted."
TRIG_OK = "Manual trigger."
#: The second line of the answer to ``set`` (settings.c).
SET_APPLIES = "The value applies from the next shot."
SET_APPLIES_WATCH = "The value applies from the next arm."
SET_APPLIES_CAL = "The value applies from the next command 'calframes'."
SET_APPLIES_RADAR = (
    "The value applies now. The radar detector starts again if it uses this value and the value "
    "changed."
)

REASON_STOP = "The command 'stop' was given."
#: Firmware shot.c (task loop): the reason after a ``stop`` during a shot.
REASON_STOP_SHOT = "The command 'stop' was given during a shot."
#: The session player (not a firmware text): all records of the session were played.
PLAYER_END = "Refused: the played session has no more records (simulator)."
#: Firmware 0.4.0 and later (shot.c ``disarm_reason``, controller link section 3).
REASON_DISARM = "The strobe is disarmed (the arm time ended, or a disarm occurred)."
DEFAULT_FAULT = (
    "FAULT: The bank voltage is 16.02 V, above 15.8 V. The strobe is disarmed. "
    "Disconnect the power supply and examine it. (SIMULATED FAULT)"
)


class SimClock:
    """The ``esp_timer`` clock of the simulated controller: us since the start-up."""

    def __init__(self) -> None:
        self._base_ns = time.perf_counter_ns()

    def restart(self) -> None:
        self._base_ns = time.perf_counter_ns()

    def now_us(self) -> int:
        return BOOT_START_US + (time.perf_counter_ns() - self._base_ns) // 1000

    def to_perf_ns(self, controller_us: int) -> int:
        """A controller time as ``time.perf_counter_ns()`` time (the inverse of ``now_us``)."""
        return self._base_ns + (controller_us - BOOT_START_US) * 1000

    def from_perf_ns(self, perf_ns: int) -> int:
        """A ``time.perf_counter_ns()`` time as controller time (us): the inverse of
        ``to_perf_ns``."""
        return BOOT_START_US + (perf_ns - self._base_ns) // 1000


@dataclass
class _Result:
    ok: bool
    text: str
    extra: dict[str, Any] | None = None
    after_ack: Callable[[], None] | None = None
    #: A command that waits before its ack (``ball present``): after ``wait_s`` (without the
    #: lock) ``then`` gives the result. The lines that arrive meanwhile wait (one console).
    then: Callable[[], _Result] | None = None
    wait_s: float = 0.0
    #: The wait ends before ``wait_s`` when the sequencer is IDLE (a watch ``set``).
    until_idle: bool = False
    #: With ``stop_shot_before_ack``: wait until the shot lines and ``state`` ``idle`` went.
    wait_idle: bool = False
    #: Text that goes only to the console, before the ack (``help``).
    console: str = ""


@dataclass(frozen=True, slots=True)
class _PendingAck:
    send: Callable[[], None]
    wait_idle: bool = False


class SimController:
    """The model. ``handle_line`` takes the lines from the computer."""

    def __init__(
        self,
        output: SimOutput,
        *,
        seed: int | None = None,
        bank_mv: int = 14_980,
        ring_s: int = RING_S,
        cameras: bool = True,
        shot_every_s: float | None = None,
        tick_s: float = 0.002,
        on_camera_trigger: Callable[[int], None] | None = None,
        on_watch_frame: Callable[[int, bool], None] | None = None,
        on_cal_frame: Callable[[int, int, int], None] | None = None,
        proto: int = PROTO,
        watch_late_us: Callable[[int], int] | None = None,
        cal_late_us: Callable[[int], int] | None = None,
        stop_records_delay_s: float = STOP_RECORDS_DELAY_S,
        stop_shot_before_ack: bool = False,
        player: SessionPlayer | None = None,
        reset_reason: str = "power_on",
        health_failed: Sequence[str] = (),
        stream: StreamShutters | None = None,
        on_shot_flashes: Callable[[Sequence[int], Sequence[int]], None] | None = None,
        on_cal_flashes: Callable[[Sequence[int], int], None] | None = None,
        on_watch_flash: Callable[[int, int], None] | None = None,
    ) -> None:
        """``on_camera_trigger``: a test hook, called with the controller time (us) of each
        camera trigger of a shot, at the moment of the trigger (with ``cameras`` only). Use
        ``clock.to_perf_ns`` to get the app time, for example to trigger test cameras.

        ``on_watch_frame``: a test hook for each watch frame (protocol 3, with ``cameras``
        only): the controller time of its camera trigger and True if it has a watch flash.

        ``on_cal_frame``: a test hook for each calibration frame (protocol 6, with
        ``cameras`` only): the controller time of its camera trigger, its index from 0 and
        the number of the command (the fields ``frame`` and ``cal`` of the record).

        ``proto``: 11 (firmware 0.15.0, the default), 10 (firmware 0.14.0: no
        ``set impact_offset_mm`` while the strobe is armed), 9 (firmware 0.13.0: also no
        ``club_auto`` 2), 8
        (firmware 0.12.0: also no ``club_auto``), 7
        (firmware 0.11.0: also no club flashes), 6
        (firmware 0.8.0: also no ``reset`` and no
        ``failed`` in ``hello``, no settings of the radar detector), 5
        (firmware 0.7.0: also no ``calframes``, no settings of the calibration flashes), 4
        (firmware 0.6.1: also no
        ``ready extend``), 3 (firmware 0.5.0: also no ``mic_blank_after_us``, no
        ``mic_blank_us`` fields) or 2 (firmware 0.4.0: also no watch settings, no ``ball``
        commands, no new fields).

        ``watch_late_us``: a test hook (NOT A FIRMWARE FUNCTION): the lateness (us) of the
        camera trigger of watch frame i. A frame later than a quarter period is skipped (as
        the firmware does): for example ``lambda i: 10**6 if i == 0 else 0`` drops frame 0.

        ``cal_late_us``: a test hook (NOT A FIRMWARE FUNCTION): the lateness (us) of the
        camera trigger of calibration frame i, from its due time. It moves the frames after
        it. A frame later than 62500 us is not triggered and ends the frames.

        ``stop_records_delay_s``: the time from the ack of ``stop`` to the last records.

        ``stop_shot_before_ack``: if True, a ``stop`` during a shot sends its ``ack`` after
        the shot lines and the ``state`` record ``idle`` (default False: ``ack`` first).
        During data collection, ``ack``-first order needs ``stop_records_delay_s > 0`` (when
        ``stop_records_delay_s <= 0``, ``_disarm_soon`` runs ``_idle_now()`` synchronously before
        the ack).

        ``player``: a session player (NOT A FIRMWARE FUNCTION, ``flopshot.sim.play``). Each
        shot then plays the next record of a synthetic session, and the player tells when the
        next shot is due. The rules of the arm and of the ball gate do not change: a shot
        starts only in READY of an arm, with the gate open when it applies. ``shot_every_s``
        does not apply.

        ``stream``: the cameras are in stream mode (``flopshot.sim.stream``): the ``shot``
        record has the edges of the stream. As in the trials with the real cameras (issue #527), the
        controller can use no shutter signal: with ``camera_sync strobe`` the shots (no edges, a
        time-out), the watch frames and the calibration frames have no flash, with ``delay`` they
        have their flashes.

        ``on_shot_flashes``: a test hook, called at the start of each shot (with ``cameras``
        only) with the planned start times (controller us) of the ball flashes and of the club
        flashes. A halt later in the shot does not change them.

        ``on_cal_flashes``: a test hook, called for each calibration sequence that fires, with the
        start times of its flashes (controller us) and the width of a flash (us).

        ``on_watch_flash``: a test hook, called for each watch flash with its start time (controller
        us) and its width (us). With ``camera_sync delay`` also without ``cameras``.

        ``reset_reason``, ``health_failed``: the fields ``reset`` and ``failed`` of ``hello``
        (protocol 7 and later). They stay after a ``restart``; a test can change the attributes."""
        if proto not in PROTOS:
            raise ValueError("proto must be 2, 3, 4, 5, 6, 7, 8, 9, 10 or 11")
        self.proto = proto
        self.fw = fw_version(proto)
        self.reset_reason = reset_reason
        self.health_failed = tuple(health_failed)
        #: With club flashes: the time from the radar detection to the microphone edge. None: no
        #: edge comes (no sound), so the shot has the predicted ball flashes or no ball flash.
        self.club_mic_delay_us: int | None = CLUB_MIC_DELAY_US
        #: With ``club_auto`` 1 or 2: the club speed that the radar measures. None: no value.
        self.club_speed_mps: float | None = CLUB_SPEED_MPS
        #: With ``club_auto`` 2: the pass time after the radar detection. None: no estimate.
        self.club_pass_after_us: int | None = CLUB_PASS_AFTER_US
        #: With ``club_auto`` 2: more microphone edges (after the radar detection, us), before the
        #: impact sound, for example a sound of the room.
        self.club_early_edges_us: tuple[int, ...] = ()
        #: With ``club_auto`` 2: the estimates of each shot, in place of the one from
        #: ``club_speed_mps`` and ``club_pass_after_us``. None: that one.
        self.club_estimates: tuple[Estimate, ...] | None = None
        self.on_watch_frame = on_watch_frame
        self.on_cal_frame = on_cal_frame
        self.stream = stream
        self.on_shot_flashes = on_shot_flashes
        self.on_cal_flashes = on_cal_flashes
        self.on_watch_flash = on_watch_flash
        self.watch_late_us = watch_late_us
        self.cal_late_us = cal_late_us
        self.stop_records_delay_s = stop_records_delay_s
        self.stop_shot_before_ack = stop_shot_before_ack
        self.output = output
        self._rng = random.Random(seed)
        self._stepped_us = 0  # the time of the last complete step, see wait_stepped
        self._seed = self._rng.randrange(2**31)
        self.bank_mv = bank_mv
        self.ring_s = ring_s
        self.cameras = cameras
        self.on_camera_trigger = on_camera_trigger
        self.player = player
        self.shot_every_s = None if player is not None else shot_every_s
        self._tick_s = tick_s
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self.clock = SimClock()
        if player is not None:
            player.attach(self.clock)
        #: All command lines that arrived, as received (for tests).
        self.lines_received: list[str] = []
        self._thread = threading.Thread(target=self._loop, name="sim-controller", daemon=True)
        self._boot_gen = 0
        self._current_req: int | None = None
        self._reset_state()

    # --- state -------------------------------------------------------------------------------

    def _reset_state(self) -> None:
        self.boot = self._rng.randrange(1, 2**32)
        self.settings: dict[str, Any] = cfg.default_settings(self.proto)
        self.radar = SyntheticRadar(self._seed + self._boot_gen)
        self.seq = "idle"  # idle, ready, shot, lockout
        self.mode: str | None = None  # normal or bench while armed
        self._arm_end_us = 0
        self._last_user_us = 0
        self._disarm_after_shot = False
        # A fault or the end of the arm time during a shot: (reason, fault, watch why). The
        # lock-out finds the disarmed strobe at its first poll (shot.c 1150-1158).
        self._lockout_idle: tuple[str, bool, str] | None = None
        self._lockout_idle_at_us = 0
        # A fault that the monitor finds at the end of a flash sequence (strobe.c 456-458).
        self._pending_fault: tuple[int, str] | None = None
        # The console waits for the end of a flash sequence (strobe_disarm, strobe.c 643-653):
        # the lines and the acks that wait, and the end of the wait.
        self._console_until_us: int | None = None
        self._console: deque[str | _PendingAck] = deque()
        self._console_active = False
        self._shot: ShotRun | None = None
        self._lockout_end_us = 0
        self._next_auto_us = 0
        self.shot_id = 0
        self.ignored_triggers = 0
        self._last_shot: dict[str, Any] | None = None  # the last ``shot`` record that was sent
        self._shot_flashes = 0  # the flashes of the shot records that were sent
        # Rule R15: the start times of the last shot flashes. Only a restart clears them.
        self._shot_starts: deque[int] = deque(maxlen=SHOT_WINDOW_MAX)
        self._recorded_mv = -1  # the bank voltage at the start of the arm
        self._last_fault = "none"
        self._ignored: deque[dict[str, Any]] = deque(maxlen=EVENT_RING)
        self._mic_events: deque[int] = deque(maxlen=EVENT_RING)
        self._shot_times: deque[tuple[int, int]] = deque(maxlen=EVENT_RING)
        self.dump_no = 0
        self.dump_active = False
        self._dump_abort: str | None = None
        # Protocol 3: the ball gate and the watch frames.
        self.gate_open = False
        self._gate_pending = False  # ball present waits for the end of the last watch frame
        self._gate_until_us = 0
        self._gated: deque[tuple[int, str]] = deque(maxlen=EVENT_RING)
        self.gated_triggers = 0
        self.watch_on = False
        self._watch: dict[str, int] = {}
        self._last_watch_frame_us: int | None = None
        self._pair: tuple[str | None, bool] | None = None  # the last (gate, watch) sent
        self.watch_frames_total = 0
        self.watch_flashes_total = 0
        self._radar_holdoff_us = 0  # a gated radar detection: no detection until this time
        # Protocol 6: the calibration frames. The start times of the last calibration sequences
        # (rule R14) stay through stop, disarm, a fault and a new arm: only a restart of the
        # controller (this method) clears them.
        self._cal: cal.CalRun | None = None
        # A fault or the end of the arm time in a calibration frame: (reason, fault). The
        # sequencer finds it at the end of the frame.
        self._cal_idle: tuple[str, bool] | None = None
        self._cal_starts: deque[int] = deque(maxlen=cal.CAL_WINDOW_MAX)
        self._cal_no = 0
        self._cal_flashes = 0
        self._last_cal_camera_us: int | None = None  # also after stop and a new arm
        self._last_flash_end_us: int | None = None  # of any flash (rule R3)
        self._sess_mode: str | None = None  # the mode of the last arm (also after its end)
        # stop or disarm: the sequencer sends its last records at this time (us), then IDLE.
        self._idle_due_us: int | None = None
        self._idle_args: tuple[str, str] = ("", "stop")

    @property
    def armed(self) -> bool:
        return self.mode is not None

    # --- start and stop ------------------------------------------------------------------------

    def start(self) -> None:
        self.send_hello()  # the start-up hello (nobody receives it if no client is connected)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        with self._lock:
            self._boot_gen += 1  # stops a running dump
        if self._thread.is_alive():
            self._thread.join(timeout=2)

    # --- output helpers ------------------------------------------------------------------------

    def _send_record(self, raw: dict[str, Any]) -> None:
        self.output.send(dumps_record(raw), raw["t"])

    def _send_text(self, text: str) -> None:
        for line in text.splitlines():
            if line:
                self.output.send(line, "text")

    def send_hello(self) -> None:
        record: dict[str, Any] = {
            "t": "hello",
            "fw": self.fw,
            "proto": self.proto,
            "now_us": self.clock.now_us(),
            "boot": self.boot,
            "ring_s": self.ring_s,
        }
        if self.proto >= 7:
            record["reset"] = self.reset_reason
            record["failed"] = list(self.health_failed)
        record["sim"] = True
        self._send_record(record)

    def _send_state_ready(self, seconds: int | None = None) -> None:
        if seconds is None:
            left = self._arm_end_us - self.clock.now_us()
            seconds = max(0, (left + 999_999) // 1_000_000)
        record: dict[str, Any] = {"t": "state", "state": "ready", "mode": self.mode}
        record["seconds"] = seconds
        if self.proto >= 3:
            pair = (self._gate_value(), self.watch_on)
            record["gate"], record["watch"] = pair
            self._pair = pair
        self._send_record(record)

    # --- protocol 3: the ball gate and the watch frames ---------------------------------------

    def _gate_applies(self) -> bool:
        """Rule R12: a normal arm with ``ball_gate`` 1 (bench arm has no gate)."""
        return self.proto >= 3 and self.mode == "normal" and int(self.settings["ball_gate"]) == 1

    def _gate_value(self) -> str | None:
        if not self._gate_applies():
            return None
        return "open" if self.gate_open else "closed"

    def _watch_should_run(self) -> bool:
        """Rule R13."""
        return (
            self._gate_applies()
            and self.seq == "ready"
            and not self.gate_open
            and not self._gate_pending
            and int(self.settings["watch_hz"]) > 0
        )

    def _begin_watch(self, now: int) -> None:
        """The watch frames run from now (the start record follows the state record)."""
        hz = int(self.settings["watch_hz"])
        period = 1_000_000 // hz
        # Frame 0: 5 ms after the start record, and one period or more after the last
        # calibration frame.
        now = cal.watch_start_us(now + WATCH_START_DELAY_US, self._last_cal_camera_us, period)
        self._watch = {
            "start_us": now,
            "period_us": period,
            "flash_div": int(self.settings["watch_flash_div"]),
            "width_us": int(self.settings["watch_flash_width_us"]),
            "i": 0,
            "frames": 0,
            "flashes": 0,
            "no_shutter": 0,
            "late": 0,
            "gated": 0,
            "next_tick_us": now + 1_000_000,
        }
        self.watch_on = True

    def _send_watch_start(self) -> None:
        w = self._watch
        self._send_record(
            {
                "t": "watch",
                "ev": "start",
                "start_us": w["start_us"],
                "period_us": w["period_us"],
                "flash_div": w["flash_div"],
                "width_us": w["width_us"],
            }
        )

    def _watch_counts(self) -> dict[str, int]:
        w = self._watch
        return {k: w.get(k, 0) for k in ("frames", "flashes", "no_shutter", "late", "gated")}

    def _stop_watch(self, why: str) -> None:
        if not self.watch_on:
            return
        self.watch_on = False
        self._send_record({"t": "watch", "ev": "stop", **self._watch_counts(), "why": why})

    def _watch_step(self, now: int) -> None:
        """The watch frames of the schedule up to ``now``: frame i at start + i x period. A
        frame later than a quarter period is skipped; the index still counts."""
        w = self._watch
        while True:
            due = w["start_us"] + w["i"] * w["period_us"]
            hook = self.watch_late_us
            late = 0
            if hook is not None:
                with contextlib.suppress(Exception):
                    late = max(0, int(hook(w["i"])))
            when = due + late
            if when > now and late <= w["period_us"] // 4:
                break
            if due > now:
                break
            i = w["i"]
            w["i"] += 1
            if late > w["period_us"] // 4 or now - due > w["period_us"] // 4:
                continue  # late by more than a quarter period: skip, do not catch up
            due = when
            lit = w["flash_div"] > 0 and i % w["flash_div"] == 0
            w["frames"] += 1
            self.watch_frames_total += 1
            self._last_watch_frame_us = due
            if lit:
                delayed = self.settings["camera_sync"] == "delay"
                if delayed or (self.cameras and self.stream is None):
                    w["flashes"] += 1
                    self.watch_flashes_total += 1
                    self._flash_end(due + w["width_us"])
                    flash_hook = self.on_watch_flash
                    if flash_hook is not None:
                        at = due + int(self.settings["camera_delay_us"]) if delayed else due
                        with contextlib.suppress(Exception):
                            flash_hook(at, w["width_us"])
                else:
                    w["no_shutter"] += 1  # no shutter signal: no watch flash
            hook = self.on_watch_frame
            if hook is not None and self.cameras:
                with contextlib.suppress(Exception):
                    hook(due, lit and self.cameras)
        if now >= w["next_tick_us"]:
            while w["next_tick_us"] <= now:  # one tick record, no catch-up
                w["next_tick_us"] += 1_000_000
            self._send_record({"t": "watch", "ev": "tick", **self._watch_counts()})

    def _update_watch(self, now: int, why: str = "disarm") -> None:
        """Start or stop the watch frames by rule R13; a ``state`` record when the pair
        (gate, watch) changes (not during a shot or the lock-out)."""
        if self.proto < 3 or self._cal is not None:
            return  # the calibration frames send their own records
        run = self._watch_should_run()
        started = False
        if run and not self.watch_on:
            self._begin_watch(now)
            started = True
        elif not run and self.watch_on:
            self._stop_watch(why)
        # Firmware 0.5.0: the state record first, then the watch start record. No state record
        # while 'ball present' waits (it sends its own).
        if self.seq == "ready" and self.armed and not self._gate_pending:
            self._state_if_changed()
        if started:
            self._send_watch_start()
        if self.watch_on:
            self._watch_step(now)

    def _state_if_changed(self) -> None:
        if (self._gate_value(), self.watch_on) != self._pair:
            self._send_state_ready()

    def _close_gate(self) -> None:
        self.gate_open = False
        self._gate_pending = False
        self._gate_until_us = 0

    def _gated_trigger(self, source: str, now: int) -> None:
        self.gated_triggers += 1
        self._gated.append((now, source))
        if self.watch_on:
            self._watch["gated"] += 1

    def _gate_blocks(self) -> bool:
        """Rule R12: a trigger in READY with the gate closed does not start a shot."""
        return self._gate_applies() and self.seq == "ready" and not self.gate_open

    def _cmd_ball(self, args: list[str]) -> _Result:
        if self.proto < 3:
            return _Result(False, console.UNKNOWN_COMMAND % "ball")
        if not args:
            return _Result(True, "\n".join(self._ball_lines()))
        if args == ["absent"]:
            if not self.gate_open:
                return _Result(True, "The ball gate was not open.")
            self._close_gate()
            self._update_watch(self.clock.now_us())
            return _Result(True, "The ball gate is closed.")
        if args != ["present"]:
            return _Result(False, "Refused: Use: ball, ball present or ball absent.")
        if self.gate_open and self._gate_applies():
            return _Result(True, "The ball gate is already open.")
        reason = self._ball_present_refusal()
        if reason:
            return _Result(False, reason)
        now = self.clock.now_us()
        self._gate_pending = True
        self._stop_watch("ball present")
        wait_s = max(0, self._watch_frame_end() - now) / 1e6

        def open_gate() -> _Result:
            self._gate_pending = False
            reason = self._ball_present_refusal()
            if reason:
                self._update_watch(self.clock.now_us())  # the watch frames again
                return _Result(False, reason)
            hold = int(self.settings["ball_hold_s"])
            # Firmware 0.5.0: the state record (open, no watch), then the gate opens, then
            # the ack.
            self.gate_open = True
            self._send_state_ready()
            self._gate_until_us = self.clock.now_us() + hold * 1_000_000
            self._radar_holdoff_us = 0  # the radar detector listens at once
            return _Result(True, f"Ball gate open for {hold} s.")

        return _Result(True, "", then=open_gate, wait_s=wait_s)

    def _watch_frame_end(self) -> int:
        """The end of the last watch frame (0: no watch frame)."""
        last = self._last_watch_frame_us
        if last is None:
            return 0
        return last + max(int(self.settings["trigger_high_us"]), WATCH_FRAME_END_US)

    def _ball_present_refusal(self) -> str:
        """The refusal texts of firmware 0.5.0 (controller link 8.6)."""
        if not self.armed:
            return "Refused: The sequencer is IDLE. The ball gate is only in a normal arm."
        if self.mode != "normal":
            return "Refused: A bench arm has no ball gate."
        if int(self.settings["ball_gate"]) != 1:
            return "Refused: The ball gate is off (ball_gate 0)."
        if self.seq != "ready":
            return "Refused: A shot or the lock-out is in progress."
        if self._cal is not None:
            return f"Refused: {cal.REQUEST_BUSY}"
        return ""

    def _ball_lines(self) -> list[str]:
        """The lines of ``ball``, and the end of ``status`` (firmware 0.5.0 and later)."""
        left = self._gate_until_us - self.clock.now_us()
        return console.ball_lines(
            gate=self._gate_value(),
            hold_left_s=max(0, (left + 999_999) // 1_000_000),
            watch=self._watch if self.watch_on else None,
            settings=self.settings,
            counts=self._watch_counts(),
            gated=self.gated_triggers,
        )

    # --- protocol 6: the calibration frames ----------------------------------------------------

    def _flash_end(self, end_us: int) -> None:
        self._last_flash_end_us = max(end_us, self._last_flash_end_us or 0)

    def _cmd_calframes(self, args: list[str]) -> _Result:
        """``calframes [frames]``: only a request. The sequencer triggers the frames
        (``_cal_step``)."""
        if self.proto < 6:
            return _Result(False, console.UNKNOWN_COMMAND % "calframes")
        if len(args) > 1:
            return _Result(False, f"Refused: {cal.REQUEST_USAGE}")
        frames = cfg.parse_u32(args[0], 1, cal.CAL_FRAMES_MAX) if args else 1
        s = self.settings
        gate = None
        if self._sess_mode == "normal" and int(s["ball_gate"]) == 1:
            gate = "open" if self.gate_open else "closed"
        reason = cal.request_refusal(
            # Disarmed in READY (the last records of a stop did not come yet): IDLE.
            seq_idle=self.seq == "idle" or (self.seq == "ready" and not self.armed),
            seq_ready=self.seq == "ready",
            mode=self._sess_mode,
            ball_gate=int(s["ball_gate"]),
            gate=gate,
            cal_running=self._cal is not None,
            frames=frames or 0,
            used=cal.used_in_window(self._cal_starts, self.clock.now_us()),
        )
        if frames is None or reason is not None:
            return _Result(False, f"Refused: {reason}")
        count, width, period = (int(s[n]) for n in cfg.CAL_NAMES)
        try:
            cfg.check_flash_pattern(count, width, period)
        except ValueError as exc:
            return _Result(False, f"Refused: {cal.REQUEST_SETTINGS}{exc}")
        self._cal_no += 1
        self._cal = cal.CalRun(self._cal_no, frames, count, width, period)
        return _Result(True, cal.ANSWER % (frames, count, width, period))

    def _cal_step(self, now: int) -> None:
        """The calibration frames up to ``now`` (never after the end of the arm time)."""
        run = self._cal
        if run is None or run.halt is not None or self._idle_due_us is not None:
            return
        now = min(now, self._arm_end_us - 1)
        if run.phase != "run" and not self._cal_begin(run, now):
            return
        while True:
            frame = run.frame
            if frame is None:
                if run.triggered == run.frames:
                    self._end_cal(None)
                    return
                # A late frame moves the frames after it (firmware cal_frame_due_us).
                due = cal.frame_due_us(run.start_us, run.triggered, self._last_cal_camera_us)
                # Only the hook and the end of the frame before make a frame late, not a step
                # that runs late: the times of the records are the planned times.
                hook = self.cal_late_us
                late = 0
                if hook is not None:
                    with contextlib.suppress(Exception):
                        late = max(0, int(hook(run.triggered)))
                at = max(due + late, run.free_us)
                if now < at:
                    return
                if cal.too_late(run.triggered, due, at):
                    self._end_cal(cal.END_LATE)
                    return
                self._cal_trigger(run, at)
                continue
            if frame.flash_at_us is not None and not frame.decided:
                if now < frame.flash_at_us:
                    return
                frame.decided = True
                if frame.near:  # firmware cal_flash_plan(): no flash, and the next frames come
                    frame.error = cal.FLASH_NEAR
                else:
                    frame.error = self._cal_flash(run, frame.flash_at_us)
                frame.fired = frame.error is None
            if now < frame.end_us:
                return
            run.free_us = frame.end_us
            self._send_cal_frame(run)
            if frame.error is not None and not frame.near:
                self._end_cal(cal.END_REFUSED)
                return

    def _cal_begin(self, run: cal.CalRun, now: int) -> bool:
        """The start of the frames: stop the watch frames, wait for the end of the last one,
        then the ``cal`` start record. True when the frames run."""
        if self.seq != "ready" or not self.armed or self._gate_value() != "closed":
            self._end_cal(cal.END_NOT_READY)
            return False
        if run.phase == "request" and self.watch_on:
            self._stop_watch("calibration")
            run.phase, run.wait_until_us = "wait", self._watch_frame_end()
        if run.phase == "wait" and now < run.wait_until_us:
            return False
        self._state_if_changed()
        run.phase, run.start_us = (
            "run",
            cal.start_us(
                now + cal.CAL_START_DELAY_US,
                self._last_cal_camera_us,
                self._last_watch_frame_us,
                self._watch.get("period_us", 0),
            ),
        )
        self._send_record(
            {
                "t": "cal",
                "ev": "start",
                "cal": run.number,
                "frames": run.frames,
                "start_us": run.start_us,
                "period_us": cal.CAL_FRAME_PERIOD_US,
                "flash": run.flash,
                "used": cal.used_in_window(self._cal_starts, now),
                "max": cal.CAL_WINDOW_MAX,
                "window_s": cal.CAL_WINDOW_US // 1_000_000,
            }
        )
        return True

    def _cal_trigger(self, run: cal.CalRun, camera_us: int) -> None:
        run.frame = cal.begin_frame(
            run,
            camera_us,
            self.settings,
            self.bank_mv,
            cameras=self.cameras and self.stream is None,
            proto=self.proto,
            last_start_us=self._cal_starts[-1] if self._cal_starts else None,
        )
        run.triggered += 1
        self._last_cal_camera_us = camera_us
        hook = self.on_cal_frame
        if hook is not None and self.cameras:
            with contextlib.suppress(Exception):
                hook(camera_us, run.frame.index, run.number)

    def _cal_flash(self, run: cal.CalRun, at: int) -> str | None:
        """Rule R14: one calibration sequence at ``at`` (the strobe module of the firmware,
        ``strobe_cal_flash``). None, or the reason of a refusal. This is the only place that
        gives calibration flashes. It does not change the arm."""
        reason = cal.flash_refusal(
            armed=self.armed and at < self._arm_end_us,
            mode=self.mode,
            seq_running=self.seq == "shot",
            count=run.count,
            width_us=run.width_us,
            period_us=run.period_us,
            now_us=at,
            last_end_us=self._last_flash_end_us,
            starts=self._cal_starts,
        )
        if reason is None:
            self._cal_starts.append(at)
            self._flash_end(at + (run.count - 1) * run.period_us + run.width_us)
            self._cal_flashes += run.count
            run.flashes += run.count
            hook = self.on_cal_flashes
            if hook is not None:
                with contextlib.suppress(Exception):
                    hook([at + k * run.period_us for k in range(run.count)], run.width_us)
        return reason

    def _send_cal_frame(self, run: cal.CalRun) -> None:
        frame = run.frame
        assert frame is not None
        run.complete = run.complete and frame.fired
        run.frame = None
        self._send_record(cal.frame_record(run, frame))

    def _end_cal(self, reason: str | None) -> None:
        """The ``cal`` end record (after the record of a frame that a halt cut)."""
        run = self._cal
        if run is None:
            return
        if run.frame is not None:
            self._send_cal_frame(run)
        self._cal = None
        complete = reason is None and run.complete and run.triggered == run.frames
        self._send_record(
            {
                "t": "cal",
                "ev": "end",
                "cal": run.number,
                "frames": run.triggered,
                "flashes": run.flashes,
                "complete": complete,
                "reason": reason,
            }
        )

    def _halt_cal(self, cause: str, at: int) -> None:
        """A halt (``cause``, records.CAUSES) during the calibration frames: no more frames
        and no more flashes. The end records come at IDLE (``_go_idle``)."""
        if self._cal is not None and self._cal.phase != "request":
            self._cal_step(at)
        run = self._cal
        if run is None or run.halt is not None:
            return
        # Firmware cal_frame(): a wait ends at a stop or a disarm, so the frame has the reason of
        # the end. After a fault or the end of the arm time, strobe_cal_flash() refuses.
        errors = {**CAUSES, "stop": REASON_STOP, "disarm": REASON_DISARM}
        run.halt, run.halt_cuts = (errors[cause], at), cause in ("stop", "disarm")
        seq_end = self._cal_seq_end()
        if run.halt_cuts and seq_end is not None and at < seq_end:
            self._console_until_us = seq_end  # strobe_disarm() waits, as in a shot

    def _idle_after_cal_frame(self, reason: str, *, fault: bool) -> None:
        """A fault or the end of the arm time: the strobe is disarmed at once. The sequencer
        finds it at the end of the calibration frame in progress, then it goes to IDLE."""
        self._cal_idle = (reason, fault)
        self.mode = None
        self._close_gate()
        self._cal_idle_step(self.clock.now_us())

    def _cal_idle_step(self, now: int | None = None) -> None:
        """The IDLE of ``_idle_after_cal_frame`` if it is due (``now`` None: at once)."""
        if self._cal_idle is None:
            return
        run = self._cal
        frame = None if run is None or run.halt_cuts else run.frame
        if now is None or frame is None or now >= frame.end_us:
            reason, fault = self._cal_idle
            self._go_idle(reason, fault=fault, aborted=fault)

    def _cal_seq_end(self) -> int | None:
        """The end of the flash sequence of the calibration frame in progress, or None."""
        frame = None if self._cal is None else self._cal.frame
        return None if frame is None else frame.seq_end_us

    # --- commands ------------------------------------------------------------------------------

    def handle_line(self, line: str) -> None:
        """One line from the computer (without the line end)."""
        self.lines_received.append(line)
        with self._lock:
            if self._console_active or self._console or self._console_busy():
                # The console waits for the flash sequence, the active command, or the shot ack.
                self._console.append(line)
                return
            self._console_active = True
            gen = self._boot_gen
        try:
            self._handle(line)
        finally:
            with self._lock:
                if gen == self._boot_gen:
                    self._console_active = False

    def _console_busy(self) -> bool:
        until = self._console_until_us
        return until is not None and self.clock.now_us() < until

    def _run_console(self) -> None:
        """The lines and the acks that waited for the flash sequence or for IDLE."""
        while True:
            with self._lock:
                if self._console_active or not self._console or self._console_busy():
                    return
                head = self._console[0]
                if (
                    isinstance(head, _PendingAck)
                    and head.wait_idle
                    and self._idle_due_us is not None
                ):
                    return
                item = self._console.popleft()
                self._console_active = True
                gen = self._boot_gen
            try:
                if isinstance(item, _PendingAck):
                    item.send()
                else:
                    self._handle(item)
            finally:
                with self._lock:
                    if gen == self._boot_gen:
                        self._console_active = False

    def _handle(self, line: str) -> None:
        line = console.without_ignored(line)
        # Firmware cmdline.c line_done(): of a line that is too long, only the first 127
        # characters are read, for the request number.
        req, command = console.read_line(line[:MAX_LINE])
        command = command.strip()
        refusal = None
        if len(line) > MAX_LINE:
            refusal = console.LINE_TOO_LONG
        elif req == 0:
            refusal = console.BAD_REQUEST
        elif not command:
            if req is None:
                return
            refusal = console.NO_COMMAND
        if refusal is not None:
            with self._lock:  # no number: a console text, no ack
                self._send_ack(req or None, "", _Result(False, refusal))
            return
        word = command.split()[0][: console.MAX_WORD]
        delay = self.output.faults.ack_delay_s.get(word, 0.0)
        with self._lock:
            gen = self._boot_gen
            self._current_req = req
            result = self._do(command)
            if result.then is None and delay <= 0:
                self._finish_handle(gen, req, word, result)
                return
        if result.then is not None:
            # ball present: the ack comes after the gate opened (a test delay is part of
            # the wait). A watch 'set' waits for IDLE.
            if result.until_idle:
                time.sleep(delay)
                self._wait_for_idle(gen, result.wait_s)
            else:
                time.sleep(result.wait_s + delay)
            with self._lock:
                if gen != self._boot_gen:
                    return
                result = result.then()
                self._finish_handle(gen, req, word, result)
            return
        if delay > 0:
            time.sleep(delay)
        with self._lock:
            self._finish_handle(gen, req, word, result)

    def _wait_for_idle(self, gen: int, longest_s: float) -> None:
        """Wait (without the lock) until the sequencer is IDLE, ``longest_s`` at most. The
        thread of the sequencer possibly runs this line (``_run_console``), so the steps of the
        sequencer are done here also."""
        end = time.monotonic() + longest_s
        while True:
            with self._lock:
                if gen != self._boot_gen:
                    return
                self._tick()
                if self.seq == "idle":
                    return
            if time.monotonic() >= end:
                return
            time.sleep(self._tick_s)

    def _finish_handle(self, gen: int, req: int | None, word: str, result: _Result) -> None:
        """Send the ack now or queue it behind the flash sequence or shot idle (under lock)."""
        if gen != self._boot_gen:
            return  # the controller restarted meanwhile: no answer

        def send_ack() -> None:
            with self._lock:
                if gen != self._boot_gen:
                    return  # the controller restarted meanwhile: no answer
                self._send_ack(req, word, result)

        wait_idle = result.wait_idle and self._idle_due_us is not None
        if self._console_busy() or wait_idle:
            self._console.appendleft(_PendingAck(send_ack, wait_idle=wait_idle))
            return
        send_ack()

    def _send_ack(self, req: int | None, word: str, result: _Result) -> None:
        self._send_text(result.console)
        if req is None:
            self._send_text(result.text)
        else:
            ack: dict[str, Any] = {"t": "ack", "req": req, "cmd": word, "ok": result.ok}
            ack["text"] = console.ack_text(result.text)
            if result.extra:
                ack.update(result.extra)
            if word == "clock" and result.ok:
                ack["now_us"] = self.clock.now_us()  # when the record is made
            self._send_record(ack)
        if result.after_ack is not None:
            result.after_ack()

    def _do(self, command: str) -> _Result:
        words = command.split()
        name, args = words[0], words[1:]
        handler = self._handlers().get(name)
        if handler is None:
            if name in FIRMWARE_COMMANDS:
                return _Result(False, FIRMWARE_ONLY % name)
            return _Result(False, console.UNKNOWN_COMMAND % name[: console.MAX_WORD])
        return handler(args)

    def _handlers(self) -> dict[str, Callable[[list[str]], _Result]]:
        return {
            "info": self._cmd_info,
            "ready": self._cmd_ready,
            "stop": self._cmd_stop,
            "disarm": self._cmd_disarm,
            "trig": self._cmd_trig,
            "get": self._cmd_get,
            "set": self._cmd_set,
            "clock": self._cmd_clock,
            "dump": self._cmd_dump,
            "status": self._cmd_status,
            "shot": self._cmd_shot,
            "help": self._cmd_help,
            "ball": self._cmd_ball,
            "calframes": self._cmd_calframes,
        }

    def _cmd_info(self, args: list[str]) -> _Result:
        if args:
            return _Result(False, NO_ARGUMENTS % "info")
        self.send_hello()
        return _Result(
            True,
            f"FlopShot controller firmware {self.fw}, protocol {self.proto}. "
            "SIMULATED CONTROLLER: this is not the firmware.",
        )

    def _cmd_help(self, args: list[str]) -> _Result:
        """The list goes to the console, not into the ``ack`` (controller link 7.10). ``ok`` is
        false for a wrong argument (ESP-IDF 5.5, components/console/commands.c)."""
        names = {*self._handlers(), *FIRMWARE_COMMANDS}
        if self.proto < 6:
            names.discard("calframes")
        if self.proto < 3:
            names.discard("ball")
        if not console.help_ok(args, names):
            return _Result(False, "", console=console.HELP_WRONG)
        return _Result(
            True,
            "",
            console=f"Simulated commands: info, ready [{self._ready_forms()}] [seconds], stop, "
            "disarm, trig, get [name], set <name> <value>, clock, dump [seconds], status, "
            "shot, help"
            + (", ball [present|absent]" if self.proto >= 3 else "")
            + (", calframes [frames]" if self.proto >= 6 else ""),
        )

    def _cmd_status(self, args: list[str]) -> _Result:
        if args:
            return _Result(False, NO_ARGUMENTS % "status")
        now = self.clock.now_us()
        left = self._arm_end_us - now if self.armed else 0
        lines = console.status_lines(
            console.StrobeStatus(
                mode=self.mode,
                seconds_left=max(0, (left + 999_999) // 1_000_000),
                since_user_s=max(0, now - self._last_user_us) // 1_000_000,
                bank_mv=self.bank_mv,
                recorded_mv=self._recorded_mv,
                flashes=self._shot_flashes + self.watch_flashes_total + self._cal_flashes,
                last_fault=self._last_fault,
                shot_used=(
                    shot_flashes_in_window(self._shot_starts, now) if self.proto >= 7 else None
                ),
            )
        )
        if self.proto >= 3:
            lines += self._ball_lines()
        return _Result(True, "\n".join(lines))

    def _cmd_shot(self, args: list[str]) -> _Result:
        """The sequencer state and the last shot. This command only gives text: it starts no
        shot and gives no flash (the firmware does the same)."""
        if args:
            return _Result(False, NO_ARGUMENTS % "shot")
        head = self._shot_head()
        if head is not None and self._shot is not None:
            state = console.shot_state(head, self._shot.halt, self.clock.now_us())
        else:
            state = self.seq.upper()
        return _Result(
            True, "\n".join(console.shot_lines(state, self.ignored_triggers, self._last_shot))
        )

    def _ready_forms(self) -> str:
        """The forms of ``ready`` for the help text. Protocol 5 adds ``extend``."""
        return "bench|auto|extend" if self.proto >= 5 else "bench|auto"

    def _cmd_ready(self, args: list[str]) -> _Result:
        """``ready [seconds]``, ``ready bench``, ``ready auto`` and, from protocol 5,
        ``ready extend``. Only the kinds "normal" and "bench" can start an arm. Before protocol
        5, the word ``extend`` is a wrong argument: the refusals below do not change the arm."""
        kind = "normal"
        if args and args[0] in self._ready_forms().split("|"):
            kind, args = args[0], args[1:]
        if len(args) > 1:
            return _Result(False, READY_USAGE if self.proto >= 5 else READY_USAGE_4)
        seconds = cfg.parse_u32(args[0], MIN_ARM_S, MAX_ARM_S) if args else DEFAULT_ARM_S
        if seconds is None:
            return _Result(False, REASON_ARM_TIME)
        self._idle_now()  # the last records of a stop first
        now = self.clock.now_us()
        end = now + seconds * 1_000_000
        if self.seq == "idle":
            if kind == "auto":
                return _Result(False, REASON_AUTO_ONLY)
            if kind not in ("normal", "bench"):  # "extend": it never starts an arm
                return _Result(False, REASON_EXTEND_ONLY)
            lo, hi = NORMAL_BANK_MV
            if self.bank_mv > hi:
                return _Result(False, REASON_BANK_HIGH)
            if kind == "normal" and self.bank_mv < lo:
                return _Result(False, REASON_BANK_LOW)
            self.mode = kind
            self._recorded_mv = self.bank_mv
            self._arm_end_us = end
            self._last_user_us = now
            self._disarm_after_shot = False
            self.seq = "ready"
            self._next_auto_us = now + int((self.shot_every_s or 0) * 1_000_000)
            self._arm_records(seconds)
            lines = [ARMED % (kind, seconds)]
            if kind == "bench":
                lines.append(ARMED_BENCH)
            lines.append(console.volts("Bank voltage at arm:", self.bank_mv))
            return _Result(True, "\n".join(lines))
        # An arm session runs (strobe_ready_decide), possibly with a disarmed strobe (a shot or
        # the lock-out after a disarm, a fault or the end of the arm time).
        if self._sess_mode == "bench":
            return _Result(False, REASON_BENCH)
        if kind == "bench":
            return _Result(False, REASON_MODE)
        return self._extend(kind == "auto", seconds, now)

    def _extend(self, auto: bool, seconds: int, now: int) -> _Result:
        """An extension of a running normal arm, as firmware 0.4.0 does it (strobe.c
        strobe_extend, strobe_logic.c strobe_check_extend and strobe_extend_deadline_us)."""
        if not self.armed or now >= self._arm_end_us:
            # The strobe is not armed (for example the arm time ended during a shot). The
            # sequencer goes to IDLE after the shot, so a new 'ready' is needed.
            return _Result(False, f"Refused: {NOT_ARMED}")
        limit_s = int(self.settings["auto_limit_s"])
        end = now + seconds * 1_000_000
        if auto:
            if limit_s == 0:
                return _Result(False, REASON_AUTO_OFF)
            if now - self._last_user_us > limit_s * 1_000_000:
                return _Result(False, REASON_AUTO_LATE)
            cap = self._last_user_us + limit_s * 1_000_000
            # Firmware 0.4.0 (review F6): refused if less than 1 s remains to the cap.
            if cap - now < 1_000_000:
                return _Result(False, REASON_AUTO_SHORT)
            # Section 7.4: not later than auto_limit_s after the last user extension.
            end = min(end, cap)
        else:
            self._last_user_us = now
        self._arm_end_us = end
        left = end - now
        # Rounded up, as firmware 0.4.0 (strobe_granted_s): never less than the real arm time.
        granted = 0 if left <= 0 else (left + 999_999) // 1_000_000
        self._send_state_ready(granted)
        lines = [EXTENDED % ("Automatic" if auto else "User", granted)]
        if granted < seconds:
            lines.append(EXTENDED_SHORT)
        if limit_s == 0:
            lines.append(EXTENDED_AUTO_OFF)
        else:
            since_s = max(0, now - self._last_user_us) // 1_000_000
            lines.append(EXTENDED_AUTO_LEFT % max(0, limit_s - since_s))
        return _Result(True, "\n".join(lines))

    def _arm_records(self, seconds: int) -> None:
        """The records of a new arm: protocol 3 sends the state record with the pair (gate,
        watch), then the watch start record."""
        self._sess_mode = self.mode
        if self.proto >= 3:
            self._pair = None
            self._update_watch(self.clock.now_us())
            if self._pair is None:
                self._send_state_ready(seconds)
        else:
            self._send_state_ready(seconds)

    @staticmethod
    def _disarm_text(word: str, text: str, args: list[str]) -> str:
        """The answer of ``stop`` and ``disarm``: they operate also with wrong arguments."""
        return "\n".join([text, ARGUMENTS_IGNORED % word]) if args else text

    def _cmd_stop(self, args: list[str]) -> _Result:
        text = self._disarm_text("stop", STOPPED, args)
        if self.seq == "idle" and not self.armed:
            return _Result(True, text)
        in_shot = self._halt_shot("stop")
        self._halt_cal("stop", self.clock.now_us())
        self._disarm_soon(REASON_STOP_SHOT if in_shot else REASON_STOP, "stop")
        return _Result(
            True,
            text,
            wait_idle=in_shot and self.stop_shot_before_ack and self._idle_due_us is not None,
        )

    def _cmd_disarm(self, args: list[str]) -> _Result:
        text = self._disarm_text("disarm", DISARMED, args)
        if self.seq == "idle" and not self.armed:
            return _Result(True, text)
        if self._idle_due_us is None and self._halt_shot("disarm"):
            # Firmware shot.c: run_shot() does not look at a disarm. The shot ends as usual
            # (its record comes at its time, without aborted), then the sequencer goes to
            # IDLE without a lock-out (1123-1126). A 'ready' in this time is refused.
            self.mode = None
            self._disarm_after_shot = True
            self._close_gate()
            return _Result(True, text)
        self._halt_cal("disarm", self.clock.now_us())
        self._disarm_soon(REASON_DISARM, "disarm")
        return _Result(True, text)

    def _shot_head(self) -> dict[str, Any] | None:
        """The ``shot`` record of the shot in progress without a halt."""
        run = self._shot
        if self.seq != "shot" or run is None:
            return None
        if run.played is not None:
            return run.played.records[0]
        return shot_head(run, cameras=self.cameras)

    def _halt_shot(self, cause: str, at_us: int | None = None) -> bool:
        """A halt (``cause``, records.CAUSES) during a shot: keep it in the shot (and in the
        played shot). True if a shot is in progress (issue #167). The halt is not before the
        camera trigger: the firmware gives the camera trigger first (shot.c 789-791)."""
        run = self._shot
        head = self._shot_head()
        if run is None or head is None:
            return False
        now = self.clock.now_us() if at_us is None else at_us
        at = max(now, int(head["camera_us"]))
        seq_end = halt_fate(head, None).seq_end_us
        planned = head.get("flash_us") or []
        if cause in ("stop", "disarm") and seq_end is not None and planned[0] <= now < seq_end:
            # strobe_disarm() waits for the end of the sequence (strobe.c 643-653), and the
            # console with it: its ack and the next lines come after the sequence.
            self._console_until_us = seq_end
        run.halt = add_halt(run.halt, cause, at)
        if run.played is not None and self.player is not None:
            played = self.player.halt(run.id, run.halt)
            if played is not None:
                run.played = played
        return True

    def _shot_fate(self) -> Any:
        run = self._shot
        head = self._shot_head()
        if run is None or head is None or run.halt is None:
            return None
        return halt_fate(head, run.halt)

    def _disarm_soon(self, reason: str, why: str) -> None:
        """stop, disarm: disarmed at once; the sequencer sends its last records (the shot
        record of a shot that ends, the watch stop, state idle) after the ack. A ``stop``
        during the flash sequence acts at the end of the sequence (issue #167)."""
        if self._idle_due_us is not None or self._cal_idle is not None:
            return  # IDLE comes in some ms
        self.mode = None
        self._close_gate()
        self._idle_args = (reason, why)
        now = self.clock.now_us()
        fate = self._shot_fate()
        cut = None if fate is None else fate.cut_us
        start = now if cut is None else max(now, cut)
        if self._console_until_us is not None:
            start = max(start, self._console_until_us)
        self._idle_due_us = start + round(self.stop_records_delay_s * 1e6)
        if self.stop_records_delay_s <= 0 and start <= now:
            self._idle_now()

    def _idle_now(self) -> None:
        if self._idle_due_us is None:
            return
        self._idle_due_us = None
        reason, why = self._idle_args
        self._go_idle(reason, fault=False, aborted=True, why=why)

    def _cmd_trig(self, args: list[str]) -> _Result:
        if args:
            return _Result(False, NO_ARGUMENTS % "trig")
        if self.seq in ("shot", "lockout"):
            self.ignored_triggers += 1  # only the count: not in the list of the dump
            return _Result(False, TRIG_BUSY)
        if not self.armed:  # IDLE, or the last records of a stop did not come yet
            return _Result(False, TRIG_IDLE)
        if self._gate_blocks():
            self._gated_trigger("manual", self.clock.now_us())
            return _Result(False, REASON_GATE)
        if self.player is not None and self.player.finished:
            return _Result(False, PLAYER_END)
        self._start_shot("manual", self.clock.now_us())
        return _Result(True, TRIG_OK)

    def _cmd_get(self, args: list[str]) -> _Result:
        if len(args) > 1:
            return _Result(False, "Refused: Use: get [name].")
        if args and args[0] not in self.settings:
            return _Result(False, f"Refused: {cfg.NOT_KNOWN}")
        if self._current_req is not None:  # section 7.3: the values only, the text is empty
            ranges = cfg.ranges(self.proto)
            return _Result(True, "", {"settings": dict(self.settings), "ranges": ranges})
        return _Result(True, "\n".join(map(self._setting_line, args or self.settings)))

    def _setting_line(self, name: str) -> str:
        return cfg.SPEC_BY_NAME[name].table_line(self.settings[name])

    def _cmd_set(self, args: list[str]) -> _Result:
        if len(args) != 2:
            return _Result(False, "Refused: Use: set <name> <value>.")
        refusal = cfg.WATCH_IDLE_ONLY
        if args[0] in cfg.RADAR_NAMES:
            refusal = cfg.RADAR_IDLE_ONLY
        elif args[0] in cfg.CLUB_NAMES:
            refusal = cfg.CLUB_IDLE_ONLY
        names = cfg.WATCH_NAMES | cfg.RADAR_NAMES | cfg.CLUB_NAMES
        idle_only = args[0] in names and args[0] in self.settings
        if args[0] == cfg.OFFSET_NAME and self.proto >= 11:  # settings_check_when
            refusal, idle_only = cfg.OFFSET_IN_SHOT, self.seq == "shot"
        if idle_only and self.armed:
            return _Result(False, refusal)
        if idle_only and self.seq != "idle":
            # Firmware settings.c settings_set: the strobe is disarmed (stop, disarm, a fault or
            # the end of the arm time) and the sequencer is not IDLE yet: wait for IDLE.
            def later() -> _Result:
                if self.seq != "idle" or self.armed:
                    return _Result(False, refusal)
                return self._apply_set(args)

            return _Result(True, "", then=later, wait_s=SET_IDLE_WAIT_S, until_idle=True)
        return self._apply_set(args)

    def _apply_set(self, args: list[str]) -> _Result:
        try:
            cfg.apply_setting(self.settings, args[0], args[1])
        except ValueError as exc:
            return _Result(False, f"Refused: {exc}")
        applies = SET_APPLIES
        if args[0] == cfg.OFFSET_NAME and self.proto >= 11:
            pass
        elif args[0] in cfg.WATCH_NAMES | cfg.CLUB_NAMES:
            applies = SET_APPLIES_WATCH
        elif args[0] in cfg.RADAR_NAMES:
            applies = SET_APPLIES_RADAR
        elif args[0] in cfg.CAL_NAMES:
            applies = SET_APPLIES_CAL
        text = f"{self._setting_line(args[0])}\n{applies}"
        if args[0] in cfg.CLUB_WARN_NAMES[: None if self.proto >= 9 else 2]:
            warning = cfg.club_wait_warning(self.settings)
            text += f"\n{warning}" if warning else ""
        return _Result(True, text)

    def _cmd_clock(self, args: list[str]) -> _Result:
        if args:
            return _Result(False, NO_ARGUMENTS % "clock")
        if self._current_req is None:
            return _Result(True, f"esp_timer {self.clock.now_us()} us")
        return _Result(True, "")  # now_us is added when the ack is made

    def _cmd_dump(self, args: list[str]) -> _Result:
        if len(args) > 1:
            return _Result(False, "Refused: Use: dump [seconds].")
        seconds = cfg.parse_u32(args[0], 1, DUMP_MAX_S) if args else DUMP_DEFAULT_S
        if seconds is None:
            return _Result(False, REASON_DUMP_TIME)
        if self.dump_active:
            return _Result(False, REASON_DUMP_BUSY)
        self.dump_no += 1
        self.dump_active = True
        self._dump_abort = None
        number, cmd_us, state, gen = self.dump_no, self.clock.now_us(), self.seq, self._boot_gen
        req = self._current_req

        def start() -> None:
            t = threading.Thread(
                target=self._dump_task,
                args=(number, req, cmd_us, seconds, state, gen),
                name="sim-dump",
                daemon=True,
            )
            t.start()

        return _Result(True, DUMP_OK % (number, seconds), after_ack=start)

    # --- sequencer -----------------------------------------------------------------------------

    def _go_idle(self, reason: str, *, fault: bool, aborted: bool, why: str = "disarm") -> None:
        self._idle_due_us = None
        self._cal_idle = None
        if self.seq == "shot" and self._shot is not None:
            self._send_shot(self._shot, aborted=aborted)
            self._shot = None
        self._end_cal(reason)
        self._stop_watch("fault" if fault else why)
        self._close_gate()
        self._pair = None
        self.seq = "idle"
        self.mode = None
        self._disarm_after_shot = False
        self._lockout_idle = None
        self._send_record({"t": "state", "state": "idle", "reason": reason, "fault": fault})

    def _start_shot(self, trigger: str, now: int) -> ShotRun:
        self.shot_id += 1
        radar_us = now if trigger == "radar" else None
        if trigger == "mic":
            mic_us: int | None = now
        elif trigger == "radar" and self.settings["mic_enable"]:
            mic_us = now + MIC_DELAY_US
        else:
            mic_us = None
        club = self.proto >= 8 and cfg.club_applies(self.settings)
        if club and trigger == "radar" and mic_us is not None:
            delay = self.club_mic_delay_us
            mic_us = None if delay is None else now + delay
        if mic_us is not None:
            if cfg.club_curve_applies(self.settings):
                self._mic_events.extend(now + t for t in self.club_early_edges_us)
            self._mic_events.append(mic_us)
            if club and mic_us > now + int(self.settings["mic_wait_ms"]) * 1000:
                mic_us = None  # after the wait: the shot does not have it
        send_at = now + int(self.settings["radar_post_ms"]) * 1000 + SEND_DELAY_US
        gate = "open" if self._gate_applies() and self.gate_open else None
        self._close_gate()  # rule R12: the gate closes at the start of a shot
        run = ShotRun(
            self.shot_id,
            trigger,
            now,
            radar_us,
            mic_us,
            send_at,
            dict(self.settings),
            self.bank_mv,
            gate=gate,
            proto=self.proto,
            club_speed_mps=self.club_speed_mps,
            club_pass_after_us=self.club_pass_after_us,
            early_edges_us=tuple(now + t for t in self.club_early_edges_us),
            club_estimates=self.club_estimates,
            stream=self.stream,
        )
        camera_us = now + CAMERA_DELAY_US  # the camera_us of the shot record
        if self.player is not None:
            played = self.player.begin(
                run.id,
                now,
                gate=gate,
                proto=self.proto,
                ignored_triggers=self.ignored_triggers,
                lockout_ms=int(self.settings["lockout_ms"]),
            )
            if played is not None:
                run.played = played
                run.send_at_us = played.send_at_us
                camera_us = played.camera_us
                if played.mic_us is not None:
                    self._mic_events.append(played.mic_us)
        if run.played is None and self.proto >= 7:
            starts = list(self._shot_starts)
            for k, at in enumerate(plan_flashes(run, cameras=self.cameras).club_us):
                if shot_budget_refusal(starts, [at]) is not None:
                    run.club_budget = k
                    break
                starts.append(at)
            planned = plan_flashes(run, cameras=self.cameras).flash_us
            run.flash_refused = shot_budget_refusal(starts, planned)
            if run.has_club:  # the wait for the microphone can end after the radar window
                end = collect_end_us(shot_head(run, cameras=self.cameras))
                run.send_at_us = max(run.send_at_us, end + SEND_DELAY_US)
        self._shot = run
        self._shot_times.append((run.id, now))
        self.seq = "shot"
        flashes_hook = self.on_shot_flashes
        if flashes_hook is not None and self.cameras:
            plan = plan_flashes(run, cameras=True)
            with contextlib.suppress(Exception):
                flashes_hook(plan.flash_us, plan.club_us)
        hook = self.on_camera_trigger
        if hook is not None and self.cameras:
            # A test hook must not stop the simulated sequencer.
            with contextlib.suppress(Exception):
                hook(camera_us)
        return run

    def _trigger(self, source: str, swing: bool) -> bool:
        """A radar or microphone trigger. True if it started a shot."""
        now = self.clock.now_us()
        if swing:
            ref = now if source == "radar" else now - MIC_DELAY_US
            self.radar.add_swing(sample_index(ref))
        enabled = (
            self.settings["radar_enable"] if source == "radar" else self.settings["mic_enable"]
        )
        if source == "mic" and self.seq == "idle":
            self._mic_events.append(now)  # section 7.5: recorded also in IDLE
        if not enabled or self.seq not in ("ready", "shot", "lockout") or not self.armed:
            return False
        if self.seq in ("shot", "lockout"):
            self.ignored_triggers += 1
            self._ignored.append({"us": now, "src": source})
            if source == "mic":
                self._mic_events.append(now)
            return False
        if self._gate_blocks():
            if source == "radar":
                if now < self._radar_holdoff_us:
                    return False  # the radar detector does not listen yet: no detection
                self._radar_holdoff_us = now + RADAR_GATED_HOLDOFF_US
            self._gated_trigger(source, now)
            if source == "mic":
                self._mic_events.append(now)
            return False
        if self.player is not None and self.player.finished:
            return False  # the played session has no more records: no shot
        self._start_shot(source, now)
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._step()
            time.sleep(self._tick_s)

    def _step(self) -> None:
        """One step of the sequencer, then the console lines that can run now."""
        with self._lock:
            self._tick()
        self._run_console()

    def _tick(self) -> None:
        now = self.clock.now_us()
        if self._idle_due_us is not None and now >= self._idle_due_us:
            self._idle_now()
        if self._pending_fault is not None and now >= self._pending_fault[0]:
            text = self._pending_fault[1]
            self._pending_fault = None
            self._fault_now(text)
        self._cal_step(now)
        self._cal_idle_step(now)
        if self.armed and now >= self._arm_end_us:
            self._halt_cal("arm_end", self._arm_end_us)
            if self.seq == "shot":
                # The end of the arm time during a shot (issue #167): strobe_flash() refuses
                # after it (strobe.c 369-372); the lock-out finds the disarm (shot.c 1147).
                self._halt_shot("arm_end", self._arm_end_us)
                self.mode = None
                self._lockout_idle = (REASON_DISARM, False, "disarm")
            elif now >= (self._cal_seq_end() or 0):  # a flash sequence runs to its end
                self._idle_after_cal_frame(REASON_DISARM, fault=False)
        if (
            self.seq == "shot"
            and self._shot is not None
            and self._idle_due_us is None  # after a stop the shot ends at IDLE
            and now >= self._shot.send_at_us
        ):
            self._send_shot(self._shot, aborted=False)
            self._shot = None
            if self._disarm_after_shot:
                self._go_idle(REASON_DISARM, fault=False, aborted=False)
            else:
                self.seq = "lockout"
                lockout_us = int(self.settings["lockout_ms"]) * 1000
                self._lockout_end_us = self.clock.now_us() + lockout_us
                self._lockout_idle_at_us = self.clock.now_us() + min(LOCKOUT_POLL_US, lockout_us)
        if (
            self.seq == "lockout"
            and self._lockout_idle is not None
            and now >= self._lockout_idle_at_us
        ):
            reason, fault, why = self._lockout_idle
            self._go_idle(reason, fault=fault, aborted=False, why=why)
        if self.seq == "lockout" and now >= self._lockout_end_us:
            self.seq = "ready"
            self._pair = None  # after the lock-out, the state record shows the new pair
        if self.gate_open and self._gate_until_us and now >= self._gate_until_us:
            self._close_gate()  # ball_hold_s
        if self._idle_due_us is None:  # after stop: the last records come at IDLE
            self._update_watch(now)
        if (
            self.player is not None
            and self.seq == "ready"
            and self.armed
            and self._idle_due_us is None
            and not self._gate_blocks()
            and self.player.due(now)
        ):
            # The session player: the next record as a shot (rules of the arm and the gate).
            self._start_shot(self._played_trigger(), now)
        if self.shot_every_s and self.seq == "ready" and now >= self._next_auto_us:
            self._next_auto_us = now + int(self.shot_every_s * 1_000_000)
            self._trigger("radar", swing=True)
        self.radar.forget_before(sample_index(now) - self.ring_s * FS)
        self._stepped_us = now

    def wait_stepped(self, t_us: int, timeout_s: float = 2.0) -> bool:
        """Wait until the sequencer did all its work up to ``t_us`` (controller time): the hooks
        then got each flash up to this time. NOT A FIRMWARE FUNCTION: the thread of the simulated
        controller can be late, the real one is not. False: the time-out, or no thread runs."""
        end = time.monotonic() + timeout_s
        while self._stepped_us < t_us:
            if self._stop.is_set() or not self._thread.is_alive() or time.monotonic() > end:
                return False
            time.sleep(self._tick_s)
        return True

    # --- shot records --------------------------------------------------------------------------

    def _played_trigger(self) -> str:
        """The trigger source of the next played record (as in the source record)."""
        assert self.player is not None
        k = self.player.started
        recs = self.player.source.records
        source = recs[k].records[0].get("trigger") if k < len(recs) else None
        return source if source in ("radar", "mic", "manual") else "radar"

    def _send_shot(self, run: ShotRun, *, aborted: bool) -> None:
        played = run.played
        if played is not None and self.player is not None:
            # A played record: its lines as in the source, or as the firmware cuts them after
            # a stop or a disarm (issue #167).
            records = played.records
            if run.halt is not None:
                records = halt_played_records(records, run.halt)
            for record in records:
                self._send_shot_record(record)
            self.player.lines_sent(played)
            return
        for record in shot_records(
            run,
            self.radar,
            now_us=self.clock.now_us(),
            aborted=aborted,
            cameras=self.cameras,
            ignored_triggers=self.ignored_triggers,
        ):
            self._send_shot_record(record)

    def _send_shot_record(self, record: dict[str, Any]) -> None:
        self._send_record(record)
        if record.get("t") == "shot":  # the command ``shot`` shows it
            self._last_shot = record
            flashes = (record.get("club_flash_us") or []) + (record.get("flash_us") or [])
            self._shot_flashes += len(flashes)
            self._shot_starts.extend(int(t) for t in flashes)
            if flashes:
                self._flash_end(int(flashes[-1]) + int(record["flash"]["width_us"]))

    # --- dump (section 7.6) --------------------------------------------------------------------

    def _dump_task(
        self, number: int, req: int | None, cmd_us: int, seconds: int, state: str, gen: int
    ) -> None:
        def cancel() -> bool:
            return gen != self._boot_gen or self._stop.is_set()

        max_ignored = DUMP_IGNORED_MAX
        if self.proto == 6:
            max_ignored = DUMP_IGNORED_MAX_6
        elif self.proto < 6:
            max_ignored = DUMP_IGNORED_MAX_4 if self.proto >= 4 else DUMP_IGNORED_MAX_OLD

        def in_window(t: int) -> bool:
            return from_us <= t < to_us  # evring_window(): the end is not in the window

        with self._lock:
            if cancel():
                return
            to_idx = sample_index(cmd_us)
            from_idx = max(0, to_idx - seconds * FS, sample_index(cmd_us) - self.ring_s * FS)
            from_us, to_us = sample_us(from_idx), sample_us(to_idx)
            n = to_idx - from_idx
            chunks = math.ceil(n / CHUNK)
            b0 = -(-from_idx // BLOCK)
            n_det = max(0, to_idx // BLOCK - b0)
            det_chunks = math.ceil(n_det / DET_CHUNK)
            head = {
                "t": "dump",
                "dump": number,
                "req": req,
                "cmd_us": cmd_us,
                "from_us": from_us,
                "to_us": to_us,
                "state": state,
                "radar": {
                    "fs": FS,
                    "first_us": from_us,
                    "n": n,
                    "missing": 0,
                    "chunks": chunks,
                },
                "det": {
                    "block_us": 5000,
                    "first_us": sample_us(b0 * BLOCK),
                    "n": n_det,
                    "chunks": det_chunks,
                },
                "mic_us": [t for t in self._mic_events if in_window(t)][-DUMP_MIC_MAX:],
                **({"mic_blank_us": []} if self.proto >= 4 else {}),  # section 9: no blank
                "ignored": [dict(x) for x in self._ignored if in_window(x["us"])][-max_ignored:],
                "shots": [i for i, t in self._shot_times if in_window(t)][-DUMP_SHOTS_MAX:],
                "settings": dict(self.settings),
            }
            newest = [[t, src] for t, src in self._gated if in_window(t)][-DUMP_GATED_MAX:]
            gated = sorted(newest, key=lambda x: x[0])
        t0 = time.perf_counter_ns()
        if not self.output.send_dump(dumps_record(head), "dump", cancel):
            return
        sent_radar = sent_det = 0
        reason: str | None = None
        for k in range(chunks):
            with self._lock:
                reason = self._dump_abort
                a = from_idx + k * CHUNK
                if reason is None and a < sample_index(self.clock.now_us()) - self.ring_s * FS:
                    reason = DUMP_OVERWRITTEN
            if reason is not None:
                break
            m = min(CHUNK, to_idx - a)
            data = self.radar.samples(a, m)
            line = dumps_record(radar_record("dump_radar", "dump", number, k, chunks, a, data))
            if not self.output.send_dump(line, "dump_radar", cancel):
                return
            sent_radar += 1
        if reason is None:
            values = self.radar.detector(b0, n_det)
            for k in range(det_chunks):
                with self._lock:
                    reason = self._dump_abort
                if reason is not None:
                    break
                a = k * DET_CHUNK
                v = values[a : a + DET_CHUNK]
                line = dumps_record(
                    det_record("dump_det", "dump", number, k, det_chunks, b0 + a, v)
                )
                if not self.output.send_dump(line, "dump_det", cancel):
                    return
                sent_det += 1
        if reason is None:
            with self._lock:  # a fault after the last line (dump.c check_continue)
                reason = self._dump_abort
        if self.proto >= 3 and reason is None:
            # Protocol 3: the gated triggers of the window, before dump_end (also empty). Not
            # after a dump that stopped before its end (controller link 8.5).
            line = dumps_record({"t": "dump_gated", "gated": gated})
            if not self.output.send_dump(line, "dump_gated", cancel):
                return
        end = {
            "t": "dump_end",
            "dump": number,
            "complete": reason is None,
            "reason": reason,
            "radar_chunks": sent_radar,
            "det_chunks": sent_det,
            "send_ms": (time.perf_counter_ns() - t0) // 1_000_000,
        }
        if not self.output.send_dump(dumps_record(end), "dump_end", cancel):
            return
        with self._lock:
            if gen == self._boot_gen:
                self.dump_active = False

    # --- test methods (not firmware commands) --------------------------------------------------

    def inject_shot(self, trigger: str = "radar", swing: bool = True) -> bool:
        """A radar or microphone trigger, with the Doppler tones of a swing if ``swing``.

        True if it started a shot (the sequencer was in READY and the source is enabled).
        """
        if trigger not in ("radar", "mic"):
            raise ValueError("trigger must be 'radar' or 'mic'")
        with self._lock:
            return self._trigger(trigger, swing)

    def inject_swing(self) -> None:
        """The tones of a swing that does not trigger (for a missed-shot dump)."""
        with self._lock:
            self.radar.add_swing(sample_index(self.clock.now_us()))

    def inject_fault(self, text: str = DEFAULT_FAULT) -> None:
        """A fault of the strobe monitor: ``fault`` record, disarm, stop of the dump."""
        with self._lock:
            head = self._shot_head()
            now = self.clock.now_us()
            seq_end = None if head is None else halt_fate(head, None).seq_end_us
            planned = [] if head is None else head.get("flash_us") or []
            self._cal_step(now)
            cal_end = self._cal_seq_end()
            if cal_end is not None and now < cal_end:
                self._pending_fault = (cal_end, text)  # as in the flash sequence of a shot
                return
            if seq_end is not None and planned[0] <= now < seq_end:
                # The monitor waits for the strobe lock (strobe.c 456-458): it finds the
                # fault at the end of the flash sequence.
                self._pending_fault = (seq_end, text)
                return
            self._fault_now(text)

    def _fault_now(self, text: str) -> None:
        """The strobe monitor found a fault (under the lock)."""
        self._last_fault = text
        self._send_record({"t": "fault", "text": text})
        if self.dump_active:
            self._dump_abort = DUMP_FAULT
        if self.seq == "shot" and self._idle_due_us is None and self._halt_shot("fault"):
            # Firmware (issue #167): the shot continues (strobe_flash() refuses before the
            # first flash, strobe.c 363-365), its record is complete, and the lock-out finds
            # the fault at its first poll: go_idle() with the fault text (shot.c 722-737).
            self.mode = None
            self._close_gate()
            self._lockout_idle = (text, True, "fault")
            return
        self._halt_cal("fault", self.clock.now_us())
        if self.armed or self.seq != "idle":
            self._idle_after_cal_frame(text, fault=True)

    def test_ready(self, seconds: int = 10**6) -> None:
        """Put the sequencer in READY (normal arm) without a command. NOT A FIRMWARE FUNCTION.

        The capture core and the headless runner never send ``ready`` (milestone 3 safety
        rule). In-process tests and ``flopshot-record --sim`` call this method so that
        ``trig`` and the automatic shots operate. The limit of 600 s of the command does not
        apply. The simulator has no strobe.
        """
        with self._lock:
            if self.armed:
                return
            self._idle_now()
            self._cal_idle_step()
            now = self.clock.now_us()
            self.mode = "normal"
            self._recorded_mv = self.bank_mv
            self._arm_end_us = now + seconds * 1_000_000
            self._last_user_us = now
            self._disarm_after_shot = False
            self._lockout_idle = None
            self.seq = "ready"
            self._next_auto_us = now + int((self.shot_every_s or 0) * 1_000_000)
            self._arm_records(seconds)

    def restart(self, send_hello: bool = True) -> None:
        """A restart: new ``boot`` value, the clock starts again near 0, default settings.

        The lines that were not sent are lost. A running dump stops without ``dump_end``.
        """
        with self._lock:
            self._boot_gen += 1
            self.output.clear()
            self.clock.restart()
            self._reset_state()
            if send_hello:
                self.send_hello()
