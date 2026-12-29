"""The tee zones of session.json for one record (shot record format, section 6.1).

Apart from ``storage/tee.py``: the analysis uses it, and ``storage/tee.py`` imports the tee watcher,
which imports the analysis.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CAMERAS = ("a", "b")


def _rotation(value: object) -> int | None:
    known = isinstance(value, int | float) and not isinstance(value, bool) and value in (0, 180)
    return int(value) if known else None  # type: ignore[call-overload]


def zones_for_record(
    tee: Mapping[str, Any], camera_settings: Mapping[str, Mapping[str, Any] | None]
) -> dict[str, Any]:
    """The zones (as in the file) of ``settings.tee_watch`` that fit the images of one record.

    session.json has one zone for each camera, but the rotation of a camera can change in the
    session (issue #556). ``camera_settings``: ``ShotRecord.camera_settings``. A zone that was
    saved with another rotation than that of the record is at the wrong place: it is left out. If
    one of the two rotations is not known, the zone stays."""
    zones, rotations = tee.get("zones"), tee.get("rotations")
    if not isinstance(zones, Mapping):
        return {}
    out: dict[str, Any] = {}
    for camera in CAMERAS:
        if camera not in zones:
            continue
        saved = _rotation(rotations.get(camera)) if isinstance(rotations, Mapping) else None
        settings = camera_settings.get(camera)
        of_record = _rotation(settings.get("rotation")) if isinstance(settings, Mapping) else None
        if saved is None or of_record is None or saved == of_record:
            out[camera] = zones[camera]
    return out
