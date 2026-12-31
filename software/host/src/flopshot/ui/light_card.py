"""The card "Light for the pictures" of the step pages "Camera pictures" and "Tee zones" (issues
#613 and #623). The words are of ``setup_light.light_view``, the commands of ``SetupLight``.

Safety: only a click of the user on ``ask_button`` asks for the light, and only a click on
``look_button`` stops the strobe for pictures with other light. The texts tell this before the
click. The warning for the eyes always shows, complete, above the buttons (docs/safety.md, section
2.3, "The setup light").
"""

from __future__ import annotations

from flopshot.ui import style
from flopshot.ui.setting_editors import set_css, text_label
from flopshot.ui.setup_light import (
    AGAIN_BUTTON,
    ASK_BUTTON,
    END_BUTTON,
    EYES_TEXT,
    LOOK_BUTTON,
    LOOK_END_BUTTON,
    LOOK_TIP,
    LightView,
    SetupLight,
)
from flopshot.ui.step_page import Card, push_button

LIGHT_TITLE = "Light for the pictures"


class LightCard(Card):
    """``look``: the card has the button for pictures with other light."""

    def __init__(self, light: SetupLight, *, look: bool = False) -> None:
        super().__init__(LIGHT_TITLE)
        self.light_label = text_label(name="light_text")
        self.eyes_label = text_label(EYES_TEXT, style.WARNING)
        self.ask_button = push_button("")
        self.ask_button.clicked.connect(light.ask)
        self.end_button = push_button(END_BUTTON, "Stop the strobe, and give the cameras back")
        self.end_button.clicked.connect(light.end)
        self.look_button = push_button(LOOK_BUTTON, LOOK_TIP)
        self.look_button.clicked.connect(light.look)
        self.look_label = text_label(colour=style.WARNING, name="look_text")
        self._has_look = look
        for widget in (
            self.light_label,
            self.eyes_label,
            self.ask_button,
            self.end_button,
            self.look_label,
            self.look_button,
        ):
            self.rows.addWidget(widget)
        self.look_label.hide()
        self.look_button.hide()

    def complete_width(self) -> int:
        """The width that shows the longest texts of the buttons complete, in each state."""
        texts = (ASK_BUTTON, AGAIN_BUTTON, LOOK_BUTTON, END_BUTTON, LOOK_END_BUTTON)
        margins = self.rows.contentsMargins()
        widest = max(self.ask_button.width_for(text) for text in texts)
        return widest + margins.left() + margins.right()

    def show_light(self, view: LightView, *, can_look: bool = False) -> None:
        """``can_look``: other light gives a picture only after ``look`` (a camera is in trigger
        mode, and the page does not have the cameras)."""
        self.show_word(view.word, view.colour)
        self.light_label.setText(view.text)
        set_css(self.light_label, "color: #ffb0ab; font-weight: bold;" if view.problem else "")
        self.ask_button.setText(view.ask)
        self.ask_button.setVisible(bool(view.ask))
        self.ask_button.setEnabled(view.ask_enabled)
        self.ask_button.setToolTip(view.ask)
        self.end_button.setText(view.end)
        self.end_button.setVisible(bool(view.end))
        shows = self._has_look and can_look and not view.end
        self.look_label.setText(view.look_note)
        self.look_label.setVisible(shows and bool(view.look_note))
        self.look_button.setVisible(shows)
        self.look_button.setEnabled(view.look_enabled)
