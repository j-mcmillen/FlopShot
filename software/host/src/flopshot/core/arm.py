"""The arm manager (design section 9): the only code that arms the strobe.

SAFETY: the strobe gives infrared radiation that nobody can see, and the product is used in
homes with children and pets. The firmware enforces the strobe rules (firmware README, R1 to
R10). This module does not replace them, and it must not make them weaker.

This is the only module that makes the text of ``ready``, ``ready auto`` and ``ready bench``.
It sends them only through its own ``ArmLink`` (safety.py), in its own job runner. ``stop``
goes through the same runner (in order with the arm commands), through a ``SafeLink``.

The rules (design 9):

- No arm at the session start. ``Ready`` arms with ``ready <arm_time_s>``.
- While the app's arm is on: ``Ready`` and ``UserActivity`` give one user extension each
  (``ready <arm_time_s>``). A ``Ready`` within 100 ms after the extension of a
  ``UserActivity`` gives no second one. A user extension that waits in the queue absorbs the
  next ones.
- After a shot record that ``checks.is_real_shot`` judges real, ``ready auto <arm_time_s>``,
  only while the app's normal arm is on. Never from a timer.
- "The app's arm": an arm session that the app started (or extended with ``Ready``). An arm
  that the app did not start (for example ``SimController.test_ready`` in the tests and in
  ``flopshot-record --sim``) is shown, but the app never extends it by itself.
- The app does not arm (``reason``) with no session, no ready link, protocol < 2, a fault
  window that is open, the setup preview open, less than 2 GB free, or a bench arm.
- ``Stop``: the queued arm commands are dropped, then ``stop`` goes at once. A command that is
  on its way completes first (at most its ack time-out), so the order on the wire is correct.
- Fault (a ``fault`` record, or a ``state`` record with ``fault`` true): one ``FaultRaised``
  and one ``stop`` for each fault, also when the firmware reports it twice. A report belongs
  to the same fault until the controller reports a new arm after the disarm of the fault, or
  restarts. No arm until ``AcknowledgeFault``.
- Less than 2 GB free while armed: ``stop`` after the current shot record (at once if no shot
  is open).
- Link lost while armed: the state stays "armed" until ``arm_end_ns`` (the firmware disarms by
  itself); then "idle".
- Session end: ``shutdown()`` closes the ArmLink and drops the queued arm commands. The core
  then sends ``stop`` as the last command.

The arm state comes from the controller: ``state`` records (with the granted seconds) and the
acks of the arm commands (controller link 7.4, 7.10). The app clock gives ``arm_end_ns``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any, Literal, Protocol

from flopshot.core import outputs as out
from flopshot.core.checks import is_real_shot
from flopshot.core.jobs import JobDone, Jobs
from flopshot.core.safety import (
    FIRMWARE_ARM_MAX_S,
    FIRMWARE_ARM_MIN_S,
    ArmLink,
    Requester,
    SafeLink,
)
from flopshot.link.client import Reply
from flopshot.link.protocol import Hello
from flopshot.storage import names

log = logging.getLogger(__name__)

#: The arm time setting of the app (design 9): default, minimum and maximum, in seconds.
ARM_TIME_DEFAULT_S = 300
ARM_TIME_MIN_S = 10
ARM_TIME_MAX_S = 600
#: A ``Ready`` this soon after the extension of a ``UserActivity`` is the same key.
DEDUPE_NS = 100_000_000
#: The firmware default of ``auto_limit_s`` (controller link 7.4), until ``get`` gives it.
AUTO_LIMIT_DEFAULT_S = 3600
#: ``UserActivity`` gives no extension when the arm time ends in less than this time. The
#: user extension is the same command as the arm (``ready <s>``): if the firmware is in IDLE
#: when it arrives, it arms. Thus a key other than Ready must not race the end of the arm.
ACTIVITY_MARGIN_NS = 1_000_000_000
#: After the end of the arm time, the firmware disarms by itself (a shot in progress ends
#: first). If no ``state`` record tells it, the app shows "idle" this time after the end.
ARM_END_GRACE_NS = 2_000_000_000

#: The job tags of the arm runner (the core gives their results to ``on_job``).
TAG_ARM = "arm_ready"
TAG_USER = "arm_user"
TAG_AUTO = "arm_auto"
TAG_BENCH = "arm_bench"
TAG_STOP = "arm_stop"
TAGS = frozenset({TAG_ARM, TAG_USER, TAG_AUTO, TAG_BENCH, TAG_STOP})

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


def needs_power_off(text: str) -> bool:
    """True if the fault text tells the user to disconnect the power supply."""
    return _POWER_OFF.search(text) is not None


def granted_seconds(text: str) -> int | None:
    """The arm time in the ack text of an arm command, or None."""
    m = _GRANTED.search(text)
    return int(m.group(1)) if m else None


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


class ArmManager:
    """The arm state and the arm commands. Runs in the core thread (no locks)."""

    def __init__(
        self,
        host: ArmHost,
        link: Requester | None,
        jobs: Jobs,
        arm_time_s: int = ARM_TIME_DEFAULT_S,
    ) -> None:
        self._host = host
        # The only ArmLink of the session. Nobody else gets it.
        self._arm_link = ArmLink(link) if link is not None else None
        self._stop_link = SafeLink(link) if link is not None else None
        self._jobs = jobs
        self.arm_time_s = check_arm_time(arm_time_s)

        self.controller: ControllerArm = "idle"
        self.arm_end_ns: int | None = None
        self.last_user_ns: int | None = None  # the arm or the last user extension of the app
        self.owned = False  # the app started this arm session (or extended it with Ready)
        self.stop_pending = False
        self.fault_active = False
        self.preview_open = False
        self.stop_after_record = False
        self.ended = False
        self._fault_episode_open = False  # a fault report now belongs to the open fault
        self._fault_disarm_seen = False  # the controller reported the disarm of that fault
        self._fault_texts: set[str] = set()
        self._user_pending = False  # a user extension waits in the queue or is on its way
        self._activity_ext_ns: int | None = None
        self._note = ""
        self._published: tuple[Any, ...] | None = None

    # ================================================================== state

    @property
    def armed(self) -> bool:
        return self.controller != "idle"

    @property
    def state(self) -> out.ArmStateName:
        if self.fault_active:
            return "fault"
        if self.stop_pending:
            return "stopped"
        return self.controller

    def auto_limit_s(self) -> int:
        value = (self._host.known_settings() or {}).get("auto_limit_s")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        return AUTO_LIMIT_DEFAULT_S

    @property
    def auto_end_ns(self) -> int | None:
        if self.controller != "armed" or not self.owned or self.last_user_ns is None:
            return None
        return self.last_user_ns + self.auto_limit_s() * 1_000_000_000

    def block_reason(self) -> str:
        """Why the Ready key cannot arm (or extend) now, in words. Empty if it can."""
        host = self._host
        if self.ended or host.ending:
            return "No session: the session ends."
        if self._arm_link is None:
            return "No controller link in this session."
        if self.fault_active:
            return "A fault occurred. Close the fault window first."
        if not host.link_ready:
            return "The controller is not connected."
        hello = host.hello
        if hello is None or (hello.proto or 0) < 2:
            return "The controller has protocol version 1. Load firmware 0.4.0 or later."
        if self.preview_open:
            return "The setup preview is open."
        if host.no_arm:
            return "The free disk space is less than 2 GB."
        if self.controller == "bench":
            return "Bench arm: the firmware does not extend a bench arm."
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
            )
        )

    def _text(self) -> str:
        if self.fault_active:
            text = "FAULT. Close the fault window before you arm again."
        elif self.stop_pending:
            text = "Stop sent. The controller did not confirm it yet."
        elif self.controller == "armed":
            text = "Armed (normal arm)."
        elif self.controller == "bench":
            text = "Armed (BENCH ARM)."
        else:
            text = "Not armed."
        if self.armed and not self._host.link_ready:
            text += " The link is lost: the strobe stays armed until the end of its arm time."
        if self._note:
            text += f" {self._note}"
        return text

    # ================================================================== user commands

    def ready(self) -> None:
        """Key R: arm in IDLE, a user extension while armed."""
        reason = self.block_reason()
        if reason:
            self._refuse(reason)
            return
        if self.controller == "armed":
            now = self._host.now_ns()
            if self._activity_ext_ns is not None and now - self._activity_ext_ns <= DEDUPE_NS:
                return  # the UserActivity of this key gave the extension
            self._user_extension()
            return
        self._submit(TAG_ARM, f"ready {self.arm_time_s}")
        self.publish("Arm requested.")

    def user_activity(self) -> None:
        """A key or a button of the main window: a user extension of the app's arm."""
        if self.controller != "armed" or not self.owned or self.stop_pending:
            return
        if self.block_reason():
            return  # no extension while the app must not arm (the reason is shown)
        now = self._host.now_ns()
        end = self.arm_end_ns
        if end is None or now >= end - ACTIVITY_MARGIN_NS:
            return  # the arm ends now: in IDLE the extension would arm (only R arms)
        if self._user_extension("activity"):
            self._activity_ext_ns = now

    def _user_extension(self, source: str = "ready") -> bool:
        if self._user_pending:
            return False  # the extension in the queue starts its arm time when it is sent
        self._user_pending = True
        self._submit(TAG_USER, f"ready {self.arm_time_s}", source=source)
        return True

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
        reason = self.block_reason()
        if not reason and self.armed:
            reason = "The strobe is armed. Push Stop first."
        if reason:
            self._refuse(reason)
            return
        self._submit(TAG_BENCH, f"ready bench {seconds}")
        self.publish("Bench arm requested.")

    def stop(self, why: str) -> None:
        """``stop`` at once: drop the queued arm commands first."""
        self.stop_after_record = False
        if self.ended or self._stop_link is None:
            return  # the session end sends its own stop
        dropped = self._jobs.drop_queued()
        if dropped:
            log.info("stop (%s): arm commands not sent: %s", why, ", ".join(dropped))
        self._user_pending = False
        link = self._stop_link
        self.stop_pending = True
        self._jobs.submit(TAG_STOP, lambda: link.request("stop"), why=why)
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
        self.preview_open = open_
        if open_ and self.armed:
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
            self.controller = "bench" if mode == "bench" else "armed"
            if isinstance(seconds, int) and not isinstance(seconds, bool):
                self.arm_end_ns = t_ns + seconds * 1_000_000_000
            if self.fault_active and self._fault_disarm_seen:
                self._fault_episode_open = False  # a new arm: a new fault is a new fault
            self.publish("")
        elif state == "idle":
            self._set_idle()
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

    def on_restart(self) -> None:
        """Design 7.2 step 1: the controller is disarmed after a restart."""
        self._set_idle()
        self.stop_pending = False
        self._fault_episode_open = False  # a new fault after the restart is a new fault
        self.publish("The controller restarted. Push Ready again.")

    def on_link(self) -> None:
        """The link became ready or was lost: ``can_arm`` and the text change."""
        self.publish()

    def on_disk(self, critical: bool) -> None:
        """Design 9 and 12: less than 2 GB free. Stop after the current record if armed."""
        if critical and self.armed:
            if self._host.record_in_progress():
                self.stop_after_record = True
                self._host.warn(
                    "arm",
                    "Free disk space less than 2 GB: the app stops the strobe after the "
                    "current record.",
                )
            else:
                self.stop("disk below 2 GB")
        self.publish()

    def on_record(self, kind: str, checks: Mapping[str, Any] | None) -> None:
        """A completed record: the stop of a low disk, or the automatic extension."""
        if self.stop_after_record:
            self.stop("disk below 2 GB")
            return
        if kind != names.SHOT or not self._may_extend():
            return
        if not is_real_shot(checks or {}):
            return  # design 9: a record without a moving ball does not extend the arm time
        self._submit(TAG_AUTO, f"ready auto {self.arm_time_s}")

    def _may_extend(self) -> bool:
        if self.controller != "armed" or not self.owned or self.stop_pending:
            return False
        if self.block_reason():
            return False
        end = self.arm_end_ns
        return end is None or self._host.now_ns() < end

    def on_tick(self, now_ns: int) -> None:
        if self.stop_after_record and not self._host.record_in_progress():
            self.stop("disk below 2 GB")
        end = self.arm_end_ns
        if self.armed and end is not None and now_ns > end + ARM_END_GRACE_NS:
            # No state record told it (for example the link is lost): the firmware disarms
            # at the end of the arm time (rule R5).
            self._set_idle()
            self.publish("The arm time ended.")

    def _set_idle(self) -> None:
        self.controller = "idle"
        self.arm_end_ns = None
        self.owned = False
        self.last_user_ns = None
        self.stop_pending = False
        self.stop_after_record = False
        self._activity_ext_ns = None

    # ================================================================== jobs

    def _submit(self, tag: str, command: str, **data: Any) -> None:
        link = self._arm_link
        if link is None or self.ended:
            return
        self._jobs.submit(tag, lambda: link.request(command), t_ns=self._host.now_ns(), **data)

    def on_job(self, done: JobDone) -> None:
        """The result of an arm runner job."""
        if done.tag == TAG_USER:
            self._user_pending = False
        if self.ended:
            return
        if done.tag == TAG_STOP:
            self._on_stop_done(done)
            return
        what = {
            TAG_ARM: "Ready",
            TAG_USER: "User extension",
            TAG_AUTO: "Automatic extension",
            TAG_BENCH: "Bench arm",
        }.get(done.tag, done.tag)
        if done.error is not None:
            self._host.warn("arm", f"{what} was not done: {done.error}")
            self.publish()
            return
        reply = done.result
        if not isinstance(reply, Reply):
            return
        if not reply.ok:
            if done.tag == TAG_AUTO:
                self._host.info("arm", f"{what} refused by the controller: {reply.text}")
            else:
                self._host.warn("arm", f"{what} refused by the controller: {reply.text}")
            self.publish()
            return
        if (
            done.tag == TAG_USER
            and done.data.get("source") == "activity"
            and not _EXTENSION.search(reply.text)
        ):
            # The firmware was in IDLE (its idle record was lost or is on its way): the
            # extension of a key other than Ready armed the strobe. Only R arms: stop.
            self.controller = "armed"
            self._host.warn(
                "arm",
                "A key extension arrived after the end of the arm: the controller armed. "
                "The app stops it. Push Ready to arm.",
            )
            self.stop("extension after the end of the arm")
            return
        sent_ns = int(done.data.get("t_ns", self._host.now_ns()))
        if done.tag == TAG_BENCH:
            self.controller = "bench"
        else:
            self.controller = "armed"
        if done.tag in (TAG_ARM, TAG_USER, TAG_BENCH):
            self.owned = True
            self.last_user_ns = sent_ns
        seconds = granted_seconds(reply.text)
        if seconds is not None:
            # The state record of an extension comes before its ack and set the end already.
            # If it was lost, this gives the end. Never earlier than the known end: the
            # display must not show "not armed" while the strobe can be armed.
            end = self._host.now_ns() + seconds * 1_000_000_000
            self.arm_end_ns = end if self.arm_end_ns is None else max(self.arm_end_ns, end)
        self.publish("")

    def _on_stop_done(self, done: JobDone) -> None:
        self.stop_pending = False
        if done.error is not None:
            self._host.warn(
                "arm",
                f"'stop' was not done: {done.error}. If the strobe is armed, it stays armed "
                "until the end of its arm time.",
            )
        elif isinstance(done.result, Reply) and not done.result.ok:
            self._host.warn("arm", f"'stop' refused: {done.result.text}")
        else:
            self._set_idle()  # the firmware always disarms on stop
            self._host.info("controller", "'stop' done")
        self.publish()

    def _refuse(self, reason: str) -> None:
        self._host.warn("arm", f"The app does not arm the strobe: {reason}")
        self.publish()

    # ================================================================== session end

    def shutdown(self) -> None:
        """Session end: no arm command after this. The core then sends ``stop`` last."""
        self.ended = True
        if self._arm_link is not None:
            self._arm_link.close()  # waits for an arm command that is on its way
        dropped = self._jobs.drop_queued()
        if dropped:
            log.info("session end: arm commands not sent: %s", ", ".join(dropped))

    def close_jobs(self, timeout: float) -> None:
        self._jobs.close(timeout)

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
