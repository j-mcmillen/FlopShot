"""Hand-made sessions with faults for the tests of the triage report (issue #420), on top of
``dataset_rig``. ``good_shot`` writes a record without a fault. Each other function puts one
fault into a record of the test session."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import dataset_rig as rig
import numpy as np
from helpers import EXAMPLE

from flopshot.core.checks import FrameInput, check_ball_seen

PAYLOAD = EXAMPLE / "records" / "0001_shot"

#: The keys of the ball values that most of the quality flags have (vision-design.md 10.1).
BALL_KEYS = ["ball_speed_mps", "vla_deg", "hla_deg"]


def edit_json(path: Path, change: Callable[[dict[str, Any]], object]) -> None:
    data = json.loads(path.read_text("utf-8"))
    change(data)
    rig.write_json(path, data)


def flag(
    name: str, keys: list[str] | None = None, *, value: Any = None, text: str | None = None
) -> dict[str, Any]:
    return {
        "name": name,
        "keys": BALL_KEYS if keys is None else keys,
        "value": value,
        "text": f"The text of {name}." if text is None else text,
    }


def quality(*flags: dict[str, Any]) -> dict[str, Any]:
    """The object ``quality`` of a result with these flags; each known flag is examined."""
    known = rig.ANALYSIS_JSON["quality"]["examined"]
    more = [f["name"] for f in flags if f["name"] not in known]
    return {"examined": [*known, *more], "flags": list(flags)}


def estimated(*keys: str) -> dict[str, Any]:
    """The value objects of these keys with the status "estimated"."""
    values = {"ball_speed_mps": 52.3, "vla_deg": 17.8, "hla_deg": -1.6}
    return {k: rig.value_object(values[k], "estimated", 0.5) for k in keys}


def camera_facts(a: int, b: int) -> dict[str, Any]:
    """The object ``cameras`` of a result, with the number of ball images of each camera."""
    return {
        cam: {"frames": [0], "ball_images": n, "club_images": 1, "text": f"{n} images."}
        for cam, n in (("a", a), ("b", b))
    }


def good_shot(session: Path, number: int = 1, *, analysis: bool = True, **shot: Any) -> Path:
    """A record with its payload files and (default) an analysis result without a flag."""
    record = rig.add_shot(session, number, payload=True, **shot)
    if analysis:
        rig.add_analysis(record, quality=quality())
    return record


def shot_with_result(session: Path, number: int = 1, **changes: Any) -> Path:
    """A good capture with an analysis result with these changes (``dataset_rig``)."""
    record = good_shot(session, number, analysis=False)
    add_result(record, **changes)
    return record


def missed_with_data(session: Path, number: int = 1) -> Path:
    """A missed-shot record with its files ``radar.npy`` and ``detector.npy``."""
    record = rig.add_missed(session, number)
    np.save(record / "radar.npy", np.zeros((480, 2), "<i4"))
    np.save(record / "detector.npy", np.zeros(2, "<f4"))

    def change(data: dict[str, Any]) -> None:
        data["radar"].update(status="ok", file="radar.npy", fs=48000, first_us=0, n=480)
        data["detector"].update(file="detector.npy", block_us=5000, first_us=0, n=2)
        data["status"] = "ok"

    edit_json(record / "missed.json", change)
    return record


def add_result(record: Path, run: int = 1, **changes: Any) -> Path:
    """``dataset_rig.add_analysis`` without a flag, and in agreement with the format: a failed
    result has no differences to the radar (shot record format, section 12.7)."""
    changes.setdefault("quality", quality())
    if changes.get("result") == "failed":
        none = {"radar_ball_difference": None, "radar_club_difference": None}
        changes.setdefault("comparison", none)
    return rig.add_analysis(record, run, **changes)


def set_check_text(record: Path, name: str, text: str, value: Any = None) -> None:
    def change(data: dict[str, Any]) -> None:
        for r in data["checks"]["results"]:
            if r["name"] == name:
                r.update(text=text, value=value)

    edit_json(record / "shot.json", change)


def lose_controller_record(record: Path) -> None:
    """The ``shot`` record of the controller is lost (capture app design, section 7.2)."""

    def change(data: dict[str, Any]) -> None:
        data.update(controller_record=None, trigger=None)
        data["radar"]["status"] = "incomplete"
        lost = ("flash_count", "flashes_in_exposure", "radar_data", "impact_time")
        data["checks"] = rig.checks_json((*lost, "detection_before_impact"))

    edit_json(record / "shot.json", change)


def lose_frame(record: Path, cam: str) -> None:
    """The camera gave no frame: no file, no frame data."""

    def change(data: dict[str, Any]) -> None:
        frame = data["cameras"][cam]["frames"][0]
        frame.update(status="missing", file=None, width=None, height=None)
        data["cameras"][cam]["status"] = "missing"
        data["checks"] = rig.checks_json((f"frame_{cam}", f"ball_seen_{cam}"))

    edit_json(record / "shot.json", change)
    (record / f"cam_{cam}_0.png").unlink()


def write_image(record: Path, cam: str, level: int | np.ndarray) -> None:
    """Replace the image of a camera with ``level``: one grey level, or an image."""
    image = np.full((800, 1280), level, np.uint8) if isinstance(level, int) else level
    ok, png = cv2.imencode(".png", image)
    assert ok
    (record / f"cam_{cam}_0.png").write_bytes(png.tobytes())


def dark_noise() -> np.ndarray:
    """A view with nothing lit: only the noise of the sensor."""
    noise = np.random.default_rng(0).normal(6, 1.5, (800, 1280))
    return np.clip(noise, 0, 255).astype(np.uint8)


def lit_mat() -> np.ndarray:
    """A view with light and without a ball: the strobe lights a part of the mat."""
    image = dark_noise()
    image[500:760, 200:1100] += 110
    return image


def set_checks(record: Path) -> None:
    """The ball checks of the core (``checks.check_ball_seen``) on the images of the record."""

    def change(data: dict[str, Any]) -> None:
        for k, r in enumerate(data["checks"]["results"]):
            if r["name"].startswith("ball_seen_"):
                cam = r["name"][-1]
                frame = FrameInput("ok", (record / f"cam_{cam}_0.png").read_bytes())
                data["checks"]["results"][k] = dict(check_ball_seen(cam, [frame]))

    edit_json(record / "shot.json", change)


def contents(folder: Path) -> dict[str, bytes | None]:
    """Each path below ``folder`` with its bytes (None: a folder)."""
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() if p.is_file() else None
        for p in sorted(folder.rglob("*"))
    }


def copy_example(root: Path) -> Path:
    """A copy of the example session of the documents."""
    return Path(shutil.copytree(EXAMPLE, root / EXAMPLE.name))
