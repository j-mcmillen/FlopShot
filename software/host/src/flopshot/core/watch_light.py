"""The setup light: the watch flashes as light for the setup, without a tee zone (issue #557;
capture-app-design.md section 7.3, docs/safety.md section 2.3). Qt-free.

The setup preview (the editor of the tee zones) and the camera calibration (its focus step and the
pictures of the board) need light. Behind the 850 nm filters, only the watch flashes give it.
``SetWatchLight`` asks for them. SAFETY, the rules:

- **It never arms.** A request sends nothing. The user arms with ``Ready``, and that arm job sends
  the present watch settings with the ball gate on (``TeeManager.arm_prep_fn``). If the controller
  does not have all of them, the arm command does not go. A request in an arm that has watch flashes
  already (the tee watcher operates) only holds the ball gate closed. In each other arm the request
  is refused: the controller changes the watch settings only in IDLE.
- **No shot.** While a request exists, the app sends no request to open the ball gate
  (``Core.tee_may_open``) and permits no bench arm (a bench arm has no gate).
- **A request is for one arm.** Each ``stop`` of the app, the end of the arm, a lost link, a restart
  of the controller and the session end also end the request. A new arm has the light only after a
  new request.
- **A request has a user in the core** (``LightUser``): the open setup preview, or the camera
  calibration (its focus step, its pictures or their pause). When that one ends, its request ends
  (``_holds``).
- **The light ends with the last request:** the firmware cannot stop the watch flashes in an arm,
  thus the app sends ``stop``. Not in an arm of the tee watcher: that one goes on as before.
- **An arm without a gate does not follow by accident.** After the end of the light, a user of the
  light that is still there blocks the arm until it asks again or ends (``arm_reason``).
- **Nobody sees the light:** no picture with light for ``DARK_S`` ends the light with a ``stop``.
  This replaces the health check of the tee watcher, which needs a tee zone.

``WatchLight`` lives in the core thread. Other threads read ``requested``, ``has``, ``arm_reason``
and ``latest`` (they only read references).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from flopshot.cameras.interface import CAMERA_IDS, CameraId, Frame
from flopshot.core import outputs as out
from flopshot.core.stream import mean_level
from flopshot.core.tee_light import WATCH_LIGHT_MIN

if TYPE_CHECKING:
    from flopshot.core.core import Core

S_NS = 1_000_000_000
#: No picture of a camera with light for this time ends the light: the 2 s after the start and the
#: 2 s of the health check of the tee watcher (``HEALTH_GRACE_S``, ``HEALTH_DARK_S``).
DARK_S = 4.0
#: Trigger mode: two frames of a camera are neighbours if they are at most this far apart.
NEIGHBOUR_NS = 80_000_000

USERS: tuple[out.LightUser, ...] = ("preview", "calibration")
_NAMES: dict[out.LightUser, str] = {
    "preview": "the setup preview",
    "calibration": "the camera calibration",
}

_NOT_THERE: dict[out.LightUser, str] = {
    "preview": "The setup preview is not open.",
    "calibration": "The focus step and the pictures of the board are not active.",
}

WAIT_TEXT = "The strobe is not armed. Push Ready (R) for the light of the watch flashes."
ARMED_TEXT = "The strobe is armed. The app waits for the watch flashes."
ON_TEXT = "The watch flashes give light for the setup. The ball gate stays closed: no shot."
OTHER_ARM = "This arm has no watch flashes. Push Stop, ask for the light again, then push Ready."
OLD_FIRMWARE = "The watch flashes need the controller firmware 0.5.0 or later."
MIXED_MODES = "The watch flashes need the two cameras in one mode (all trigger or all stream)."
NO_LIGHT = (
    "The pictures show no light from the watch flashes. Check the cameras, their exposure and the "
    "strobe"
)
BLOCKED = "The light of {name} ended. Ask for the light there again, or close it, then push Ready."
GATE_HELD = "The setup uses the light of the watch flashes: a person is possibly at the unit."


class LightFinder:
    """Trigger mode: which frames have the light of a watch flash. The brighter one of two frames
    that follow each other (every second watch frame has a flash). Thus the camera delay, which
    the core does not know before the first shot, is not necessary. Only the detector thread."""

    def __init__(self) -> None:
        self._last: dict[CameraId, tuple[Frame, float, bool]] = {}

    def add(self, frame: Frame) -> Frame | None:
        """The next frame of a camera. The frame with light that it shows, or None."""
        level = mean_level(frame.payload)
        if level is None:
            return None
        before = self._last.get(frame.camera)
        found: Frame | None = None
        if before is not None and frame.t_ns - before[0].t_ns <= NEIGHBOUR_NS:
            if level - before[1] >= WATCH_LIGHT_MIN:
                found = frame
            elif before[1] - level >= WATCH_LIGHT_MIN and not before[2]:
                found = before[0]
        self._last[frame.camera] = (frame, level, found is frame)
        return found


class WatchLight:
    """The requests for the setup light (module text)."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self._users: frozenset[out.LightUser] = frozenset()
        #: The light of these ended with an arm, and they did not ask again (``arm_reason``).
        self._ended: frozenset[out.LightUser] = frozenset()
        self._stop_no = 0  # ``ArmManager.stop_no`` at the request
        self._arm_no: int | None = None  # the arm session that has the light
        self._on = False
        self._seen_ns = 0  # the last picture with light, or the start of the light
        self._frames: dict[CameraId, Frame] = {}
        self._sequence = 0
        self._event: tuple[Any, ...] = ("off", (), "")

    # ------------------------------------------------------------------ state (any thread)

    @property
    def requested(self) -> bool:
        return bool(self._users)

    def has(self, user: out.LightUser) -> bool:
        return user in self._users

    def latest(self, camera: CameraId) -> Frame | None:
        """The newest picture with light while the light is on, or None."""
        return self._frames.get(camera)

    def arm_reason(self) -> str:
        """Why the Ready key must not arm now (empty: no reason from here). A person is possibly at
        the unit, and an arm without the light can have no ball gate."""
        for user in USERS:
            if user in self._ended and self._holds(user):
                return BLOCKED.format(name=_NAMES[user])
        return ""

    def _holds(self, user: out.LightUser) -> bool:
        """This user of the light is still there, with a person possibly at the unit."""
        return self.core.preview_open if user == "preview" else self.core.board.in_use

    # ------------------------------------------------------------------ commands

    def request(self, user: out.LightUser, on: bool) -> None:
        """``SetWatchLight``."""
        if user not in USERS:
            self.core.warn("light", f"SetWatchLight: {user!r} is not known")
            return
        if not on:
            self._ended -= {user}
            if user in self._users:
                self._let_go(user, f"{_NAMES[user]} does not need it.")
            else:
                self._tell(force=True)
            self.core.arm.publish()
            return
        if user in self._users:
            self._tell(force=True)
            return
        reason = self._refusal(user)
        if reason:
            self.core.warn("light", f"No light for {_NAMES[user]}: {reason}")
            self._tell(reason, refused=user)
            return
        arm = self.core.arm
        if not self._users:
            self._stop_no = arm.stop_no
            self._arm_no = arm.arm_no if arm.armed and not arm.stop_pending else None
            self._seen_ns = self.core.now_ns()
        self._users |= {user}
        self._ended -= {user}
        tee = self.core.tee
        if tee.gate == "open" or arm.gate_open_out:
            tee.close_gate("light for the setup")
        if user == "preview":
            self.core.preview_modes()
        arm.publish()
        self.poll()
        self._tell(force=True)

    def _refusal(self, user: out.LightUser) -> str:
        core, arm, tee = self.core, self.core.arm, self.core.tee
        if not self._holds(user):
            return _NOT_THERE[user]
        if core.ending:
            return "The session ends."
        if not core.link_ready or core.hello is None:
            return "The controller is not connected."
        if not tee.proto3:
            return OLD_FIRMWARE
        if len({core.session_camera_modes.get(c) for c in CAMERA_IDS}) > 1:
            return MIXED_MODES
        if self._users:
            return ""  # the same light
        if arm.arm_jobs_out:
            return "An arm command is on its way. Ask again."
        if arm.armed and not arm.stop_pending and not tee.has_watch_flashes:
            return OTHER_ARM
        return ""

    def _let_go(self, user: out.LightUser, why: str) -> None:
        if self._users == {user}:
            self.end(why, block=False)
            return
        self._users -= {user}
        if user == "preview":
            self.core.preview_modes()
        self._tell(force=True)

    def end(self, why: str, block: bool = True) -> None:
        """All requests end. ``stop`` if this arm is only for the light, or on its way."""
        if not self._users:
            return
        users, self._users = self._users, frozenset()
        if block:
            self._ended |= users
        self._on, self._arm_no, self._frames = False, None, {}
        core = self.core
        if not core.ending:
            # ``light_left``: the tee watcher forgets the arm when the link is lost.
            only_light = (
                core.tee.light_arm_or_job
                or core.tee.light_left
                or (core.preview_open and core.arm.armed)
            )
            if only_light and not core.arm.stop_pending:
                core.arm.stop("the light for the setup ended")
            if "preview" in users:
                core.preview_modes()
            core.arm.publish()
        text = f"The light of the watch flashes ended: {why}"
        core.info("light", text)
        self._tell(text)

    # ------------------------------------------------------------------ the core thread

    def poll(self) -> None:
        """After each input of the core and at each tick."""
        core, arm, tee = self.core, self.core.arm, self.core.tee
        if not self._users:
            self._ended = frozenset(u for u in self._ended if self._holds(u))
            quiet = arm.armed and not arm.arm_jobs_out and not arm.stop_pending
            if tee.light_left or (quiet and self.arm_reason()):
                # An arm that nobody asked for after the end of the light: with the settings of the
                # light, or possibly without a ball gate while a person is at the unit.
                arm.stop("no request for the light of the watch flashes")
            return
        for user in USERS:
            if user in self._users and not self._holds(user):
                self._let_go(user, f"{_NAMES[user]} ended.")
        if not self._users:
            return
        if core.ending:
            self.end("the session ends.", block=False)
        elif not core.link_ready:
            # The ``stop`` goes when the link is ready again: until then, or until the end of the
            # arm time, the watch flashes go on.
            self.end("the link to the controller is lost.")
        elif arm.stop_no != self._stop_no:
            self.end(f"the app sent 'stop' ({arm.stop_why}).")
        elif self._arm_no is not None and arm.arm_no != self._arm_no:
            self.end("the arm ended.")
        elif arm.armed and not (arm.arm_jobs_out or arm.stop_pending) and not tee.has_watch_flashes:
            self.end("another arm is on.")
        else:
            self._watch()

    def _watch(self) -> None:
        core, arm = self.core, self.core.arm
        now = core.now_ns()
        if not arm.armed or arm.arm_jobs_out or arm.stop_pending:
            if self._arm_no is None:
                self._tell(WAIT_TEXT)
            return
        if self._arm_no is None:
            self._arm_no, self._seen_ns = arm.arm_no, now
        if core.tee.flashes_run:
            self._on = True
        if core.tee.light_arm and now - self._seen_ns > round(DARK_S * S_NS):
            core.error("light", f"{NO_LIGHT}. The app stops the strobe.")
            self.end(f"{NO_LIGHT}.")
            return
        self._tell(ON_TEXT if self._on else ARMED_TEXT)

    def on_images(self, images: Sequence[tuple[CameraId, int, Any]]) -> None:
        """The pictures with the light of a watch flash (``Core.on_lit_watch_images``)."""
        if not self._users:
            return
        frames = dict(self._frames)
        for camera, t_ns, image in images:
            if not isinstance(image, np.ndarray) or image.ndim != 2:
                continue
            old = frames.get(camera)
            if old is not None and old.t_ns >= t_ns:
                continue
            self._sequence += 1
            height, width = image.shape
            frames[camera] = Frame(camera, self._sequence, t_ns, image, "png-gray8", width, height)
            self._seen_ns = max(self._seen_ns, t_ns)
        self._frames = frames

    # ------------------------------------------------------------------ the event

    def _tell(
        self, text: str | None = None, refused: out.LightUser | None = None, force: bool = False
    ) -> None:
        state: out.LightState = "off"
        if self._users:
            state = "on" if self._on else "waiting"
        users = tuple(u for u in USERS if u in self._users)
        if text is None:
            text = self._event[2]
        key = (state, users, text)
        if key == self._event and not force and refused is None:
            return
        if refused is None:
            self._event = key
        self.core.emit(out.WatchLightEvent(self.core.now_ns(), state, users, text, refused))

    @property
    def text(self) -> str:
        """The text of the last event about the state."""
        return str(self._event[2])
