"""The step "Camera pictures" as a page (design 10.1, issue #613).

At the left: the light for the pictures (``ui/setup_light.py``). At the right, for each camera: its
live picture, and below it its rotation and its exposure. At the bottom: the changes of these values
with Discard and Apply.

One value, one place: the rotation and the exposure are those of the page Settings, section Cameras
(``settings_sections.CameraBox``). ``CameraValues`` is a second view of the same object: an edit
here is an edit there, with the same baseline, the same note, the same refusal and the same rule:
nothing operates before Apply. Apply of this page sends only the values that it shows. An edit that
is not applied stays when the user leaves the page; the mark of the tab Settings counts it.

Safety: to show the page sends nothing. The pictures are what the cameras give now
(``CameraPictures`` only reads). Only the button of the light sends ``SetPreview`` and
``SetWatchLight``; each way that hides the page, and each window that opens, gives them back.

While the light is on, the pictures are the newest ones, also dark ones: the user sees what the
exposure does. (On the page Setup, a dark frame is no picture.)
"""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QHideEvent, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QDoubleSpinBox,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.cameras.rotation import ROTATIONS
from flopshot.ui import style
from flopshot.ui.setting_editors import SettingRow, prepare_editor, set_css, text_label
from flopshot.ui.settings_catalog import camera_text
from flopshot.ui.settings_page import ChangesBar, SettingsPage
from flopshot.ui.settings_sections import (
    EXPOSURE,
    MIN_EXPOSURE_UNKNOWN_TEXT,
    STEP_VALUES,
    CameraBox,
)
from flopshot.ui.setup_light import END_BUTTON, EYES_TEXT, LightView, SetupLight
from flopshot.ui.setup_pictures import CameraPictures
from flopshot.ui.setup_steps import StepKey
from flopshot.ui.step_page import Card, StepPage, push_button

INTRO_TEXT = (
    "Each camera must show the tee the right way up, not too dark and not too bright. The rotation "
    "and the exposure are the same values as in Settings, Cameras."
)
LIGHT_TITLE = "Light for the pictures"
SETTINGS_TEXT = "More camera settings..."
ROTATION_HELP = "180 degrees for a camera that is mounted upside down."
#: The page sends nothing when it shows, thus also no read of the controller settings.
MINIMUM_TEXT = "The minimum for the flash sequence is not known: the page Settings reads it."
#: The reasons why there is no picture, for this page.
TRIGGER_TEXT = (
    'No picture: in trigger mode, this page gets pictures only with the "Light for the pictures".'
)
#: Another page can have changes that are not applied: the mark of the tab Settings counts them.
NO_CHANGES_TEXT = "No changes on this page."
DARK_TEXT = 'No light in the picture: the cameras see only a flash. See "Light for the pictures".'
#: A page that is narrower than this puts its parts one below the other.
WIDE_PX = 900
LIGHT_PART, PICTURES_PART = 27, 73
#: The smallest height of a picture (px): the page scrolls before a picture gets lower.
PICTURE_PX = 150


class CameraValues(QWidget):
    """The rotation and the exposure of one camera: a view of its ``CameraBox``."""

    def __init__(self, box: CameraBox) -> None:
        super().__init__()
        self.box = box
        self.rotation = QComboBox()
        self.rotation.setObjectName(f"step_{box.camera}_rotation")
        for value in ROTATIONS:
            self.rotation.addItem(f"{value} degrees", value)
        self.exposure = QDoubleSpinBox()
        self.exposure.setObjectName(f"step_{box.camera}_exposure")
        for editor in (self.rotation, self.exposure):
            prepare_editor(editor)
        self.rotation_row = SettingRow("Rotation", [self.rotation], help_text=ROTATION_HELP)
        self.exposure_row = SettingRow(camera_text(EXPOSURE).title, [self.exposure])
        self.exposure_row.setToolTip(camera_text(EXPOSURE).help)
        for row in (self.rotation_row, self.exposure_row):
            # The usual policy of a row (at most its size hint) cuts a wrapped line in a narrow
            # column: the size hint is for a wide row.
            row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.minimum_label = text_label()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.rotation_row)
        layout.addWidget(self.exposure_row)
        layout.addWidget(self.minimum_label)
        layout.addStretch(1)
        self.rotation.currentIndexChanged.connect(box.rotation.setCurrentIndex)
        self.exposure.valueChanged.connect(self._exposure_edited)
        box.changed.connect(self.refresh)
        self.refresh()

    def _exposure_edited(self, value: float) -> None:
        self.box.editors[EXPOSURE].setValue(value)

    def refresh(self) -> None:
        """Show the values, the range and the notes of the box."""
        box, source = self.box, self.box.editors[EXPOSURE]
        for editor in (self.rotation, self.exposure):
            editor.blockSignals(True)
        self.rotation.setCurrentIndex(box.rotation.currentIndex())
        self.exposure.setDecimals(source.decimals())
        self.exposure.setSingleStep(source.singleStep())
        self.exposure.setRange(source.minimum(), source.maximum())
        if self.exposure.value() != source.value():
            self.exposure.setValue(source.value())
        for editor in (self.rotation, self.exposure):
            editor.blockSignals(False)
        self.rotation.setEnabled(box.rotation.isEnabled())
        self.exposure.setEnabled(source.isEnabled())
        for row, shown in (
            (box.rotation_row, self.rotation_row),
            (box.rows[EXPOSURE], self.exposure_row),
        ):
            shown.name_label.setText(row.name_label.text())
            shown.set_change(row.changed, row.note_label.text(), blocked=row.blocked)
            shown.set_problem(row.problem_label.text())
        self.exposure_row.set_info(box.rows[EXPOSURE].info_label.text())
        self.exposure_row.unit_label.setText(box.rows[EXPOSURE].unit_label.text())
        self.exposure_row.unit_label.setVisible(bool(box.rows[EXPOSURE].unit_label.text()))
        minimum = box.min_exposure_label.text()
        self.minimum_label.setText(
            MINIMUM_TEXT if minimum == MIN_EXPOSURE_UNKNOWN_TEXT else minimum
        )
        set_css(self.minimum_label, box.min_exposure_label.styleSheet())


