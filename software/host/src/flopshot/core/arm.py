"""The arm manager (design section 9): the only code that arms the strobe.

SAFETY: the strobe gives infrared radiation that nobody can see, and the product is used in
homes with children and pets. The firmware enforces the strobe rules (firmware README, R1 to
R10). This module does not replace them, and it must not make them weaker.

This is the only module that makes the text of ``ready``, ``ready extend``, ``ready auto``,
``ready bench`` and ``calframes``. It sends them only through its own ``ArmLink`` (safety.py),
in its own job runner. ``stop`` goes through a ``SafeLink`` in a runner of its own
(``stop_jobs``): it never waits behind an arm command, the settings before an arm, or a
``ball present`` that waits for its ack.

The principle: check the rules at the send, not only at the queue; an arm command without an
answer counts as done; a stop intention stays until the controller confirms the disarm.

The rules (design 9 and 9.1):

- No arm at the session start. ``Ready`` arms with ``ready <arm_time_s>``.
- Session start: the arm state of the controller is not known (a crashed app or an earlier
  session can leave the strobe armed). The session starts with a stop intention: at the
  first link ready the runner sends ``stop``. Until the controller confirms the arm state
  (``_start_unknown``) the state is "stopped" and ``unconfirmed`` is True, also when
  ``armed`` is False. After 600 s (firmware rule R5: the longest arm time) an arm from
  before the session start has ended.
- While the strobe is armed, ``Ready`` gives a user extension (``ready <arm_time_s>``). A user
  extension that waits in the queue absorbs the next one.
- ``UserActivity`` (each key and each button of the main window but Stop) sends
  ``ready extend <arm_time_s>`` (protocol 5): the firmware extends a normal arm that runs and
  refuses the command in each other state, thus it never arms. Only for the app's arm, only
  while it is armed, only in the same arm session, with no stop intention, one at a time. A
  plain ``ready`` never goes in its place, also not after a refusal or a time-out. If an ack
  or a ``state`` record shows a new arm all the same, the app sends ``stop``. With protocol 4
  or less the text never goes: ``UserActivity`` has no effect on the arm.
- After a shot record that ``checks.is_real_shot`` judges real, ``ready auto <arm_time_s>``,
  only while the app's normal arm is on. Never from a timer.
- "The app's arm" (``owned``): an arm session that the app started (or extended with
  ``Ready``). An arm that the app did not start (for example ``SimController.test_ready`` in
  the tests and in ``flopshot-record --sim``) is shown, but the app never extends it by
  itself. ``stop``, a fault and a lost link end the app's arm: then only ``Ready`` arms.
- The app does not arm (``reason``) with no session, no ready link, protocol < 2, a fault
  window that is open, the setup preview open, less than 2 GB free, or a bench arm.
- Check at the send: each arm job checks the rules again in the runner thread, just before
  it sends (``_send_check``). If the rules do not permit it now, the job raises
  ``ArmNotSent`` and the controller gets nothing. An automatic extension also needs the same
  arm session (``_arm_no``) that it was queued for, an app's arm and no stop intention. A
  user extension also needs the same arm session (final check finding F6: else it armed
  from IDLE without the tee watcher settings). R after Esc, while the controller did not
  confirm the stop yet, is an arm from IDLE (with the tee watcher settings after the stop),
  not an extension of the arm session that the stop ends.
- An arm command without an answer (ack time-out, link lost) is "possibly done": the state
  is armed until the end of the arm time of that command, ``unconfirmed`` is True, and the
  user is told to push R again.
- ``Stop`` (owner rule: ``stop`` always goes at once): the stop intention is set, the queued
  arm commands and the queued ``trig`` are dropped, and ``stop`` goes at once in its own
  runner. It does not wait for an arm job that runs (the tee watcher settings before the arm
  stop at the stop intention), nor for a command that waits for its ack (the link client
  writes each line at once; only the wait for the ack takes time). The order on the wire:
  an arm job checks the rules again just before its write, with the send lock of the ArmLink
  held, and an arm job waits until no ``stop`` is on its way. An arm job that was on its way
  when ``stop`` came "crossed" the stop: its arm command can reach the controller after the
  ``stop``. If it was possibly done (an ok ack or no answer), the manager sends ``stop`` again,
  and until its result the stop intention stays (a doubt shows as armed). The stop intention
  (``stop_pending``) stays until the controller confirms the disarm: the ack of ``stop``, a
  ``state`` record with ``idle``, a restart, or the end of the arm time. A ``stop`` that fails
  goes one more time at once if the link is ready, and again each time the link becomes
  ready. Only ``Ready`` and a bench arm end the intention (their job waits for the ``stop``
  on its way first).
- At each sign of an arm (the ack of an arm command or its "possibly done", a ``state``
  record with ``ready``, the link ready again) the manager checks again (``_enforce``): an
  arm while the fault window or the setup preview is open, after a problem of the tee watcher
  without a new ``Ready``, or while a stop intention has no ``stop`` on its way, gets a
  ``stop``; an arm with less than 2 GB free gets the disk stop.
- Fault (a ``fault`` record, or a ``state`` record with ``fault`` true): one ``FaultRaised``
  and one ``stop`` for each fault, also when the firmware reports it twice. A report belongs
  to the same fault until the controller reports a new arm after the disarm of the fault, or
  restarts. No arm until ``AcknowledgeFault``.
- Problem of the tee watcher (its health check, issue #560): not a fault of the strobe. The
  same ``stop``, with its stop intention, and one ``TeeWatchProblem``. No fault window and no
  acknowledgement: the next ``Ready`` (or bench arm) of the user arms, with the usual checks.
  Until then (``tee_stopped``) nothing else arms: an arm that shows gets a ``stop``.
- Setup preview open: ``stop`` always, also when the app thinks that the strobe is idle (an
  arm command can be on its way). No arm while it is open, with one exception: after it asked for
  the setup light (issue #557, ``core/watch_light.py``), ``Ready`` arms with the watch flashes and
  the closed ball gate. The gate does not open in that arm, and a bench arm (it has no gate) is
  refused. The last check before the write compares the settings of the job with the request.
- Camera calibration (the focus step, the pictures of the board and their result) and the state
  "session calibration": no arm without a ball gate (issues #605, #614, ``core/watch_light.py``).
  ``Ready`` is refused, and an arm without a gate that is on gets a ``stop``. The last check before
  the write examines the settings of the job.
- A calibration step can start its own arm (issue #614, ``ArmForCalibration``,
  ``WatchLight.arm_for_step``). It calls ``ready`` of this module, thus it has each rule of
  ``Ready``. It is only for an arm for the setup light: the ball gate stays closed. The user's
  ``Stop`` wins also when the two come at the same time: no such arm until the stop is confirmed
  and ``STEP_AFTER_STOP_S`` passed (``step_reason``). Only ``Ready`` extends such an arm: the user
  activity and the automatic extension do not (``_step_arm``).
- Less than 2 GB free: ``stop`` after the current shot record if armed with a shot open, else
  ``stop`` at once (also when the app thinks that the strobe is idle).
- Link lost while armed: the state stays "armed" until ``arm_end_ns`` (the firmware disarms by
  itself); then "idle".
- Session end: ``shutdown()`` closes the ArmLink and drops the queued arm commands. The core
  then sends ``stop`` as the last command.
- The ball gate (protocol 3, issues #53 and #54): only this module sends ``ball present``,
  through its ArmLink (the client lets only the holder of the arm key send it). It goes in
  its own job runner (``gate_jobs``), so that a ``stop`` never waits for its ack (the firmware
  waits for the end of the last watch frame before the ack). It goes only for the app's
  normal arm, with no stop intention and no fault, in the same arm session, and only while
  the tee watcher of the core sees the status "placed" (``ArmHost.tee_may_open``): the check
  is done again just before the send. Its ack can take some seconds (``GATE_OPEN_TIMEOUT_S``).
  ``stop`` drops a queued ``ball present``. ``ball absent`` (close the gate) goes through the
  SafeLink. The gate never arms: the gate only restricts the triggers of an arm that the user
  started. The session end does not wait for a ``ball present`` on its way: its ``stop``
  goes first, and again after it.
- The calibration frames (protocol 6, issue #132): ``calframes <n>`` makes the strobe flash with
  the ball gate closed. Only this module sends it, through its ArmLink, in the arm runner, and
  only for a session calibration that the user started (``calibration_frames``). It never arms,
  never extends the arm time and never opens the gate. It goes only in the app's normal arm that
  the controller confirmed, with no stop intention, no ``stop`` on its way, no fault and the gate
  closed; the check is done again just before the write. ``stop`` drops a queued one. It is not
  an arm command: a lost ack or a crossing with ``stop`` never shows an arm (the firmware refuses
  it in IDLE), and it is not sent again.
- Before each arm from IDLE (``Ready``), the job first sends the tee watcher settings of the
  core (``ArmHost.tee_arm_prep``; ``set`` only, through the SafeLink), then the arm command. The
  two are one unit (issue #614): the job holds the ``SettingsLock`` of the core from before the
  settings until the answer to the arm command, and each ``set`` of the core needs that lock. Else
  an old job could switch the ball gate off between them. ``stop`` does not need the lock.

The arm state comes from the controller: ``state`` records (with the granted seconds) and the
acks of the arm commands (controller link 7.4, 7.10). The app clock gives ``arm_end_ns``.
"""

