"""The inputs of the replay tool of the radar bench (issue #413).

An input is a radar bench set, one ``.npy`` file, a shot record folder, a missed-shot record
folder (the dump of the last seconds) or a session folder. ``load`` gives the samples of each
case or record, one after the other.

The records are read with ``flopshot.storage``. No code here reads ``truth.json``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.radarbench.format import (
    FS_HZ,
    SET_FILE,
    BenchCase,
    BenchSetError,
    check_samples,
    read_samples,
    read_set,
)
from flopshot.storage import names
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import MissedRecord, ShotRecord
from flopshot.storage.reader import FormatError, list_records, read_record

#: The radar data from the start of a flash to this time after its end is not used
#: (hardware-interface.md, section 6; ``BLANK_AFTER_FLASH_US`` of the firmware).
BLANK_AFTER_FLASH_US = 1500.0


class InputError(ValueError):
    """An input that the tool cannot read."""


@dataclass(frozen=True, slots=True)
class ReplayInput:
    """The samples of one case or record, with its times.

    ``reference_us``: the time to compare the detections with: the impact of a case, the
    microphone time or the trigger time of a record. ``reference`` tells which one it is.
    ``case`` is the truth of a case of a set.
    """

    name: str
    samples: np.ndarray
    first_us: float = 0.0
    blank_us: tuple[tuple[float, float], ...] = ()
    reference_us: float | None = None
    reference: str = ""
    case: BenchCase | None = None


def load(path: Path, message: Callable[[str], None]) -> Iterator[ReplayInput]:
    """The inputs of a path. ``message`` gets a text for each record that is skipped and for
    each limit of the data. ``InputError``: the path itself is not an input."""
    path = Path(path)
    if path.is_file():
        if path.suffix != ".npy":
            raise InputError(f"{path.name} is not a .npy file")
        try:
            samples = read_samples(path)
        except BenchSetError as exc:
            raise InputError(str(exc)) from exc
        yield ReplayInput(path.stem, samples)
        return
    if not path.is_dir():
        raise InputError(f"{path.name} was not found")
    if (path / SET_FILE).is_file():
        yield from _load_set(path)
        return
    # resolve(): the name of the folder is a part of the record format, also for "."
    if names.parse_record_folder(path.resolve().name) is not None:
        try:
            item = _load_record(path.resolve(), message)
        except (FormatError, OSError) as exc:
            raise InputError(f"the record {path.name} cannot be read: {exc}") from exc
        if item is not None:
            yield item
        return
    if (path / names.SESSION_JSON).is_file() or (path / names.RECORDS_DIR).is_dir():
        for ref in list_records(path):
            try:
                item = _load_record(ref.path, message)
            except (FormatError, OSError) as exc:
                message(f"{ref.path.name}: skipped, the record cannot be read: {exc}")
                continue
            if item is not None:
                yield item
        return
    raise InputError(
        f"{path.name} is not a radar bench set, a .npy file, a record folder or a session folder"
    )


def _load_set(path: Path) -> Iterator[ReplayInput]:
    try:
        bench = read_set(path)
        for case in bench.cases:
            yield ReplayInput(
                case.name,
                bench.samples(case),
                case.first_us,
                case.blank_us,
                case.impact_us,
                "impact" if case.impact_us is not None else "",
                case,
            )
    except (OSError, ValueError) as exc:
        raise InputError(f"the set {path.name} cannot be read: {exc}") from exc


def _load_record(folder: Path, message: Callable[[str], None]) -> ReplayInput | None:
    record = read_record(folder)
    radar = record.radar
    name = folder.name
    if radar.samples is None or radar.samples.shape[0] == 0:
        message(f"{name}: skipped, the record has no radar data")
        return None
    if radar.fs != FS_HZ or radar.first_us is None:
        message(f"{name}: skipped, the sample rate is not {FS_HZ} Hz or the time is not known")
        return None
    try:
        samples = check_samples(np.asarray(radar.samples, dtype=np.int32))
    except BenchSetError as exc:
        message(f"{name}: skipped, {exc}")
        return None
    if radar.status != "ok" or radar.missing:
        message(
            f"{name}: some radar samples are lost (they are 0 in the data): "
            "the values near them are not correct"
        )
    if isinstance(record, MissedRecord):
        reference_us, reference = _dump_reference(record)
        blank: tuple[tuple[float, float], ...] = ()
        if (record.dump_record or {}).get("shots"):
            message(
                f"{name}: shots started in the time of the dump. The dump does not have the "
                "times of their flashes: the tool ignores no data near them"
            )
    else:
        reference_us, reference = _shot_reference(record)
        blank = flash_blanks(record.controller_record or {})
    return ReplayInput(name, samples, float(radar.first_us), blank, reference_us, reference)


def _number(value: Any) -> float | None:
    is_number = isinstance(value, int | float) and not isinstance(value, bool)
    return float(value) if is_number else None


def flash_blanks(controller_record: Mapping[str, Any]) -> tuple[tuple[float, float], ...]:
    """The interval of each flash of a shot, also of each club flash (controller link 13), in the
    order of the times: from its start to 1.5 ms after its end."""
    width = _number((controller_record.get(FLASH_KEY) or {}).get("width_us")) or 0.0
    keys = ("club_flash_us", "flash_us")
    times = [_number(t) for key in keys for t in controller_record.get(key) or ()]
    known = sorted(t for t in times if t is not None)
    return tuple((t, t + width + BLANK_AFTER_FLASH_US) for t in known)


def _shot_reference(record: ShotRecord) -> tuple[float | None, str]:
    data = record.controller_record or {}
    for key, text in (("mic_us", "microphone"), ("trigger_us", "trigger")):
        value = _number(data.get(key))
        if value is not None:
            return value, text
    return None, ""


def _dump_reference(record: MissedRecord) -> tuple[float | None, str]:
    """The last microphone event of the dump: the user pushes the key after the missed shot."""
    times = [_number(t) for t in (record.dump_record or {}).get("mic_us") or ()]
    known = [t for t in times if t is not None]
    return (max(known), "last microphone event") if known else (None, "")
