"""Helpers of the dataset tests: data roots made from the example session.

``make_session`` copies the session.json of the example session into a new session folder.
``add_shot`` and ``add_missed`` write records with the JSON of the example record, changed as
the test needs (no images or radar data unless ``payload``: the index does not read them).
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any

from helpers import EXAMPLE

from flopshot.core.checks import CHECKS, REQUIRED
from flopshot.storage import reference as ref

SHOT_JSON = json.loads((EXAMPLE / "records" / "0001_shot" / "shot.json").read_text("utf-8"))
SESSION_JSON = json.loads((EXAMPLE / "session.json").read_text("utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=1), encoding="utf-8", newline="\n")


def make_session(
    root: Path,
    name: str = "tests",
    stamp: str = "2026-12-20_143005",
    *,
    start_utc: str = "2026-12-20T19:30:05.123456Z",
    end_utc: str | None = "2026-12-20T20:30:05.123456Z",
) -> Path:
    folder = root / f"{stamp}_{name}"
    (folder / "records").mkdir(parents=True)
    data = copy.deepcopy(SESSION_JSON)
    data.update(name=name, start_utc=start_utc, end_utc=end_utc, session_id=f"id-{name}")
    write_json(folder / "session.json", data)
    return folder


def labels_json(
    club: str | None = "7i",
    ball: str | None = "normal",
    player: str | None = "Jordan",
    *,
    note: str = "",
    false_trigger: bool = False,
    bad_capture: bool = False,
    utc: str = "2026-12-20T19:30:35.816767Z",
) -> dict[str, Any]:
    history = [
        {"utc": utc, "field": f, "old": None, "new": v, "source": "capture"}
        for f, v in (("club", club), ("ball", ball), ("player", player))
        if v is not None
    ]
    return {
        "format": "flopshot-labels",
        "format_version": 1,
        "club": club,
        "ball": ball,
        "player": player,
        "reports": {"false_trigger": false_trigger, "bad_capture": bad_capture},
        "note": note,
        "history": history,
    }


def checks_json(failed: tuple[str, ...] = ()) -> dict[str, Any]:
    results = [
        {"name": n, "pass": n not in failed, "required": req, "value": None, "text": ""}
        for n, req in CHECKS
    ]
    ok = all(r["pass"] for r in results if REQUIRED[r["name"]])
    return {"version": 1, "verdict": "pass" if ok else "fail", "results": results}


def add_shot(
    session: Path,
    number: int,
    *,
    trigger: str | None = "radar",
    failed: tuple[str, ...] = (),
    created_utc: str | None = None,
    payload: bool = False,
    **labels: Any,
) -> Path:
    folder = session / "records" / f"{number:04d}_shot"
    folder.mkdir()
    data = copy.deepcopy(SHOT_JSON)
    data["record"] = number
    data["trigger"] = trigger
    if data["controller_record"] is not None:
        data["controller_record"]["trigger"] = trigger
    data["created_utc"] = (
        created_utc or f"2026-12-20T19:{31 + number // 60:02d}:{number % 60:02d}.000000Z"
    )
    data["checks"] = checks_json(failed)
    for cam, check in (("a", "frame_a"), ("b", "frame_b")):
        if check in failed:
            data["cameras"][cam]["status"] = "missing"
    write_json(folder / "shot.json", data)
    write_json(folder / "labels.json", labels_json(**labels))
    if payload:
        src = EXAMPLE / "records" / "0001_shot"
        for name in ("cam_a_0.png", "cam_b_0.png", "radar.npy", "link.txt"):
            shutil.copy2(src / name, folder / name)
    return folder


def add_missed(
    session: Path, number: int, *, created_utc: str | None = None, **labels: Any
) -> Path:
    folder = session / "records" / f"{number:04d}_missed"
    folder.mkdir()
    data = {
        "format": "flopshot-record",
        "format_version": 1,
        "kind": "missed",
        "record": number,
        "session_id": "id",
        "created_utc": created_utc
        or f"2026-12-20T19:{31 + number // 60:02d}:{number % 60:02d}.000000Z",
        "app": {"version": "0.1.0", "commit": None},
        "controller": {"fw": "0.4.0", "proto": 2, "boot": 1, "boot_id": 1, "shot_id": None},
        "clock": None,
        "press_utc": "2026-12-20T19:31:00.000000Z",
        "dump_record": None,
        "dump_end": None,
        "radar": {
            "status": "none",
            "file": None,
            "fs": None,
            "first_us": None,
            "n": None,
            "missing": None,
            "chunks_expected": None,
            "chunks_received": None,
        },
        "detector": {"file": None, "block_us": None, "first_us": None, "n": None},
        "status": "failed",
    }
    write_json(folder / "missed.json", data)
    write_json(folder / "labels.json", labels_json(**labels))
    return folder


def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    """Each file below ``root`` with its size and modification time (to prove no write)."""
    return {
        str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


ANALYSIS_JSON = json.loads((EXAMPLE / "records" / "0001_shot" / "analysis.json").read_text("utf-8"))
SHOT_KEYS = tuple(ANALYSIS_JSON["shot"])


def value_object(
    value: float | None,
    status: str = "measured",
    confidence: float | None = 1.0,
    method: str | None = "stereo",
) -> dict[str, Any]:
    """A value object of the analysis result (shot record format, section 12.4)."""
    if value is None or status == "none":
        return {"value": None, "uncertainty": None, "status": "none", "confidence": None} | {
            "method": None
        }
    return {
        "value": value,
        "uncertainty": 0.1,
        "status": status,
        "confidence": confidence,
        "method": method,
    }


def analysis_json(
    number: int,
    run: int = 1,
    *,
    result: str = "ok",
    shot: dict[str, Any] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """The JSON object of an analysis result: the example result with these changes. ``shot``:
    key -> value object (``value_object``), for the keys that change. ``result`` "failed":
    each value has the status "none"."""
    data = copy.deepcopy(ANALYSIS_JSON)
    data.pop("_example", None)
    data.update(record=number, run=run, result=result)
    if result == "failed":
        data["shot"] = {k: value_object(None) for k in SHOT_KEYS}
        data["cameras_used"] = []
        data["error"] = "No moving ball image."
    data["shot"].update(shot or {})
    data.update(fields)
    return data


def add_analysis(record: Path, run: int = 1, **changes: Any) -> Path:
    """Write ``analysis.json`` (run 1) or ``analysis_<run>.json`` into a shot record folder,
    as the analysis does: a new file, never a change of a file. Returns the path."""
    number = int(record.name.split("_")[0])
    path = record / ("analysis.json" if run == 1 else f"analysis_{run}.json")
    assert not path.exists()
    write_json(path, analysis_json(number, run, **changes))
    return path


#: The changes of ``analysis_json`` for a result from one camera only (section 12.8; the
#: values of the second example of section 12.11).
ONE_CAMERA_RESULT: dict[str, Any] = {
    "result": "partial",
    "cameras_used": ["a"],
    "shot": {
        "ball_speed_mps": value_object(51.7, "estimated", 0.58, "radius"),
        "vla_deg": value_object(18.4, "estimated", 0.65, "radius"),
        "hla_deg": value_object(2.9, "estimated", 0.49, "radius"),
        "club_speed_mps": value_object(37.6, "estimated", 0.54, "ball_depth"),
        "spin_rate_rpm": value_object(7300, "estimated", 0.65, "model"),
    },
    "quality": {
        "examined": ["one_camera", "club_overlap"],
        "flags": [
            {
                "name": "one_camera",
                "keys": ["ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps"],
                "value": "a",
                "text": "Only camera A gave the ball positions. The horizontal launch angle "
                "is not measured.",
            },
            {
                "name": "club_overlap",
                "keys": ["ball_speed_mps", "vla_deg"],
                "value": 2,
                "text": "The club head covers the ball in camera B.",
            },
        ],
    },
}


REFERENCE_UTC = "2026-12-27T15:04:05.000000Z"


def add_reference(
    record: Path,
    ball: str | None = "rpt",
    *,
    reading: str = ref.VALUES,
    source: str = "manual",
    kinds: dict[str, str] | None = None,
    device: ref.Device = ref.Device("Rapsodo MLM2PRO"),
    **values: Any,
) -> Path:
    """Write reference.json of a record with the storage code. MADE values, not from a device.
    ``values``: field key -> number, text or ``(number, side letter)``, in the first unit of the
    field. ``kinds``: field key -> kind (else the default kind for ``ball``). Returns the path."""
    current = ref.read_reference(record).reference
    common: dict[str, Any] = {"utc": REFERENCE_UTC, "source": source, "device": device}
    if reading == ref.NO_READING:
        command = ref.set_no_reading(current, ball=ball, **common)
    else:
        made = {}
        for key, value in values.items():
            number, side = value if isinstance(value, tuple) else (value, None)
            unit = (ref.UNITS[ref.FIELDS[key].group] or (None,))[0]
            kind = (kinds or {}).get(key) or ref.default_kind(key, ball)
            made[key] = ref.ReferenceValue(number, unit, kind, side)
        command = ref.set_values(current, made, ball=ball, **common)
    ref.write_command(record, command)
    return record / ref.REFERENCE_FILE