from __future__ import annotations

import contextlib
import logging
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from flopshot.cameras.interface import CameraId
from flopshot.core import outputs as out
from flopshot.core.checks import is_real_shot
from flopshot.core.jobs import JobDone, Jobs
from flopshot.core.safety import (
    CAL_FRAMES_MAX,
    FIRMWARE_ARM_MAX_S,
    FIRMWARE_ARM_MIN_S,
    ArmLink,
    Requester,
    SafeLink,
    SafetyError,
)
from flopshot.link.client import (
    CommandRefused,
    NotConnectedNotSent,
    ProtocolVersionError,
    Reply,
)
from flopshot.link.protocol import Hello
from flopshot.storage import names

log = logging.getLogger(__name__)

S_NS = 1_000_000_000

#: The arm time setting of the app (design 9): default, minimum and maximum, in seconds.
ARM_TIME_DEFAULT_S = 300
ARM_TIME_MIN_S = 10
ARM_TIME_MAX_S = 600
#: The firmware default of ``auto_limit_s`` (controller link 7.4), until ``get`` gives it.
AUTO_LIMIT_DEFAULT_S = 3600
#: After the end of the arm time, the firmware disarms by itself (a shot in progress ends
#: first). If no ``state`` record tells it, the app shows "idle" this time after the end.
ARM_END_GRACE_NS = 2_000_000_000

#: An arm job waits at most this time for a ``stop`` on its way (its ack time-out is 0.5 s),
#: so that the ``stop`` is first on the wire. Then the arm command does not go.
STOP_WAIT_S = 2.0
#: No arm of a calibration step for this time after the user's Stop: a click that comes together
#: with Stop loses.
STEP_AFTER_STOP_S = 1.0

#: ``stop(why)`` of the user's Stop.
USER_STOP = "user"
#: The job tags of the arm runner (the core gives their results to ``on_job``).
TAG_ARM = "arm_ready"
TAG_USER = "arm_user"
TAG_EXTEND = "arm_extend"  # user activity: the extend-only command (protocol 5)
TAG_AUTO = "arm_auto"
TAG_BENCH = "arm_bench"
TAG_STOP = "arm_stop"
#: The ball gate (protocol 3): ``ball present`` (ArmLink) and ``ball absent`` (SafeLink).
#: The time-out of ``ball present``: the firmware waits for the end of the last watch frame
#: and for the records of its sequencer (up to approximately 2.4 s on a slow link, and it
#: refuses after 3 s; controller link 8.6).
GATE_OPEN_TIMEOUT_S = 4.5
TAG_GATE_OPEN = "gate_open"
TAG_GATE_CLOSE = "gate_close"
GATE_TAGS = frozenset({TAG_GATE_OPEN, TAG_GATE_CLOSE})
#: The calibration frames of a session calibration (protocol 6): not an arm command.
TAG_CAL_FRAMES = "cal_frames"
#: The jobs that send an arm command (all but ``stop``).
ARM_COMMAND_TAGS = frozenset({TAG_ARM, TAG_USER, TAG_EXTEND, TAG_AUTO, TAG_BENCH})
TAGS = ARM_COMMAND_TAGS | {TAG_STOP, TAG_CAL_FRAMES} | GATE_TAGS
#: The jobs that a stop (or another end of the arm) removes from the queue.
FLASH_TAGS = ARM_COMMAND_TAGS | {TAG_CAL_FRAMES}
#: The jobs of the Ready key: an arm in IDLE, a user extension while armed.
READY_TAGS = frozenset({TAG_ARM, TAG_USER})
#: The jobs that must not arm: they only extend the arm session that runs.
ONLY_EXTEND_TAGS = frozenset({TAG_EXTEND, TAG_AUTO})
#: The first protocol version with the extend-only command (controller link section 10).
EXTEND_ONLY_PROTO = 5
#: The first protocol version with the calibration frames (controller link section 11).
CAL_FRAMES_PROTO = 6

ControllerArm = Literal["idle", "armed", "bench"]

# The firmware text of a fault that needs the power off (firmware strobe.c and shot.c):
# "Disconnect the power supply and examine it." (bank above 15.8 V), "DISCONNECT THE USB-C
# POWER SUPPLY (OR THE BENCH SUPPLY) NOW." (bank low: emitters possibly on), and the latched
# fault of a state record: "... a failure possibly keeps the emitters on ...".
_POWER_OFF = re.compile(
    r"disconnect\s+the\s+(?:[\w-]+\s+){0,3}?power\s+supply|keeps?\s+the\s+emitters\s+on",
    re.IGNORECASE,
)
# The granted seconds in the ack text: "ARMED (normal arm) for 300 s.", "... stays armed for
# 41 s from now." (firmware 0.4.0 shot.c; the simulator has the same numbers).
_GRANTED = re.compile(r"\bfor (\d+) s\b")
# An extension ack: "User extension: ...", "Automatic extension: ..." (firmware and simulator).
# An arm from IDLE has a different text ("ARMED (normal arm) for 300 s.").
_EXTENSION = re.compile(r"\bextension\b", re.IGNORECASE)


class ArmNotSent(RuntimeError):
    """The rules did not permit the arm command at the time of the send: nothing was sent.

    ``prep``: the result of the tee watcher settings that the job sent before (or None)."""

    def __init__(self, reason: str, prep: object = None) -> None:
        super().__init__(reason)
        self.prep = prep


class SessionEnded(ArmNotSent):
    """A user extension whose arm session ended before its send (final check finding F6).
    Nothing was sent: a plain ``ready`` would arm from IDLE without the tee watcher
    settings. The arm manager arms from IDLE in its place (R means arm), unless a stop came
    after the R."""


#: The errors of an arm job that show that the command did not go to the controller (also
#: ``NotConnectedNotSent``: the link was not connected before the write). Any other error (a
#: time-out, a link lost during the write or the wait) leaves the outcome unknown: "possibly
#: done".
NOT_SENT_ERRORS: tuple[type[BaseException], ...] = (
    ArmNotSent,
    SafetyError,
    CommandRefused,
    ProtocolVersionError,
    NotConnectedNotSent,
)


@dataclass(frozen=True, slots=True)
class Sent:
    """The result of an arm job: the reply and the app time just before the send.

    ``prep``: the result of the tee watcher settings that the job sent first (or None)."""

    reply: Reply
    sent_ns: int
    prep: object = None


#: The prepare step of an arm job (tee watcher settings): runs in the arm runner thread with
#: the SafeLink of the arm manager, before the arm command. It must not raise.
ArmPrep = Callable[[SafeLink], object]


def needs_power_off(text: str) -> bool:
    """True if the fault text tells the user to disconnect the power supply."""
    return _POWER_OFF.search(text) is not None


def granted_seconds(text: str) -> int | None:
    """The arm time in the ack text of an arm command, or None."""
    m = _GRANTED.search(text)
    return int(m.group(1)) if m else None


@dataclass(slots=True)
class _ArmJob:
    """One arm command job of the arm runner (core thread only)."""

    tag: str
    #: ``stop`` came while the job was on its way: its command can follow the stop.
    crossed: bool = False


