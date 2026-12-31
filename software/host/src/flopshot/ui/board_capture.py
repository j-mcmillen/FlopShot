"""The display of the pictures of the board (issues #528 and #637; software/docs/calibration.md
section 5): the timed guidance for a person that stands at the unit with the board, 1 m to 2 m from
the screen. The page "Camera calibration" (``ui/calibration_step.py``) shows it.

``PoseDisplay`` shows the events of the core (``BoardCaptureEvent``) in large letters: what to do
now, the result of the pose with its reason, the count, and what to do next. The two pictures are
those of the last pose. Their place is also the place of a later live picture. ``ResultCard`` shows
the result of the calculation with a short list of its reasons. The two send nothing and decide
nothing. A person at the unit cannot scroll: ``PoseDisplay`` gets the height that shows, and its
pictures get the part of it that the texts do not need (``set_room``). The beeps are only an
addition: the display alone is sufficient (the bench computer has no speaker).
"""

from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.flash_pictures import START_AGAIN
from flopshot.core.board_capture import STOP_TEXT
from flopshot.ui import style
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
    "starting": "The light is on. The pictures start.",
    "ending": "The step ends.",
}
REFUSED_TEXT = "The camera calibration is REFUSED and not used. The list below has the reasons."
NEXT_TEXT = "Continue with more pictures, or correct the sizes of the board and calculate again."
#: (small, large): the letters (px), readable from the unit.
WORD_PX, TEXT_PX, POSE_PX, SMALL_PX = (50, 96), (18, 32), (22, 40), (14, 20)
#: How the display saves height when the texts are long: (the line of the details, the lines of the
#: list "Still missing"). The first one that leaves ``PICTURE_MIN`` for the pictures operates.
STEPS = ((True, 3), (False, 3), (False, 2), (False, 1))
#: (px) A lower picture tells nothing: then the texts have its place.
PICTURE_MIN, PICTURE_LEAST = 90, 40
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
        kinds.setdefault(key, []).append(reason.text)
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
    """The picture of a pose. ``PoseDisplay`` gives its height."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumWidth(120)
        self.setFixedHeight(PICTURE_MIN)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return self.minimumSize()


class CameraPanel(QWidget):
    """One camera: the picture of the last pose, and its result."""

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
        self.show_pose(None)

    def show_pose(self, pose: Any) -> None:
        if pose is None:
            self.picture.show_view(None)
            self.text.setText("No picture yet.")
            set_css(self.text, f"color: {style.MUTED};")
        elif pose is not self._pose:
            self.picture.show_view(pose.view)
            self.text.setText(pose.text)
            set_css(self.text, f"color: {style.OK if pose.ok else style.WARNING};")
        self._pose = pose
        self._keep_text_height()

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

        def centred(name: str) -> QLabel:
            label = text_label(name=name)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            return label

        self.word = ElidedLabel()
        self.word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.instruction = centred("board_instruction")
        self.pose = centred("board_pose")
        self.count = centred("board_count")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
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
        layout.addWidget(self.count)
        layout.addWidget(self.progress)
        layout.addWidget(self.details)
        layout.addLayout(row)
        layout.addWidget(self.missing)
        self._timer = QTimer(self)  # the countdown of the word; it sends nothing
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._show_word)
        self.hide()

    def show_state(self, event: Any, phase: str, state: str, light: str = "") -> None:
        """``event``: the last ``BoardCaptureEvent``. ``state``: ``BoardStep.state``. ``light``:
        "dark" (the controller told that the strobe is not armed), "doubt", or ""."""
        before, self.phase = self.phase, phase
        waits = WAIT_WORDS.get(state, "")
        self.setVisible(bool(waits) and state != "ending" or phase != "off")
        if phase != before:
            self._beep()
        self._end_ns = None if waits or event is None else event.phase_end_ns
        self._word = ("WAIT", style.MISSED) if waits else WORDS[phase]
        if event is not None and event is not self._event:
            self._show_event(event)
        self._event = event
        counts = phase in CYCLE or phase == "paused"
        self._counts = counts and not waits
        for widget in (self.count, self.progress):
            widget.setVisible(self._counts)
        self.pose.setVisible(phase in CYCLE and not waits and bool(self.pose.text()))
        for panel in self.panels.values():
            panel.setVisible(phase not in ("done", "failed") or bool(waits))
        text = waits or self._instruction(event)
        if light == "doubt":
            text = DOUBT_TEXT
        elif light == "dark":  # the end of the pictures ended the arm of the step
            text = text.replace(f"{STOP_TEXT} ", "").removesuffix(f" {STOP_TEXT}")
        self.instruction.setText(text)
        if self._end_ns is not None and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self._show_word()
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
        pictures lower, then the list shorter.

        Never call this in a layout pass of Qt (``resizeEvent``): Qt can lose a height that changes
        in it, and a picture was then on the text below it. ``_resized`` calls it after the pass."""
        width = self.width()
        height = PICTURE_MIN
        for details, lines in STEPS:
            self.details.setVisible(self._counts and details)
            self._show_missing(lines)
            left = self._room - self._texts_height(width)
            height = min(left, round((width - PANEL_GAP) / 2 * PICTURE_SHAPE))
            if left >= PICTURE_MIN or not self._counts:
                break
        for panel in self.panels.values():
            panel.picture.setVisible(height >= PICTURE_LEAST)
            panel.picture.setFixedHeight(max(height, PICTURE_LEAST))
            panel._keep_text_height()
        layouts = [*(panel.layout() for panel in self.panels.values()), self.layout()]
        for layout in layouts:  # at once: no picture is on a text until the next pass
            if layout is not None:
                layout.activate()

    def _texts_height(self, width: int) -> int:
        """The height of all of the display without the pictures."""
        layout = self.layout()
        assert layout is not None
        parts = [self.word.sizeHint().height()]
        for label in (self.instruction, self.pose, self.count, self.details, self.missing):
            if not label.isHidden():
                parts.append(max(0, label.heightForWidth(width)))
        if not self.progress.isHidden():
            parts.append(self.progress.height())
        panels = [p for p in self.panels.values() if not p.isHidden()]
        if panels:
            parts.append(max(p.texts_height((width - PANEL_GAP) // 2) for p in panels))
        return sum(parts) + layout.spacing() * (len(parts) - 1)

    def _show_missing(self, wanted: int) -> None:
        missing = () if self._event is None else self._event.missing
        lines = missing[:wanted]
        more = len(missing) - len(lines)
        text = "\n".join(f"- {m}" for m in lines)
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
        self.count.setText(
            f"{event.pairs} of {event.pairs_wanted} good pictures with the two cameras"
        )
        self.details.setText(
            f"Good pictures: {event.pictures}. Poses: {event.poses}. "
            f"Movement not known: {event.unchecked}."
        )
        wanted = max(1, event.pairs_wanted)
        self.progress.setRange(0, wanted)
        self.progress.setValue(min(event.pairs, wanted))

    def _beep(self) -> None:
        """One beep: hold still. Two: move. Three: the user must do something."""
        times = {"still": 1, "move": 2, "paused": 3, "done": 3, "failed": 3}.get(self.phase, 0)
        for k in range(times):
            QTimer.singleShot(200 * k, self, QApplication.beep)

    def _show_word(self) -> None:
        word, colour = self._word
        if self._end_ns is not None:
            left = max(0, math.ceil((self._end_ns - self.proxy.now_ns()) / 1e9))
            word = f"{word}  {left}"
        self.word.setText(word)
        set_css(self.word, style.badge_css(colour))

    def set_window_width(self, width: int, part: float = 1.0) -> None:
        """``part``: smaller letters, for a system where the texts need too much height."""

        def px(sizes: tuple[int, int]) -> int:
            return round(scaled(sizes, width) * part)

        set_px(self.word, px(WORD_PX), True)
        set_px(self.instruction, px(TEXT_PX), True)
        set_px(self.pose, px(POSE_PX), True)
        set_px(self.count, px(TEXT_PX), True)
        set_px(self.details, px(SMALL_PX), False)
        set_px(self.missing, px(SMALL_PX), True)
        for panel in self.panels.values():
            panel.set_letters(px(SMALL_PX))
        self._fit()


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
