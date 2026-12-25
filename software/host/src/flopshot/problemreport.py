"""The problem report: a zip with the data that a person needs to examine a fault (issue #423).

The capture app design (section 12.2) gives the entries and the removal of personal
data. This module has no Qt, opens no network connection and does not read the settings store
or the folder of the app log itself: the caller gives the log files, the settings and the
cameras.

- ``plan`` makes the list of the entries and writes nothing. The window shows this list.
- ``write`` writes the zip. It writes the same entries as the list.
- ``Scrubber`` (and ``scrub`` for one text) removes the personal data. The images and the
  ``.npy`` files are copied without a change.

The report reads a session that is damaged or that still records. It takes no session lock and
it changes nothing in the session. A file that cannot be read gives an entry with a note (in
``plan``) or a line in ``problems.txt`` (in ``write``), not an exception.
"""

from __future__ import annotations

import ast
import contextlib
import getpass
import importlib.metadata
import json
import os
import re
import time
import unicodedata
import uuid
import zipfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flopshot.secretnames import (
    SECRET_TEXT,
    has_secret_name,
    is_secret_name,
    looks_like_json,
    without_secrets,
)
from flopshot.storage import names
from flopshot.storage.fileio import json_text, rename_with_retry
from flopshot.storage.model import AppInfo
from flopshot.storage.session import computer_name

REPORT_FORMAT = "flopshot-problem-report"
REPORT_FORMAT_VERSION = 1

REPORT_JSON = "report.json"
VERSIONS_TXT = "versions.txt"
CAMERAS_JSON = "cameras.json"
SETTINGS_JSON = "settings.json"
PROBLEMS_TXT = "problems.txt"
LOGS_DIR = "logs"
SESSION_DIR = "session"

DEFAULT_RECORDS = 5
"""The number of records that the report has by default (the last ones of the session)."""
DEFAULT_RUNS = 3
"""The number of runs of the app whose log files the report has: this run and 2 before it."""

USER_TEXT = "<user>"
HOME_TEXT = "<home>"
COMPUTER_TEXT = "computer"
LOCATION_TEXT = "<location>"

#: Files that are copied without a change. All other files are text and lose the personal data.
RAW_SUFFIXES = frozenset({".png", ".jpg", ".npy"})
_IMAGE_RE = re.compile(r"^cam_[ab]_\d+\.(?:png|jpg)$")
_ANALYSIS_RE = re.compile(r"^analysis(?:_\d+)?\.json$")
_RECORD_TEXTS = (
    names.SHOT_JSON,
    names.MISSED_JSON,
    names.LABELS_JSON,
    names.ANNOTATIONS_JSON,
    names.TRUTH_JSON,
    names.LINK_TXT,
)
_RECORD_ARRAYS = (names.RADAR_NPY, names.DETECTOR_NPY)
_SESSION_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}_")
#: The name of a log file: ``flopshot-<UTC time>-p<pid>.log``, ``.log.1`` for an older part and
#: ``.fault.log`` for the file of ``faulthandler``.
_LOG_RE = re.compile(r"^flopshot-(\d{8}T\d{6}Z)-p(\d+)(\.fault)?\.log(?:\.(\d+))?$")

#: The first lines of a log file have the settings: ``settings: players = 'Ann,Bo'``.
_LOG_SETTING = re.compile(r"(\bsettings: (players|player|location) = )([^\r\n]*)")
#: The first lines of a log file have the cameras of the command line (a USB serial number or a
#: device path): ``options: camera_a = 'SN987650'``.
_LOG_CAMERA = re.compile(r"(\boptions: camera_([ab]) = )([^\r\n]*)")
#: The part of a log file that is examined for the names in these lines.
_LOG_HEADER_BYTES = 65_536

#: Names of accounts and computers that name no person. They are also usual words of the logs
#: ("data root"), thus only the path of the user folder is replaced for them.
_COMMON_NAMES = frozenset(
    [
        "admin",
        "administrator",
        "capture",
        "computer",
        "default",
        "flopshot",
        "guest",
        "home",
        "localhost",
        "owner",
        "pc",
        "player",
        "public",
        "root",
        "system",
        "user",
        "users",
    ]
)
#: Usual words of the logs, of the notes and of the fixed values of the formats. A name of two or
#: more words can have one of them ("Rose Field"). In small letters it stays: it is the word.
_USUAL_WORDS = frozenset(
    re.findall(
        r"[a-z]+",
        """
        active address after again all also analysis and any arm auto axis back background bad
        ball bay been before being bench best black blue boot box bright brown browser but
        calibration cam camera cameras can cannot capture change changed check chip chunks
        classic clean clock close closed club clubs confirm confirmed connect contradiction
        controller correct could count data day days deg delay depth det did disagrees disarm
        does done down drive driver early end english error estimated event events examination
        example exposure face fade fail failed failure false far fault few field file files
        finder firmware first fit five fixture flash flashes folder for found four frame frames
        free from gate gave get got grade gray green grip hall hand handler hard has head heel
        held hello her high hill him his hit hla hook hour house how human idle image images
        info input into invalid iron just key known labels lane last late launch left lens level
        light like line list live local lock loft log logs long look lost low made main make man
        manual mark marked mat may mean measured mic middle miss missed mode model month more
        most moved movement name names near new night none normal north not now npy null object
        objects off old one online only open orphan other our out outdated output outside over
        overlap page park part partial pass path pattern pick pin player png point pop port
        program pull push putt putter radar radius read ready real record records red rejected
        release removed render replaced replay report reports rest right rose run sand saturated
        save saw scale second seconds see seen session set setting settings setup shaft sharp
        she short shot shots show side sim six size slice slow small some source south speed
        spin spring stand start started state stereo stop stream strobe strong summer sun swing
        tag take tee tell temp ten test text than that the their them then there this thread
        three time tip toe top trace track trigger true two under unit unknown update usb use
        used user value verdict very vla vlm wait warn warning was watch weak wedge were west
        what when where which white who why wide width will window windows winter with wood word
        yes you young zero
        """,
    )
)
#: The program name in ``synthetic.played.player`` of session.json. It is not a person.
_SIM_PLAYER = "flopshot-sim"
#: JSON fields whose values are codes of the format, not free text: a player with the name
#: "Pass" must not change ``"verdict": "pass"``.
_CODE_KEYS = frozenset(
    [
        "ball",
        "encoding",
        "field",
        "format",
        "kind",
        "mode",
        "status",
        "t",
        "type",
        "verdict",
    ]  # t: controller lines
)
#: The text is changed in blocks of this length: one call of ``re`` keeps the Python lock, and
#: a long call would stop the window.
_BLOCK_CHARS = 32_768
_READ_TRIES = 3
#: The radar data of a controller line (controller-link.md, sections 4.4 and 7: the fields ``q``
#: and ``i``) is base64. It is not a text: a name in it stays. The quotes can have an escape,
#: when the line is a text in another line.
_DATA_FORMAT = "s24le_b64"
_DATA_KEYS = ("q", "i")
_DATA_FIELD = re.compile(
    r"""\\*["'][qi]\\*["']\s*:\s*\\*["'](?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?"""
    r"""\\*["']"""
)
_BASE64 = re.compile(r"(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?")


