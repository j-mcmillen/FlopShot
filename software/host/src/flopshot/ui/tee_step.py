"""The step "Tee zones" as a page (design 10.1, issue #623). It replaced the setup preview window.

At the left: the light for the pictures (``ui/light_card.py``). At the right, for each camera: its
picture with the tee zone and the ball that the detector finds, and below it the numbers of the
zone. At the bottom: what is not saved, what Save does, and the buttons.

Safety: to show the page and to leave it sends nothing, except that a page that has the light or the
cameras gives them back (``SetupLight.release``). Only these buttons send a command: the buttons of
the light, "Save tee zones" and "The zones are correct". None of them arms or triggers.

The pictures:

- With the light, or with the cameras for other light (``SetupLight.look``): always the newest
  frame, also a dark one, with a text that tells it. No frame that is older than ``LIVE_S`` shows.
- Else: the rule of the page Setup (``ui/setup_pictures.py``): the last picture with light, for
  ``HOLD_S``. Then the zone at its place in an empty frame, and the reason.

The zones:

- An edit is a click or a drag on a picture that shows, or a number. Nothing goes to the core before
  "Save tee zones". That sends one ``SetTeeWatch`` (``tee_settings.with_zones``) with the zones, the
  image sizes, the rotations and the measured radius of the ball.
- A zone is saved when the core reports it (``TeeEvent``), not when the command goes. Without an
  answer in ``ANSWER_MS`` the page tells it, and the edits stay. "Discard" shows the zones of the
  last report (``_base``), never those of a command without an answer.
- An edit during a save is not lost and not locked: it is a new change after the answer.
- **An event of the core and a timer never change what the user edits.** The core sends up to 10
  events each second. The page writes the numbers of a camera only when they are different from the
  zone of the report, the camera has no edit (``_edited``), and none of its fields has the keyboard
  focus (``ZoneRow.busy``). If the saved zone of such a camera changes, the page tells it. A camera
  without an edit follows the report when the user leaves its field (``on_row_left``).
- "The zones are correct" is a Save without an edit, for the zones of an earlier session. The core
  has no other way to record that the user checked them. It is possible when each camera with a zone
  gave a picture since the page shows.

``leave`` asks before the page goes away with zones that are not saved: Save, Discard or Stay, as
the page Settings. The light and the cameras go back at once, not after the answer. R, Ready and
Stop never wait for it.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import numpy as np
from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QHideEvent, QImage, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.cameras.rotation import zone_rotation_text
from flopshot.core import commands as cmd
from flopshot.teewatch.limits import checked_rotation, checked_size
from flopshot.teewatch.types import CameraId, TeeWatchConfig, TeeZone
from flopshot.ui import live_view, style
from flopshot.ui import tee_settings as tee
from flopshot.ui.camera_step import DARK_TEXT, LIGHT_PART, PICTURES_PART, TRIGGER_TEXT, WIDE_PX
from flopshot.ui.light_card import LightCard
from flopshot.ui.live_view import (
    CAMERAS,
    UPDATE_INTERVAL_MS,
    CameraFeed,
    CameraView,
    DecodedFrame,
    FrameWorker,
    error_text,
    process_frame,
    stop_workers,
)
from flopshot.ui.page_names import page_names
from flopshot.ui.setting_editors import set_css, text_label
from flopshot.ui.settings_page import LeaveQuestion
from flopshot.ui.setup_light import LightView, SetupLight
from flopshot.ui.setup_pictures import (
    DARK_NOW_TEXT,
    GATE_OPEN_TEXT,
    HOLD_S,
    LIVE_S,
    NO_FRAME_TEXT,
    NO_SESSION_TEXT,
    NOT_CONNECTED_TEXT,
    NOT_NEW_TEXT,
    S_NS,
    UNREADABLE_TEXT,
    has_light,
)
from flopshot.ui.setup_steps import KEPT_TEXT, StepKey
from flopshot.ui.status import can_be_armed
from flopshot.ui.step_page import TEXT_PX, StepPage, push_button, set_px
from flopshot.ui.tee_zone import PreviewDetector, ZoneRow, clamp_zone, make_detector
from flopshot.ui.top_bar import scaled

if TYPE_CHECKING:
    from flopshot.cameras.interface import Frame

INTRO_TEXT = (
    "Put a ball on the tee. In each picture, click the centre of the tee and drag to set the "
    "radius, or type the numbers. Then push Save tee zones."
)
SAVE_BUTTON = "Save tee zones"
CORRECT_BUTTON = "The zones are correct"
RESET_BUTTON = "Reset best focus"
START_TEXT = "Start a session first."
SAVED_TEXT = "The tee zones are saved."
NONE_TEXT = "No tee zone."
EARLIER_TEXT = "Zones of an earlier session, not in use: check the circle in the pictures."
SAVING_TEXT = "The app waits for the answer to Save."
NO_ANSWER_TEXT = "The app did not get an answer in the time limit. Try again."
NOT_SENT_TEXT = "No session: not sent."
NO_DETECTOR_TEXT = "The ball finder is not available: the images show the zones only."
#: After "Discard", when the last Save had no answer.
UNANSWERED_TEXT = (
    "The last Save had no answer. The page shows the zones that the app reported before it."
)
STOPS_NOW_TEXT = "The app stops the strobe. Wait."
STOPPED_TEXT = "The strobe stopped. Push R to arm again."
NO_LIGHT_MOUSE_TEXT = "Without a picture, only the numbers change a zone."
LOOK_DARK_TEXT = "The picture is dark: switch the lamp on, or make the exposure time longer."
LOST_TEXT = "The session ended: the changes of the tee zones are not saved."
#: The core answers a ``SetTeeWatch`` at once. After this time the page tells that no answer came.
ANSWER_MS = 5000
#: The ball radius of a camera is the median of its last radii (a ball in the zone) from the
#: last ``RADIUS_MAX_AGE_S``; Save needs ``RADIUS_MIN_SAMPLES`` of them.
RADIUS_SAMPLES = 10
RADIUS_MIN_SAMPLES = 3
RADIUS_MAX_AGE_S = 3.0
#: The page is wide when the two rows of numbers fit at the right of a light card that shows its
#: buttons complete (``LightCard.complete_width``). This width is for the spaces and the scroll bar.
SPACES_PX = 40
#: A zone value that changes by more than this (px) when it is clamped to the image changed.
ZONE_CHANGE_PX = 0.05


def names(cameras: list[CameraId]) -> str:
    return " and ".join(c.upper() for c in cameras)


def size_text(camera: str, got: tuple[int, int], saved: tuple[int, int]) -> str:
    return (
        f"Camera {camera.upper()} gives {got[0]} x {got[1]} images, but its tee zone is for "
        f"{saved[0]} x {saved[1]}. Check the zone, then push Save tee zones."
    )


def no_ball_text(cameras: list[CameraId], shows: Callable[[CameraId], bool]) -> str:
    """Before the click: a Save gives no ball size for these cameras. ``shows``: a picture shows."""
    texts = []
    if seen := [c for c in cameras if shows(c)]:
        texts.append(
            f"The app has no ball size for camera {names(seen)}: put a ball on the tee and save "
            "again."
        )
    if unseen := [c for c in cameras if not shows(c)]:
        texts.append(
            f"The app has no ball size for camera {names(unseen)}. Get a picture with a ball on "
            "the tee to measure it."
        )
    return " ".join(texts)


def zone_moved(a: TeeZone | None, b: TeeZone | None) -> bool:
    if a is None or b is None:
        return a is not b
    return any(abs(x - y) > ZONE_CHANGE_PX for x, y in ((a.cx, b.cx), (a.cy, b.cy), (a.r, b.r)))


class SaveBar(QFrame):
    """What is not saved, what Save does, and the buttons. The buttons take no keyboard focus."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("saveBar")
        self.head_label = text_label(name="save_head")  # it wraps: the reason is always complete
        #: The page puts it in its body when it is narrow: many lines must not push the page away.
        self.text_label = text_label(name="tee_status")
        self.correct_button = push_button(CORRECT_BUTTON, min_text="Correct")
        self.discard_button = push_button(
            "Discard", "Show the saved zones again. It sends nothing.", min_text="Discard"
        )
        self.save_button = push_button(SAVE_BUTTON, min_text="Save")
        self.save_button.setObjectName("tee_save")
        self.texts = QVBoxLayout()
        self.texts.setSpacing(0)
        self.texts.addWidget(self.head_label)
        self.texts.addWidget(self.text_label)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 8, 4)
        row.addLayout(self.texts, 1)
        for button in (self.correct_button, self.discard_button, self.save_button):
            row.addWidget(button)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

    def show_head(self, text: str, colour: str, changes: bool) -> None:
        self.head_label.setText(text)
        set_css(self.head_label, f"color: {colour};")
        border = style.SHOT if changes else "#343842"
        set_css(
            self,
            f"#saveBar {{ background-color: {style.PANEL}; border: 1px solid {border}; "
            "border-radius: 4px; }",
        )
        primary = self.save_button.isEnabled() and changes
        set_css(self.save_button, style.button_css(style.SHOT, padding=4) if primary else "")
        correct = self.correct_button.isEnabled()
        set_css(self.correct_button, style.button_css(style.SHOT, padding=4) if correct else "")


