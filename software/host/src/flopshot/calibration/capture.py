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
board, the corners of the last two new frames are at the same positions (median movement at
most ``still_px``); the time from the first to the second of these two frames is the still
interval of the camera. The still intervals of the two cameras must overlap
(``max(prev_t_a, prev_t_b) <= min(t_a, t_b)``): then there is a time at which the two cameras
both show the board at rest at the place of the pair. Without this rule, a camera that drops
frames or runs at a lower frame rate can give an old position of the board (review finding U3
of pull request #201). A frame with exactly the same pixels as the frame before it is not a
new frame (some camera modes repeat a frame). The two latest frames must also be at most
``max_skew_s`` apart. After a pair, it takes the next pair only after the board moved
(``move_px``) and when the guidance does not find it a copy of an earlier picture
(``flopshot.calibration.guidance.check_picture``).

**The folder.** ``<name>_a.png`` and ``<name>_b.png`` for each picture (8-bit grey PNG, the
frames as the camera layer gave them, after the rotation); the capture command uses the names
``pair_0001``, ``pair_0002`` and so on. A picture that only one camera has is one file. The
file ``capture.json`` records the board, the rotation, the optics state, the camera settings,
the identity of each camera (``devices``) and the time of each frame. The ``solve`` command
reads such a folder; it also reads a folder of pictures from another program if the
file names follow the rule.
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
from flopshot.calibration.devices import devices_from_json, devices_json
from flopshot.calibration.guidance import (
    DEFAULT_GUIDANCE,
    Guidance,
    GuidanceSettings,
    PictureCheck,
    check_picture,
    guidance,
)
from flopshot.calibration.result import CAMERAS, Optics, rotation_from_json
from flopshot.calibration.solve import DEFAULT_SETTINGS, CalibrationSettings, Picture
from flopshot.cameras.identity import CameraIdentity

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
    #: The sequence number of the last frame that was examined (also a repeated frame).
    sequence: int | None = None
    #: The time of the last new frame and of the new frame before it (the still interval).
    t_ns: int = 0
    prev_t_ns: int | None = None
    image: np.ndarray | None = None
    detection: Detection | None = None
    still: bool = False
    motion: float | None = None
    #: Frames with exactly the same pixels as the frame before them (not new frames).
    repeated: int = 0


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
        track.sequence = frame.sequence
        image = frame_image(frame)
        if track.image is not None and np.array_equal(image, track.image):
            # The same pixels as the frame before: the camera repeated a frame (some modes do).
            # It is not a new frame: it does not show that the board is still now.
            track.repeated += 1
            return False
        det = detect_board(image, self.board, camera=cam, settings=self.detect)
        move = None
        if track.detection is not None and det.count and track.detection.count:
            move = motion_px(track.detection, det)
        both_empty = det.count == 0 and track.detection is not None and track.detection.count == 0
        track.still = both_empty or (move is not None and move <= self.capture.still_px)
        track.motion = move
        track.prev_t_ns = track.t_ns if track.image is not None else None
        track.t_ns, track.image, track.detection = frame.t_ns, image, det
        return True

    def _still_together(self) -> bool:
        """The still intervals of the two cameras overlap: there is a time at which the two
        cameras both show the still board (module text). ``max(prev_a, prev_b) <= min(t_a,
        t_b)``."""
        a, b = self._tracks["a"], self._tracks["b"]
        if a.prev_t_ns is None or b.prev_t_ns is None:
            return False
        return max(a.prev_t_ns, b.prev_t_ns) <= min(a.t_ns, b.t_ns)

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
        if not self._still_together():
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
        self,
        name: str,
        images: Mapping[str, np.ndarray],
        t_ns: Mapping[str, int],
        movement_px: Mapping[str, float | None] | None = None,
    ) -> None:
        """``movement_px``: the movement check of each camera, None without a check (the pictures
        with the strobe, ``flash_pictures``)."""
        from flopshot.storage.fileio import write_bytes_durable

        files = {}
        for cam, image in sorted(images.items()):
            ok, data = cv2.imencode(".png", np.asarray(image))
            if not ok:
                raise OSError(f"the picture {name} of camera {cam.upper()} cannot be encoded")
            file_name = f"{name}_{cam}.png"
            write_bytes_durable(self.path / file_name, data.tobytes())
            files[cam] = file_name
        entry: dict[str, Any] = {
            "name": name,
            "files": files,
            "t_ns": {c: int(v) for c, v in t_ns.items()},
        }
        if movement_px is not None:
            entry["movement_px"] = dict(movement_px)
        self.info["pictures"].append(entry)
        self.save()

    def save(self) -> None:
        from flopshot.storage.fileio import write_json_atomic

        write_json_atomic(self.path / CAPTURE_FILE, self.info)


def read_capture_info(folder: Path) -> dict[str, Any]:
    """The content of ``capture.json`` of a folder, or an empty dict. Raises ``ValueError``
    with a clear text for a file that is not valid: not JSON, another format, a rotation that
    is not 0 or 180, or board numbers or camera identities that are not valid."""
    path = Path(folder) / CAPTURE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} cannot be read: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != CAPTURE_FORMAT:
        raise ValueError(f"{path} is not a file of the calibration pictures")
    if "rotation" in data:
        try:
            data["rotation"] = rotation_from_json(data["rotation"])
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
    if "board" in data:
        try:
            BoardSpec.from_json(data["board"])
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
    if "devices" in data:
        try:
            devices_from_json(data["devices"])
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
    return data


