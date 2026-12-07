"""Durable and atomic file operations (shot record format, section 3).

- ``write_bytes_durable``: write, flush and fsync one file.
- ``write_json_atomic``: write a temporary file in the same folder, fsync it, then replace the
  old file with ``os.replace``. A stop or a power failure leaves the old or the new file.
- ``fsync_dir``: make a rename or a new file in a folder durable. Windows cannot open a folder
  for fsync from Python; NTFS journals the folder data, so this is a no-op there.
- ``rename_with_retry``: Windows refuses a rename while another program (an antivirus or the
  search indexer) has a file open for a short time. Retry a few times before failing.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

RENAME_TRIES = 8
"""Tries for a rename on Windows (sharing violation), with RENAME_WAIT_S doubled each time."""
RENAME_WAIT_S = 0.02


def json_default(obj: object) -> Any:
    """Convert numpy values that the core can give (np.int64, np.float32, arrays)."""
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    raise TypeError(f"not JSON serialisable: {type(obj).__name__}")


def json_text(obj: object) -> str:
    """The JSON style of the format files: indent 1, UTF-8 text, a line end at the end."""
    text = json.dumps(obj, indent=1, ensure_ascii=False, allow_nan=False, default=json_default)
    return text + "\n"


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


def rename_with_retry(src: Path, dst: Path, *, replace: bool = False) -> None:
    """``os.rename`` (or ``os.replace``), retried on PermissionError (Windows sharing)."""
    op = os.replace if replace else os.rename
    wait = RENAME_WAIT_S
    for attempt in range(RENAME_TRIES):
        try:
            op(src, dst)
            return
        except PermissionError:
            if attempt == RENAME_TRIES - 1:
                raise
            time.sleep(wait)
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
