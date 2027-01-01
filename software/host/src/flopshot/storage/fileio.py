"""Durable and atomic file operations (shot record format, section 3).

- ``write_bytes_durable``: write, flush and fsync one file.
- ``write_bytes_atomic`` / ``write_json_atomic``: write a temporary file in the same folder,
  fsync it, then replace the old file with ``os.replace``. A stop or a power failure leaves
  the old or the new file.
- ``read_format_json`` / ``check_format``: read a JSON file and check its ``format`` and its
  ``format_version``. Each reader gives its error type and its texts (``FormatTexts``).
- ``fsync_dir``: make a rename or a new file in a folder durable. Windows cannot open a folder
  for fsync from Python; NTFS journals the folder data, so this is a no-op there.
- ``rename_with_retry``: Windows refuses a rename while another program (an antivirus or the
  search indexer) has a file of the folder open. Retry with a capped backoff for about 20 s
  (``RENAME_BUDGET_S``), or for the time that the caller gives. The storage writer thread gives
  0.2 s for the folder of a record (``RENAME_FIRST_BUDGET_S``): the next shots wait for it.
- ``json_text`` / ``json_line``: the JSON of the format files and of events.jsonl. A number
  that is not finite (NaN, infinity) becomes ``null``; JSON has no value for it.
"""

from __future__ import annotations

import codecs
import json
import math
import os
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

RENAME_FIRST_WAIT_S = 0.05
"""The first wait after a refused rename. Each next wait is two times longer, up to the cap."""
RENAME_MAX_WAIT_S = 0.5
"""The longest wait between two tries of a rename."""
RENAME_BUDGET_S = 20.0
"""The total wait of ``rename_with_retry`` before it gives up (Windows antivirus locks)."""
RENAME_FIRST_BUDGET_S = 0.2
"""The total wait of the storage writer thread for the rename of a record folder, before the
record goes to its "rename pending" list (issue #433). The next shots wait for this time."""


def error_cause(exc: BaseException, *, with_name: bool = False) -> str:
    """The type and the text of an error for a message or an event, without the full paths that
    ``str(exc)`` of an ``OSError`` has: a path can show a user folder, and a user can share a
    session folder (issue #483). ``with_name``: add the name of the file or folder (without its
    path), for a message that does not tell it."""
    if not isinstance(exc, OSError) or exc.strerror is None:
        return f"{type(exc).__name__}: {exc}"
    winerror = getattr(exc, "winerror", None)  # only on Windows
    code = f"Errno {exc.errno}" if winerror is None else f"WinError {winerror}"
    text = f"{type(exc).__name__}: [{code}] {exc.strerror}"
    if with_name and isinstance(exc.filename, str | os.PathLike):
        text += f": {Path(exc.filename).name}"
    return text


def json_default(obj: object) -> Any:
    """Convert numpy values that the core can give (np.int64, np.float32, arrays)."""
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return json_safe(float(obj))
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return json_safe(obj.tolist())
    raise TypeError(f"not JSON serialisable: {type(obj).__name__}")


def _lenient_default(obj: object) -> Any:
    """``json_default``, and the text of any other object (last resort of the writer)."""
    try:
        return json_default(obj)
    except TypeError:
        return str(obj)