@dataclass(frozen=True)
class ReportEntry:
    """One file of the zip. An entry with no ``source`` and no ``text`` is not written: its
    ``note`` tells why (for example a file that is missing)."""

    name: str
    source: Path | None
    text: str | None
    size: int
    """Bytes. For a file: its size on the disk, before the removal of personal data."""
    note: str
    scrubber: Scrubber | None = field(default=None, compare=False, repr=False)
    """The removal of personal data of this report. ``None``: the values of this computer. A
    ``text`` with a scrubber has no personal data any more."""

    @property
    def included(self) -> bool:
        return self.source is not None or self.text is not None

    @property
    def raw(self) -> bool:
        """The file is copied without a change (an image or an array)."""
        return self.source is not None and self.source.suffix.lower() in RAW_SUFFIXES


@dataclass(frozen=True)
class ReportOptions:
    session_dir: Path | None = None
    records: Sequence[str] = ()
    images: bool = False
    log_files: Sequence[Path] = ()
    settings: Mapping[str, object] | None = None
    cameras: Sequence[Mapping[str, object]] = ()
    #: The values to remove. ``None``: the values of this computer. Tests give invented values.
    user_names: Sequence[str] | None = None
    homes: Sequence[str | Path] | None = None
    computers: Sequence[str] | None = None
    now: datetime | None = None


# ================================================================== personal data


def system_homes() -> list[str]:
    """The user folder of this computer."""
    found: list[str] = []
    with contextlib.suppress(RuntimeError, OSError):
        found.append(str(Path.home()))
    found.append(os.environ.get("USERPROFILE", ""))
    return _unique(found)


def system_user_names() -> list[str]:
    """The user name of this computer (the account, and the name of the user folder)."""
    found: list[str] = []
    with contextlib.suppress(Exception):  # no account name on this system
        found.append(getpass.getuser())
    found += [os.environ.get("USERNAME", ""), os.environ.get("USER", "")]
    found += [_folder_name(h) for h in system_homes()]
    return _unique(found)


def _folder_name(path: str | Path) -> str:
    parts = [p for p in re.split(r"[\\/]+", str(path)) if p]
    return parts[-1] if parts and not parts[-1].endswith(":") else ""