def capture_devices(info: Mapping[str, Any]) -> dict[str, CameraIdentity | None]:
    """The identity of each camera in ``capture.json`` (its content ``info``). A folder without
    this information (pictures from another program, an old file) gives None for each camera:
    the calculation then adds the warning ``no_camera_identity``."""
    if "devices" not in info:
        return {c: None for c in CAMERAS}
    return devices_from_json(info["devices"])


#: A 16-bit picture whose largest value is less than this is read as almost black: the hint
#: of ``read_folder`` (10-bit or 12-bit values in a 16-bit file).
_DARK_16_BIT = 4096


def read_folder(
    folder: Path, *, notes: list[str] | None = None
) -> list[tuple[str, dict[str, np.ndarray]]]:
    """The pictures of a folder (file names: module text), sorted by name.

    Raises ``ValueError`` with the file name for a file that is empty or not an image, and for
    pictures of one camera with different sizes. ``notes``: a list that gets the hints for the
    user (a 16-bit picture with 10 or 12 significant bits is read as almost black)."""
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
    first: dict[str, tuple[str, tuple[int, int]]] = {}
    dark: list[str] = []
    for name in sorted(found):
        images = {}
        for cam, path in sorted(found[name].items()):
            raw = path.read_bytes()
            if not raw:
                raise ValueError(f"{path.name} is empty (0 bytes)")
            data = np.frombuffer(raw, dtype=np.uint8)
            try:
                deep = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE | cv2.IMREAD_ANYDEPTH)
            except cv2.error:
                deep = None
            if deep is None:
                raise ValueError(f"{path.name} is not an image")
            if deep.dtype == np.uint16:
                if int(deep.max()) < _DARK_16_BIT:
                    dark.append(path.name)
                # The conversion of IMREAD_GRAYSCALE: the value divided by 256, rounded.
                grey = np.clip(np.rint(deep / 256.0), 0, 255).astype(np.uint8)
            elif deep.dtype == np.uint8:
                grey = deep
            else:
                grey = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
                if grey is None:
                    raise ValueError(f"{path.name} is not an image")
            size = (int(grey.shape[1]), int(grey.shape[0]))
            if cam in first and first[cam][1] != size:
                other, osize = first[cam]
                raise ValueError(
                    f"{path.name} is {size[0]} x {size[1]} px, {other} is {osize[0]} x "
                    f"{osize[1]} px: the pictures of camera {cam.upper()} must have one size"
                )
            first.setdefault(cam, (path.name, size))
            images[cam] = grey
        out.append((name, images))
    if dark and notes is not None:
        notes.append(
            f"{len(dark)} pictures are 16-bit with values below {_DARK_16_BIT} (for example "
            f"{dark[0]}): they are read as almost black (the 8 high bits). Convert them to "
            "8-bit with the full range of grey levels."
        )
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
    no_frame_s: float | None = None,
    silent: list[str] | None = None,
) -> str:
    """Give the latest frames to the session until the guidance says enough, the number of
    pictures is reached, the time is over or ``should_stop`` is True. ``latest``: for each
    camera a function that gives its latest frame (``CameraService.latest``).

    ``no_frame_s``: the capture also ends when a camera gives no new frame (a new sequence
    number) for this time; ``silent`` then gets the names of these cameras.

    Returns the reason of the end: "enough", "count", "time", "stopped" or "no_frames"."""
    start = clock()
    last_new = {c: start for c in latest}
    last_seq: dict[str, Any] = {c: None for c in latest}
    while True:
        frames = {c: f() for c, f in latest.items()}
        now = clock()
        for c, fr in frames.items():
            seq = None if fr is None else fr.sequence
            if seq is not None and seq != last_seq[c]:
                last_seq[c] = seq
                last_new[c] = now
        step = session.offer(frames)
        if on_step is not None:
            on_step(step)
        if stop_when_enough and session.guidance.enough:
            return "enough"
        if len(session.pictures) >= max_pictures:
            return "count"
        now = clock()
        if no_frame_s is not None:
            quiet = [c for c in sorted(latest) if now - last_new[c] >= no_frame_s]
            if quiet:
                if silent is not None:
                    silent.extend(quiet)
                return "no_frames"
        if timeout_s is not None and now - start >= timeout_s:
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
    devices: Mapping[str, CameraIdentity | None] | None = None,
) -> dict[str, Any]:
    """The information of ``capture.json`` (without the list of the pictures). ``devices``: the
    identity of each camera from the camera layer (None: the field is not written)."""
    info: dict[str, Any] = {
        "board": board.json(),
        "rotation": {c: int(v) for c, v in sorted(rotation.items())},
        "optics": optics.json(),
        "camera_mode": "stream",
        "camera_settings": {c: dict(v) for c, v in sorted((cameras or {}).items())},
        "note": note,
    }
    if devices is not None:
        info["devices"] = devices_json(devices)
    return info


__all__ = [
    "CAPTURE_FILE",
    "DEFAULT_CAPTURE",
    "FILE_PATTERN",
    "CaptureSession",
    "CaptureSettings",
    "CaptureStep",
    "PictureFolder",
    "capture_devices",
    "capture_info",
    "frame_image",
    "motion_px",
    "read_capture_info",
    "read_folder",
    "run_capture",
]
