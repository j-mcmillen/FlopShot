"""The pictures of the calibration: pairs from two free-running cameras, and the picture folder
(task V3-T1, issue #75; software/docs/calibration.md sections 4 and 5).

**Camera mode.** The cameras run in stream mode with the default format of the camera layer:
YUY2, 1280 x 800, 10 frames each second (``OpenCvConfig``). YUY2 is not compressed: the
corners have no JPEG artefacts, and the calibration needs the best corner positions. MJPG
gives 120 frames each second, but the board is still for each picture: the frame rate is not
necessary. The camera layer turns the frames by the rotation of each camera (0 or 180): the
folder records it, and the calibration belongs to that rotation.

**Pairs without a trigger.** The two cameras run free: their frames are not taken at the same
time (up to one frame period apart, 0.1 s). A pair is correct only if the board did not move
between the two frames. ``CaptureSession`` takes a pair when, in each camera that sees the
board, the corners of the last two frames are at the same positions (median movement at most
``still_px``), and the two frames are at most ``max_skew_s`` apart. After a pair, it takes the
next pair only after the board moved (``move_px``) and when the guidance does not find it a
copy of an earlier picture (``flopshot.calibration.guidance.check_picture``).

**The folder.** ``<name>_a.png`` and ``<name>_b.png`` for each picture (8-bit grey PNG, the
frames as the camera layer gave them, after the rotation); the capture command uses the names
``pair_0001``, ``pair_0002`` and so on. A picture that only one camera has is one file. The
file ``capture.json`` records the board, the rotation, the optics state, the camera settings
and the time of each frame. The ``solve`` command reads such a folder; it also reads a folder
of pictures from another program if the file names follow the rule.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.detect import DEFAULT_DETECT, Detection, DetectSettings, detect_board
from flopshot.calibration.guidance import (
    DEFAULT_GUIDANCE,
    Guidance,
    GuidanceSettings,
    PictureCheck,
    check_picture,
    guidance,
)
from flopshot.calibration.result import CAMERAS, Optics
from flopshot.calibration.solve import DEFAULT_SETTINGS, CalibrationSettings, Picture

CAPTURE_FILE = "capture.json"
CAPTURE_FORMAT = "flopshot-calibration-pictures"
CAPTURE_FORMAT_VERSION = 1
#: ``<name>_a.png`` or ``<name>_b.png`` (also .jpg, .jpeg, .bmp, .tif, .tiff).
FILE_PATTERN = re.compile(r"^(?P<name>.+)_(?P<cam>[ab])\.(png|jpe?g|bmp|tiff?)$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class CaptureSettings:
    """The rules of the pair capture (first values; software/docs/calibration.md section 5)."""

    #: The board is still when the median movement of its corners between two frames of a
    #: camera is at most this (px). The detection error is about 0.1 px.
    still_px: float = 0.4
    #: The board moved (a new pose) when the median movement is more than this (px), or when it
    #: left the view of a camera.
    move_px: float = 15.0
    #: The largest time between the frames of camera A and camera B of one pair.
    max_skew_s: float = 0.15


DEFAULT_CAPTURE = CaptureSettings()


def frame_image(frame: Any) -> np.ndarray:
    """The 8-bit grey image of a camera frame (``Frame`` or ``RawFrame``)."""
    if frame.encoding == "png-gray8":
        return np.asarray(frame.payload)
    data = np.frombuffer(frame.payload, dtype=np.uint8)
    grey = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if grey is None:
        raise ValueError("the JPEG frame cannot be decoded")
    return grey


def motion_px(previous: Detection, current: Detection) -> float | None:
    """The median movement (px) of the corners that two detections have in common, or None
    when they have fewer than 4 corners in common."""
    common, ia, ib = np.intersect1d(previous.ids, current.ids, return_indices=True)
    if common.size < 4:
        return None
    d = np.linalg.norm(previous.corners_px[ia] - current.corners_px[ib], axis=1)
    return float(np.median(d))


@dataclass(slots=True)
class _CameraTrack:
    sequence: int | None = None
    t_ns: int = 0
    image: np.ndarray | None = None
    detection: Detection | None = None
    still: bool = False
    motion: float | None = None


@dataclass(frozen=True, slots=True)
class CaptureStep:
    """What one call of ``CaptureSession.offer`` did. ``taken``: the new picture, or None.
    ``state``: a short text of each camera (board or not, still or moving)."""

    taken: Picture | None
    check: PictureCheck | None
    guidance: Guidance | None
    state: dict[str, str] = field(default_factory=dict)


class CaptureSession:
    """Takes still pairs from the latest frames of two cameras (module text). No thread and no
    camera: the caller gives the frames (``offer``)."""

    def __init__(
        self,
        board: BoardSpec,
        folder: PictureFolder | None = None,
        *,
        capture: CaptureSettings = DEFAULT_CAPTURE,
        detect: DetectSettings = DEFAULT_DETECT,
        settings: CalibrationSettings = DEFAULT_SETTINGS,
        guide: GuidanceSettings = DEFAULT_GUIDANCE,
    ) -> None:
        self.board = board
        self.folder = folder
        self.capture = capture
        self.detect = detect
        self.settings = settings
        self.guide = guide
        self.pictures: list[Picture] = []
        self.rejected_copies = 0
        self._tracks = {c: _CameraTrack() for c in CAMERAS}
        self._last_taken: dict[str, Detection] | None = None
        self._armed = True
        self.guidance: Guidance = guidance([], board, settings=settings, guide=guide)

    def _update(self, cam: str, frame: Any) -> bool:
        track = self._tracks[cam]
        if frame is None or frame.sequence == track.sequence:
            return False
        image = frame_image(frame)
        det = detect_board(image, self.board, camera=cam, settings=self.detect)
        move = None
        if track.detection is not None and det.count and track.detection.count:
            move = motion_px(track.detection, det)
        both_empty = det.count == 0 and track.detection is not None and track.detection.count == 0
        track.still = both_empty or (move is not None and move <= self.capture.still_px)
        track.motion = move
        track.sequence, track.t_ns, track.image, track.detection = (
            frame.sequence,
            frame.t_ns,
            image,
            det,
        )
        return True

    def _moved_since_taken(self) -> bool:
        if self._last_taken is None:
            return True
        for cam in CAMERAS:
            det = self._tracks[cam].detection
            before = self._last_taken.get(cam)
            if det is None:
                continue
            if before is None:
                if det.accepted:
                    return True
                continue
            if not det.accepted:
                return True
            move = motion_px(before, det)
            if move is None or move > self.capture.move_px:
                return True
        return False

    def offer(self, frames: Mapping[str, Any]) -> CaptureStep:
        """Give the latest frame of each camera (``Frame`` or None). Takes a picture when the
        rules of the module text allow it."""
        changed = [self._update(c, frames.get(c)) for c in CAMERAS]
        state = {c: self._state_text(c) for c in CAMERAS}
        if not any(changed):
            return CaptureStep(None, None, None, state)
        if not self._armed and self._moved_since_taken():
            self._armed = True
        tracks = self._tracks
        if not self._armed or any(t.detection is None for t in tracks.values()):
            return CaptureStep(None, None, None, state)
        if not all(t.still for t in tracks.values()):
            return CaptureStep(None, None, None, state)
        if abs(tracks["a"].t_ns - tracks["b"].t_ns) > self.capture.max_skew_s * 1e9:
            return CaptureStep(None, None, None, state)
        seen = {c: t.detection for c, t in tracks.items() if t.detection and t.detection.accepted}
        if not seen:
            return CaptureStep(None, None, None, state)
        name = f"pair_{len(self.pictures) + 1:04d}"
        dets = {c: _renamed(d, name) for c, d in seen.items()}
        picture = Picture(name, dets)
        check = check_picture(
            picture, self.pictures, self.board, settings=self.settings, guide=self.guide
        )
        self._armed = False
        self._last_taken = dict(seen)  # type: ignore[arg-type]
        if not check.useful:
            self.rejected_copies += 1
            return CaptureStep(None, check, None, state)
        self.pictures.append(picture)
        if self.folder is not None:
            self.folder.write_picture(
                name,
                {c: tracks[c].image for c in seen},  # type: ignore[misc]
                {c: tracks[c].t_ns for c in seen},
            )
        self.guidance = guidance(
            self.pictures, self.board, settings=self.settings, guide=self.guide
        )
        return CaptureStep(picture, check, self.guidance, state)

    def _state_text(self, cam: str) -> str:
        t = self._tracks[cam]
        if t.detection is None:
            return "no frame"
        if t.detection.count == 0:
            return "no board"
        if not t.detection.accepted:
            return t.detection.reason_text
        if t.still:
            return f"{t.detection.count} corners, still"
        if t.motion is None:
            return f"{t.detection.count} corners"
        return f"{t.detection.count} corners, moving {t.motion:.1f} px"


def _renamed(det: Detection, name: str) -> Detection:
    from dataclasses import replace

    return replace(det, name=name)


class PictureFolder:
    """The folder of the pictures (module text)."""

    def __init__(self, path: Path, info: Mapping[str, Any] | None = None) -> None:
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.info: dict[str, Any] = {
            "format": CAPTURE_FORMAT,
            "format_version": CAPTURE_FORMAT_VERSION,
            "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            **dict(info or {}),
            "pictures": [],
        }
        self.save()

    def write_picture(
        self, name: str, images: Mapping[str, np.ndarray], t_ns: Mapping[str, int]
    ) -> None:
        from flopshot.storage.fileio import write_bytes_durable

        files = {}
        for cam, image in sorted(images.items()):
            ok, data = cv2.imencode(".png", np.asarray(image))
            if not ok:
                raise OSError(f"the picture {name} of camera {cam.upper()} cannot be encoded")
            file_name = f"{name}_{cam}.png"
            write_bytes_durable(self.path / file_name, data.tobytes())
            files[cam] = file_name
        self.info["pictures"].append(
            {"name": name, "files": files, "t_ns": {c: int(v) for c, v in t_ns.items()}}
        )
        self.save()

    def save(self) -> None:
        from flopshot.storage.fileio import write_json_atomic

        write_json_atomic(self.path / CAPTURE_FILE, self.info)


def read_capture_info(folder: Path) -> dict[str, Any]:
    """The content of ``capture.json`` of a folder, or an empty dict."""
    path = Path(folder) / CAPTURE_FILE
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != CAPTURE_FORMAT:
        raise ValueError(f"{path} is not a file of the calibration pictures")
    return data


def read_folder(folder: Path) -> list[tuple[str, dict[str, np.ndarray]]]:
    """The pictures of a folder (file names: module text), sorted by name."""
    found: dict[str, dict[str, Path]] = {}
    for path in sorted(Path(folder).iterdir()):
        m = FILE_PATTERN.match(path.name)
        if m is None or not path.is_file():
            continue
        cams = found.setdefault(m.group("name"), {})
        cam = m.group("cam").lower()
        if cam in cams:
            raise ValueError(f"two files for the picture {m.group('name')} of camera {cam}")
        cams[cam] = path
    out = []
    for name in sorted(found):
        images = {}
        for cam, path in sorted(found[name].items()):
            data = np.frombuffer(path.read_bytes(), dtype=np.uint8)
            grey = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
            if grey is None:
                raise ValueError(f"{path.name} is not an image")
            images[cam] = grey
        out.append((name, images))
    return out


def run_capture(
    latest: Mapping[str, Callable[[], Any]],
    session: CaptureSession,
    *,
    max_pictures: int = 40,
    timeout_s: float | None = None,
    stop_when_enough: bool = True,
    poll_s: float = 0.03,
    on_step: Callable[[CaptureStep], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """Give the latest frames to the session until the guidance says enough, the number of
    pictures is reached, the time is over or ``should_stop`` is True. ``latest``: for each
    camera a function that gives its latest frame (``CameraService.latest``). Returns the
    reason of the end: "enough", "count", "time" or "stopped"."""
    start = clock()
    while True:
        step = session.offer({c: f() for c, f in latest.items()})
        if on_step is not None:
            on_step(step)
        if stop_when_enough and session.guidance.enough:
            return "enough"
        if len(session.pictures) >= max_pictures:
            return "count"
        if timeout_s is not None and clock() - start >= timeout_s:
            return "time"
        if should_stop is not None and should_stop():
            return "stopped"
        time.sleep(poll_s)


def capture_info(
    board: BoardSpec,
    rotation: Mapping[str, int],
    optics: Optics,
    cameras: Mapping[str, Mapping[str, Any]] | None = None,
    note: str = "",
) -> dict[str, Any]:
    """The information of ``capture.json`` (without the list of the pictures)."""
    return {
        "board": board.json(),
        "rotation": {c: int(v) for c, v in sorted(rotation.items())},
        "optics": optics.json(),
        "camera_mode": "stream",
        "camera_settings": {c: dict(v) for c, v in sorted((cameras or {}).items())},
        "note": note,
    }


__all__ = [
    "CAPTURE_FILE",
    "DEFAULT_CAPTURE",
    "FILE_PATTERN",
    "CaptureSession",
    "CaptureSettings",
    "CaptureStep",
    "PictureFolder",
    "capture_info",
    "frame_image",
    "motion_px",
    "read_capture_info",
    "read_folder",
    "run_capture",
]