class StopsOut:
    """The ``stop`` jobs whose result the core does not have yet, for the arm job threads: an
    arm job waits until none is (then the core knows the result of the stop before the arm
    command goes). Thread-safe."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._out = 0

    def add(self) -> None:
        with self._cond:
            self._out += 1

    def done(self) -> None:
        with self._cond:
            self._out = max(0, self._out - 1)
            self._cond.notify_all()

    @property
    def clear(self) -> bool:
        with self._cond:
            return self._out == 0

    def wait_clear(self, timeout: float) -> bool:
        """Wait until no ``stop`` is on its way. True if none is."""
        with self._cond:
            return self._cond.wait_for(lambda: self._out == 0, timeout)


class ArmHost(Protocol):
    """What the arm manager needs from the core."""

    link_ready: bool
    hello: Hello | None
    no_arm: bool

    @property
    def ending(self) -> bool: ...

    def now_ns(self) -> int: ...

    def emit(self, event: out.CoreEvent) -> None: ...

    def info(self, source: str, text: str) -> None: ...

    def warn(self, source: str, text: str) -> None: ...

    def error(self, source: str, text: str) -> None: ...

    def known_settings(self) -> Mapping[str, Any] | None: ...

    def record_in_progress(self) -> bool: ...

    def light_reason_step(self, step: str) -> str:
        """Why ``ArmForCalibration`` of this step must not arm now, from the requests for the setup
        light (empty: it can). Any thread: reads only."""
        ...

    def drop_queued_trig(self) -> None:
        """Remove the ``trig`` jobs that wait in the link queue (each ``stop``)."""
        ...

    def tee_may_open(self) -> str:
        """Why ``ball present`` must not go now (empty: it may). Any thread: reads only."""
        ...

    def calibration_frames_reason(self, at_send: bool) -> str:
        """Why no calibration frames can go now (empty: they can). ``at_send``: also the
        closed ball gate, and a session calibration that waits for them. Any thread: reads
        only."""
        ...

    def tee_arm_prep(self) -> ArmPrep | None:
        """The tee watcher settings to send before an arm from IDLE (core thread), or None."""
        ...

    def tee_arm_prepared(self, prep: object) -> None:
        """The result of ``tee_arm_prep`` (core thread)."""
        ...

    def tee_user_arm(self) -> None:
        """The controller confirmed an arm or an extension of the Ready key (core thread)."""
        ...


class ArmManager:
    """The arm state and the arm commands. Runs in the core thread (no locks).

    ``_send_check`` runs in the runner thread. It only reads the state.
    """

    def __init__(
        self,
        host: ArmHost,
        link: Requester | None,
        jobs: Jobs,
        arm_time_s: int = ARM_TIME_DEFAULT_S,
        gate_jobs: Jobs | None = None,
        stop_jobs: Jobs | None = None,
    ) -> None:
        self._host = host
        # The only ArmLink of the session. Nobody else gets it.
        self._arm_link = ArmLink(link) if link is not None else None
        self._stop_link = SafeLink(link) if link is not None else None
        self._jobs = jobs
        # The ball gate commands: their own runner (a stop must not wait for their ack).
        self._gate_jobs = gate_jobs if gate_jobs is not None else jobs
        # ``stop``: its own runner (owner rule: stop always goes at once). Without one, the
        # arm runner (then the queue gives the order on the wire).
        self._stop_jobs = stop_jobs if stop_jobs is not None else jobs
        self._stops = StopsOut() if self._stop_jobs is not jobs else None
        # The arm command jobs in the queue or on their way, in their order (the runner runs
        # them in order: the jobs that a drop does not remove are on their way).
        self._arm_running: list[_ArmJob] = []
        self.arm_time_s = check_arm_time(arm_time_s)

        self.controller: ControllerArm = "idle"
        # The session start (design 9.1): the arm state of the controller is not known until
        # the controller confirms it. A stop intention from the start: ``on_link`` sends
        # ``stop`` at the first link ready.
        self._start_unknown = link is not None
        self._start_ns = host.now_ns()
        self.arm_end_ns: int | None = None
        self.last_user_ns: int | None = None  # the arm or the last user extension of the app
        self.owned = False  # the app started this arm session (or extended it with Ready)
        # A stop intention that the controller did not confirm yet.
        self.stop_pending = self._start_unknown
        self.fault_active = False
        # The tee watcher stopped the strobe, and no Ready or bench arm came after it (#560).
        self.tee_stopped = False
        self.preview_open = False
        self.stop_after_record = False
        self.ended = False
        self._arm_no = 0  # the arm session: one more at each disarm (_set_idle)
        self._stop_no = 0  # one more at each stop(): a stop after an R wins over that R
        self.stop_why = ""  # of the last stop()
        self._user_stop_ns: int | None = None  # the last Stop of the user, until the next Ready
        #: Why the last Ready did not arm (its job ended without an arm).
        self.not_armed = ""
        #: The arm session that was on at the last Ready from IDLE (its ``stop`` waited), or None.
        #: Its records can still come before the new arm.
        self.arm_before: int | None = None
        self._assumed = False  # an arm command without an answer: armed, not confirmed
        self._ready_unanswered = False  # the same for a Ready, and no stop came after it
        self._ready_state_ns: int | None = None  # the last state record with "ready"
        self._stops_out = 0  # stop jobs in the queue or on their way
        self._stop_failures = 0  # failed stops since the last stop intention or link ready
        self._ready_jobs_out = 0  # Ready jobs (arm or user extension) in the queue or on the way
        self._arm_jobs_out = 0  # jobs with an arm command in the queue or on the way
        self._fault_episode_open = False  # a fault report now belongs to the open fault
        self._fault_disarm_seen = False  # the controller reported the disarm of that fault
        self._fault_texts: set[str] = set()
        self._user_pending = False  # a user extension waits in the queue or is on its way
        self._extend_pending = False  # an extend-only job waits in the queue or is on its way
        # An extend-only command without an answer yet (also after its time-out), and no
        # Ready, bench arm, restart or lost link after it: a new arm in a state record is
        # not expected.
        self._extend_unanswered = False
        self._gate_open_out = 0  # ball present jobs in the queue or on their way
        self._gate_close_out = 0
        self._cal_out = False  # a calibration frames job is in the queue or on its way
        self._idle_reported = False  # a state record with "idle" since the last arm
        # The stop intention stays only for an arm command that crossed the stop.
        self._held_by_crossing = False
        self._note = ""
        self._published: tuple[Any, ...] | None = None

    # ================================================================== state

    @property
    def armed(self) -> bool:
        return self.controller != "idle"

    @property
    def arm_jobs_out(self) -> bool:
        """A job with an arm command is in the queue or on its way (the tee watcher sends no
        settings in IDLE then: the arm job sends them)."""
        return self._arm_jobs_out > 0

    @property
    def ready_or_stop_out(self) -> bool:
        """A Ready (an arm or a user extension) or a ``stop`` is in the queue or on its way."""
        return self._ready_jobs_out > 0 or self._stops_out > 0

    @property
    def start_unknown(self) -> bool:
        """The controller did not confirm its arm state since the session start."""
        return self._start_unknown

    @property
    def unconfirmed(self) -> bool:
        """The app assumes the arm: an arm command without an answer, or a stop that the
        controller did not confirm (``armed`` stays True). Also from the session start until
        the controller confirms its arm state (``armed`` can be False then: not known)."""
        return (self.armed and (self._assumed or self.stop_pending)) or self._start_unknown

    @property
    def state(self) -> out.ArmStateName:
        if self.fault_active:
            return "fault"
        if self.stop_pending or (self._start_unknown and self.controller == "idle"):
            return "stopped"
        return self.controller

    def auto_limit_s(self) -> int:
        value = (self._host.known_settings() or {}).get("auto_limit_s")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        return AUTO_LIMIT_DEFAULT_S

    @property
    def auto_end_ns(self) -> int | None:
        """When the automatic extensions stop. None for an arm that a calibration step started: it
        has no automatic extension (``_step_arm``, issue #633), only its arm time."""
        if self.controller != "armed" or not self.owned or self.last_user_ns is None:
            return None
        if self._step_arm:
            return None
        return self.last_user_ns + self.auto_limit_s() * S_NS

    def block_reason(self, bench: bool = False, step: str = "") -> str:
        """Why the Ready key cannot arm (or extend) now, in words. Empty if it can. ``bench``: the
        same for a bench arm, without the rule of issue #605 (no arm without a ball gate in the
        camera calibration). ``step``: the same for ``ArmForCalibration`` of this step, without the
        block that its request for the setup light ends."""
        host = self._host
        if self.ended or host.ending:
            return "No session: the session ends."
        if self._arm_link is None:
            return "No controller link in this session."
        if self.fault_active:
            return "A fault occurred. Close the fault window first."
        if getattr(host, "link_released", False):  # ReleaseController (design 10.2)
            return "The controller port is released for the firmware update."
        if not host.link_ready:
            return "The controller is not connected."
        hello = host.hello
        if hello is None or (hello.proto or 0) < 2:
            return "The controller has protocol version 1. Load firmware 0.4.0 or later."
        if problem := getattr(host, "stream_problem", ""):
            return problem
        if self.preview_open and not self._preview_light():
            return "The setup preview is open."
        # A bench arm that is on has its own reason below: Ready does not extend it.
        no_gate_rule = not bench and self.controller != "bench"
        if step:
            reason = host.light_reason_step(step)
        else:
            reason = getattr(host, "light_reason" if no_gate_rule else "light_reason_bench", "")
        if reason:
            return str(reason)
        if host.no_arm:
            return "The free disk space is less than 2 GB."
        if self.controller == "bench":
            return "Bench arm: the firmware does not extend a bench arm."
        return ""

    def step_reason(self) -> str:
        """Why no calibration step can arm now although ``Ready`` could: the user pushed Stop."""
        since = self._user_stop_ns
        if since is None:
            return ""
        if self.stop_pending or self._host.now_ns() - since < round(STEP_AFTER_STOP_S * S_NS):
            return "You pushed Stop. Wait until the strobe is off."
        return ""

    @property
    def step(self) -> out.LightUser | None:
        """The calibration step that started this arm (issue #614), or None. Not before a record of
        the controller showed the closed ball gate."""
        return getattr(self._host, "arm_step", None) if self.controller == "armed" else None

    def _preview_light(self) -> bool:
        """The setup preview asked for the setup light (issue #557): Ready can arm for it. The ball
        gate stays closed (``ArmHost.tee_may_open``)."""
        return bool(getattr(self._host, "preview_light", False))

    def _bench_reason(self) -> str:
        """Why no bench arm can go (issue #557): it has no ball gate and no watch flashes."""
        if self.preview_open or getattr(self._host, "light_requested", False):
            return "The setup uses the light of the watch flashes: no bench arm."
        return ""

    def publish(self, note: str | None = None) -> None:
        """Give an ``ArmState`` to the UI if something changed."""
        if note is not None:
            self._note = note
        reason = self.block_reason()
        text = self._text()
        key = (
            self.armed,
            text,
            self.state,
            self.arm_end_ns,
            self.auto_end_ns,
            not reason,
            reason,
            self.arm_time_s,
            self.unconfirmed,
            self.step,
        )
        if key == self._published:
            return
        self._published = key
        self._host.emit(
            out.ArmState(
                self._host.now_ns(),
                self.armed,
                text,
                self.state,
                self.arm_end_ns,
                self.auto_end_ns,
                not reason,
                reason,
                self.arm_time_s,
                self.unconfirmed,
                self.step,
            )
        )

    def _text(self) -> str:
        if self.fault_active:
            text = "FAULT. Close the fault window before you arm again."
        elif self._start_unknown and self.controller == "idle":
            text = (
                "Arm state not known: a crashed app or an earlier session can leave the strobe "
                "armed. The app sends 'stop' at the session start. The controller did not "
                "confirm it yet."
            )
        elif self.stop_pending:
            text = "Stop sent. The controller did not confirm it yet."
        elif self.controller == "armed":
            text = "Armed (normal arm)."
            if self.step is not None:
                text = "Armed by the calibration. The ball gate stays closed: no shot."
            elif self._step_arm:
                text = (
                    "Armed by the calibration. The app waits for the ball gate: a trigger can "
                    "still start a shot."
                )
        elif self.controller == "bench":
            text = "Armed (BENCH ARM)."
        else:
            text = "Not armed."
        if self.tee_stopped and not self.fault_active:
            text += " Cause: a problem of the tee watcher. Push R to arm again."
        if self.armed and self._assumed:
            text += " Possibly armed: the controller did not confirm the arm command."
        if self.armed and not self._host.link_ready:
            text += " The link is lost: the strobe stays armed until the end of its arm time."
        if self._note:
            text += f" {self._note}"
        return text

    # ================================================================== user commands

    def ready(self) -> None:
        """Key R or the Ready button: arm in IDLE, a user extension while armed."""
        reason = self.block_reason()
        if reason:
            self._refuse(reason)
            return
        # R after Esc, before the controller confirmed the stop (final check finding F6): the
        # stop ends this arm session, thus R is an arm from IDLE (with the tee watcher
        # settings), not an extension of the session that the stop ends.
        after_stop = self.stop_pending
        self._end_stop_intention()
        # The Ready command does the same and more than an extend-only command that waits.
        self._drop_queued(frozenset({TAG_EXTEND}), "Ready")
        if self.controller == "armed" and not after_stop:
            if not self._user_pending:  # the extension in the queue starts its time when sent
                self._user_pending = True
                self._submit(TAG_USER, self.arm_time_s, f"ready {self.arm_time_s}")
            self.publish("")
            return
        self.arm_before = self._arm_no if self.armed else None
        self._submit(TAG_ARM, self.arm_time_s, f"ready {self.arm_time_s}")
        self.publish("Arm requested.")

    def user_activity(self) -> None:
        """A key or a button of the main window: the extend-only command (protocol 5). It
        never arms. When the rules do not permit it, nothing goes and nobody is told: the
        user did not ask for an arm. It does not extend an arm that a calibration step started
        (issue #614): a key on another page is not a sign that a person needs that light."""
        if not self._has_extend_only() or not self._may_extend() or self.stop_after_record:
            return
        if self._user_pending or self._extend_pending:
            return  # the extension in the queue starts its time when sent
        self._extend_pending = True
        self._submit(TAG_EXTEND, self.arm_time_s, f"ready extend {self.arm_time_s}")

    def _has_extend_only(self) -> bool:
        """The firmware has the extend-only command (else its text must not go)."""
        hello = self._host.hello
        return hello is not None and (hello.proto or 0) >= EXTEND_ONLY_PROTO

    def bench(self, seconds: int, confirmed: bool) -> None:
        """Bench arm from the settings window, after the warning (design 9). Never a key."""
        if confirmed is not True:
            self._refuse("Bench arm needs the confirmation of the warning.")
            return
        if (
            not isinstance(seconds, int)
            or isinstance(seconds, bool)
            or not FIRMWARE_ARM_MIN_S <= seconds <= FIRMWARE_ARM_MAX_S
        ):
            self._refuse(
                f"The bench arm time must be {FIRMWARE_ARM_MIN_S} s to {FIRMWARE_ARM_MAX_S} s."
            )
            return
        reason = self.block_reason(bench=True)
        if not reason and self.armed:
            reason = "The strobe is armed. Push Stop first."
        reason = reason or self._bench_reason()
        if reason:
            self._refuse(reason)
            return
        self._end_stop_intention()
        self._submit(TAG_BENCH, seconds, f"ready bench {seconds}")
        self.publish("Bench arm requested.")

    def _end_stop_intention(self) -> None:
        """The user wants to arm: a stop that waits in the queue still goes first. An arm
        command on its way that crossed the stop is what the user wants now."""
        self.tee_stopped = False
        self._user_stop_ns = None
        self.not_armed = ""
        self.stop_pending = self._held_by_crossing = False
        self._stop_failures = 0
        for job in self._arm_running:
            job.crossed = False

    def stop(self, why: str) -> None:
        """``stop`` at once: drop the queued arm commands (and ``trig``) first.

        The stop intention stays until the controller confirms the disarm (``_set_idle``).
        A stop that is in the queue or on its way already is enough: the queue has no arm
        command before it.
        """
        self.owned = False
        self.stop_after_record = False
        self._stop_no += 1
        self.stop_why = why
        if why == USER_STOP:
            self._user_stop_ns = self._host.now_ns()
        # A user extension on its way must not absorb the next Ready (R after Esc).
        self._user_pending = self._ready_unanswered = False
        if self.ended or self._stop_link is None:
            return  # the session end sends its own stop
        # The intention first: an arm job that runs checks it before its write, and the tee
        # watcher settings of an arm job stop at it.
        self.stop_pending = True
        self._held_by_crossing = False
        self._stop_failures = 0
        self._drop_queued(FLASH_TAGS, f"stop ({why})")
        self._drop_gate_open(f"stop ({why})")
        self._host.drop_queued_trig()
        for job in self._arm_running:
            job.crossed = True  # on its way: its command can follow the stop on the wire
        if self._stops_out == 0:
            self._submit_stop(why)
        self.publish("")

    def set_arm_time(self, seconds: int) -> bool:
        try:
            self.arm_time_s = check_arm_time(seconds)
        except ValueError as exc:
            self._host.warn("arm", str(exc))
            return False
        self._host.info("arm", f"Arm time: {self.arm_time_s} s.")
        self.publish()  # the settings window shows the arm time of the core
        return True

    def acknowledge_fault(self) -> None:
        if not self.fault_active:
            return
        self.fault_active = False
        self._fault_episode_open = False
        self._fault_texts.clear()
        self._host.emit(out.FaultCleared(self._host.now_ns()))
        self.publish("")

    def set_preview(self, open_: bool) -> None:
        """The setup preview: ``stop`` always when it opens (an arm can be on its way)."""
        self.preview_open = open_
        if open_:
            self.stop("setup preview")
        self.publish()

    # ================================================================== controller

    def on_state(
        self,
        t_ns: int,
        state: str | None,
        mode: str | None,
        seconds: int | None,
        fault: bool | None,
        reason: str | None,
    ) -> None:
        """A ``state`` record (controller link 4.2, 7.4, 7.8)."""
        if state == "ready":
            # The records come in order: an extension of a running arm never follows an idle.
            # While a Ready job is out, an arm is what the user asked for, not an arm by an
            # extension that is also in the queue.
            new_arm = (
                self.controller == "idle" and self._extend_unanswered and not self._ready_jobs_out
            )
            self._idle_reported = False
            self.controller = "bench" if mode == "bench" else "armed"
            # The record of a Ready job (its ack can be late or lost).
            ready_done = self._ready_jobs_out > 0 or self._ready_unanswered
            self._assumed = self._ready_unanswered = False
            self._start_unknown = False  # the controller tells its arm state
            self._ready_state_ns = t_ns
            if isinstance(seconds, int) and not isinstance(seconds, bool):
                self.arm_end_ns = t_ns + seconds * S_NS
            if self._ready_jobs_out and self.controller == "armed" and not self.stop_pending:
                # The arm of a Ready job (its ack can be late or lost): the app's arm.
                self.owned = True
                if self.last_user_ns is None:
                    self.last_user_ns = t_ns
            if self.fault_active and self._fault_disarm_seen:
                self._fault_episode_open = False  # a new arm: a new fault is a new fault
            if new_arm:
                self._stop_unexpected_arm("extension by a key")
                return
            if ready_done and self.controller == "armed" and not self.stop_pending:
                self._host.tee_user_arm()
            self.publish("")
            self._enforce()
        elif state == "idle":
            self._set_idle()
            self._idle_reported = True
            if self.fault_active:
                self._fault_disarm_seen = True
            if fault is True:
                self.on_fault(t_ns, reason or "fault (no text)")
            else:
                self.publish(reason or "")

    def on_fault(self, t_ns: int, text: str) -> None:
        """A fault report (a ``fault`` record, or a ``state`` record with ``fault`` true)."""
        if text not in self._fault_texts:
            self._fault_texts.add(text)
            self._host.error("controller", text)
        if self.fault_active and self._fault_episode_open:
            return  # the same fault: no second window, no second stop
        self.fault_active = True
        self._fault_episode_open = True
        self._fault_disarm_seen = self.controller == "idle"
        self._host.emit(out.FaultRaised(t_ns, text, needs_power_off(text)))
        self.stop("fault")

    def tee_problem(self, kind: out.TeeProblemKind, text: str, camera: CameraId | None) -> None:
        """The health check of the tee watcher found a problem (issue #560): ``stop`` as for a
        fault, and one ``TeeWatchProblem``. It is not a fault of the strobe: no fault window.
        The user pushes R to arm again (``tee_stopped`` until then).

        While a fault of the controller is open, its ``stop`` went already and its window tells
        what to do: only the message."""
        self.tee_stopped = True
        if not (self.fault_active and self._fault_episode_open):
            self.stop("tee watcher")
            self._host.emit(out.TeeWatchProblem(self._host.now_ns(), kind, text, camera))
        self._host.error("tee", text)

    # ================================================================== calibration frames

    @property
    def has_calibration_frames(self) -> bool:
        """The firmware has the command for calibration frames (else its text must not go)."""
        hello = self._host.hello
        return hello is not None and (hello.proto or 0) >= CAL_FRAMES_PROTO

    @property
    def calibration_frames_out(self) -> bool:
        """A calibration frames job is in the queue or on its way."""
        return self._cal_out

    @property
    def stop_no(self) -> int:
        """One more at each ``stop`` of the app."""
        return self._stop_no

    def calibration_reason(self, at_send: bool = False) -> str:
        """Why no calibration frames can go now, in words for the user (empty: they can).
        ``at_send`` False: without the ball gate (a session calibration closes it first).
        Any thread: reads the state only."""
        if self._host.hello is not None and not self.has_calibration_frames:
            return (
                "The session calibration needs the controller firmware 0.8.0 or later. Write the "
                "newer firmware to the controller."
            )
        if self.controller == "bench":
            return "A bench arm has no calibration frames. Push Stop, then Ready."
        reason = self.block_reason()
        if reason:
            return reason
        if self.tee_stopped:
            return "The tee watcher stopped the strobe. Push Ready to arm again."
        if self.stop_pending or self._stops_out:
            return "A stop waits for the confirmation of the controller."
        if self.controller != "armed":
            return "The strobe is not armed. Arm the strobe (Ready key) with the tee watch on."
        if not self.owned:
            return "The app did not start this arm. Push Stop, then Ready."
        if self.unconfirmed:
            return "The controller did not confirm the arm. Push Ready again."
        if self.stop_after_record:
            return "The app stops the strobe after the current record."
        if self.arm_end_ns is not None and self._host.now_ns() >= self.arm_end_ns:
            return "The arm time ended. Push Ready again."
        if at_send and self._gate_open_out:
            return "A command that opens the ball gate is on its way."
        return self._host.calibration_frames_reason(at_send)

    def calibration_frames(self, frames: int) -> str:
        """Ask the controller for ``frames`` calibration frames (1 to 8). Empty if the command
        is in the queue, else the reason. It never arms and never extends the arm time."""
        link = self._arm_link
        if type(frames) is not int or not 1 <= frames <= CAL_FRAMES_MAX:
            return f"The number of calibration frames must be 1 to {CAL_FRAMES_MAX}."
        if self._cal_out:
            return "Calibration frames are already requested."
        reason = self.calibration_reason(at_send=True)
        if reason or link is None:
            return reason or "No controller link in this session."
        arm_no, stop_no = self._arm_no, self._stop_no

        def check() -> None:
            # The runner thread, with the send lock of the ArmLink held, just before the write.
            if arm_no != self._arm_no or stop_no != self._stop_no:
                raise ArmNotSent("The arm session of this request ended.")
            why = self.calibration_reason(at_send=True)
            if why:
                raise ArmNotSent(why)

        self._cal_out = True
        self._jobs.submit(
            TAG_CAL_FRAMES, lambda: link.request(f"calframes {frames}", check=check), arm_no=arm_no
        )
        return ""

    def drop_calibration_frames(self) -> None:
        """The session calibration ended: a queued command does not go."""
        self._drop_queued(frozenset({TAG_CAL_FRAMES}), "session calibration ended")

    # ================================================================== the ball gate

    def gate_reason(self) -> str:
        """Why ``ball present`` cannot go now (empty: it can). Reads the state only."""
        reason = self.block_reason()
        if reason:
            return reason
        if self.preview_open:
            return "The setup preview is open."
        if self.stop_pending:
            return "A stop waits for the confirmation of the controller."
        if self.controller != "armed" or not self.owned:
            return "The app does not own a normal arm."
        return ""

    def ball_present(self) -> bool:
        """Open the ball gate (protocol 3). Only for the app's normal arm; never arms.
        True if the command is in the queue."""
        link = self._arm_link
        if link is None or self.ended or self._gate_open_out or self.gate_reason():
            return False
        arm_no = self._arm_no
        host = self._host

        def job() -> Reply:
            # The runner thread, just before the send.
            reason = self.gate_reason()
            if not reason and arm_no != self._arm_no:
                reason = "The arm session of this request ended."
            if not reason:
                reason = host.tee_may_open()
            if reason:
                raise ArmNotSent(reason)

            def last_check() -> None:
                # With the send lock of the ArmLink held (an arm command can be on its way).
                why = self.gate_reason()
                if not why and arm_no != self._arm_no:
                    why = "The arm session of this request ended."
                if not why:
                    why = host.tee_may_open()  # the tee status can change during the wait
                if why:
                    raise ArmNotSent(why)

            return link.request("ball present", GATE_OPEN_TIMEOUT_S, check=last_check)

        self._gate_open_out += 1
        self._gate_jobs.submit(TAG_GATE_OPEN, job, arm_no=arm_no)
        return True

    def ball_absent(self, why: str) -> bool:
        """Close the ball gate (anybody may). True if the command is in the queue."""
        link = self._stop_link
        if link is None or self.ended or self._gate_close_out:
            return False
        self._gate_close_out += 1
        self._gate_jobs.submit(TAG_GATE_CLOSE, lambda: link.request("ball absent"), why=why)
        return True

    def on_gate_job(self, done: JobDone) -> None:
        """The result of a ball gate job (the core gives it to the tee watcher after this)."""
        if done.tag == TAG_GATE_OPEN:
            self._gate_open_out = max(0, self._gate_open_out - 1)
        elif done.tag == TAG_GATE_CLOSE:
            self._gate_close_out = max(0, self._gate_close_out - 1)

    @property
    def arm_no(self) -> int:
        """The arm session: one more at each disarm."""
        return self._arm_no

    @property
    def gate_close_out(self) -> bool:
        """A ``ball absent`` is in the queue or on its way."""
        return self._gate_close_out > 0

    @property
    def gate_open_out(self) -> bool:
        """A ``ball present`` is in the queue or on its way."""
        return self._gate_open_out > 0

    def _drop_gate_open(self, why: str) -> None:
        dropped = self._gate_jobs.drop_queued({TAG_GATE_OPEN})
        self._gate_open_out = max(0, self._gate_open_out - len(dropped))
        if dropped:
            log.info("%s: 'ball present' not sent", why)

    def on_restart(self) -> None:
        """Design 7.2 step 1: the controller is disarmed after a restart. An arm command in
        the queue is dropped: the user must push R again."""
        self._drop_queued(FLASH_TAGS, "controller restart")
        self._drop_gate_open("controller restart")
        self._set_idle()
        self._extend_unanswered = False  # a command from before the restart arms nothing
        self._fault_episode_open = False  # a new fault after the restart is a new fault
        self.publish("The controller restarted. Push R again.")

    def on_link(self) -> None:
        """The link became ready or was lost.

        Lost: the arm is no longer the app's arm (no automatic extension; only Ready arms).
        Ready: a stop intention without a stop on its way sends ``stop`` again; then the
        rules are checked again.
        """
        if not self._host.link_ready:
            self.owned = False
            self._extend_unanswered = False  # an arm after this is not by that extension
        else:
            if self.stop_pending and self._stops_out == 0 and not self.ended:
                self._stop_failures = 0
                why = "session start" if self._start_unknown else "the link is ready again"
                self._submit_stop(why)
            self._enforce()
        self.publish()

    def on_disk(self, critical: bool) -> None:
        """Design 9 and 12: less than 2 GB free. Stop after the current record if armed with
        a shot open, else at once (an arm command can be on its way)."""
        if critical:
            self._disk_stop()
        self.publish()

    def _disk_stop(self) -> None:
        if self.armed and self._host.record_in_progress():
            if not self.stop_after_record:
                self._host.warn(
                    "arm",
                    "Free disk space less than 2 GB: the app stops the strobe after the "
                    "current record.",
                )
            self._drop_queued(FLASH_TAGS, "disk below 2 GB")
            self.stop_after_record = True
        else:
            self.stop("disk below 2 GB")

    def _enforce(self) -> None:
        """At each sign of an arm: an arm that the rules do not permit gets a ``stop``."""
        if not self.armed or self.ended:
            return
        if self.fault_active:
            self.stop("fault window open")
        elif self.tee_stopped:
            self.stop("tee watcher: no new Ready")
        elif self.preview_open and not self._preview_arm():
            self.stop("setup preview")
        elif self.stop_pending and self._stops_out == 0:
            self.stop("stop not confirmed")
        elif self._host.no_arm and not self.stop_after_record:
            self._disk_stop()

    def _preview_arm(self) -> bool:
        """The arm of now is the one of the setup light that the setup preview asked for. The
        ``state`` record can come before the result of its Ready job (then ``_enforce`` runs
        again)."""
        if self.controller != "armed" or not self._preview_light():
            return False
        return self._ready_jobs_out > 0 or bool(getattr(self._host, "light_arm", False))

    def on_record(self, kind: str, checks: Mapping[str, Any] | None) -> None:
        """A completed record: the stop of a low disk, or the automatic extension."""
        if self.stop_after_record:
            self.stop("disk below 2 GB")
            return
        if kind != names.SHOT or not self._may_extend():
            return
        if not is_real_shot(checks or {}):
            return  # design 9: a record without a moving ball does not extend the arm time
        self._submit(TAG_AUTO, self.arm_time_s, f"ready auto {self.arm_time_s}")

    def _may_extend(self) -> bool:
        if self.controller != "armed" or not self.owned or self.stop_pending:
            return False
        if self._step_arm or self.block_reason():
            return False
        end = self.arm_end_ns
        return end is None or self._host.now_ns() < end

    @property
    def _step_arm(self) -> bool:
        """A calibration step started this arm: only R and the button Ready extend it."""
        return bool(getattr(self._host, "step_arm", False))

    def on_tick(self, now_ns: int) -> None:
        if self.stop_after_record and not self._host.record_in_progress():
            self.stop("disk below 2 GB")
        end = self.arm_end_ns
        if self.armed and end is not None and now_ns > end + ARM_END_GRACE_NS:
            # No state record told it (for example the link is lost): the firmware disarms
            # at the end of the arm time (rule R5).
            self._set_idle(confirmed=False)
            self.publish("The arm time ended.")
        start_end = self._start_ns + FIRMWARE_ARM_MAX_S * S_NS + ARM_END_GRACE_NS
        if self._start_unknown and now_ns > start_end:
            # No confirmation from the controller: an arm from before the session start
            # ended at the latest 600 s after the start (rule R5).
            self._start_unknown = False
            if not self.armed:
                self._set_idle(confirmed=False)
            self.publish("An arm from before the session start ended (600 s maximum).")

    def _set_idle(self, confirmed: bool = True) -> None:
        """The controller is disarmed: a new arm session starts at the next arm.

        ``confirmed`` False: the end of the arm time without a word of the controller. It does
        not confirm the arm state of the session start."""
        if confirmed:
            self._start_unknown = False
        self.controller = "idle"
        self.arm_end_ns = None
        self.owned = False
        self.last_user_ns = None
        # An arm command that crossed a stop can still arm the controller: the intention
        # stays until its result (a doubt shows as armed).
        self.stop_pending = self._held_by_crossing = self.crossing
        self.stop_after_record = False
        self._assumed = self._ready_unanswered = False
        self._stop_failures = 0
        self._arm_no += 1

    # ================================================================== jobs

    @property
    def crossing(self) -> bool:
        """An arm command job that was on its way when ``stop`` came has no result yet."""
        return any(job.crossed for job in self._arm_running)

    def _submit(self, tag: str, seconds: int, command: str) -> None:
        link = self._arm_link
        if link is None or self.ended:
            return
        if tag == TAG_EXTEND:
            self._extend_unanswered = True
        elif tag != TAG_AUTO:
            self._extend_unanswered = False  # the user wants an arm now
        arm_no = self._arm_no
        now_ns = self._host.now_ns
        stop_link = self._stop_link
        stops = self._stops
        # An arm from IDLE: the tee watcher settings go first (firmware: only in IDLE).
        prep_fn = self._host.tee_arm_prep() if tag == TAG_ARM else None
        token = _ArmJob(tag)
        refusal = getattr(self._host, "tee_arm_refusal", lambda prep: "")
        settings_lock = getattr(self._host, "settings_lock", None) or contextlib.nullcontext()

        def refuse(reason: str, prep: object = None) -> ArmNotSent:
            if tag == TAG_USER and arm_no != self._arm_no:
                return SessionEnded(reason, prep)
            return ArmNotSent(reason, prep)

        def job() -> Sent:
            # The runner thread, just before the send (core-verify rule 1).
            reason = self._send_check(tag, arm_no)
            if reason:
                raise refuse(reason)
            if prep_fn is None:
                return send()
            if stops is not None and not stops.wait_clear(STOP_WAIT_S):
                # The settings only in IDLE: after a stop on its way (R after Esc).
                raise ArmNotSent("A stop is on its way.")
            # The settings and the arm command are one unit: no other ``set`` goes between them.
            with settings_lock:
                return send()

        def send() -> Sent:
            prep: object = None
            if prep_fn is not None and stop_link is not None:
                # Only "get" and "set": nothing that arms. They stop at a stop intention.
                prep = prep_fn(stop_link)
            # A stop on its way goes first on the wire.
            if stops is not None and not stops.wait_clear(STOP_WAIT_S):
                raise ArmNotSent("A stop is on its way.", prep)

            def last_check() -> None:
                # With the send lock of the ArmLink held, just before the write: the rules,
                # and no stop on its way (the arm command can wait there for a 'ball
                # present' that waits for its ack).
                why = self._send_check(tag, arm_no)
                if not why and stops is not None and not stops.clear:
                    why = "A stop is on its way."
                if not why and prep_fn is not None:
                    why = refusal(prep)
                if why:
                    raise refuse(why, prep)

            sent_ns = now_ns()
            try:
                reply = link.request(command, check=last_check)
            except BaseException as exc:
                if getattr(exc, "prep", None) is None:
                    exc.prep = prep  # type: ignore[attr-defined]  # review X2: every outcome
                raise
            return Sent(reply, sent_ns, prep)

        if tag in READY_TAGS:
            self._ready_jobs_out += 1
        self._arm_jobs_out += 1
        self._arm_running.append(token)
        self._jobs.submit(
            tag,
            job,
            t_ns=now_ns(),
            seconds=seconds,
            arm_no=arm_no,
            stop_no=self._stop_no,
            job=token,
        )

    def _send_check(self, tag: str, arm_no: int) -> str:
        """Why the arm job must not send now (empty: it can). Reads the state only."""
        reason = self.block_reason(bench=tag == TAG_BENCH)
        if reason:
            return reason
        if self.stop_pending:
            return "A stop waits for the confirmation of the controller."
        if tag == TAG_BENCH and (reason := self._bench_reason()):
            return reason
        if tag == TAG_EXTEND and not self._has_extend_only():
            return "The firmware does not have the extend-only command."
        if tag in ONLY_EXTEND_TAGS and self._step_arm:
            return "A calibration step started this arm: only Ready (R) extends it."
        if tag == TAG_EXTEND and self.stop_after_record:
            return "The app stops the strobe after the current record."
        if tag in ONLY_EXTEND_TAGS and (
            arm_no != self._arm_no or self.controller != "armed" or not self.owned
        ):
            return "The arm session of this extension ended."
        if tag == TAG_USER and arm_no != self._arm_no:
            # Final check finding F6: a user extension that waited (for example behind a
            # 'ball present' that waits for its ack) must never go as a plain 'ready' into
            # an ended or a new arm session: from IDLE it arms without the tee watcher
            # settings. on_job arms from IDLE in its place, unless a stop came after the R.
            return "The arm session of this extension ended. Push R to arm again."
        return ""

    def _submit_stop(self, why: str) -> None:
        link = self._stop_link
        if link is None:
            return
        self._stops_out += 1
        if self._stops is not None:
            self._stops.add()  # done() when the core has its result (on_job)
        self._stop_jobs.submit(TAG_STOP, lambda: link.request("stop"), why=why)

    def _drop_queued(self, tags: frozenset[str] | None, why: str) -> None:
        dropped = self._jobs.drop_queued(tags)
        if tags is None and self._stops is not None:
            stops = self._stop_jobs.drop_queued(None)
            for _ in stops:
                self._stops.done()
            dropped += stops
        for tag in dropped:
            # The runner runs its jobs in order: a dropped one is the last one with its tag.
            for i in range(len(self._arm_running) - 1, -1, -1):
                if self._arm_running[i].tag == tag:
                    del self._arm_running[i]
                    break
            if tag == TAG_STOP:
                self._stops_out = max(0, self._stops_out - 1)
            elif tag in READY_TAGS:
                self._ready_jobs_out = max(0, self._ready_jobs_out - 1)
            if tag in ARM_COMMAND_TAGS:
                self._arm_jobs_out = max(0, self._arm_jobs_out - 1)
            if tag == TAG_USER:
                self._user_pending = False
            elif tag == TAG_EXTEND:
                self._extend_pending = self._extend_unanswered = False
            elif tag == TAG_CAL_FRAMES:
                self._cal_out = False
        if dropped:
            log.info("%s: arm runner jobs not sent: %s", why, ", ".join(dropped))

    def on_job(self, done: JobDone) -> None:
        """The result of an arm runner job (or of a ball gate job)."""
        if done.tag in GATE_TAGS:
            self.on_gate_job(done)
            return
        if done.tag == TAG_CAL_FRAMES:
            self._cal_out = False  # the session calibration reads the result; no arm state here
            return
        crossed = False
        if done.tag in READY_TAGS:
            self._ready_jobs_out = max(0, self._ready_jobs_out - 1)
        if done.tag in ARM_COMMAND_TAGS:
            self._arm_jobs_out = max(0, self._arm_jobs_out - 1)
            token = done.data.get("job")
            crossed = isinstance(token, _ArmJob) and token.crossed
            self._arm_running = [j for j in self._arm_running if j is not token]
        if done.tag == TAG_USER:
            self._user_pending = False
        elif done.tag == TAG_EXTEND:
            self._extend_pending = False
            if done.error is None or isinstance(done.error, NOT_SENT_ERRORS):
                self._extend_unanswered = False
        if done.tag == TAG_STOP:
            self._stops_out = max(0, self._stops_out - 1)
        if done.tag == TAG_ARM and not self.ended:
            prep = done.result.prep if isinstance(done.result, Sent) else None
            if prep is None:
                prep = getattr(done.error, "prep", None)
            if prep is not None:
                self._host.tee_arm_prepared(prep)
            if not isinstance(done.error, NOT_SENT_ERRORS):
                self._new_arm_sent(int(done.data.get("t_ns", 0)))
        if self.ended:
            if done.tag == TAG_STOP and self._stops is not None:
                self._stops.done()
            return
        if done.tag == TAG_STOP:
            self._on_stop_done(done)
            if self._stops is not None:
                # After the core has the result: an arm job that waits for it goes now.
                self._stops.done()
            return
        what = {
            TAG_ARM: "Ready",
            TAG_USER: "User extension",
            TAG_EXTEND: "Extension by a key",
            TAG_AUTO: "Automatic extension",
            TAG_BENCH: "Bench arm",
        }.get(done.tag, done.tag)
        if isinstance(done.error, SessionEnded) and self._rearm(done):
            return
        if isinstance(done.error, NOT_SENT_ERRORS):
            self._host.info("arm", f"{what} not sent: {done.error}")
            self._crossing_ended()
            if done.tag == TAG_ARM:
                self.not_armed = str(done.error)
            # The reason shows in the arm state (not "Arm requested.").
            self.publish(f"{what} not sent: {done.error}" if done.tag in READY_TAGS else None)
            return
        if done.error is not None:
            self._possibly_done(done, what)
            if crossed:
                self._crossed_stop(what, cannot_arm=done.tag == TAG_EXTEND)
            self._enforce()
            return
        sent = done.result
        if not isinstance(sent, Sent):
            return
        reply = sent.reply
        if reply.ok and crossed:
            # The command was on its way when stop came: it possibly armed after the stop.
            self.controller = "bench" if done.tag == TAG_BENCH else "armed"
            self._extend_end(self._host.now_ns() + int(done.data.get("seconds", 0)) * S_NS)
            extended = done.tag == TAG_EXTEND and _EXTENSION.search(reply.text) is not None
            self._crossed_stop(what, cannot_arm=extended)
            return
        if not reply.ok:
            self._crossing_ended()
            if done.tag in ONLY_EXTEND_TAGS:
                self._host.info("arm", f"{what} refused by the controller: {reply.text}")
            else:
                self._host.warn("arm", f"{what} refused by the controller: {reply.text}")
                self.not_armed = f"The controller refused it: {reply.text}"
            self.publish()
            return
        if done.tag in ONLY_EXTEND_TAGS and not _EXTENSION.search(reply.text):
            # The firmware refuses these commands in IDLE. An ack that shows a new arm is not
            # expected: only Ready arms, so stop.
            self.controller = "armed"
            self._stop_unexpected_arm(what[0].lower() + what[1:])
            return
        if done.tag == TAG_EXTEND and done.data.get("arm_no") != self._arm_no:
            # The controller extended, then the arm session ended (its disarm came before the
            # ack in the core queue): the ack tells nothing about the state now.
            self.publish()
            return
        self.controller = "bench" if done.tag == TAG_BENCH else "armed"
        self._assumed = False
        self._start_unknown = False  # the ack of an arm command tells the arm state
        if done.tag in (TAG_ARM, TAG_USER, TAG_BENCH):
            if not self.stop_pending:  # as on_state: an arm during a stop is not the app's arm
                self.owned = True
            self.last_user_ns = sent.sent_ns
        elif done.tag == TAG_EXTEND:
            self.last_user_ns = sent.sent_ns  # "owned" does not change: it extends only
        seconds = granted_seconds(reply.text)
        if seconds is not None:
            # The state record of an extension comes before its ack and set the end already.
            # If it was lost, this gives the end. Never earlier than the known end: the
            # display must not show "not armed" while the strobe can be armed.
            self._extend_end(self._host.now_ns() + seconds * S_NS)
        if done.tag in READY_TAGS and not self.stop_pending:
            self._host.tee_user_arm()
        self.publish("")
        self._enforce()

    def _new_arm_sent(self, submitted_ns: int) -> None:
        """The arm command of ``Ready`` from IDLE went. If the arm of before still seemed to be on,
        the answer to its ``stop`` was lost: the controller took the settings of the job, thus it
        was in IDLE. A record of the ball gate from that arm tells nothing about this one."""
        if self._arm_no == self.arm_before and (self._ready_state_ns or 0) < submitted_ns:
            getattr(self._host, "tee_forget_gate", lambda: None)()
        self.arm_before = None

    def _stop_unexpected_arm(self, what: str) -> None:
        """The controller armed for a command that only extends: only ``Ready`` arms."""
        self._extend_unanswered = False
        self._host.warn(
            "arm",
            f"The controller armed for an {what}. The app stops it. Push Ready to arm.",
        )
        self.stop(f"{what} armed the controller")

    def _rearm(self, done: JobDone) -> bool:
        """A user extension whose arm session ended (``SessionEnded``): R means arm, thus an
        arm from IDLE with the tee watcher settings goes in its place. Not when a stop came
        after the R (the stop wins), when the app cannot arm, or when the controller is
        armed again (a new session: the user pushes R again). True if the arm job went."""
        if done.data.get("stop_no") != self._stop_no or self.block_reason():
            return False
        if self.controller != "idle" or self.stop_pending:
            return False
        self._host.info(
            "arm",
            "User extension: the arm session ended before it went. The app arms again "
            "(with the tee watcher settings).",
        )
        self._submit(TAG_ARM, self.arm_time_s, f"ready {self.arm_time_s}")
        self.publish("Arm requested.")
        return True

    def _crossed_stop(self, what: str, cannot_arm: bool) -> None:
        """An arm command that crossed a ``stop`` was possibly done after it: stop again.

        ``cannot_arm``: the extend-only command. The stop is the same, only the text is
        different: after the ``stop`` the controller refuses this command."""
        if cannot_arm:
            text = (
                "An extension of the arm time was on its way when 'stop' came. This command "
                "cannot arm the strobe. The app sends 'stop' again."
            )
        else:
            text = (
                f"{what} was on its way when 'stop' came: the controller possibly armed after "
                "the stop. The app sends 'stop' again."
            )
        self._host.warn("arm", text)
        out_before = self._stops_out
        self.stop("an arm command crossed the stop")
        if out_before and self._stop_link is not None and not self.ended:
            # The stop on its way possibly went before the arm command: one more after it.
            self._submit_stop("an arm command crossed the stop")

    def _crossing_ended(self) -> None:
        """A crossing arm command did not arm: a stop that the controller confirmed while it
        was on its way is enough now."""
        if self._held_by_crossing and not self.crossing:
            self._held_by_crossing = False
            self.stop_pending = False

    def _extend_end(self, end: int) -> None:
        self.arm_end_ns = end if self.arm_end_ns is None else max(self.arm_end_ns, end)

    def _possibly_done(self, done: JobDone, what: str) -> None:
        """An arm command without an answer: the controller possibly did it (rule 3)."""
        if done.tag == TAG_EXTEND and (not self.armed or done.data.get("arm_no") != self._arm_no):
            # The extend-only command cannot arm: a disarm that the app knows stays a disarm.
            self._host.info("arm", f"{what}: no answer from the controller ({done.error}).")
            self.publish()
            return
        seconds = done.data.get("seconds")
        if isinstance(seconds, int):
            self._extend_end(self._host.now_ns() + seconds * S_NS)
        if done.tag == TAG_BENCH:
            self.controller = "bench"
        elif done.tag in READY_TAGS:
            self.controller = "armed"
        # The app's arm needs an answer: "owned" does not change here.
        submitted = int(done.data.get("t_ns", 0))
        confirmed = self._ready_state_ns is not None and self._ready_state_ns >= submitted
        if self.armed and not confirmed:
            self._assumed = True
            self._ready_unanswered = self._ready_unanswered or done.tag in READY_TAGS
        if done.tag == TAG_AUTO:
            note = "The automatic extension is possibly done."
        elif done.tag == TAG_EXTEND:
            note = "The extension of the arm time is possibly done."
        else:
            note = "The controller did not confirm. Push R again."
        self._host.warn(
            "arm",
            f"{what}: no answer from the controller ({done.error}). The strobe is possibly "
            f"armed until the end of the arm time. {note}",
        )
        self.publish(note)

    def _on_stop_done(self, done: JobDone) -> None:
        if done.error is None and isinstance(done.result, Reply) and done.result.ok:
            self._set_idle()  # the firmware always disarms on stop
            self._host.info("controller", "'stop' done")
            self.publish()
            return
        if done.error is not None:
            text = f"'stop' was not done: {done.error}."
        else:
            reply_text = done.result.text if isinstance(done.result, Reply) else "no reply"
            text = f"'stop' refused: {reply_text}."
        if not self.stop_pending:
            # The controller confirmed the disarm meanwhile, or the user pushed Ready. A late
            # ack (the firmware answers a 'stop' during 'ball present' after that command)
            # with an IDLE that the controller reported is no problem: no warning.
            if done.error is not None and self.controller == "idle" and self._idle_reported:
                self._host.info("arm", f"{text} The controller reported IDLE.")
            else:
                self._host.warn("arm", text)
            self.publish()
            return
        self._stop_failures += 1
        if self._stops_out == 0 and self._host.link_ready and self._stop_failures == 1:
            self._host.warn("arm", f"{text} The app sends 'stop' again.")
            self._submit_stop(str(done.data.get("why", "again")))
        elif self._stops_out == 0:
            self._host.warn(
                "arm",
                f"{text} The app sends 'stop' again when the link is ready. If the strobe is "
                "armed, it stays armed until the end of its arm time.",
            )
        self.publish()

    def _refuse(self, reason: str) -> None:
        self._host.warn("arm", f"The app does not arm the strobe: {reason}")
        self.publish()

    # ================================================================== session end

    def shutdown(self) -> bool:
        """Session end: no arm command after this. The core then sends ``stop`` last.

        Waits for an arm command on its way, not for a ``ball present`` on its way (its ack
        can take seconds). True if a ``ball present`` is on its way: then the core sends
        ``stop`` at once, and again after ``wait_gate`` (so that ``stop`` is the last
        command)."""
        self.ended = True
        gate_busy = False
        if self._arm_link is not None:
            gate_busy = self._arm_link.close()  # waits for an arm command that is on its way
        self._drop_queued(None, "session end")
        if self._gate_jobs is not self._jobs:
            self._gate_jobs.drop_queued(None)
        return gate_busy

    def wait_gate(self, timeout: float) -> bool:
        """Wait until no ``ball present`` is on its way (the session end). True if none is."""
        link = self._arm_link
        return True if link is None else link.wait_idle(timeout)

    def close_jobs(self, timeout: float) -> None:
        self._jobs.close(timeout)
        if self._gate_jobs is not self._jobs:
            self._gate_jobs.close(timeout)
        if self._stop_jobs is not self._jobs:
            self._stop_jobs.close(timeout)

    def session_stop_done(self, ok: bool) -> None:
        if ok:
            self._set_idle()
        self.publish()


def check_arm_time(seconds: int) -> int:
    """The arm time setting, 10 s to 600 s. Raises ValueError."""
    if not isinstance(seconds, int) or isinstance(seconds, bool):
        raise ValueError("The arm time must be a whole number of seconds.")
    if not ARM_TIME_MIN_S <= seconds <= ARM_TIME_MAX_S:
        raise ValueError(f"The arm time must be {ARM_TIME_MIN_S} s to {ARM_TIME_MAX_S} s.")
    return seconds