class CameraStepPage(StepPage):
    """The page. It gets the model of the values from the page Settings."""

    def __init__(
        self, proxy: Any, settings: SettingsPage, light: SetupLight, parent: QWidget | None = None
    ) -> None:
        super().__init__(StepKey.PICTURES, INTRO_TEXT, parent)
        self.settings = settings
        self.light = light
        self.light_card = Card(LIGHT_TITLE)
        self.light_label = text_label(name="light_text")
        self.eyes_label = text_label(EYES_TEXT, style.WARNING)
        self.ask_button = push_button("")
        self.ask_button.clicked.connect(light.ask)
        self.end_button = push_button(END_BUTTON, "Stop the strobe, and give the cameras back")
        self.end_button.clicked.connect(light.end)
        self.settings_button = push_button(
            SETTINGS_TEXT, "Open the page Settings, section Cameras", min_text="More"
        )
        self.settings_button.clicked.connect(lambda: self.ask_main_window("cameras"))
        for widget in (self.light_label, self.eyes_label, self.ask_button, self.end_button):
            self.light_card.rows.addWidget(widget)
        self.light_card.rows.addStretch(1)
        self.light_card.rows.addWidget(self.settings_button)
        boxes = settings.cameras.boxes
        self.values = {camera: CameraValues(box) for camera, box in boxes.items()}
        self.pictures = CameraPictures(
            proxy, below=self.values, trigger_text=TRIGGER_TEXT, dark_text=DARK_TEXT
        )
        for view in self.pictures.views.values():
            view.setMinimumHeight(PICTURE_PX)
            view.usual_height = PICTURE_PX  # the rest of the height goes to it
        self.rotation_warning = text_label(colour=style.WARNING, name="step_rotation_warning")
        self._wide = True
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(8)
        self.columns.addWidget(self.light_card, LIGHT_PART)
        self.columns.addWidget(self.pictures, PICTURES_PART)
        self.body.addWidget(self.rotation_warning)
        self.body.addLayout(self.columns, 1)
        self.bar = ChangesBar(NO_CHANGES_TEXT)
        self.bar.apply_button.clicked.connect(self.apply)
        self.bar.discard_button.clicked.connect(settings.discard_step_values)
        self.lines.addWidget(self.bar)
        settings.cameras.changed.connect(self.show_changes)
        self.show_changes()

    def apply(self) -> None:
        focus = self.focusWidget()
        if focus is not None:
            focus.clearFocus()  # a number that the user typed becomes the value of its field
        self.settings.apply_step_values()

    def changes(self) -> int:
        return len(self.settings.cameras.changes(STEP_VALUES))

    def show_changes(self) -> None:
        self.bar.show_changes(self.settings.cameras.changes(STEP_VALUES))
        warning = self.settings.cameras.rotation_warning.text()
        self.rotation_warning.setText(warning)
        self.rotation_warning.setVisible(bool(warning))

    def show_light(self, view: LightView) -> None:
        self.light_card.show_word(view.word, view.colour)
        self.light_label.setText(view.text)
        set_css(self.light_label, "color: #ffb0ab; font-weight: bold;" if view.problem else "")
        self.ask_button.setText(view.ask)
        self.ask_button.setVisible(bool(view.ask))
        self.ask_button.setEnabled(view.ask_enabled)
        self.ask_button.setToolTip(view.ask)
        self.end_button.setVisible(view.end)

    # ------------------------------------------------------------------ the end of the page

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 (Qt name)
        """Each way that hides the page gives the light back: another page, the list, a minimised
        window, the end of the app. Nobody looks at the pictures then."""
        super().hideEvent(event)
        self.light.release()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        direction = QBoxLayout.Direction
        wide = self.width() >= WIDE_PX
        if wide is not self._wide:
            self._wide = wide
            self.columns.setDirection(direction.LeftToRight if wide else direction.TopToBottom)
            self.pictures.set_side_by_side(wide)
