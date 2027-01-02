"""The learning of the offset distance in the session core (issue #546).

Design: ``software/docs/radar-impact-prediction.md`` section 5. The calculation is in
``flopshot.core.impact_offset``. This module knows when a shot counts and when the app can send the
value. The methods run in the core thread, except ``_not_now`` (also from the job) and the function
that ``before_arm`` gives (the arm job).

- **A shot counts one time.** With the live analysis, a shot waits for its result: the launch time
  is the better reference. If no result comes, the microphone time is the reference. A repeated
  result of the same record replaces the earlier one.
- **The value belongs to the setup.** A new session calibration removes the distances, also those of
  the shots whose analysis is not complete, and the app goes back to the start value. The start
  value is the value of the controller at the session start, or the last value that the user or a
  unit profile set. When the user sets a value, the learning starts again from it.
- **The send never disturbs a shot or an arm.** The app never sends ``stop`` for it. A new value
  waits and goes at the first of these moments:

  - with protocol 11 or later (firmware 0.15.0, issue #625): between two shots, also while the
    strobe is armed (``poll``, each tick). The controller uses it from the next shot. It refuses it
    during a shot: the app then tries again soon, with no warning.
  - with protocol 10, the controller takes the setting only while the strobe is not armed, as the
    other settings of the club flashes. The value also waits during a long arm with many
    extensions. It goes as soon as the controller is IDLE (``poll``).
  - in the arm job from IDLE, after the settings of the tee watcher and before the arm command
    (``before_arm``). This is for a user who pushes R immediately after the end of an arm. A problem
    with this ``set`` never prevents the arm.
- The job examines again, immediately before the ``set``, that the learning is on and that the value
  is still the one that waits.
- **A value that is far from the true distance.** Without a launch time, the microphone edge of each
  shot is then too far from the prediction, and the app cannot learn. After ``FAR_SHOTS`` such
  shots, the status tells the user to measure the distance and to set it. The app does not change
  it.
- **A warning of the controller** in the answer to the ``set`` (``mic_wait_ms`` is too short for the
  new distance) goes to the user one time, not after each shot. It comes again after a ``set`` with
  no warning, or after a new start value.
- ``set`` goes only with ``club_auto`` 2 and detector v1, and only if the controller has the
  setting (firmware 0.14.0 or later).
"""

from __future__ import annotations

import dataclasses
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from flopshot.core import outputs as out
from flopshot.core.impact_offset import (
    MIC_LIMIT_US,
    MIN_CHANGE_MM,
    MIN_SHOTS,
    OffsetLearning,
    Rejected,
    ShotTimes,
    shot_distance,
    shot_times,
)
from flopshot.core.settings_rules import controller_warning
from flopshot.core.tee_fw import TEE_ACK_S
from flopshot.link.client import LinkError
from flopshot.sim.settings import OFFSET_IN_SHOT

if TYPE_CHECKING:
    from flopshot.core.core import Core
    from flopshot.core.safety import SafeLink
    from flopshot.storage.model import ShotRecord

log = logging.getLogger(__name__)

SETTING = "impact_offset_mm"
#: The first protocol version that takes the setting while the strobe is armed (controller link
#: section 16.1).
ARMED_PROTO = 11
#: The first firmware that takes a negative distance (issue #690). The protocol version is the same.
NEGATIVE_FROM = (0, 16)
TAG_OFFSET = "offset_apply"
#: The wait after a ``set`` that the controller did not take.
RETRY_NS = 30_000_000_000
#: The wait after a refusal because of a shot that started before the ``set``.
SHOT_RETRY_NS = 2_000_000_000
#: The shots whose values stay for a (repeated) result of the analysis.
KEEP_SHOTS = 40
#: After this number of consecutive shots with an edge that is too far from the prediction, the
#: status tells it. FIRST VALUE.
FAR_SHOTS = 5
SOURCE = "impact"
BOUNCED_TEXT = "the images show the ball only after a bounce on the mat"