def _unique(values: Iterable[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        value = value.strip()
        if value and value not in out:
            out.append(value)
    return out


_SEP = r"(?:[\\/]|%5C|%2F)+"
#: The path of any user folder, also of another computer. A Windows name can have spaces: they
#: are taken when a separator comes after the name. ``Public`` and ``Default`` name no person.
_ANY_HOME = (
    rf"(?:[a-z]:)?{_SEP}(?:Users|Documents\ and\ Settings){_SEP}"
    r"(?!(?:Public|Default|All\ Users|Shared)(?!\w))"
    r"(?:(?:[^\\/:*?\"<>|\r\n\t']|'(?=\w)){1,60}?(?=[\\/])|[^\\/\s:*?\"<>|',;()\[\]{}]+)"
    rf"|{_SEP}home{_SEP}[^\\/\s:*?\"<>|',;()\[\]{{}}]+"
)
_URL_LOGIN = r"(?<=://)[^\s/:@\"']+:[^\s/@\"']+(?=@)"
#: A name starts after a character that is not a letter or a digit, or after an escape in a
#: text (``\n``, ``%5C``).
_WORD_START = r"(?:(?<![^\W_])|(?<=\\[nrtfvb])|(?<=%[0-9a-f]{2}))"
_WORD_END = r"(?![^\W_])"
#: The strings of a JSON text, with the ``:`` that makes a string a key.
_JSON_STRING = re.compile(r'"((?:[^"\\\r\n]|\\.)*)"(\s*:)?')


def _home_pattern(home: str | Path) -> str | None:
    parts = [p for p in re.split(r"[\\/]+", str(home)) if p]
    drive = ""
    if parts and re.fullmatch(r"[A-Za-z]:", parts[0]):
        drive = re.escape(parts.pop(0))
    if not parts:
        return None  # the root of a disk is not a user folder
    start = f"(?:{drive})?" if drive else ""
    if len(parts) == 1:
        start = drive or r"(?<![\w.\-])"  # "/root", but not "data/root"
    folders = _SEP.join(re.escape(p).replace(r"\ ", r"(?:\ |%20)") for p in parts)
    return rf"{start}{_SEP}{folders}(?![^\W_]|[_\-]|\.\w)"


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


#: Letters that have no accent to remove, and their usual form without it.
_PLAIN_LETTERS = str.maketrans(
    {"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "ı": "i"}
    | {"æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ß": "ss", "þ": "th", "Þ": "Th"}
)


def _plain(text: str) -> str:
    """The text without accents: "José" -> "Jose"."""
    letters = unicodedata.normalize("NFKD", text.translate(_PLAIN_LETTERS))
    return "".join(c for c in letters if not unicodedata.combining(c))


def _forms(name: str) -> list[str]:
    """The forms in which a name can be in a text: composed and decomposed accents, no accents,
    and the escapes of JSON and of a URL."""
    forms = [unicodedata.normalize(f, name) for f in ("NFC", "NFD")]
    url = ["".join(c if c.isascii() else _url_escape(c) for c in f) for f in forms]
    return _unique([name, *forms, _plain(name), *(json.dumps(f)[1:-1] for f in forms), *url])


def _url_escape(char: str) -> str:
    return "".join(f"%{b:02X}" for b in char.encode("utf-8", errors="replace"))


def _joined_forms(name: str) -> list[str]:
    """The name with each separator that a file name or a URL has between its words."""
    words = [w for w in re.split(r"[\s_\-]+", name) if w]
    return _unique([name, *(sep.join(words) for sep in (" ", "_", "-", "%20", "+"))])


class Scrubber:
    """Removes the personal data of the texts of one report.

    The same player gets the same number in all the files of the report. ``users``, ``homes``
    and ``computers``: ``None`` gives the values of this computer.
    """

    def __init__(
        self,
        players: Iterable[str] = (),
        *,
        users: Iterable[str] | None = None,
        homes: Iterable[str | Path] | None = None,
        computers: Iterable[str] | None = None,
        serials: Mapping[str, str] | None = None,
        secrets: Iterable[str] = (),
    ) -> None:
        self.homes = [str(h) for h in (system_homes() if homes is None else homes)]
        given = system_user_names() if users is None else list(users)
        self.users = _unique([*given, *(_folder_name(h) for h in self.homes)])
        found = [computer_name()] if computers is None else list(computers)
        self.computers = _unique([*found, *(c.split(".")[0] for c in found)])
        #: Serial number of a camera -> the text that replaces it.
        self.serials = dict(serials or {})
        self.secrets = _unique(secrets)
        self._players: dict[str, int] = {}
        self._player_names: list[str] = []
        self._compile()
        self.add_players(players)

    @property
    def player_count(self) -> int:
        return len(self._player_names)

    def add_players(self, players: Iterable[str]) -> None:
        """A name that is not known gets the next number."""
        before = len(self._player_names)
        for name in players:
            name = name.strip()
            if name and _fold(name) not in self._players:
                self._player_names.append(name)
                self._players[_fold(name)] = len(self._player_names)
        if len(self._player_names) > before:
            self._compile()

    def add_serials(self, serials: Mapping[str, str]) -> None:
        """Serial numbers that are not known. A known one keeps its text."""
        new = {serial: label for serial, label in serials.items() if serial not in self.serials}
        if new:
            self.serials = {**self.serials, **new}
            self._compile()

    def _compile(self) -> None:
        #: Text in lower case -> replacement. The first entry of a text wins.
        table: dict[str, str] = {}
        exact: list[str] = []  # only with the same capital letters
        loose: list[str] = []
        in_path: list[str] = []
        seen: set[tuple[bool, str]] = set()

        def add(name: str, replacement: str, *, same_case: bool = False) -> None:
            if len(name) < 2 or name.isdigit() or _fold(name) in _COMMON_NAMES:
                return
            same_case = same_case or len(name) < 3
            for form in _forms(name):
                if len(form) < 2 or table.setdefault(form.casefold(), replacement) != replacement:
                    continue
                key = (same_case, form if same_case else form.lower())
                if key not in seen:
                    seen.add(key)
                    (exact if same_case else loose).append(form)

        def add_words(name: str, replacement: str) -> None:
            for form in _joined_forms(name):
                add(form, replacement)

        for secret in self.secrets:
            if len(secret) >= 6:
                add(secret, SECRET_TEXT, same_case=True)
                # The log file has the line end of the system: ``\r\n`` on Windows.
                add(secret.replace("\n", "\r\n"), SECRET_TEXT, same_case=True)
        labels = [(n, f"player {i}") for i, n in enumerate(self._player_names, 1)]
        for name, label in labels:
            add_words(name, label)
        for name, label in labels:
            # The session name can have the player name ("jordan-lee"): the folder name too.
            clean = names.sanitise_name(name)
            if clean != names.DEFAULT_SESSION_NAME and len(clean) >= 3:
                add_words(clean, label)
        for computer in self.computers:
            add(computer, COMPUTER_TEXT)
        for user in self.users:
            add_words(user, USER_TEXT)
        for serial, label in self.serials.items():
            if len(serial) >= 6:
                add(serial, label)
        for name, label in labels:
            # A first name or a family name alone, for example in a note.
            for part in name.split():
                if len(part) < 3 or not part[0].isupper():
                    continue
                if part.lower() in _USUAL_WORDS or _plain(part).lower() in _USUAL_WORDS:
                    for form in (part, part.capitalize(), part.upper()):
                        add(form, label, same_case=True)
                else:
                    add(part, label)
        for name in [*self._player_names, *self.computers, *self.users]:
            if len(name) == 2 and not name.isdigit():  # as a folder: in any upper and lower case
                in_path += [f for f in _forms(name) if f.casefold() in table]

        paths = [p for p in (_home_pattern(h) for h in sorted(self.homes, key=len)[::-1]) if p]
        path_part = "|".join([*(f"(?:{p})" for p in paths), _ANY_HOME])
        groups = [f"(?P<home>{path_part})", f"(?P<login>{_URL_LOGIN})"]
        only_paths = re.compile("|".join(groups), re.IGNORECASE)
        words = [(w, re.escape(w)) for w in loose]
        words += [(w, f"(?-i:{re.escape(w)})") for w in exact]
        if words:
            words.sort(key=lambda item: len(item[0]), reverse=True)
            one_of = "|".join(pattern for _, pattern in words)
            groups.append(f"{_WORD_START}(?P<word>{one_of}){_WORD_END}")
        if in_path:
            one_of = "|".join(re.escape(w) for w in in_path)
            groups.append(rf"(?<=[\\/])(?P<part>{one_of})(?=[\\/])")
        # Another thread possibly uses this scrubber now: the new table has all the old texts,
        # thus it comes before the new pattern.
        self._words = table
        self._paths = only_paths
        self._all = re.compile("|".join(groups), re.IGNORECASE)

    # ------------------------------------------------------------------ texts

    def _replace(self, match: re.Match[str]) -> str:
        kind = match.lastgroup
        if kind == "home":
            return HOME_TEXT
        if kind == "login":
            return SECRET_TEXT
        found = match.group()
        if found.islower() and _is_key(match):
            return found  # a field name of a JSON line, for example "player":
        return self._words.get(found.casefold(), USER_TEXT)

    def text(self, text: str) -> str:
        """A text that is not JSON (a log, a note, the controller lines)."""
        if _DATA_FORMAT not in text:
            return self._clean(text)
        out: list[str] = []
        for line in _lines(text):
            at = 0
            for match in _DATA_FIELD.finditer(line) if _DATA_FORMAT in line else ():
                out += [self._clean(line[at : match.start()]), match.group()]
                at = match.end()
            out.append(self._clean(line[at:]))
        return "".join(out)

    def _clean(self, text: str) -> str:
        if len(text) <= _BLOCK_CHARS:
            return self._all.sub(self._replace, text)
        return "".join(self._all.sub(self._replace, block) for block in _blocks(text))

    def json_text(self, text: str) -> str:
        """A JSON text. Only the texts in the strings change: a file that is valid JSON stays
        valid JSON, and all the numbers stay as they are. A damaged text is accepted."""
        try:
            json.loads(text)
            damaged = False
        except (ValueError, RecursionError):
            damaged = True
        data = f'"{_DATA_FORMAT}"' in text
        out: list[str] = []
        at = 0
        for match, key, label_field in _json_strings(text):
            between = text[at : match.start()]
            out.append(self.text(between) if damaged else between)
            at = match.end()
            old = _decode(match.group(1))
            if old is None:
                out.append(self.text(match.group()))
                continue
            if data and key in _DATA_KEYS and _BASE64.fullmatch(old):
                out.append(match.group())  # the name of the field, or its radar data
                continue
            new = self._key(old) if match.group(2) else self._value(old, key, label_field)
            if new == old:
                out.append(match.group())
            else:
                out.append(json.dumps(new, ensure_ascii=False) + (match.group(2) or ""))
        out.append(self.text(text[at:]) if damaged else text[at:])
        return "".join(out)

    def json_lines(self, text: str) -> str:
        """A text with one JSON object on each line."""
        return "".join(self.json_text(line) for line in _lines(text))

    def file_text(self, name: str, text: str) -> str:
        """The text of a file: the end of its name gives the type."""
        if name.endswith(".json"):
            return self.json_text(text)
        if name.endswith(".jsonl"):
            return self.json_lines(text)
        text = _LOG_SETTING.sub(self._log_setting, text)
        return self.text(_LOG_CAMERA.sub(self._log_camera, text))

    def _log_camera(self, match: re.Match[str]) -> str:
        """The camera of the command line in the first lines of a log file."""
        start, camera, value = match.groups()
        found = _values_of_repr(value)
        if not found:
            return match.group()
        return start + self.serials.get(found[0], f"camera {camera}")

    def _log_setting(self, match: re.Match[str]) -> str:
        """A setting in the first lines of a log file."""
        start, key, value = match.groups()
        values = _values_of_repr(value)
        if not values:
            return match.group()
        if key == "location":
            return start + LOCATION_TEXT
        return start + ", ".join(self._player_field(v) for v in values)

    def _key(self, text: str) -> str:
        new = self._paths.sub(self._replace, text)
        if not text.islower():  # the field names of the formats have only small letters
            return self._words.get(text.casefold(), new)
        return new

    def _value(self, text: str, key: str, label_field: str) -> str:
        if not text:
            return text
        if is_secret_name(key):
            return SECRET_TEXT
        if key == "computer":
            return COMPUTER_TEXT
        if key == "serial":
            return self.serials.get(text, "removed")
        if key == "camera" and text in self.serials:
            return self.serials[text]
        if key in ("player", "players") or (key in ("old", "new") and label_field == "player"):
            return self._player_field(text)
        if key in _CODE_KEYS:
            return self._paths.sub(self._replace, text)
        if looks_like_json(text):  # a setting that is a JSON text itself
            try:
                json.loads(text)
            except (ValueError, RecursionError):
                return SECRET_TEXT if has_secret_name(text) else self.text(text)
            return self.json_text(text)
        return self.text(text)

    def _player_field(self, text: str) -> str:
        """The value of a player field: one name, or the list of the settings ("Ann,Bo")."""
        if text == _SIM_PLAYER:
            return text
        if _fold(text.strip()) not in self._players and "," in text:
            return ",".join(self._player_field(p) if p.strip() else p for p in text.split(","))
        if _fold(text.strip()) not in self._players:
            self.add_players([text])
        number = self._players.get(_fold(text.strip()))
        return text if number is None else f"player {number}"


def _is_key(match: re.Match[str]) -> bool:
    text, start, end = match.string, match.start(), match.end()
    return (
        start > 0
        and text[start - 1] == '"'
        and text[end : end + 1] == '"'
        and text[end + 1 : end + 8].lstrip().startswith(":")
    )


def _lines(text: str) -> list[str]:
    """The lines with their ends. Only ``\\n`` ends a line: ``str.splitlines`` also cuts at
    characters that a JSON text can have (U+2028)."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def _blocks(text: str) -> Iterator[str]:
    """The text in blocks that end at a line end (a name is never cut in two)."""
    at = 0
    while at < len(text):
        end = text.find("\n", at + _BLOCK_CHARS)
        end = len(text) if end < 0 else end + 1
        yield text[at:end]
        at = end


def _decode(raw: str) -> str | None:
    if "\\" not in raw:
        return raw
    try:
        return str(json.loads(f'"{raw}"', strict=False))
    except ValueError:
        return None


def _json_strings(text: str) -> Iterator[tuple[re.Match[str], str, str]]:
    """Each string of a JSON text, the key that it belongs to, and the value of the last
    ``field`` (the history of labels.json: ``"field": "player", "old": ..., "new": ...``)."""
    key = label_field = ""
    for match in _JSON_STRING.finditer(text):
        if match.group(2):
            key = _decode(match.group(1)) or ""
        elif key == "field":
            label_field = match.group(1)
        yield match, key, label_field


def scrub(
    text: str,
    names: Sequence[str] | None = None,
    *,
    users: Sequence[str] | None = None,
    homes: Sequence[str | Path] | None = None,
    computers: Sequence[str] | None = None,
) -> str:
    """The text without user names, paths of user folders and the computer name. ``names``: the
    player names, which become ``player 1``, ``player 2``, ... in this order."""
    return Scrubber(names or (), users=users, homes=homes, computers=computers).text(text)


def _players_in(text: str, *, session: bool) -> list[str]:
    """The player names of session.json or labels.json, also of a damaged file."""
    found: list[str] = []
    for match, key, label_field in _json_strings(text):
        if match.group(2):
            continue
        wanted = (
            key == "players"
            if session
            else key == "player" or (key in ("old", "new") and label_field == "player")
        )
        if wanted:
            found.append(_decode(match.group(1)) or "")
    return _unique(found)


def _values_of_repr(text: str) -> list[str]:
    """The texts of a setting in a log line: the ``repr`` of a text (with commas) or a list."""
    try:
        value = ast.literal_eval(text.strip())
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        value = text  # not complete: take the text itself
    if value is None:
        return []
    items = value if isinstance(value, list | tuple) else [value]
    return _unique(part for item in items for part in str(item).split(","))


def _log_header(path: Path) -> str:
    """The first lines of a log file: the options and the settings."""
    try:
        with path.open("rb") as f:
            return f.read(_LOG_HEADER_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _players_in_log(header: str) -> list[str]:
    """The player names of the settings in the first lines of a log file. An older run can have
    names that are not in the settings of today."""
    found = [m for m in _LOG_SETTING.finditer(header) if m.group(2) != "location"]
    return _unique(name for m in found for name in _values_of_repr(m.group(3)))


def _cameras_in_log(header: str) -> dict[str, str]:
    """The cameras of the command line in the first lines of a log file."""
    found: dict[str, str] = {}
    for match in _LOG_CAMERA.finditer(header):
        for serial in _values_of_repr(match.group(3))[:1]:
            if "/" in serial or "\\" in serial:
                continue  # a device path: only this line loses it
            found.setdefault(serial, f"camera {match.group(2)}")
    return found


def _players_of_settings(settings: Mapping[str, object] | None) -> list[str]:
    found: list[str] = []
    for key in ("players", "player"):
        value = (settings or {}).get(key)
        if isinstance(value, str):
            found += value.split(",")
        elif isinstance(value, list | tuple):
            found += [str(v) for v in value]
    return _unique(found)


# ================================================================== sessions, records, logs


def sessions(data_root: Path) -> list[Path]:
    """The session folders of a data root, newest first."""
    try:
        entries = [p for p in Path(data_root).iterdir() if p.is_dir()]
    except OSError:
        return []
    found = [p for p in entries if _SESSION_RE.match(p.name) or (p / names.SESSION_JSON).is_file()]
    return sorted(found, key=lambda p: p.name, reverse=True)


def newest_session(data_root: Path) -> Path | None:
    found = sessions(data_root)
    return found[0] if found else None


def session_records(session_dir: Path) -> list[str]:
    """The names of the record folders, newest first. Also the ``.partial`` folders: a record
    that is not complete is frequently the reason for the report."""
    try:
        entries = [p.name for p in (Path(session_dir) / names.RECORDS_DIR).iterdir() if p.is_dir()]
    except OSError:
        return []
    parsed = [(names.parse_record_folder(name), name) for name in entries]
    found = [(p.number, name) for p, name in parsed if p is not None]
    return [name for _, name in sorted(found, reverse=True)]


def last_records(session_dir: Path, count: int = DEFAULT_RECORDS) -> list[str]:
    """The last ``count`` records of a session, newest first."""
    return session_records(session_dir)[: max(0, count)]


def select_log_files(
    where: Path | Iterable[Path], runs: int = DEFAULT_RUNS, *, current: Path | None = None
) -> list[Path]:
    """The log files of the newest ``runs`` runs, newest run first, with all their parts and
    their fault files. ``where``: the log folder or a list of files. ``current``: a file of this
    run; the runs that started after it (a second app) do not count."""
    if isinstance(where, Path):
        try:
            files = [p for p in where.iterdir() if p.is_file()]
        except OSError:
            return []
    else:
        files = [Path(p) for p in where]
    by_run: dict[tuple[str, int], list[tuple[bool, int, Path]]] = {}
    for path in files:
        match = _LOG_RE.match(path.name)
        if match is not None:
            run = (match.group(1), int(match.group(2)))
            part = (match.group(3) is not None, int(match.group(4) or 0), path)
            by_run.setdefault(run, []).append(part)
    order = sorted(by_run, reverse=True)
    own = None if current is None else _LOG_RE.match(Path(current).name)
    if own is not None:
        order = [r for r in order if r <= (own.group(1), int(own.group(2)))]
    return [path for run in order[: max(0, runs)] for _, _, path in sorted(by_run[run])]


def default_file_name(now: datetime | None = None) -> str:
    """``flopshot-report-<UTC time>.zip``."""
    return f"flopshot-report-{(now or datetime.now(UTC)).astimezone(UTC):%Y%m%dT%H%M%SZ}.zip"


def target_problem(target: Path, data_root: Path | None) -> str:
    """Why the zip must not go to this place, or "" if the place is good."""
    if data_root is None:
        return ""
    with contextlib.suppress(OSError, ValueError):
        folder = Path(target).parent.resolve()
        for session in sessions(data_root):
            if folder.is_relative_to(session.resolve()):
                return "This folder is a part of a session. Select a different folder."
    return ""


# ================================================================== plan


def _read_bytes(path: Path) -> bytes:
    """The bytes of a file. The file is open only for a short time, because Windows refuses a
    rename while a file is open. A second try: the app possibly replaces the file now."""
    for left in reversed(range(_READ_TRIES)):
        try:
            return _where_it_is(path).read_bytes()
        except OSError:
            if not left:
                raise
            time.sleep(0.02)
    raise AssertionError  # not possible: the last try returns or raises


def _where_it_is(path: Path) -> Path:
    """The path, or its new place when the app completed the record after the plan."""
    folder = path.parent
    if folder.name.endswith(names.PARTIAL_SUFFIX) and not folder.exists():
        return folder.with_name(folder.name.removesuffix(names.PARTIAL_SUFFIX)) / path.name
    return path


def _read_text(path: Path) -> str:
    return _read_bytes(path).decode("utf-8", errors="replace")


def _text_or_empty(path: Path) -> str:
    try:
        return _read_text(path)
    except OSError:
        return ""


def _error_note(exc: OSError) -> str:
    # Not the text of the exception: it has the path.
    return f"not in the report: the file cannot be read ({type(exc).__name__})"


def _file_entry(name: str, path: Path, note: str, scrubber: Scrubber) -> ReportEntry:
    try:
        size = path.stat().st_size
        with path.open("rb"):
            pass
    except OSError as exc:
        missing = isinstance(exc, FileNotFoundError)
        note = "not in the report: the file is missing" if missing else _error_note(exc)
        return ReportEntry(name, None, None, 0, note, scrubber)
    return ReportEntry(name, path, None, size, note, scrubber)


def _text_entry(name: str, text: str, note: str, scrubber: Scrubber) -> ReportEntry:
    clean = scrubber.file_text(name, text)
    return ReportEntry(name, None, clean, len(_encode(clean)), note, scrubber)


def _encode(text: str) -> bytes:
    return text.encode("utf-8", errors="replace")


def _record_entries(
    session_dir: Path, record: str, images: bool, scrubber: Scrubber
) -> list[ReportEntry]:
    parsed = names.parse_record_folder(record)
    if parsed is None:
        return []  # not a record folder: also stops a path with ".."
    folder = session_dir / names.RECORDS_DIR / record
    where = f"{SESSION_DIR}/{names.RECORDS_DIR}/{record}"
    try:
        found = sorted(p.name for p in folder.iterdir() if p.is_file())
    except OSError as exc:
        note = f"not in the report: the record cannot be read ({type(exc).__name__})"
        return [ReportEntry(where, None, None, 0, note, scrubber)]
    main = names.SHOT_JSON if parsed.kind == names.SHOT else names.MISSED_JSON
    note = "record that is not complete" if parsed.partial else "record"
    out = []
    if main not in found:
        text = "not in the report: the file is missing"
        out.append(ReportEntry(f"{where}/{main}", None, None, 0, text, scrubber))
    for name in found:
        is_image = _IMAGE_RE.match(name) is not None
        if is_image or name in _RECORD_ARRAYS:
            if images:
                kind = "image, no change" if is_image else "data, no change"
                out.append(_file_entry(f"{where}/{name}", folder / name, kind, scrubber))
        elif name in _RECORD_TEXTS or _ANALYSIS_RE.match(name):
            out.append(_file_entry(f"{where}/{name}", folder / name, note, scrubber))
    return out


def _session_cameras(session_text: str) -> list[dict[str, Any]]:
    """The cameras of session.json; an empty list for a damaged file."""
    try:
        cameras = json.loads(session_text)["cameras"]
        return [
            {"camera": str(c), **device}
            for c, device in cameras.items()
            if isinstance(device, Mapping)
        ]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return []


def _with_model(camera: Mapping[str, object]) -> dict[str, object]:
    """The camera, with the name of its model from the table of the known models."""
    from flopshot.cameras.models import model_for

    settings = camera.get("settings")
    usb_id = settings.get("usb_id") if isinstance(settings, Mapping) else None
    vid, _, pid = usb_id.partition(":") if isinstance(usb_id, str) else ("", "", "")
    model = model_for((vid, pid))
    return {**camera, "model": "not known" if model is None else model.name}


def _camera_label(camera: Mapping[str, object], index: int) -> str:
    return f"camera {camera.get('camera') or 'abcdefgh'[index % 8]}"


def versions_text(app: AppInfo) -> str:
    """The versions of the app, Python, the system and the packages, and the clock."""
    from flopshot.__main__ import environment_report

    lines = [environment_report(), f"commit: {app.commit or 'not known'}", "", "Packages:"]
    try:
        needed = importlib.metadata.requires("flopshot") or []
    except importlib.metadata.PackageNotFoundError:
        needed = []
        lines.append("  the app is not an installed package")
    for name in sorted({re.split(r"[^\w.\-]", n, maxsplit=1)[0] for n in needed}, key=str.lower):
        try:
            lines.append(f"  {name} {importlib.metadata.version(name)}")
        except importlib.metadata.PackageNotFoundError:
            lines.append(f"  {name}: not installed")
    return "\n".join(lines) + "\n"


def plan(options: ReportOptions) -> list[ReportEntry]:
    """The entries of the report. Nothing is written."""
    session_dir = None if options.session_dir is None else Path(options.session_dir)
    records = [r for r in dict.fromkeys(options.records) if names.parse_record_folder(r)]
    session_text = ""
    players: list[str] = []
    if session_dir is not None:
        session_text = _text_or_empty(session_dir / names.SESSION_JSON)
        players += _players_in(session_text, session=True)
        for record in records:
            labels = _text_or_empty(session_dir / names.RECORDS_DIR / record / names.LABELS_JSON)
            players += _players_in(labels, session=False)
    players += _players_of_settings(options.settings)

    session_cameras = _session_cameras(session_text)
    cameras = [dict(c) for c in options.cameras] or session_cameras
    serials: dict[str, str] = {}
    for group in (session_cameras, cameras):
        for index, camera in enumerate(group):
            serial = camera.get("serial")
            if isinstance(serial, str) and serial:
                serials.setdefault(serial, _camera_label(camera, index))

    secrets: list[str] = []
    settings = without_secrets(dict(options.settings or {}), found=secrets)
    if isinstance(settings, dict) and settings.get("location"):
        settings["location"] = LOCATION_TEXT
    computers = [computer_name()] if options.computers is None else list(options.computers)
    computers += [
        _decode(m.group(1)) or ""
        for m, key, _ in _json_strings(session_text)
        if key == "computer" and not m.group(2)
    ]
    scrubber = Scrubber(
        players,
        users=options.user_names,
        homes=options.homes,
        computers=computers,
        serials=serials,
        secrets=secrets,
    )

    logs = _log_entries(options.log_files, scrubber)
    app = AppInfo.current()
    entries = [
        _text_entry(VERSIONS_TXT, versions_text(app), "versions and clock", scrubber),
        _text_entry(
            CAMERAS_JSON,
            json_text({"cameras": [_with_model(c) for c in cameras]}, lenient=True),
            "camera models and properties" if cameras else "no camera is known",
            scrubber,
        ),
        _text_entry(
            SETTINGS_JSON,
            json_text(settings, lenient=True),
            "settings of the app" if options.settings else "no settings were given",
            scrubber,
        ),
    ]
    entries += logs
    if session_dir is not None:
        for file, note in ((names.SESSION_JSON, "session"), (names.EVENTS_JSONL, "events")):
            path = session_dir / file
            entries.append(_file_entry(f"{SESSION_DIR}/{file}", path, note, scrubber))
        for record in records:
            entries += _record_entries(session_dir, record, options.images, scrubber)

    return [_report_entry(options, entries, scrubber), *entries]


def with_new_logs(
    entries: Sequence[ReportEntry], options: ReportOptions, log_files: Sequence[Path]
) -> list[ReportEntry]:
    """The same entries with a new list of the log files. The log can rotate after ``plan``: the
    newest lines of the list are then in a file that the list does not have. ``options``: the
    options of the plan."""
    scrubber = next((e.scrubber for e in entries if e.scrubber is not None), None)
    if scrubber is None:
        return list(entries)
    others = [e for e in entries if e.name != REPORT_JSON]
    old = [i for i, e in enumerate(others) if e.name.startswith(f"{LOGS_DIR}/")]
    first = [i for i, e in enumerate(others) if e.name.startswith(f"{SESSION_DIR}/")]
    at = (old or first or [len(others)])[0]
    others = [e for e in others if not e.name.startswith(f"{LOGS_DIR}/")]
    others[at:at] = _log_entries(log_files, scrubber)
    return [_report_entry(options, others, scrubber), *others]


def _log_entries(log_files: Sequence[Path], scrubber: Scrubber) -> list[ReportEntry]:
    """The log files. The names and the cameras of their first lines go to the scrubber."""
    headers = [_log_header(Path(path)) for path in log_files]
    scrubber.add_players(name for header in headers for name in _players_in_log(header))
    for header in headers:
        scrubber.add_serials(_cameras_in_log(header))
    used: set[str] = set()
    entries = []
    for path in log_files:
        name = _free_name(f"{LOGS_DIR}/{scrubber.text(Path(path).name)}", used)
        entries.append(_file_entry(name, Path(path), "app log", scrubber))
    return entries


def _report_entry(
    options: ReportOptions, entries: Sequence[ReportEntry], scrubber: Scrubber
) -> ReportEntry:
    report = _report_json(options, AppInfo.current(), entries, scrubber)
    return _text_entry(REPORT_JSON, report, "content of the report", scrubber)


def _free_name(name: str, used: set[str]) -> str:
    free, number = name, 2
    while free.casefold() in used:
        free, number = f"{name}.{number}", number + 1
    used.add(free.casefold())
    return free


def _report_json(
    options: ReportOptions, app: AppInfo, entries: Sequence[ReportEntry], scrubber: Scrubber
) -> str:
    now = (options.now or datetime.now(UTC)).astimezone(UTC)
    session = None if options.session_dir is None else Path(options.session_dir).name
    return json_text(
        {
            "format": REPORT_FORMAT,
            "format_version": REPORT_FORMAT_VERSION,
            "utc": f"{now:%Y-%m-%dT%H:%M:%SZ}",
            "app": {"version": app.version, "commit": app.commit},
            "session": session,
            "images": options.images,
            "entries": [
                {"name": e.name, "size": e.size, "note": e.note} for e in entries if e.included
            ],
            "not_included": [{"name": e.name, "note": e.note} for e in entries if not e.included],
            "personal_data": {
                "user_name": f"replaced by {USER_TEXT}",
                "user_folder": f"replaced by {HOME_TEXT}",
                "computer_name": f"replaced by '{COMPUTER_TEXT}'",
                "player_names": f"{scrubber.player_count} replaced by 'player 1', 'player 2', ...",
                "camera_serials": "replaced by 'camera a', 'camera b'",
                "location": f"replaced by {LOCATION_TEXT} in the settings and the logs",
                "hidden_settings": f"replaced by {SECRET_TEXT}",
                "notes": "kept, without the names and paths above",
                "images": "copied without a change",
            },
        }
    )


# ================================================================== content and zip


def _scrubber_of(entry: ReportEntry) -> Scrubber:
    return Scrubber() if entry.scrubber is None else entry.scrubber


def entry_bytes(entry: ReportEntry) -> bytes:
    """The bytes that the zip gets for this entry. ``OSError`` if the file cannot be read."""
    if entry.raw:
        assert entry.source is not None
        return _read_bytes(entry.source)
    if entry.source is None:
        text = entry.text or ""
        if entry.scrubber is None:  # the text of another caller
            text = _scrubber_of(entry).file_text(entry.name, text)
        return _encode(text)
    return _encode(_scrubber_of(entry).file_text(entry.source.name, _read_text(entry.source)))


def preview_text(entry: ReportEntry, limit: int = 200_000) -> str:
    """The text of an entry as the zip gets it, for the window. Of a long log the view has the
    start and the end."""
    if not entry.included:
        return entry.note
    if entry.raw:
        return "This file is not a text. The report has a copy of it without a change."
    try:
        if entry.source is None or entry.source.suffix == ".json":
            return _cut(entry_bytes(entry).decode("utf-8"), limit)
        text = _cut(_read_text(entry.source), limit)
    except OSError as exc:
        return _error_note(exc)
    return _scrubber_of(entry).file_text(entry.source.name, text)


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    # Complete lines only: a part of a name at the cut would stay in the view.
    head = text[: limit // 2]
    tail = text[-(limit // 2) :]
    head = head[: head.rfind("\n") + 1]
    tail = tail[tail.find("\n") + 1 :] if "\n" in tail else ""
    left = len(text) - len(head) - len(tail)
    return f"{head}\n[... {left} characters are not in this view ...]\n\n{tail}"


def write(
    entries: Sequence[ReportEntry],
    target: Path,
    *,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Write the zip and return its path. The zip gets a temporary name in the same folder
    first: ``target`` is never a part of a zip. ``progress(done, total)`` counts the entries.

    A file that cannot be read any more gives a line in ``problems.txt`` of the zip.
    ``OSError`` if the zip itself cannot be written."""
    target = Path(target)
    todo = [e for e in entries if e.included]
    temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    stamp = datetime.now(UTC).timetuple()[:6]
    problems: list[str] = []

    def add(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
        info = zipfile.ZipInfo(name, stamp)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        archive.writestr(info, data)

    try:
        with zipfile.ZipFile(temporary, "x", zipfile.ZIP_DEFLATED) as archive:
            for done, entry in enumerate(todo):
                if progress is not None:
                    progress(done, len(todo))
                try:
                    data = entry_bytes(entry)
                except OSError as exc:
                    problems.append(f"{entry.name}: {_error_note(exc)}")
                    continue
                add(archive, entry.name, data)
            if problems:
                add(archive, PROBLEMS_TXT, _encode("\n".join(problems) + "\n"))
        rename_with_retry(temporary, target, replace=True, budget_s=2.0)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise
    if progress is not None:
        progress(len(todo), len(todo))
    return target
