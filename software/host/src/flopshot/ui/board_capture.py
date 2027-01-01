"""The display of the pictures of the board (issues #528 and #637; software/docs/calibration.md
section 5): the timed guidance for a person that stands at the unit with the board, 1 m to 2 m from
the screen. The page "Camera calibration" (``ui/calibration_step.py``) shows it.

``PoseDisplay`` shows the events of the core (``BoardCaptureEvent``) in large letters: what to do
now, the result of the pose with its reason, the count, and what to do next. While the pictures are
in work, the two pictures are live (``BoardLiveEvent``, issue #665): with the found board, the areas
that have corners, and the box for the next pose (``ui/board_live_view.py``). In a pause they are
those of the last pose. Each picture is a mirror, and the texts tell the left and the right of the
user. In the mode "still", the large word and the instruction are those of the newest live result,
because no clock tells the user when to hold still. ``ResultCard`` shows
the result of the calculation with a short list of its reasons. The two send nothing and decide
nothing. A person at the unit cannot scroll: ``PoseDisplay`` gets the height that shows, and its
pictures get the part of it that the texts do not need (``set_room``). The beeps are only an
addition: the display alone is sufficient (the bench computer has no speaker).
"""

from __future__ import annotations

import dataclasses
import math
import re
from typing import Any

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFontMetricsF, QImage, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.board_target import change_text
from flopshot.calibration.flash_pictures import START_AGAIN
from flopshot.core.board_capture import STOP_TEXT
from flopshot.ui import style
from flopshot.ui.board_live_view import (
    HOLD,
    LIVE_OLD_NS,
    MIRROR_NOTE,
    MIRROR_TEXT,
    Marks,
    areas_text,
    draw_picture,
    live_word,
    sight_title,
    user_side,
)
from flopshot.ui.board_mode import STILL, TIME
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.page_names import page_names
from flopshot.ui.setting_editors import set_css, text_label
from flopshot.ui.step_page import Card, set_px
from flopshot.ui.top_bar import scaled

#: The safety rule on the display (docs/safety.md, section 2.5).
SAFETY_TEXT = (
    "SAFETY: hold the board 0.3 m or more from the unit. Keep 100 mm or more between the emitters "
    "and the eyes. Do not put your head between the board and the unit. Keep children and animals "
    "away. A continuous light of the lamp IR ON (D8) shows a fault: disconnect the USB-C power "
    "supply."
)
#: The large word and its colour for each phase.
WORDS: dict[str, tuple[str, str]] = {
    "off": ("NOT STARTED", style.NEUTRAL),
    "start": ("GO TO THE UNIT", style.NEUTRAL),
    "still": ("HOLD STILL", style.FAIL),
    "picture": ("HOLD STILL", style.FAIL),
    "move": ("MOVE", style.PASS),
    "wait": ("WAIT", style.MISSED),
    "paused": ("PAUSED", style.MISSED),
    "calculating": ("CALCULATING", style.NEUTRAL),
    "done": ("DONE", style.PASS),
    "failed": ("NO RESULT", style.FAIL),
}
#: The phases in which the pictures are taken.
CYCLE = frozenset({"start", "still", "picture", "move", "wait"})
#: The words before the first phase of the core: ``BoardStep.state``.
WAIT_WORDS = {
    "arming": "Do not go to the unit yet. The app waits for the light.",
    "ending": "The step ends.",
}
REFUSED_TEXT = "The camera calibration is REFUSED and not used. The list below has the reasons."
NEXT_TEXT = "Correct them and calculate again, or continue with more pictures."
#: (small, large): the letters (px), readable from the unit.
WORD_PX, TEXT_PX, POSE_PX, SMALL_PX = (50, 96), (18, 32), (22, 40), (14, 20)
#: How the display saves height when the texts are long: (the line of the details, the lines of the
#: list "Still missing"). The first one that leaves ``PICTURE_MIN`` for the pictures operates.
STEPS = ((True, 3), (False, 3), (False, 2), (False, 1))
#: (px) A lower picture tells nothing: then the texts have its place.
PICTURE_MIN, PICTURE_LEAST = 90, 40
#: While the pictures are live, they are more important than the line of the details and a long
#: list: a lower picture than this (px) makes these shorter. In the mode "still" the box on the
#: picture tells what to do; by the time, the list does it.
LIVE_PICTURE_MIN = {STILL: 300, TIME: 220}
#: (px) If the shortest texts leave less than this for the live pictures, the letters get smaller in
#: these steps: a system with wide letters needs more lines (Windows without fonts: 117 px at
#: 1920 x 1080). No letter gets smaller than ``LETTER_LEAST``.
LIVE_PICTURE_LEAST = 220
LETTER_PARTS = (1.0, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.65, 0.6)
LETTER_LEAST = 11
#: The count in the word (s) in the mode "still", while the clock does not come soon.
LONG_COUNT_S = 10
#: The height of a picture of a camera, as a part of its width.
PICTURE_SHAPE = 0.625
PANEL_GAP = 12
#: The core tells a pause with the reason why R is blocked. The user reads this page from the unit:
#: the page has the button, and the light ended (Stop, the end of the arm time).
LIGHT_GONE = re.compile(r"The camera calibration asked for the light.*?Then push Ready \(R\)\.")
LIGHT_ENDED = "the light of the strobe ended."
#: The count in the text of a pause is that of the pause. The last pose can still get its result
#: after it: only the count below the text is correct then.
KEEPS = re.compile(r"The app keeps the \d+ good pictures\.")
#: The word of the page is "possibly on". A person is possibly at the unit and reads only this.
DOUBT_TEXT = "Keep away from the emitters: the strobe possibly still flashes."
KEEPS_TEXT = "The app keeps the good pictures."
#: In the phase "start" of the mode "still": a board that is still at the end of the count starts
#: the first picture at once. The core tells only that the first flashes come soon.
FIRST_SOON = "The first flash sequence comes soon."
FIRST_STILL_TEXT = "The flashes come when the count ends and the board is still."
TRENDS = {
    "better": ("BETTER", style.OK),
    "worse": ("WORSE", style.LEVEL_COLOURS["error"]),
    "same": ("SAME", style.MUTED),
}


