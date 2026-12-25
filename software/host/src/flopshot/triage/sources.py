"""What ``records`` and ``thumbs`` both use for the files of a record (issue #420): the image of
a frame, and a text of a file without the paths in it.

- ``frame_image`` is the only place where the triage opens a frame file. It refuses the name
  ``truth.json`` (each case, also through a link) before the file is opened: ``shot.json`` gives
  the name, and a damaged or hand-made ``shot.json`` can have each text there.
- ``no_path``: a report has no path of a user folder. Each text of a file and each text of an
  exception that the report shows goes through it.
"""

from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from flopshot.core.ballfind import decode_image
from flopshot.storage import names
from flopshot.storage.model import FrameRecord
from flopshot.storage.reader import FormatError, load_frame_image

# ---------------------------------------------------------------- the image of a frame

#: The reasons of ``frame_image``.
MISSING = "The image file is missing."
NOT_AN_IMAGE = "The file is not an image."
NOT_GREY = "The file is not an 8-bit grey image."
NOT_PERMITTED = "The name of the image file is not permitted."


def is_truth_file(record_dir: Path, file: str) -> bool:
    """The frame file is ``truth.json``, by its name or by the name of the file that it links
    to. No file is opened. Windows ignores the case, and points and spaces at the end."""
    path = Path(record_dir) / file
    try:
        target = path.resolve().name
    except (OSError, ValueError):
        target = ""
    return any(n.rstrip(". ").lower() == names.TRUTH_JSON for n in (file, target))


def frame_image(record_dir: Path, frame: FrameRecord) -> tuple[np.ndarray | None, str]:
    """The grey image, or ``None`` and the reason. The reason has no path of a folder."""
    if frame.file is None:
        return None, MISSING
    if not isinstance(frame.file, str) or is_truth_file(record_dir, frame.file):
        return None, NOT_PERMITTED
    try:
        payload = load_frame_image(record_dir, frame)
    except FileNotFoundError:
        return None, MISSING
    except OSError as exc:
        return None, f"The image file cannot be read ({type(exc).__name__})."
    except FormatError:
        return None, _format_problem(Path(record_dir) / frame.file)
    if payload is None:
        return None, NOT_PERMITTED
    try:
        image = decode_image(payload)
    except cv2.error:
        image = None
    return (None, NOT_AN_IMAGE) if image is None else (image, "")


def _format_problem(path: Path) -> str:
    """Why the reader refused the file: it is not an image, or it is another type of image."""
    try:
        image = decode_image(path.read_bytes())
    except (OSError, cv2.error):
        image = None
    return NOT_AN_IMAGE if image is None else NOT_GREY


# ---------------------------------------------------------------- a text without a path

#: The start of a full path: a drive, ``file://``, a home folder (``~``), or separators before a
#: name. Not a separator between words or numbers ("1/2", "m/s", "3 / 4") and not a web address.
_START = (
    r"(?:(?<![\w])[A-Za-z]:[\\/]+"
    r"|(?<![\w])file:[\\/]+"
    r"|(?<![\w./\\~])~(?:[^\W\d][\w.-]*)?[\\/]+"
    r"|(?<![\w.:/\\~)])[\\/]+(?=[^\W\d]|[_.])"
    r"|(?<=:)[\\/](?=[^\W\d]|[_.]))"
)
#: One word of a folder name. A file name with an ending before a space ends the path, as a colon,
#: a comma or a semicolon before a space.
_WORD = r"""(?:(?!\.\w{1,8}\s)[^\s\\/*?"'<>|:,;]|[:,;'](?!\s))+"""
#: A folder name has three words at most ("Jordan Smith"): more words are a text.
_FOLDER = rf"{_WORD}(?: {_WORD}){{0,2}}[\\/]+"
_LAST = r"""[^\s\\/*?"'<>|:,;()]*"""
#: In quotes the end of the path is known, also with spaces in its last name.
_PATH = re.compile(
    rf"""'(?P<single>{_START}[^'\r\n]*)'|"(?P<double>{_START}[^"\r\n]*)\""""
    rf"""|(?P<plain>{_START}(?:{_FOLDER})*{_LAST})"""
)
_SEPARATORS = re.compile(r"[\\/]+")
_FILE_NAME = re.compile(r"[^.].*\.\w{1,8}")
#: The folders of the users: the name directly in them is the name of a user, not of a file.
_HOMES = frozenset({"home", "users"})
#: The text in the place of a path without a file name.
PATH_TEXT = "(path)"


def _short(path: str) -> str:
    """The file name of a full path, or ``PATH_TEXT`` if its last name is not a file name."""
    parts = _SEPARATORS.split(path)
    last = parts[-1]
    in_home = len(parts) > 1 and parts[-2].lower() in _HOMES
    return last if _FILE_NAME.fullmatch(last) and not in_home else PATH_TEXT


def no_path(text: str) -> str:
    """The text with only the file name of each full path (Windows or POSIX).

    A path that ends with a folder becomes ``PATH_TEXT``: its last name can be the name of a
    user. One separator and one name ("/s") is not a path. A path that is not full ("a/b.png")
    stays: it cannot be told apart from "1/2/3" or "km/h". Limit: a folder name with a space at
    the end of a path that has no quotes keeps its second word."""

    def replace(match: re.Match[str]) -> str:
        found = match[0]
        for quote, group in (("'", "single"), ('"', "double")):
            if match[group] is not None:
                return quote + _short(match[group]) + quote
        path = found.rstrip(".")
        names_ = [p for p in _SEPARATORS.split(path) if p]
        if found[0] in "\\/" and len(names_) < 2:
            return found
        return _short(path) + found[len(path) :]

    return _PATH.sub(replace, text)


__all__ = ["PATH_TEXT", "frame_image", "is_truth_file", "no_path"]
