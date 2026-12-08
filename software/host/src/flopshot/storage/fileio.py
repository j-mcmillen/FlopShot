"""Durable and atomic file operations (shot record format, section 3).

- ``write_bytes_durable``: write, flush and fsync one file.
- ``write_json_atomic``: write a temporary file in the same folder, fsync it, then replace the
  old file with ``os.replace``. A stop or a power failure leaves the old or the new file.
- ``fsync_dir``: make a rename or a new file in a folder durable. Windows cannot open a folder
  for fsync from Python; NTFS journals the folder data, so this is a no-op there.
- ``rename_with_retry``: Windows refuses a rename while another program (an antivirus or the
  search indexer) has a file of the folder open. Retry with a capped backoff for about 20 s.
- ``json_text`` / ``json_line``: the JSON of the format files and of events.jsonl. A number
  that is not finite (NaN, infinity) becomes ``null``; JSON has no value for it.
"""

from __future__ import annotations

import json
import math
import os
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import numpy as np

RENAME_FIRST_WAIT_S = 0.05
"""The first wait after a refused rename. Each next wait is two times longer, up to the cap."""
RENAME_MAX_WAIT_S = 0.5
"""The longest wait between two tries of a rename."""
RENAME_BUDGET_S = 20.0
"""The total wait of ``rename_with_retry`` before it gives up (Windows antivirus locks)."""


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


def write_json_atomic(path: Path, obj: object) -> None:
    """Replace ``path`` with the JSON of ``obj``: temporary file, fsync, os.replace."""
    path = Path(path)
    text = json_text(obj)  # serialise first: an error leaves no temporary file
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        write_text_durable(tmp, text)
        rename_with_retry(tmp, path, replace=True)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    fsync_dir(path.parent)