OLD_FIRMWARE_TEXT = "Not available: it needs controller firmware 0.14.0 or later."
NOT_KNOWN_TEXT = "The settings of the controller are not known yet."
NOT_CURVE_TEXT = 'Not in use: "Club: how the flashes find the impact" is not "Radar curve".'
DETECTOR_TEXT = "Not in use: the radar curve needs radar detector v1."
OFF_TEXT = "The learning is off: the app does not change the distance."
FAR_TEXT = (
    "The app cannot learn: in the last {} shots, the sound was more than "
    f"{MIC_LIMIT_US / 1000:g} ms from the predicted impact. The true distance is possibly far from "
    "the present value. Measure the distance along the path of the club, from the place where the "
    "club passes the radar to the ball, and set it by hand."
)


#: ``poll``: the job did not send, because an arm or a shot came, or the value does not wait now.
CHANGED_TEXT = "The state changed."
#: A value waits: the texts for ``armed_send`` and for an older controller.
WAITS_SHOT_TEXT = "A new value waits: {} mm, used from the next shot."
WAITS_TEXT = "A new value waits: {} mm, used from the next arm."


@dataclass(slots=True)
class _ArmSend:
    """The ``set`` in an arm job. The job writes ``done`` last, the core thread reads it first."""

    value: int
    old: object
    boot: int
    sent: bool = False
    ok: bool = False
    text: str = ""
    done: bool = False