class TeeStepPage(StepPage):
    """The page. ``light``: the one ``SetupLight`` of the main window."""

    #: A level and a text for the messages of the main window.
    reported = Signal(str, str)

    def __init__(
        self,
        proxy: Any,
        light: SetupLight,
        parent: QWidget | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(StepKey.TEE_ZONES, INTRO_TEXT, parent)
        self.proxy = proxy
        self.light = light
        self._clock = clock
        self._live = self._lit = False
        self.feeds = {c: CameraFeed(c) for c in CAMERAS}
        self.views = {c: CameraView(self.feeds[c], clock) for c in CAMERAS}
        #: One decode worker for each camera (issue #367) while the page shows; empty: decode in
        #: the UI thread (``live_view.DECODE_IN_WORKER``). The slot keeps only the workers: the page
        #: object is deleted then (review B7 of #384).
        self.workers: dict[CameraId, FrameWorker] = {}
        workers = self.workers
        self.destroyed.connect(lambda *_: stop_workers(workers.values()))
        self.zone_rows = {c: ZoneRow(c) for c in CAMERAS}
        #: The size of the pictures that came since the page shows.
        self._image_sizes: dict[CameraId, tuple[int, int]] = {}
        #: The cameras that gave a picture with light since the page shows: the user saw the circle.
        self._seen: set[CameraId] = set()
        #: The user did not want the zone of these cameras in the image (``discard``).
        self._stays_outside: set[CameraId] = set()
        #: (time, radius) of the last balls in the zone of each camera (review finding M2).
        self._radii: dict[CameraId, deque[tuple[float, float]]] = {
            c: deque(maxlen=RADIUS_SAMPLES) for c in CAMERAS
        }
        #: The radii at the start of ``leave``: the pictures end with the light.
        self._left_radii: dict[CameraId, float] = {}
        self.detector = PreviewDetector(make_detector())
        #: The settings that the core reported last (or those of an earlier session), their source
        #: (``tee_settings.base_tee_watch``), and the cameras whose zone the user changed.
        self._saved_watch = self._before_report = tee.default_tee_watch(), "default"
        self._edited: set[CameraId] = set()
        #: The saved zone of these cameras changed while the user edits them.
        self._moved: set[CameraId] = set()
        self._sent: cmd.SetTeeWatch | None = None  # a Save that waits for its answer
        self._last_sent: cmd.SetTeeWatch | None = None
        self._unanswered: cmd.SetTeeWatch | None = None  # the last Save had no answer
        self._discarded = False
        #: What the texts tell: the cameras with a measured ball, and those with a picture.
        self._told: tuple[set[CameraId], set[CameraId]] = set(), set()
        self._missing: list[CameraId] = []  # of this Save: the cameras without a measured ball
        self._result = self._problem = ""
        #: What the result tells about the arm of now: "", "next arm", "tee watcher" or "no zone".
        self._result_arm = ""
        self._sent_arm = ""  # the same for the Save that waits
        self._stopped = False  # after "no zone": the strobe is not armed any more
        self._light_gone = ""  # ``LightView.gone``
        self._notes: dict[CameraId, str] = {}  # what the page did to the zone of a camera
        self._answer_limit = QTimer(self)
        self._answer_limit.setSingleShot(True)
        self._answer_limit.setInterval(ANSWER_MS)
        self._answer_limit.timeout.connect(lambda: self._failed(NO_ANSWER_TEXT))
        self._after: Callable[[], None] | None = None  # what the question waits for
        self._what = ""
        self._build()
        proxy.events.camera_status.connect(self.on_camera_status)
        proxy.events.tee_event.connect(self.on_tee_event)
        self.timer = QTimer(self)
        self.timer.setInterval(UPDATE_INTERVAL_MS)
        self.timer.timeout.connect(self.update_frames)
        self.reload()

    def _build(self) -> None:
        self.light_card = LightCard(self.light, look=True)
        self.light_label = self.light_card.light_label
        self.ask_button, self.end_button = self.light_card.ask_button, self.light_card.end_button
        self.look_button = self.light_card.look_button
        self.reset_button = push_button(
            RESET_BUTTON, "Forget the best focus value of each picture", min_text="Reset"
        )
        self.reset_button.clicked.connect(self.reset_best)
        self.light_card.rows.addStretch(1)
        self.light_card.rows.addWidget(self.reset_button)
        self.pictures = QWidget()
        self.grid = QGridLayout(self.pictures)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(4)
        for camera in CAMERAS:
            self.views[camera].zone_drawn = self.on_zone_drawn
            self.zone_rows[camera].changed.connect(self.on_zone_typed)
            self.zone_rows[camera].left.connect(self.on_row_left)
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(8)
        self.columns.addWidget(self.light_card, LIGHT_PART)
        self.columns.addWidget(self.pictures, PICTURES_PART)
        self.body.addLayout(self.columns, 1)
        self.bar = SaveBar()
        self.tee_label = self.bar.text_label
        self.save_button = self.bar.save_button
        self.correct_button = self.bar.correct_button
        self.discard_button = self.bar.discard_button
        self.save_button.clicked.connect(self.save_zones)
        self.correct_button.clicked.connect(self.save_zones)
        self.discard_button.clicked.connect(self.discard)
        self.lines.addWidget(self.bar)
        self.question = LeaveQuestion("Save")
        self.question.apply_button.clicked.connect(self._answer_save)
        self.question.discard_button.clicked.connect(self._answer_discard)
        self.question.stay_button.clicked.connect(self.stay)
        self.lines.insertWidget(1, self.question)
        self._wide: bool | None = None
        self._set_wide(True)

    # ------------------------------------------------------------------ the pictures

    def show_light(
        self, view: LightView, *, live: bool, lit: bool, trigger: bool, running: bool
    ) -> None:
        """The main window tells the state of the light. ``live``: each newest frame shows.
        ``lit``: with the watch flashes (else with other light). ``trigger``: a camera is in trigger
        mode."""
        self.light_card.show_light(view, can_look=trigger)
        self._light_gone = view.gone
        if (live, lit) != (self._live, self._lit):
            self._live, self._lit = live, lit
            for camera in CAMERAS:
                self.feeds[camera].restart(counted=lit)
                self.views[camera].note = ""
                self.views[camera].image_changed()
                self._radii[camera].clear()
        for row in self.zone_rows.values():
            row.setEnabled(running)
        self.show_state()

    def update_frames(self) -> None:
        """Read the newest frame of each camera (the QTimer calls this). An error of one camera does
        not stop the other. A view paints again only for a new frame or a new text."""
        now, now_ns = self._clock(), self.proxy.now_ns()
        for camera in CAMERAS:
            feed, view = self.feeds[camera], self.views[camera]
            try:
                changed, scaled = self._update_camera(camera, now, now_ns)
            except Exception as exc:  # the app ended, the camera service is gone, a bad frame
                # A result of the worker waits for the next tick: the error text stays for this
                # tick (review B5 of #384).
                feed.error = error_text(exc)
                changed, scaled = True, None
            if changed:
                view.setToolTip(view.note if view.feed.image is not None else view.reason)
                view.image_changed(scaled)
                self._feed_detector(camera, now)
            elif view.texts_changed():
                view.update()
        measured = {c for c in CAMERAS if self.measured_radius(c, now) is not None}
        told = measured, {c for c in CAMERAS if self.views[c].shows_picture}
        if told != self._told:
            self._told = told
            self.show_state()

    def _update_camera(
        self, camera: CameraId, now: float, now_ns: int
    ) -> tuple[bool, QImage | None]:
        """(the view must paint a new image or none, the image in the size of the view)"""
        feed, view, worker = self.feeds[camera], self.views[camera], self.workers.get(camera)
        frame, reason, keep = self._read(camera, now_ns)
        done: DecodedFrame | None = None
        changed = False
        if frame is not None and feed.take(frame, now) == "new":
            if worker is None:
                done = process_frame(frame)
            else:
                worker.submit(feed.generation, frame, view.view_size())
        if frame is None:
            view.reason = reason
            if not keep:
                return feed.take(None, now) == "cleared", None
        if not self._live and feed.image is not None and now_ns - feed.image_ns > HOLD_S * S_NS:
            feed.image = feed.focus = None
            changed = True
        taken = None if worker is None else worker.take()
        if taken is not None and taken[0] == feed.generation:
            done = taken[1]
        if done is not None and self._accept(camera, done):
            if not self._live and done.image is not None:
                # It stays for a time: the ring of the camera can use the memory again.
                done = replace(done, image=done.image.copy())
            feed.apply(done)
            return True, done.scaled if done.image is not None else None
        return changed, None

    def _read(self, camera: CameraId, now_ns: int) -> tuple[Frame | None, str, bool]:
        """(the newest frame that is new enough or None, why there is none, a picture that shows can
        stay)"""
        if self.proxy.state != "running":
            return None, NO_SESSION_TEXT, False
        status = self.proxy.camera_status(camera)
        if status is not None and not status.connected:
            return None, NOT_CONNECTED_TEXT, False
        frame = self.proxy.latest_frame(camera)
        if frame is not None and now_ns - frame.t_ns <= (LIVE_S if self._live else HOLD_S) * S_NS:
            return frame, "", True
        if self._live:
            return None, NOT_NEW_TEXT, False
        return None, TRIGGER_TEXT if self._trigger(camera) else NO_FRAME_TEXT, True

    def _trigger(self, camera: CameraId) -> bool:
        return getattr(self.proxy.camera_status(camera), "mode", None) == "trigger"

    def _accept(self, camera: CameraId, done: DecodedFrame) -> bool:
        """The picture shows. Without the light, a dark picture does not replace one with light."""
        view = self.views[camera]
        if done.image is None:
            view.reason = UNREADABLE_TEXT
            return True
        light = has_light(done.image) or (
            view.zone is not None and has_light(done.image, view.zone)
        )
        if self._live:
            if light:
                self._saw(camera)
            view.note = "" if light else DARK_NOW_TEXT if self._lit else LOOK_DARK_TEXT
            return True
        if light:
            self._saw(camera)
        else:
            view.reason = (
                TRIGGER_TEXT
                if self._trigger(camera)
                else GATE_OPEN_TEXT
                if self._gate_open()
                else DARK_TEXT
            )
        return light

    def _saw(self, camera: CameraId) -> None:
        if camera not in self._seen:
            self._seen.add(camera)
            self.show_state()  # "The zones are correct" is possible now

    def _gate_open(self) -> bool:
        event = getattr(self.proxy, "tee_event", None)
        return (
            can_be_armed(getattr(self.proxy, "arm_state", None))
            and getattr(event, "gate", None) == "open"
        )

    def _feed_detector(self, camera: CameraId, now: float) -> None:
        image = self.feeds[camera].image
        if image is None:
            self.views[camera].tee_view = None
            return
        size = (int(image.shape[1]), int(image.shape[0]))
        if self._image_sizes.get(camera) != size:
            self._image_sizes[camera] = size
            self.views[camera].size_px = size
            if not self.zone_rows[camera].busy:  # else ``on_row_left``
                self.zone_rows[camera].set_limits(*size)
                self._check_size(camera, size)
            self.show_state()
        view = self.detector.feed(camera, now, image)
        if view is not None:
            self.views[camera].tee_view = view
            ball = view.ball
            if ball is not None and view.state in ("moving", "still") and ball.r > 0:
                self._radii[camera].append((now, float(ball.r)))
        if self.detector.error and self.views[camera].tee_view is not None:
            self.views[camera].tee_view = None
            self.show_state()

    def on_camera_status(self, status: Any) -> None:
        if status.camera in self.feeds:
            self.feeds[status.camera].show_status(status)
            self.views[status.camera].update()

    def reset_best(self) -> None:
        for feed in self.feeds.values():
            feed.best.reset()
            if feed.focus is not None:
                feed.best.add(feed.focus)
        for view in self.views.values():
            view.update()

    # ------------------------------------------------------------------ the zones

    def zones(self) -> dict[CameraId, TeeZone | None]:
        return {c: self.views[c].zone for c in CAMERAS}

    @property
    def _base(self) -> TeeWatchConfig:
        return self._saved_watch[0].config

    @property
    def _source(self) -> str:
        return self._saved_watch[1]

    def _reported(self) -> tuple[cmd.SetTeeWatch, str]:
        """The last settings that the core reported. Before the first report: the settings that the
        app had before it sent a command."""
        reported = tee.reported_tee_watch(self.proxy)
        if reported is not None:
            return reported
        if tee.session_tee_watch(self.proxy) is None:
            self._before_report = tee.base_tee_watch(self.proxy)
        return self._before_report

    def _start(self) -> tuple[cmd.SetTeeWatch, str]:
        """The settings that a Save starts from: also a change of the page Settings that waits for
        its report, but not a Save without an answer."""
        lost = self._unanswered
        if lost is not None and tee.session_tee_watch(self.proxy) is lost:
            return self._saved_watch
        return tee.base_tee_watch(self.proxy)

    def changes(self) -> list[CameraId]:
        """The cameras with a zone that is not saved. During a Save: different from what it sent."""
        base = self._base if self._sent is None else self._sent.config
        return [c for c in CAMERAS if c in self._edited and self.views[c].zone != base.zones.get(c)]

    @property
    def zones_saved(self) -> bool:
        return self._source == "session" and self._sent is None and not self.changes()

    @property
    def zones_edited(self) -> bool:
        return bool(self.changes())

    def reload(self) -> None:
        """Show the zones that the core reported (else of an earlier session). An edit of the user
        stays, and a field that the user types in. During a Save nothing changes."""
        if self._sent is not None:
            return
        before, self._saved_watch = self._base, self._reported()
        config = self._base
        self._edited = set(self.changes())
        users = {c for c in CAMERAS if c in self._edited or self.zone_rows[c].busy}
        sent = self._last_sent.config.zones if self._last_sent is not None else None
        # The detector of the page does not use these values (``_configure_detector``).
        plain = replace(before, ball_r_ref_px={}, image_sizes={}, rotations={}, zones={})
        new = plain != replace(config, ball_r_ref_px={}, image_sizes={}, rotations={}, zones={})
        for c in CAMERAS:
            zone = config.zones.get(c)
            other = zone != before.zones.get(c)
            if c in users:
                if other and (sent is None or zone != sent.get(c)):
                    self._moved.add(c)
                continue
            self._moved.discard(c)
            if other or config.image_sizes.get(c) != before.image_sizes.get(c):
                self._notes.pop(c, None)
                self._stays_outside.discard(c)
            if zone != self.views[c].zone:
                self.views[c].zone = zone
                new = True
            if not self.zone_rows[c].shows(zone):
                self.zone_rows[c].set_zone(zone)
            size = self._image_sizes.get(c)
            if size is not None:
                self._check_size(c, size)
        if new:
            self._configure_detector()
        self.show_state()

    def on_row_left(self, camera: str) -> None:
        """The user completed a number, or left the field: what waited for it."""
        cam: CameraId = "a" if camera == "a" else "b"
        if self.zone_rows[cam].busy:
            return
        size = self._image_sizes.get(cam)
        if size is not None:
            self.zone_rows[cam].set_limits(*size)
        self.reload()

    def _moved_texts(self) -> list[str]:
        """The saved zone of a camera changed, and the page kept what the user edits."""
        edited = [c for c in CAMERAS if c in self._moved and c in self._edited]
        typed = [c for c in CAMERAS if c in self._moved and c not in self._edited]
        texts = [
            f"The saved tee zone of camera {c.upper()} changed. Your change stays: {SAVE_BUTTON} "
            "replaces the saved zone, and Discard shows it."
            for c in edited
        ]
        return texts + [
            f"The saved tee zone of camera {c.upper()} changed. The numbers show it when you leave "
            "the field."
            for c in typed
        ]

    def camera_rotation(self, camera: CameraId) -> int | None:
        """The rotation of the frames of an open camera (its settings), or None."""
        return checked_rotation(self._settings_of(camera).get("rotation"))

    def _settings_of(self, camera: CameraId) -> Mapping[str, Any]:
        try:
            settings = self.proxy.camera_settings(camera)
        except Exception:
            return {}
        return settings if isinstance(settings, Mapping) else {}

    def _size_of(self, camera: CameraId) -> tuple[int, int] | None:
        """The size of the images: of a picture, else of the settings of the camera."""
        settings = self._settings_of(camera)
        return self._image_sizes.get(camera) or checked_size(
            (settings.get("width"), settings.get("height"))
        )

    def _rotation_texts(self) -> list[str]:
        """Review F6: a zone that was saved with another rotation of the camera is at the wrong
        place. The user must set it again (the core does not use it)."""
        config, texts = self._base, []
        for c in CAMERAS:
            saved, now = config.rotations.get(c), self.camera_rotation(c)
            unchanged = c in config.zones and c not in self._edited
            if unchanged and saved is not None and now is not None and saved != now:
                texts.append(page_names(zone_rotation_text(c, saved, now)))
        return texts

    def _check_size(self, camera: CameraId, size: tuple[int, int]) -> None:
        """The size of the pictures of a camera: warn if its zone is for another size, and move a
        zone into the image (this is a change that is not saved)."""
        zone = self.views[camera].zone
        if zone is None or camera in self._edited:
            return
        texts: list[str] = []
        saved = self._base.image_sizes.get(camera)
        if saved is not None and saved != size:
            texts.append(size_text(camera, size, saved))
        clamped = clamp_zone(zone, *size)
        if zone_moved(zone, clamped) and camera not in self._stays_outside:
            self.zone_rows[camera].set_zone(clamped)
            self._zone_changed(camera, clamped)
            texts.append(
                f"The tee zone of camera {camera.upper()} was outside the image: it is moved "
                "into the image. Check it, then push Save tee zones."
            )
        self._notes[camera] = " ".join(texts)

    def measured_radius(self, camera: CameraId, now: float) -> float | None:
        """The median radius of the recent balls in the zone of a camera, or None."""
        radii = [r for t, r in self._radii[camera] if now - t <= RADIUS_MAX_AGE_S]
        if len(radii) < RADIUS_MIN_SAMPLES:
            return self._left_radii.get(camera)
        return round(float(np.median(radii)), 2)

    def _configure_detector(self) -> None:
        # The page measures the ball: the global radius range, no image size check.
        base = replace(self._base, ball_r_ref_px={}, image_sizes={})
        self.detector.configure(base, self.zones())
        self._left_radii.clear()
        for c in CAMERAS:
            self.views[c].tee_view = None
            self._radii[c].clear()

    def _zone_changed(self, camera: CameraId, zone: TeeZone | None) -> None:
        self.views[camera].zone = zone
        self._edited.add(camera)
        self._notes.pop(camera, None)
        self._clear_result()
        self._configure_detector()
        self.show_state()

    def on_zone_drawn(self, camera: str, zone: TeeZone) -> None:
        """A click or a drag on the picture of a camera."""
        cam: CameraId = "a" if camera == "a" else "b"
        self.zone_rows[cam].set_zone(zone)
        self._zone_changed(cam, zone)

    def on_zone_typed(self, camera: str, zone: TeeZone | None) -> None:
        """An edit of the numbers, or Clear. A zone outside the image is clamped, and the numbers
        show the clamped zone."""
        cam: CameraId = "a" if camera == "a" else "b"
        size = self._size_of(cam)
        if zone is not None and size is not None:
            clamped = clamp_zone(zone, *size)
            if zone_moved(zone, clamped):
                self.zone_rows[cam].set_zone(clamped)
            zone = clamped
        self._zone_changed(cam, zone)

    # ------------------------------------------------------------------ Save

    def _command(self) -> tuple[cmd.SetTeeWatch, list[CameraId]]:
        """The ``SetTeeWatch`` of a Save now, and the cameras for which it has no ball size: no ball
        measured now, and the size that the core has is of another zone."""
        zones, now = self.zones(), self._clock()
        used = [c for c in CAMERAS if zones[c] is not None]
        refs = {c: r for c in used if (r := self.measured_radius(c, now)) is not None}
        rotations = {c: r for c in CAMERAS if (r := self.camera_rotation(c)) is not None}
        command = tee.with_zones(
            self.proxy, zones, refs, dict(self._image_sizes), rotations, start=self._start()
        )
        return command, [c for c in used if c not in command.config.ball_r_ref_px]

    def _clear_result(self) -> None:
        self._result = self._problem = self._result_arm = ""
        self._discarded = False

    def _take_typed(self) -> None:
        """A number that the user typed becomes the value of its field."""
        focus = self.focusWidget()
        if focus is not None:
            focus.clearFocus()

    def save_zones(self) -> None:
        """The buttons "Save tee zones" and "The zones are correct": the user activity, then one
        ``SetTeeWatch``. The answer is the next ``TeeEvent`` with these zones."""
        self._take_typed()
        if self._sent is not None:
            return
        self._clear_result()
        command, missing = self._command()
        in_use = not self.light.held and tee.arm_uses_tee_watcher(
            getattr(self.proxy, "arm_state", None), getattr(self.proxy, "tee_event", None)
        )
        self._sent_arm = (
            "next arm" if not in_use else "tee watcher" if command.enabled else "no zone"
        )
        self._sent, self._missing = command, missing
        self._last_sent, self._unanswered = command, None
        self._answer_limit.start()
        if not all(self.proxy.command(c) is not False for c in (cmd.UserActivity(), command)):
            self._failed(NOT_SENT_TEXT)
        self.show_state()

    def on_tee_event(self, event: Any) -> None:
        """The core reports the settings of the session."""
        if self._sent is not None:
            if self._answers(event, self._sent):
                self._saved(self._sent)
            return
        if self._unanswered is not None and self._answers(event, self._unanswered):
            self._unanswered = None  # a late answer
            self._clear_result()
        self.reload()

    def _answers(self, event: Any, command: cmd.SetTeeWatch) -> bool:
        got, sent = tee.event_tee_watch(event), command.config
        if got is None or isinstance(got, tee.KeptTeeWatch):
            return False
        return (got.config.zones, got.config.ball_r_ref_px) == (sent.zones, sent.ball_r_ref_px)

    def _saved(self, command: cmd.SetTeeWatch) -> None:
        self._answer_limit.stop()
        self._sent = None
        self._notes.clear()
        if not command.config.zones:
            text = "Saved: no tee zone. The tee watcher is off."
        elif command.enabled:
            text = "Saved. The tee watcher is on."
        else:
            text = "Saved. The tee watcher stays off (page Settings, Tee watcher)."
        if self._missing:
            shows = all(self.views[c].shows_picture for c in self._missing)
            text += (
                f" No ball measured for camera {names(self._missing)}: the zone is saved without a "
                f"ball size. {'Put' if shows else 'Get a picture with'} a ball on the tee"
                f"{'' if shows else ' to measure it'}, then push Save tee zones again."
            )
        self._result, self._result_arm, self._stopped = text, self._sent_arm, False
        if self._result_arm == "next arm" and not command.enabled:
            self._result_arm = ""  # the tee watcher is off: nothing waits
        self.reload()
        if self._after is not None:
            self._go_on()

    def _failed(self, reason: str) -> None:
        """No answer, or nothing was sent: the edits stay."""
        self._answer_limit.stop()
        self._unanswered = self._sent if reason == NO_ANSWER_TEXT else None
        self._sent = None
        self.reload()  # a report that came during the Save
        self._problem = reason
        self.stay()

    def discard(self) -> None:
        """Show the zones that the core reported last. It sends nothing."""
        self._take_typed()
        self._stays_outside |= self._edited
        self._edited.clear()
        self._moved.clear()
        self._clear_result()
        self._discarded = self._unanswered is not None
        self._notes.clear()
        self.reload()

    def session_gone(self) -> None:
        """The session ended or starts: there is nothing to save to."""
        lost = bool(self.changes())
        self._answer_limit.stop()
        self._sent = self._after = self._last_sent = self._unanswered = None
        self.question.hide()
        self._image_sizes.clear()
        self._seen.clear()
        self.discard()
        if lost:
            self.reported.emit("warning", LOST_TEXT)

    # ------------------------------------------------------------------ the texts

    def show_state(self) -> None:
        """The circles, the texts and the buttons, from the zones and the last events."""
        running = self.proxy.state == "running"
        changes, sent = self.changes(), self._sent is not None
        self._follow_arm()
        zones = [c for c in CAMERAS if self._base.zones.get(c) is not None]
        to_check = self._source in ("kept", "remembered") and bool(zones)
        unseen = [c for c in zones if c not in self._seen]
        unused = tee.unused_zones(self.proxy)
        for c in CAMERAS:
            view = self.views[c]
            saved = self._source == "session" and not sent and c not in unused
            saved = saved and view.zone == self._base.zones.get(c)
            size = self._size_of(c)
            if (view.zone_saved, view.size_px) != (saved, size or view.size_px):
                view.zone_saved, view.size_px = saved, size or view.size_px
                view.update()
        asks = self.asking
        show_correct = to_check and not changes and not sent
        self.correct_button.setVisible(show_correct)
        self.correct_button.setEnabled(running and not unseen and not asks)
        self.save_button.setVisible(not show_correct)
        # Without a change: again, with the size of the ball.
        again = self._source == "session" and bool(zones)
        self.save_button.setEnabled(running and not sent and not asks and bool(changes or again))
        self.discard_button.setEnabled(bool(changes) and not sent and not asks)

        head, colour = NONE_TEXT if not zones else SAVED_TEXT, style.TEXT
        if self._problem:
            head, colour = f"Not saved. {self._problem}", "#ffb0ab"
        elif not running:
            head, colour = START_TEXT, "#a4a9b2"
        elif sent:
            head = SAVING_TEXT
        elif changes:
            head, colour = f"Not saved: the tee zone of camera {names(changes)}.", style.WARNING
        elif to_check:
            head = KEPT_TEXT if self._source == "kept" else EARLIER_TEXT
            colour = style.WARNING
        self.bar.show_head(head, colour, bool(changes) and not sent)
        texts = self._texts(changes, to_check, zones, unseen) if running else []
        self.tee_label.setText(" ".join(texts))
        self.save_button.setToolTip(self._effect() if running else START_TEXT)
        self.correct_button.setToolTip(self.save_button.toolTip())
        if asks:
            self._question_text()

    def _effect(self) -> str:
        armed = can_be_armed(getattr(self.proxy, "arm_state", None))
        command = self._command()[0]
        return tee.save_effect(
            self.proxy, command, armed=armed, light=self.light.held, start=self._start()
        )

    def _follow_arm(self) -> None:
        """The part of the result about the arm: it is true only until the end of this arm."""
        armed = can_be_armed(getattr(self.proxy, "arm_state", None))
        if self._result_arm != "no zone":
            self._result_arm = self._result_arm if armed else ""
        elif not armed:
            self._stopped = True
        elif self._stopped:
            self._result_arm = ""  # the user armed again

    def _result_text(self) -> str:
        if self._result_arm != "no zone":
            more = {"next arm": tee.NEXT_ARM_TEXT, "tee watcher": tee.FLASH_NEXT_ARM_TEXT}
            return f"{self._result} {more.get(self._result_arm, '')}".strip()
        linked = tee.has_link(self.proxy)
        now = STOPPED_TEXT if self._stopped else STOPS_NOW_TEXT if linked else tee.CANNOT_STOP_TEXT
        return f"{self._result} {now}"

    def _texts(
        self,
        changes: list[CameraId],
        to_check: bool,
        zones: list[CameraId],
        unseen: list[CameraId],
    ) -> list[str]:
        texts = [self._light_gone] if self._light_gone else []
        texts += [t for t in self._notes.values() if t] + self._rotation_texts()
        texts += self._moved_texts()
        if text := tee.unused_zones_text(self.proxy):
            texts.append(text)
        if self.detector.error:
            texts.append(self.detector.error)
        elif not self.detector.available:
            texts.append(NO_DETECTOR_TEXT)
        if self._sent is not None:
            return texts
        if changes or (self._problem and not to_check):
            texts.append(f"{SAVE_BUTTON}: {self._effect()}")
            others = [c for c in zones if c not in changes]
            if to_check and others:  # the core has one mark for all the zones
                text = f"It also marks the zone of camera {names(others)} as checked"
                look = "." if not set(others) & set(unseen) else ": look at its picture before."
                texts.append(text + look)
        elif to_check:
            if unseen:
                texts.append(
                    f'"{CORRECT_BUTTON}" needs a picture of camera {names(unseen)}: use the light.'
                )
            else:
                texts.append(f"{CORRECT_BUTTON}: {self._effect()}")
        elif self._result:
            texts.append(self._result_text())
        if self._discarded:
            texts.append(UNANSWERED_TEXT)
        if (changes or to_check) and (without := self._command()[1]):
            texts.append(no_ball_text(without, lambda c: self.views[c].shows_picture))
        if not self._base.zones and not changes and not self._result:
            missing = [c for c in CAMERAS if self.views[c].feed.image is None]
            if missing:
                texts.append(NO_LIGHT_MOUSE_TEXT)
        return texts

    # ------------------------------------------------------------------ the question

    @property
    def asking(self) -> bool:
        return self._after is not None

    def leave(self, what: str, then: Callable[[], None]) -> bool:
        """The user wants to leave the page (``what``, for example "go to the page Play"). True: no
        change, go on. False: the page asks; ``then`` runs after Save or Discard. The light and the
        cameras go back at once."""
        self._take_typed()
        now = self._clock()
        self._left_radii = {
            c: r for c in CAMERAS if (r := self.measured_radius(c, now)) is not None
        }
        self.light.release()
        if self._sent is None and not self.changes():
            self._after = None
            self.question.hide()
            return True
        self._what, self._after = what, then
        self._show_question()
        return False

    def _show_question(self) -> None:
        self.question.show()
        self.show_state()

    def _question_text(self) -> None:
        """Always from the state of now: the light that ended a moment ago changes what Save
        does."""
        waits = self._sent is not None
        text = f"The app waits for the answer to Save before you {self._what}."
        if not waits:
            text = (
                f"The tee zone of camera {names(self.changes())} is not saved. Save or discard "
                f"before you {self._what}? Save: {self._effect()}"
            )
        self.question.label.setText(text)
        self.question.apply_button.setEnabled(not waits)
        self.question.discard_button.setEnabled(not waits)

    def stay(self) -> None:
        """Stay on the page. The edits stay. Esc does this too, after Stop. The light does not come
        back by itself."""
        self._after = None
        self._left_radii.clear()
        self.question.hide()
        self.show_state()

    def _answer_save(self) -> None:
        self.save_zones()
        if self._after is not None:  # else it was not sent: the page tells why
            self._show_question()

    def _answer_discard(self) -> None:
        self.discard()
        self._go_on()

    def _go_on(self) -> None:
        """After the answer. An edit that came during the save asks again."""
        if self.changes():
            self._show_question()
            return
        then, self._after = self._after, None
        self.question.hide()
        self.show_state()
        if then is not None:
            then()

    # ------------------------------------------------------------------ the page

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt name)
        """A new visit: the pictures, the best focus and the check of the zones start again."""
        super().showEvent(event)
        if self.timer.isActive():
            return  # it shows already
        self._image_sizes.clear()
        self._seen.clear()
        self._stays_outside.clear()
        for camera in CAMERAS:
            feed = self.feeds[camera]
            feed.restart(counted=self._lit)
            feed.best.reset()
            self.views[camera].image_changed()
            status = self.proxy.camera_status(camera)
            if status is not None:
                feed.show_status(status)
            if live_view.DECODE_IN_WORKER:
                self.workers[camera] = FrameWorker(camera)
        self._configure_detector()
        self.reload()
        self.update_frames()
        self.timer.start()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 (Qt name)
        """Each way that hides the page gives the light and the cameras back (as "Camera
        pictures")."""
        super().hideEvent(event)
        self.light.release()
        if not event.spontaneous():  # else the user made the window small: the page comes back
            self.light.forget_end()
        self.timer.stop()
        stop_workers(self.workers.values())
        self.workers.clear()

    def set_window_width(self, width: int) -> None:
        super().set_window_width(width)
        pixels = scaled(TEXT_PX, width)
        set_px(self.bar.head_label, pixels, True)
        set_px(self.tee_label, pixels, False)
        set_px(self.question.label, pixels, True)

    def _set_wide(self, wide: bool) -> None:
        """Wide: the cameras side by side at the right of the light. Else: one below the other."""
        if wide is self._wide:
            return
        self._wide = wide
        direction = QBoxLayout.Direction
        self.columns.setDirection(direction.LeftToRight if wide else direction.TopToBottom)
        for number, camera in enumerate(CAMERAS):
            row, column = (0, number) if wide else (2 * number, 0)
            self.grid.addWidget(self.views[camera], row, column)
            self.grid.addWidget(self.zone_rows[camera], row + 1, column)
        self.grid.setRowStretch(0, 1)
        self.grid.setRowStretch(2, 0 if wide else 1)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1 if wide else 0)
        if wide:
            self.bar.texts.addWidget(self.tee_label)
        else:
            self.body.insertWidget(1, self.tee_label)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        rows = sum(row.minimumSizeHint().width() for row in self.zone_rows.values())
        needed = rows + self.light_card.complete_width() + SPACES_PX
        self._set_wide(self.width() >= max(WIDE_PX, needed))
