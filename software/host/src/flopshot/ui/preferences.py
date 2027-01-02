"""The settings of the user interface that stay from one start of the app to the next.

The club list (contract section 5: a UI setting), the players and the last session values.
They are stored with ``QSettings`` in INI format (ui/app.py ``settings_store``; on Windows
the file ``%APPDATA%\\FlopShot\\capture.ini``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Any

from PySide6.QtCore import QSettings

from flopshot.storage.reference import DEFAULT_FIELDS, FIELD_KEYS, MODES, ReferenceSettings
from flopshot.ui.keys import BALL_TYPES, DEFAULT_CLUBS
from flopshot.ui.reference_settings import settings_from_text, settings_to_text

log = logging.getLogger(__name__)

#: The key of the arm time (s) that the user set last (issue #555).
ARM_TIME_KEY = "arm_time_s"
#: The key of the switch "learn the distance from the radar to the impact" (issue #546).
LEARN_OFFSET_KEY = "learn_impact_offset"


def settings_store() -> QSettings:
    """The preference store of the capture app. flopshot-record reads the camera rotation
    from it too (runner/cli.py)."""
    return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "FlopShot", "capture")


def load_arm_time(store: Any) -> int | None:
    """The kept arm time (s), or None. The core examines the range (``SessionParams``)."""
    value = None if store is None else store.value(ARM_TIME_KEY)
    if value is None or not str(value).strip():
        return None
    try:
        return int(str(value))
    except ValueError:
        log.warning("the kept arm time %r is damaged: ignored", value)
        return None


def save_arm_time(store: Any, seconds: int) -> None:
    """Keep the arm time that the user set for the next sessions."""
    if store is None:
        return
    store.setValue(ARM_TIME_KEY, int(seconds))
    store.sync()


def load_learn_offset(store: Any) -> bool:
    """The kept switch of the learning of ``impact_offset_mm``. The default is on."""
    value = None if store is None else store.value(LEARN_OFFSET_KEY)
    return str(value).strip().lower() not in ("0", "false")


def save_learn_offset(store: Any, on: bool) -> None:
    """Keep the switch that the user set for the next sessions."""
    if store is None:
        return
    store.setValue(LEARN_OFFSET_KEY, "1" if on else "0")
    store.sync()


def split_list(text: str) -> list[str]:
    """Items of a comma-separated text, without spaces and empty items, no duplicates."""
    out: list[str] = []
    for part in text.replace("\n", ",").split(","):
        item = part.strip()
        if item and item not in out:
            out.append(item)
    return out


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return split_list(value)
    return [str(v) for v in value if str(v).strip()]


#: The store has this key when an app with the present default of the reference fields wrote it.
FIELDS_CHOSEN_KEY = "reference_fields_chosen"


def _new_default_fields(reference: ReferenceSettings) -> ReferenceSettings:
    """A store of an app before issue #691: "all the fields" was the default, and the store cannot
    tell it from a choice of the user. It becomes the present default one time, and the main window
    tells it (``Preferences.fields_changed``)."""
    if reference.fields != FIELD_KEYS or reference.ignored.get("fields"):
        return reference
    return replace(reference, fields=DEFAULT_FIELDS)


@dataclass
class Preferences:
    clubs: list[str] = field(default_factory=lambda: list(DEFAULT_CLUBS))
    players: list[str] = field(default_factory=list)
    name: str = "session"
    club: str | None = None
    ball: str = "normal"
    player: str | None = None
    location: str = ""
    light: str = ""
    setup: str = ""
    #: The settings of the reference data (issue #140).
    reference: ReferenceSettings = field(default_factory=ReferenceSettings)
    #: The mode of the last session (issue #593): the next start begins with it. The option
    #: ``--opengolfsim`` always gives OpenGolfSim mode.
    mode: str = "capture"
    #: The values come from a new start of a session: "New session with the same values" can use
    #: them. A session that only continued does not give them.
    from_start: bool = False
    #: ``load`` replaced the old default of the reference fields. Not in the store.
    fields_changed: bool = field(default=False, compare=False)

    @classmethod
    def load(cls, store: QSettings | None) -> Preferences:
        prefs = cls()
        if store is None:
            return prefs
        clubs = _as_list(store.value("clubs"))
        if clubs:
            prefs.clubs = clubs
        prefs.players = _as_list(store.value("players"))
        prefs.name = str(store.value("name") or prefs.name)
        prefs.club = str(store.value("club")) if store.value("club") else None
        ball = str(store.value("ball") or "normal")
        prefs.ball = ball if ball in BALL_TYPES else "normal"
        prefs.player = str(store.value("player")) if store.value("player") else None
        for key in ("location", "light", "setup"):
            setattr(prefs, key, str(store.value(key) or ""))
        reference = store.value("reference")
        if reference:
            prefs.reference = settings_from_text(str(reference))
            if not store.value(FIELDS_CHOSEN_KEY):
                old = prefs.reference
                prefs.reference = _new_default_fields(old)
                prefs.fields_changed = prefs.reference != old
        mode = str(store.value("mode") or "")
        prefs.mode = mode if mode in MODES else "capture"
        prefs.from_start = str(store.value("from_start") or "") == "1"
        return prefs

    def save(self, store: QSettings | None) -> None:
        if store is None:
            return
        store.setValue("clubs", ",".join(self.clubs))
        store.setValue("players", ",".join(self.players))
        store.setValue("name", self.name)
        store.setValue("club", self.club or "")
        store.setValue("ball", self.ball)
        store.setValue("player", self.player or "")
        for key in ("location", "light", "setup"):
            store.setValue(key, getattr(self, key))
        store.setValue("reference", settings_to_text(self.reference))
        store.setValue(FIELDS_CHOSEN_KEY, "1")
        store.setValue("mode", self.mode)
        store.setValue("from_start", "1" if self.from_start else "")
        store.sync()