def bgr_image(view: np.ndarray) -> QImage:
    """A colour picture (BGR) of the core as a QImage with its own pixels."""
    data = np.ascontiguousarray(view)
    height, width = data.shape[:2]
    return QImage(data.data, width, height, data.strides[0], QImage.Format.Format_BGR888).copy()


class PictureLabel(QLabel):
    """A picture that fills its place and keeps its shape."""

    def __init__(self) -> None:
        super().__init__()
        self._pixmap: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(240, 150)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setStyleSheet("background-color: #000000;")

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(480, 300)

    def show_view(self, view: np.ndarray | None) -> None:
        self._pixmap = None if view is None else QPixmap.fromImage(bgr_image(view))
        self._scale()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._scale()

    def _scale(self) -> None:
        if self._pixmap is None:
            self.clear()
            return
        self.setPixmap(
            self._pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


def reason_lines(result: Any) -> list[str]:
    """The reasons of a result, the refusals first. One line for the reasons of one kind of one
    camera: 9 pictures with a large error are one line. The report has each of them."""
    kinds: dict[tuple[str, str, str], list[str]] = {}
    for reason in sorted(result.reasons, key=lambda r: r.level != "refuse"):
        key = reason.level, reason.code, str(reason.camera)
        # As the message of the app does it. The report below has the side of the real picture.
        text = user_side(reason.text, MIRROR_NOTE)
        kinds.setdefault(key, []).append(text)
    lines = []
    for (level, _, _), texts in kinds.items():
        more = f" (and {len(texts) - 1} more: see the report)" if len(texts) > 1 else ""
        lines.append(f"{'REFUSED' if level == 'refuse' else 'Warning'}: {texts[0]}{more}")
    return lines


def number_lines(result: Any) -> list[str]:
    """The residuals of a camera calibration in some words."""
    lines = [
        f"Camera {c.upper()}: error {lens.rms_px:.3f} px ({lens.views} pictures)"
        for c, lens in sorted(result.cameras.items())
    ]
    st = result.stereo
    if st is not None:
        lines.append(
            f"Distance of the cameras: {st.baseline_m * 1000:.1f} mm, error between them "
            f"{st.epipolar_rms_px:.3f} px ({st.pairs} pairs)"
        )
    return lines


class _PosePicture(PictureLabel):
    """A live picture, or that of a pose, with its marks. ``PoseDisplay`` gives its height."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumWidth(120)
        self.setFixedHeight(PICTURE_MIN)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._view: np.ndarray | None = None
        self._marks = Marks()

    def show_marks(self, view: np.ndarray | None, marks: Marks) -> None:
        self._view, self._marks = view, marks
        self._scale()

    def _scale(self) -> None:
        pixmap = draw_picture(self._view, self._marks, self.width(), self.height())
        if pixmap is None:
            self.clear()
        else:
            self.setPixmap(pixmap)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return self.minimumSize()


class CameraPanel(QWidget):
    """One camera: the live picture or that of the last pose, and the result of the last pose."""

    def __init__(self, camera: str) -> None:
        super().__init__()
        self.camera = camera
        self.title = ElidedLabel(f"Camera {camera.upper()}")
        self.picture = _PosePicture()
        self.text = text_label(name=f"pose_{camera}")
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(self.title)
        layout.addWidget(self.picture)
        layout.addWidget(self.text)
        layout.addStretch(1)
        self._pose: Any = None
        self._sight: Any = None  # the last live result, until the end of the pictures
        self._sight_target: int | None = None  # the number of the target of this result
        self._marks = Marks()
        self.show_pose(None)

    def show_pose(self, pose: Any) -> None:
        if pose is None:
            self.text.setText("No picture yet.")
            set_css(self.text, f"color: {style.MUTED};")
        elif pose is not self._pose:
            self.text.setText(pose.text)
            set_css(self.text, f"color: {style.OK if pose.ok else style.WARNING};")
        self._pose = pose
        self._keep_text_height()
        self._draw()

    # ------------------------------------------------------------------ the picture

    def show_marks(self, coverage: Any, target: Any) -> None:
        """The areas of a ``CameraState``, and the target if it is of this camera."""
        mine = target if target is not None and target.camera == self.camera else None
        self._marks = Marks(getattr(coverage, "cells", ()), mine)
        self._draw()

    def show_sight(self, sight: Any, target: int | None = None) -> None:
        """A live result, and the number of its target. None: the pictures ended."""
        if sight is not self._sight:
            self._sight, self._sight_target = sight, target
            self._draw()

    def _draw(self) -> None:
        sight, pose = self._sight, self._pose
        view = sight.view if sight is not None else None if pose is None else pose.view
        marks = dataclasses.replace(self._marks, sight=sight, sight_target=self._sight_target)
        self.picture.show_marks(view, marks)

    def change(self, target: int) -> tuple[str, ...]:
        """What the user must change for this target: that of the last result of this camera. A live
        event does not have the two cameras each time."""
        sight = self._sight
        return sight.change if sight is not None and self._sight_target == target else ()

    def show_title(self, now_ns: int) -> None:
        """The distance and the tilt of the live result, or its age: also without a new event."""
        text, colour = sight_title(self.camera, self._sight, now_ns)
        if self._sight is None and self._pose is not None:
            text = f"{text}: last pose"
        self.title.setText(text)
        set_css(self.title, f"color: {colour};" if colour else "")

    def _keep_text_height(self) -> None:
        """The place of the complete text: a layout in a scroll area takes it from the picture."""
        self.text.setMinimumHeight(0)  # a QLabel adds its minimum to the result below
        self.text.setMinimumHeight(max(0, self.text.heightForWidth(self.width())))

    def texts_height(self, width: int) -> int:
        """The height without the picture."""
        layout = self.layout()
        assert layout is not None
        self.text.setMinimumHeight(0)
        text = self.text.heightForWidth(width)
        return self.title.sizeHint().height() + max(0, text) + 2 * layout.spacing()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._keep_text_height()

    def set_letters(self, pixels: int) -> None:
        set_px(self.title, pixels, True)
        set_px(self.text, pixels, True)
        self._keep_text_height()


class PoseDisplay(QWidget):
    """The guidance (module text)."""

    def __init__(self, proxy: Any) -> None:
        super().__init__()
        self.proxy = proxy
        self.phase = "off"
        self._word = WORDS["off"]
        self._end_ns: int | None = None
        self._event: Any = None
        self._room = 0  # the height that shows without a scroll, or 0: not known
        self._resized = QTimer(self)  # only for the heights; it sends nothing
        self._resized.setSingleShot(True)
        self._resized.setInterval(0)
        self._resized.timeout.connect(self._fit)
        self._counts = False  # the phase has a count and a list "Still missing"
        self._live: Any = None  # the last ``BoardLiveEvent`` of these pictures
        self._waits, self._light = "", ""
        self._beeped: Any = None  # the phase and the target number of the beep "hold still"
        self._longest = ""  # its height stays while the live texts change
        self._letters = (0, 1.0)  # the width of ``set_window_width`` and its part
        self._part = 0.0  # the part of ``_fit``; 0: no letters are set

        def centred(name: str) -> QLabel:
            label = text_label(name=name)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            return label

        self.word = ElidedLabel()
        self.word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.instruction = centred("board_instruction")
        self._ruler = text_label()  # never shows: the height of a text with the same letters
        self._ruler.setParent(self)
        self._ruler.hide()
        self.pose = centred("board_pose")
        self.count = ElidedLabel(min_text="20 of 20")
        self.count.setObjectName("board_count")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress.setMinimumWidth(60)
        counts = QHBoxLayout()  # one line for the two: the pictures need the height
        counts.setSpacing(PANEL_GAP)
        counts.addWidget(self.count)
        counts.addWidget(self.progress, 1)
        self.details = centred("board_details")
        self.missing = text_label(name="board_missing")
        row = QHBoxLayout()
        row.setSpacing(PANEL_GAP)
        self.panels = {c: CameraPanel(c) for c in ("a", "b")}
        for panel in self.panels.values():
            row.addWidget(panel, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.word)
        layout.addWidget(self.instruction)
        layout.addWidget(self.pose)
        layout.addLayout(counts)
        layout.addWidget(self.details)
        layout.addLayout(row)
        layout.addWidget(self.missing)
        # The countdown of the word and the age of the live picture; it sends nothing.
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._show_now)
        self.hide()

    def show_state(self, event: Any, phase: str, state: str, light: str = "") -> None:
        """``event``: the last ``BoardCaptureEvent``. ``state``: ``BoardStep.state``. ``light``:
        "dark" (the controller told that the strobe is not armed), "doubt", or ""."""
        before, self.phase = self.phase, phase
        waits = WAIT_WORDS.get(state, "")
        self.setVisible(bool(waits) and state != "ending" or phase != "off")
        if phase != before:
            self._beep()
        if phase not in CYCLE or (phase == "start" and before != "start"):
            self._live = self._beeped = None  # the live view of other pictures
            for panel in self.panels.values():
                panel.show_sight(None)
        self._waits, self._light = waits, light
        self._end_ns = None if waits or event is None else event.phase_end_ns
        self._word = ("WAIT", style.MISSED) if waits else WORDS[phase]
        if event is not None and event is not self._event:
            self._show_event(event)
            self._longest = self._long_change(event.target)
        self._event = event
        counts = phase in CYCLE or phase == "paused"
        self._counts = counts and not waits
        for widget in (self.count, self.progress):
            widget.setVisible(self._counts)
        self.pose.setVisible(phase in CYCLE and not waits and bool(self.pose.text()))
        for panel in self.panels.values():
            panel.setVisible(phase not in ("done", "failed") or bool(waits))
        if (self._end_ns is not None or phase in CYCLE) and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self._show_now(fit=False)
        self._fit()

    def show_live(self, event: Any) -> None:
        """A ``BoardLiveEvent``: the pictures, and in the mode "still" the words. It sends
        nothing: the core starts the poses."""
        if self.phase not in CYCLE:
            return
        self._live = event
        for camera, sight in event.cameras.items():
            if camera in self.panels:
                self.panels[camera].show_sight(sight, event.target)
        self._show_now()

    # ------------------------------------------------------------------ the words of now

    def _live_now(self) -> Any:
        """The live event that tells the words, or None: the phase tells them. Only in the mode
        "still", in the phase "move", for the target of now, and not an old one. Also in the phase
        "start" when the board is still: the flashes come when its count ends. SAFETY: a doubt
        about the strobe comes first."""
        live, event = self._live, self._event
        if live is None or event is None or event.trigger != STILL:
            return None
        if self.phase != "move" and not (self.phase == "start" and live.waits == "time"):
            return None
        if self._waits or self._light == "doubt" or event.target is None:
            return None
        if live.target != event.target.number:
            return None  # for the target of before
        return live if self.proxy.now_ns() - live.t_ns <= LIVE_OLD_NS else None

    def _show_now(self, fit: bool = True) -> None:
        """What changes without an event of the pictures: the word with its count, the instruction
        and the lines above the pictures."""
        live = self._live_now()
        found = None
        if live is not None:
            target = self._event.target
            found = live_word(live, self.panels[target.camera].change(target.number))
        self._show_word(found)
        if found is HOLD and self._beeped != (self.phase, live.target):
            self._beeped = self.phase, live.target
            self._beep_times(1)
        text = self._waits or self._instruction(self._event)
        if live is not None and live.text and found is not None:
            text = user_side(live.text)
            if self.phase == "start":
                text = f"{text} {FIRST_STILL_TEXT}"
        if self._light == "doubt":
            text = DOUBT_TEXT
        elif self._light == "dark":  # the end of the pictures ended the arm of the step
            text = text.replace(f"{STOP_TEXT} ", "").removesuffix(f" {STOP_TEXT}")
        now = self.proxy.now_ns()
        for panel in self.panels.values():
            panel.show_title(now)
        if text != self.instruction.text():
            self.instruction.setText(text)
            before = self.instruction.minimumHeight()
            if fit and self._instruction_height(self.width()) > before:
                self._fit()

    # ------------------------------------------------------------------ the height

    def set_room(self, height: int) -> None:
        """The height of the page that shows without a scroll."""
        self._room = height
        self._fit()

    def texts(self) -> tuple[Any, ...]:
        """What ``least_height`` depends on, without the letters."""
        labels = [self.instruction, self.pose, self.count]
        labels += [panel.text for panel in self.panels.values()]
        shown = tuple((label.text(), label.isHidden()) for label in labels)
        return (*shown, self._counts, None if self._event is None else self._event.missing)

    def least_height(self, width: int) -> int:
        """The height that this display needs with this width: without the pictures and the line of
        the details, with the short list."""
        if not self._counts:
            return 0  # no result that must show
        details, missing = self.details.isHidden(), self.missing.text()
        self.details.setVisible(False)
        self._show_missing(STEPS[-1][1])
        height = self._texts_height(width)
        self.missing.setText(missing)
        self.details.setVisible(not details)
        return height

    def _fit(self) -> None:
        """The texts first, then the pictures: a person at the unit sees each result and the list
        "Still missing" without a scroll. Long texts, wide letters or a small window make the
        pictures lower, then the list shorter. Live pictures do not get lower than
        ``LIVE_PICTURE_LEAST``: the letters get smaller before this.

        Never call this in a layout pass of Qt (``resizeEvent``): Qt can lose a height that changes
        in it, and a picture was then on the text below it. ``_resized`` calls it after the pass."""
        width = self.width()
        height = PICTURE_MIN
        live = self.phase in CYCLE and self._event is not None
        plans = [(LETTER_PARTS[0], step) for step in STEPS]
        if live and self._counts:
            plans += [(part, STEPS[-1]) for part in LETTER_PARTS[1:]]
        for part, (details, lines) in plans:
            self._set_part(part)
            self.details.setVisible(self._counts and details)
            self._show_missing(lines)
            left = self._room - self._texts_height(width)
            full = round((width - PANEL_GAP) / 2 * PICTURE_SHAPE)
            height = min(left, full)
            wanted = PICTURE_MIN
            if live:
                last = (details, lines) == STEPS[-1]
                wanted = LIVE_PICTURE_LEAST if last else LIVE_PICTURE_MIN[self._event.trigger]
                wanted = min(full, wanted)
            if left >= wanted or not self._counts:
                break
        for panel in self.panels.values():
            panel.picture.setVisible(height >= PICTURE_LEAST)
            panel.picture.setFixedHeight(max(height, PICTURE_LEAST))
            panel._keep_text_height()
        layouts = [*(panel.layout() for panel in self.panels.values()), self.layout()]
        for layout in layouts:  # at once: no picture is on a text until the next pass
            if layout is not None:
                layout.activate()
        # Qt keeps the last height of each widget in the layout above it. When the page activates
        # its layout before the event of an inner one, Qt does not clear that height, and the page
        # was then one line higher than its texts.
        widget: QWidget | None = self
        while widget is not None and not isinstance(widget, QScrollArea):
            widget.updateGeometry()
            widget = widget.parentWidget()

    @staticmethod
    def _long_change(target: Any) -> str:
        """The longest usual live text for this target: its place is there before it comes."""
        if target is None:
            return ""
        tilt = [] if target.tilt == "any" else ["tilt_right_away"]  # the longest one
        return user_side(change_text(["down", "right", "farther", *tilt]))

    def _texts_height(self, width: int) -> int:
        """The height of all of the display without the pictures."""
        layout = self.layout()
        assert layout is not None
        parts = [self.word.sizeHint().height()]
        parts.append(self._instruction_height(width))
        for label in (self.pose, self.details, self.missing):
            if not label.isHidden():
                parts.append(max(0, label.heightForWidth(width)))
        if not self.count.isHidden():
            parts.append(max(self.count.sizeHint().height(), self.progress.height()))
        panels = [p for p in self.panels.values() if not p.isHidden()]
        if panels:
            parts.append(max(p.texts_height((width - PANEL_GAP) // 2) for p in panels))
        return sum(parts) + layout.spacing() * (len(parts) - 1)

    def _instruction_height(self, width: int) -> int:
        """While the live texts change some times each second, the height is that of the longest
        one, and of two lines or more: the pictures below must not move."""
        label = self.instruction
        label.setMinimumHeight(0)  # a QLabel adds its minimum to the result below
        needed = max(0, label.heightForWidth(width))
        if self._is_still:
            line = math.ceil(QFontMetricsF(label.font()).lineSpacing())  # as a QLabel does it
            self._ruler.setFont(label.font())
            self._ruler.setText(self._longest)
            before = self._ruler.heightForWidth(width) if self._longest else 0
            if needed >= before:
                self._longest = label.text()
            needed = max(before, needed, 2 * line)
        label.setMinimumHeight(needed)
        return needed

    @property
    def _is_still(self) -> bool:
        """The pictures are in work in the mode "still"."""
        busy = self.phase in CYCLE and not self._waits and self._event is not None
        return busy and self._event.trigger == STILL

    def _show_missing(self, wanted: int) -> None:
        missing = () if self._event is None else self._event.missing
        lines = missing[:wanted]
        more = len(missing) - len(lines)
        text = "\n".join(f"- {user_side(m)}" for m in lines)
        self.missing.setText(f"Still missing:\n{text}" + (f" (and {more} more)" if more else ""))
        self.missing.setVisible(self._counts and bool(lines))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._resized.start()

    def _instruction(self, event: Any) -> str:
        if event is None:
            return ""
        if event.phase == "failed" and event.result is not None:
            again = START_AGAIN in event.missing  # more pictures do not repair it
            return f"{REFUSED_TEXT} {START_AGAIN if again else NEXT_TEXT}"
        if event.phase in CYCLE:
            text = user_side(event.text)
            if event.phase != "start":
                return text
            if event.trigger == STILL:
                text = f"{text.replace(FIRST_SOON, '').rstrip()} {FIRST_STILL_TEXT}"
            return f"{text} {MIRROR_TEXT}"
        return page_names(KEEPS.sub(KEEPS_TEXT, LIGHT_GONE.sub(LIGHT_ENDED, event.text)))

    def _show_event(self, event: Any) -> None:
        self.pose.setText(event.pose_text)
        good = event.pose_good
        set_css(self.pose, f"color: {style.OK if good else style.LEVEL_COLOURS['error']};")
        for camera, panel in self.panels.items():
            if camera in event.cameras:
                panel.show_pose(event.cameras[camera])
            elif event.phase == "start" or not event.cameras:
                panel.show_pose(None)
            panel.show_marks(event.coverage.get(camera), event.target)
        self.count.setText(
            f"{event.pairs} of {event.pairs_wanted} good pictures with the two cameras"
        )
        self.details.setText(
            f"Good pictures: {event.pictures}. Poses: {event.poses}. "
            f"Movement not known: {event.unchecked}. {areas_text(event.coverage)}".rstrip()
        )
        wanted = max(1, event.pairs_wanted)
        self.progress.setRange(0, wanted)
        self.progress.setValue(min(event.pairs, wanted))

    def _beep(self) -> None:
        """One beep: hold still. Two: move. Three: the user must do something."""
        self._beep_times(
            {"still": 1, "move": 2, "paused": 3, "done": 3, "failed": 3}.get(self.phase, 0)
        )

    def _beep_times(self, times: int) -> None:
        for k in range(times):
            QTimer.singleShot(200 * k, self, QApplication.beep)

    def _show_word(self, live: tuple[str, str] | None = None) -> None:
        """``live``: the word of the live result. It has no count: the board starts the picture.
        Without it, a long count in the mode "still" is that of the clock: it does not show,
        because the board can start the picture before it. In the phase "start" the count stays:
        the first picture comes at its end."""
        word, colour = live or self._word
        if self._end_ns is not None and (live is None or self.phase == "start"):
            left = max(0, math.ceil((self._end_ns - self.proxy.now_ns()) / 1e9))
            if self.phase != "move" or not self._is_still or left <= LONG_COUNT_S:
                word = f"{word}  {left}"
        self.word.setText(word)
        set_css(self.word, style.badge_css(colour))

    def set_window_width(self, width: int, part: float = 1.0) -> None:
        """``part``: smaller letters, for a system where the texts need too much height."""
        self.set_letters(width, part)
        self._fit()

    def set_letters(self, width: int, part: float) -> None:
        """``set_window_width`` without the new heights: ``set_room`` comes after it."""
        self._letters = width, part
        self._part = 0.0
        self._set_part(1.0)

    def _set_part(self, more: float) -> None:
        """``more``: the part of ``_fit``, for the live pictures."""
        if more == self._part:
            return
        self._part = more
        width, part = self._letters

        def px(sizes: tuple[int, int]) -> int:
            return max(LETTER_LEAST, round(scaled(sizes, width) * part * more))

        set_px(self.word, px(WORD_PX), True)
        set_px(self.instruction, px(TEXT_PX), True)
        set_px(self.pose, px(POSE_PX), True)
        set_px(self.count, px(TEXT_PX), True)
        set_px(self.details, px(SMALL_PX), False)
        set_px(self.missing, px(SMALL_PX), True)
        for panel in self.panels.values():
            panel.set_letters(px(SMALL_PX))


class ResultCard(Card):
    """The last result of the pictures of this page: the reasons, then the numbers. It stays after
    the end of the step, until the next start or the end of the session."""

    def __init__(self) -> None:
        super().__init__("Result of the last calculation")
        self.reasons = text_label(name="result_reasons")
        self.numbers = text_label(name="result_numbers")
        self.rows.addWidget(self.reasons)
        self.rows.addWidget(self.numbers)
        self.hide()

    def add_offer(self, offer: QWidget) -> None:
        """The ``SpacingOffer`` of the page, directly below the reasons."""
        self.rows.insertWidget(self.rows.indexOf(self.numbers), offer)

    def show_event(self, event: Any) -> None:
        """An event with a result, or None."""
        self.setVisible(event is not None)
        if event is None:
            return
        result = event.result
        word, colour = {
            "ok": ("OK: active", style.OK),
            "warning": ("WARNING: active", style.WARNING),
        }.get(event.status, ("REFUSED: not used", style.LEVEL_COLOURS["error"]))
        self.show_word(f"{word}  {result.calibration_id}", colour)
        lines = reason_lines(result)
        self.reasons.setText("\n".join(f"- {line}" for line in lines))
        self.reasons.setVisible(bool(lines))
        self.numbers.setText("\n".join(number_lines(result)))

    def set_window_width(self, width: int) -> None:
        super().set_window_width(width)
        set_px(self.reasons, scaled(TEXT_PX, width) * 5 // 6, True)
        set_px(self.numbers, scaled(SMALL_PX, width), False)
