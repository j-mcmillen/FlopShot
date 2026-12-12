"""The settings of the user interface that stay from one start of the app to the next.

The club list (contract section 5: a UI setting), the players and the last session values.
They are stored with ``QSettings`` in INI format (ui/app.py ``settings_store``; on Windows
the file ``%APPDATA%\\FlopShot\\capture.ini``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QSettings

from flopshot.ui.keys import BALL_TYPES, DEFAULT_CLUBS


def settings_store() -> QSettings:
    """The preference store of the capture app. flopshot-record reads the camera rotation
    from it too (runner/cli.py)."""
    return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "FlopShot", "capture")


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
        store.sync()