class OffsetManager:
    """The learning of one session."""

    def __init__(self, core: Core, enabled: bool = True) -> None:
        self.core = core
        self.enabled = enabled
        self.learning = OffsetLearning()
        self._times: dict[int, ShotTimes] = {}
        #: Record number: the edge was too far from the prediction (True), or a good shot (False).
        self._far: dict[int, bool] = {}
        #: ``waiting_mm`` of the last ``publish``. The jobs read it from their threads.
        self._waiting: int | None = None
        self._job_out = False
        self._arm_send: _ArmSend | None = None
        self._retry_ns = 0
        self._warned = ""  # the warning of the controller that the user has
        self._last: out.ImpactOffsetStatus | None = None

    # ------------------------------------------------------------------ the shots

    def on_shot(self, record: ShotRecord, *, analysis: bool) -> None:
        """A shot record is complete. ``analysis``: the live analysis gives a result later."""
        times = shot_times(record.controller_record)
        if isinstance(times, Rejected):
            if not self.problem:  # else no shot has the values, and a line for each is noise
                self._not_used(record.number, times)
            return
        self._times[record.number] = times
        while len(self._times) > KEEP_SHOTS:
            self._times.pop(next(iter(self._times)))
        if not analysis:
            self.on_analysis(record.number, None)

    def on_analysis(self, number: int, launch_us: float | None, bounced: bool = False) -> None:
        """The result of the image analysis of a record. None: there is no launch time.

        ``bounced``: the images show the ball only after a bounce on the mat. Then the ball did not
        leave as in a usual shot, and the shot is not used, also not with its microphone time."""
        times = self._times.get(number)
        if times is None:  # not usable, or from before a new setup
            return
        found = Rejected(BOUNCED_TEXT) if bounced else shot_distance(times, launch_us)
        if isinstance(found, Rejected):
            self.learning.remove(number)
            self._far.pop(number, None)
            if found.far:
                self._far[number] = True
            self._not_used(number, found)
        else:
            self.learning.set(number, found)
            self._far[number] = False
            log.info(
                "impact offset: record %d gives %.0f mm (reference %s); %d shots, value %s mm",
                number,
                found.mm,
                found.reference,
                self.learning.shots,
                self.learning.wanted_mm,
            )
        self.poll()

    @property
    def far_shots(self) -> int:
        """The number of the last consecutive shots with an edge too far from the prediction. Shots
        that are not usable for another reason do not count and do not start the count again."""
        count = 0
        for number in sorted(self._far, reverse=True):
            if not self._far[number]:
                break
            count += 1
        return count

    def _not_used(self, number: int, why: Rejected) -> None:
        text = f"record {number} is not used to learn the distance: {why.reason}."
        log.info("impact offset: %s", text)
        self.core.info(SOURCE, text)

    # ------------------------------------------------------------------ the setup

    def _restart(self, start_mm: int | None) -> None:
        self.learning.restart(start_mm)
        self._times.clear()
        self._far.clear()
        self._retry_ns = 0
        self._warned = ""

    def first_settings(self, settings: Mapping[str, Any]) -> None:
        """The first settings of the session that have the distance: the start value."""
        value = settings.get(SETTING)
        if self.learning.start_mm is None and isinstance(value, int):
            self.learning.start_mm = value

    def user_value(self, value: object) -> None:
        """The user or a unit profile set the distance: a new start value."""
        if isinstance(value, int) and not isinstance(value, bool):
            self._restart(value)
            self.publish()

    def new_session_calibration(self) -> None:
        """Possibly another place of the unit: learn again from the start value."""
        if self.learning.shots and self.enabled:
            self.core.info(
                SOURCE,
                "A new session calibration: the app learns the distance from the radar to the "
                f"impact again, from {self.learning.start_mm} mm.",
            )
        self._restart(self.learning.start_mm)
        self.poll()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.publish(force=True)
        self.poll()

    # ------------------------------------------------------------------ the send

    @property
    def problem(self) -> str:
        """Why the distance has no effect now (empty: it has one)."""
        settings = self.core.controller_settings
        if settings is None:
            return NOT_KNOWN_TEXT
        if SETTING not in settings:
            return OLD_FIRMWARE_TEXT
        if settings.get("club_auto") != 2:
            return NOT_CURVE_TEXT
        if settings.get("radar_detector") != 1:
            return DETECTOR_TEXT
        return ""

    @property
    def waiting_mm(self) -> int | None:
        """The value that waits until the controller can take it, or None."""
        if not self.enabled or self.problem:
            return None
        present = (self.core.controller_settings or {}).get(SETTING)
        value = self.learning.to_send(present)
        if value is not None and value < 0 and not self.negative_taken:
            # The nearest value that the controller takes, or nothing if it has this value.
            return 0 if isinstance(present, int) and present > 0 else None
        return value

    @property
    def negative_taken(self) -> bool:
        """The controller takes a negative distance (firmware 0.16.0, issue #690)."""
        hello = self.core.hello
        found = re.match(r"(\d+)\.(\d+)", (hello.fw if hello is not None else None) or "")
        return found is not None and (int(found[1]), int(found[2])) >= NEGATIVE_FROM

    @property
    def armed_send(self) -> bool:
        """The controller takes the value also while the strobe is armed."""
        hello = self.core.hello
        return hello is not None and (hello.proto or 0) >= ARMED_PROTO

    def _armed_now(self) -> bool:
        """The strobe is surely or possibly armed, and the controller does not take the value
        now. With ``armed_send`` only a state that is not clear counts: an arm command or a
        ``stop`` on its way."""
        arm = self.core.arm
        if self.armed_send and arm.armed:
            return bool(arm.arm_jobs_out or arm.start_unknown or arm.stop_pending)
        return bool(self.core.not_idle_text())

    def _not_now(self) -> bool:
        """The controller cannot take the setting now, or a shot is possibly in work. The job calls
        it too, immediately before the ``set``: it only reads."""
        core = self.core
        return bool(
            core.ending
            or core.link_released
            or not core.link_ready
            or self._armed_now()
            or core.shot_in_work
        )

    def _not_wanted(self, value: int) -> bool:
        """The learning is off, or ``value`` is not the value that waits. For the jobs: it only
        reads."""
        return not self.enabled or self._waiting != value

    def poll(self) -> None:
        """Each tick of the core: tell a change, and send the value if it waits and the controller
        can take it."""
        # A firmware update during the session can bring the setting.
        self.first_settings(self.core.controller_settings or {})
        self._take_arm_send()
        self.publish()
        core, value = self.core, self.waiting_mm
        if value is None or self._job_out or core.now_ns() < self._retry_ns or self._not_now():
            return
        boot = core.boot

        def cancel() -> str:
            changed = self._not_now() or core.boot != boot or self._not_wanted(value)
            return CHANGED_TEXT if changed else ""

        self._job_out = core.submit_settings(TAG_OFFSET, {SETTING: value}, cancel)

    def on_done(self, outcome: out.SettingOutcome | None, error: str, warning: str = "") -> None:
        """The answer to the send of ``poll``. ``outcome`` None: the job had an error.
        ``warning``: of the controller, with a value that it took."""
        self._job_out = False
        if outcome is not None and outcome.state == "set":
            self._told(outcome.value, warning)
        elif outcome is not None and outcome.text.strip() == OFFSET_IN_SHOT:
            self._retry_ns = self.core.now_ns() + SHOT_RETRY_NS
        elif outcome is None or outcome.text != CHANGED_TEXT:  # else again when it is possible
            self._failed(error if outcome is None else outcome.text or outcome.state)
        self.publish()

    def before_arm(self) -> Callable[[SafeLink], None] | None:
        """For an arm from IDLE: the function that sends the value that waits, or None. The arm job
        calls it with the lock of the settings, before the arm command. It never raises."""
        value, core = self.waiting_mm, self.core
        if value is None or core.now_ns() < self._retry_ns:
            return None
        self._waiting = value
        old = (core.controller_settings or {}).get(SETTING)
        item = self._arm_send = _ArmSend(value, old, core.boot)

        def send(link: SafeLink) -> None:
            try:
                if core.ending or core.arm.stop_pending or self._not_wanted(value):
                    return
                item.sent = True
                reply = link.request(f"set {SETTING} {value}", TEE_ACK_S)
                item.ok, item.text = reply.ok, reply.text
            except (LinkError, OSError) as exc:
                item.text = f"no answer: {exc}"
            except Exception as exc:  # the arm must not fail because of this value
                log.exception("impact offset before an arm")
                item.text = str(exc)
            finally:
                item.done = True

        return send

    def on_arm_prepared(self) -> None:
        self._take_arm_send()
        self.publish()

    def _take_arm_send(self) -> None:
        item = self._arm_send
        if item is None or not item.done:
            return
        self._arm_send = None
        if not item.sent or item.boot != self.core.boot:
            return
        if item.ok:
            self.core.setting_learned(SETTING, item.value, item.old)
            self._told(item.value, controller_warning(item.text))
        else:
            self._failed(item.text)

    def _told(self, value: object, warning: str) -> None:
        learned = self.learning.learned_mm is not None
        why = f"learned from {self.learning.shots} shots" if learned else "the start value"
        self.core.info(SOURCE, f"The distance from the radar to the impact is {value} mm ({why}).")
        if warning and warning != self._warned:
            self.core.settings_warning(warning)
        self._warned = warning

    def _failed(self, reason: str) -> None:
        self._retry_ns = self.core.now_ns() + RETRY_NS
        self.core.warn(SOURCE, f"The controller did not take the learned distance: {reason}")

    # ------------------------------------------------------------------ the user interface

    def _text(self) -> str:
        if problem := self.problem:
            return problem
        if not self.enabled:
            return OFF_TEXT
        if (value := self.waiting_mm) is not None:
            return (WAITS_SHOT_TEXT if self.armed_send else WAITS_TEXT).format(value)
        if (far := self.far_shots) >= FAR_SHOTS:
            return FAR_TEXT.format(far)
        if self.learning.learned_mm is None:
            left = max(1, MIN_SHOTS - self.learning.shots)
            return f"The app needs {left} more good shot{'' if left == 1 else 's'} for a value."
        return f"The app changes the distance only for a difference of {MIN_CHANGE_MM} mm or more."

    def publish(self, *, force: bool = False) -> None:
        """The event ``ImpactOffsetStatus``, if something changed."""
        present = (self.core.controller_settings or {}).get(SETTING)
        self._waiting = self.waiting_mm
        event = out.ImpactOffsetStatus(
            self.core.now_ns(),
            enabled=self.enabled,
            in_use=not self.problem,
            present_mm=present if isinstance(present, int) else None,
            learned_mm=self.learning.learned_mm,
            shots=self.learning.shots,
            start_mm=self.learning.start_mm,
            waiting_mm=self._waiting,
            text=self._text(),
        )
        last = self._last
        if not force and last is not None and event == dataclasses.replace(last, t_ns=event.t_ns):
            return
        self._last = event
        self.core.emit(event)