def json_safe(obj: Any) -> Any:
    """A copy of ``obj`` with each float that is not finite changed to None.

    Goes into dicts, lists and tuples; numpy floats and arrays are converted on the way.
    Other values are returned as they are.
    """
    if isinstance(obj, float | np.floating):
        value = float(obj)
        return value if math.isfinite(value) else None
    if isinstance(obj, Mapping):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [json_safe(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return json_safe(obj.tolist())
    return obj


def _dumps(obj: object, indent: int | None, lenient: bool) -> str:
    default: Callable[[Any], Any] = _lenient_default if lenient else json_default
    return json.dumps(
        json_safe(obj), indent=indent, ensure_ascii=False, allow_nan=False, default=default
    )


def json_text(obj: object, *, lenient: bool = False) -> str:
    """The JSON style of the format files: indent 1, UTF-8 text, a line end at the end.

    Not finite floats become null. ``lenient``: write the text of an object that JSON cannot
    show (instead of ``TypeError``); the storage writer uses it so as not to lose a record.
    """
    return _dumps(obj, 1, lenient) + "\n"


def json_line(obj: object) -> str:
    """One line of JSON (events.jsonl), without the line end. Not finite floats become null."""
    return _dumps(obj, None, False)


def write_bytes_durable(path: Path, data: bytes) -> None:
    with Path(path).open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def write_text_durable(path: Path, text: str) -> None:
    write_bytes_durable(path, text.encode("utf-8"))


def fsync_dir(path: Path) -> None:
    """fsync a folder where the operating system permits it (not on Windows)."""
    if os.name == "nt":
        return
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def rename_with_retry(
    src: Path, dst: Path, *, replace: bool = False, budget_s: float | None = None
) -> None:
    """``os.rename`` (or ``os.replace``), retried on PermissionError (Windows sharing).

    The waits are ``RENAME_FIRST_WAIT_S``, two times longer each time, at most
    ``RENAME_MAX_WAIT_S``, until their sum gets to ``budget_s`` (default
    ``RENAME_BUDGET_S``). Then the last PermissionError is raised. ``budget_s`` 0: one try.
    """
    op = os.replace if replace else os.rename
    budget = RENAME_BUDGET_S if budget_s is None else budget_s
    wait = RENAME_FIRST_WAIT_S
    waited = 0.0
    while True:
        try:
            op(src, dst)
            return
        except PermissionError:
            if waited >= budget:
                raise
            step = min(wait, RENAME_MAX_WAIT_S, budget - waited)
            time.sleep(step)
            waited += step
            wait *= 2


def write_bytes_atomic(path: Path, data: bytes, *, budget_s: float | None = None) -> None:
    """Replace ``path`` with ``data``: temporary file, fsync, os.replace. ``budget_s``: the
    total wait of the rename (``rename_with_retry``)."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        write_bytes_durable(tmp, data)
        rename_with_retry(tmp, path, replace=True, budget_s=budget_s)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    fsync_dir(path.parent)


def write_json_atomic(path: Path, obj: object) -> None:
    """Replace ``path`` with the JSON of ``obj`` (``write_bytes_atomic``)."""
    # The text is made first: an error of the JSON leaves no temporary file.
    write_bytes_atomic(path, json_text(obj).encode("utf-8"))


# ---------------------------------------------------------------- reading


@dataclass(frozen=True, slots=True)
class FormatTexts:
    """The error texts of one reader. ``str.format`` fills in ``{where}`` (the file) and, where
    the text has them, ``{error}``, ``{found}`` and ``{expected}``. ``not_json`` None: the error
    of the JSON module goes to the caller without a change."""

    not_json: str | None = "{where}: not valid JSON: {error}"
    not_object: str = "{where}: not a JSON object"
    bad_format: str = "{where}: format is {found!r}, not {expected!r}"
    bad_version: str = "{where}: format_version {found!r} cannot be read by this version"


def read_format_json(
    path: Path,
    expected: str | None,
    version: int = 1,
    *,
    error: type[Exception] = ValueError,
    texts: FormatTexts = FormatTexts(),
    where: str | None = None,
    detect_encoding: bool = False,
    raw: bytes | None = None,
) -> dict[str, Any]:
    """The JSON object of a file, with the check of ``check_format``.

    ``expected`` None: no check of the format. ``error``: the type of the error for a damaged
    file. An ``OSError`` of the read goes to the caller. ``where``: the name of the file in the
    texts (default: the path). ``detect_encoding``: also accept the other encodings that
    ``json.loads`` finds in the bytes (UTF-8 with a byte order mark, UTF-16, UTF-32). ``raw``: the
    bytes of the file, if the caller has them (only with ``detect_encoding``).
    """
    path = Path(path)
    where = str(path) if where is None else where
    try:
        if detect_encoding:
            data = json.loads(path.read_bytes() if raw is None else raw)
        else:
            data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:  # JSONDecodeError, UnicodeDecodeError
        if texts.not_json is None:
            raise
        raise error(texts.not_json.format(where=where, error=exc)) from exc
    if not isinstance(data, dict):
        raise error(texts.not_object.format(where=where))
    if expected is not None:
        check_format(data, expected, version, error=error, texts=texts, where=where)
    return data


def is_plain_utf8(raw: bytes) -> bool:
    """True if the bytes of a JSON file are UTF-8 without a byte order mark: a reader without
    ``detect_encoding`` can then read them. (UTF-16 and UTF-32 without a mark have NUL bytes.)"""
    if raw.startswith(codecs.BOM_UTF8) or b"\0" in raw:
        return False
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def check_format(
    data: Mapping[str, Any],
    expected: str,
    version: int = 1,
    *,
    where: str,
    error: type[Exception] = ValueError,
    texts: FormatTexts = FormatTexts(),
) -> None:
    """``error`` if ``format`` is not ``expected``, or if ``format_version`` is not a whole
    number from 1 to ``version`` (the last version that the caller can read)."""
    found = data.get("format")
    if found != expected:
        raise error(texts.bad_format.format(where=where, found=found, expected=expected))
    found = data.get("format_version")
    if isinstance(found, bool) or not isinstance(found, int) or not 1 <= found <= version:
        raise error(texts.bad_version.format(where=where, found=found))
