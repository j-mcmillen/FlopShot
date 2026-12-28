"""The review queue of the labelling tool (task V9-T4, issue #109).

The queue is a list of frames that a person must look at, with the reasons. It reads the image
labels with ``read_annotations`` only (shot record format, section 5.9). It does not write.

Reasons, from the most important (shot record format, sections 5.9.5 and 5.9.6):

1. ``newer_source_disagrees``: a person completed the frame for a kind, and a source examined
   the frame later (for example a newer detector). The current items of that source for the
   kind do not agree with the current human items.
2. ``sources_disagree``: no person completed the frame for a kind, and two sources examined it
   for that kind. Their current items do not agree.
3. ``low_confidence``: no person completed the frame for a kind, and a current item of a
   source has a confidence less than ``LOW_CONFIDENCE``.
4. ``no_label``: no source examined the frame for ball, and the frame has no current ball
   circle or club box.
5. ``not_checked``: a source examined the frame for ball, but no person. (The last reason: the
   work of the first target of the milestone.)

Agreement (``agree``): two ball circles agree if their centres are within
``BALL_CENTRE_AGREE_PX`` and their radii within ``BALL_RADIUS_AGREE_PX``. Two club boxes agree
if each edge and the club point are within ``CLUB_AGREE_PX``. Two sets of items of one kind
agree if each item of one set agrees with a different item of the other set (the same number
of items).

The versions: for each source ("finder", "vlm") the queue compares the items of the version
with the newest current examination of the kind in the frame. The older versions are not in
the comparison. "Newer" and "later" use the order of the ids (the order of the writes, format
section 5.9.2), not ``created_utc``: the clocks of two computers can be different.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any

from flopshot.storage import annotations as store
from flopshot.storage.annotations import Annotations, FrameState, Item, Kind

log = logging.getLogger(__name__)

#: Two ball circles agree if their centres are within this distance (pixels) ...
BALL_CENTRE_AGREE_PX = 3.0
#: ... and their radii within this difference (pixels). First values (section 5.9.5).
BALL_RADIUS_AGREE_PX = 2.0
#: Two club boxes agree if each edge and the club point are within this distance (pixels).
CLUB_AGREE_PX = 3.0
#: An item of a source with a confidence less than this goes into the queue. First value.
LOW_CONFIDENCE = 0.5
KINDS: tuple[Kind, ...] = ("ball", "club")


class Reason(IntEnum):
    """The reasons, in the order of importance (the smallest value first)."""

    NEWER_SOURCE_DISAGREES = 1
    SOURCES_DISAGREE = 2
    LOW_CONFIDENCE = 3
    NO_LABEL = 4
    NOT_CHECKED = 5


REASON_TEXT = {
    Reason.NEWER_SOURCE_DISAGREES: "a newer source does not agree with the person",
    Reason.SOURCES_DISAGREE: "two sources do not agree",
    Reason.LOW_CONFIDENCE: "low confidence",
    Reason.NO_LABEL: "no image label",
    Reason.NOT_CHECKED: "not checked by a person",
}


@dataclass(frozen=True)
class Entry:
    """One frame of the queue."""

    session_folder: Path
    session_name: str
    number: int
    folder: Path
    camera: str
    frame: int
    reasons: tuple[Reason, ...]
    detail: str

    @property
    def reason(self) -> Reason:
        return min(self.reasons)

    @property
    def sort_key(self) -> tuple[Any, ...]:
        return (self.reason, str(self.session_folder), self.number, self.camera, self.frame)

    @property
    def text(self) -> str:
        return "; ".join(REASON_TEXT[r] for r in sorted(self.reasons))


# ---------------------------------------------------------------- agreement


def agree(a: Item, b: Item) -> bool:
    """True if two current items of one type are for the same object (see the module text)."""
    if a.type != b.type:
        return False
    if a.type == "ball":
        ax, ay, ar, bx, by, br = a.x, a.y, a.r, b.x, b.y, b.r
        if ax is None or ay is None or ar is None or bx is None or by is None or br is None:
            return False
        return (
            math.hypot(ax - bx, ay - by) <= BALL_CENTRE_AGREE_PX
            and abs(ar - br) <= BALL_RADIUS_AGREE_PX
        )
    if a.type == "club":
        names = ("box_x_min", "box_y_min", "box_x_max", "box_y_max", "x", "y")
        values = [(getattr(a, n), getattr(b, n)) for n in names]
        if any(u is None or v is None for u, v in values):
            return False
        return all(abs(u - v) <= CLUB_AGREE_PX for u, v in values)
    return False


def sets_agree(first: Sequence[Item], second: Sequence[Item]) -> bool:
    """True if each item of one set agrees with a different item of the other set: an exact
    one-to-one matching (bipartite matching with augmenting paths). A greedy matching by
    distance can miss a matching that exists."""
    if len(first) != len(second):
        return False
    edges = [[j for j, b in enumerate(second) if agree(a, b)] for a in first]
    match_of_b: dict[int, int] = {}  # index in ``second`` -> index in ``first``

    def augment(i: int, seen: set[int]) -> bool:
        for j in edges[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in match_of_b or augment(match_of_b[j], seen):
                match_of_b[j] = i
                return True
        return False

    return all(augment(i, set()) for i in range(len(first)))


# ---------------------------------------------------------------- one frame


def newest_versions(annotations: Annotations, camera: str, frame: int, kind: str) -> list[Item]:
    """The newest current examination of the kind of each source that is not "human"."""
    exams = [
        e
        for e in annotations.current_items(camera=camera, frame=frame, type="examination")
        if e.kind == kind and e.source != "human"
    ]
    newest: dict[str, Item] = {}
    for exam in exams:
        old = newest.get(exam.source)
        if old is None or exam.id > old.id:
            newest[exam.source] = exam
    return sorted(newest.values(), key=lambda e: e.id)


def _items_of(
    annotations: Annotations, camera: str, frame: int, kind: str, exam: Item
) -> list[Item]:
    return list(
        annotations.current_items(
            camera=camera,
            frame=frame,
            type=kind,
            source=exam.source,
            source_version=exam.source_version,
        )
    )


def frame_reasons(annotations: Annotations, camera: str, frame: int) -> tuple[list[Reason], str]:
    """The reasons of one frame, and a text with the details (empty list: not in the queue)."""
    reasons: set[Reason] = set()
    details: list[str] = []
    for kind in KINDS:
        state = store.frame_state(annotations, camera, frame, kind)
        exams = newest_versions(annotations, camera, frame, kind)
        human_done = state in (FrameState.HUMAN_WITH_LABELS, FrameState.HUMAN_NO_OBJECT)
        if human_done:
            human_exams = [
                e
                for e in annotations.current_items(
                    camera=camera, frame=frame, type="examination", source="human"
                )
                if e.kind == kind
            ]
            last_human = max(e.id for e in human_exams)
            human_items = list(
                annotations.current_items(camera=camera, frame=frame, type=kind, source="human")
            )
            for exam in exams:
                if exam.id <= last_human:
                    continue
                if not sets_agree(_items_of(annotations, camera, frame, kind, exam), human_items):
                    reasons.add(Reason.NEWER_SOURCE_DISAGREES)
                    details.append(f"{kind}: {exam.source} {exam.source_version} after the person")
            continue
        for n, first in enumerate(exams):
            for second in exams[n + 1 :]:
                a = _items_of(annotations, camera, frame, kind, first)
                b = _items_of(annotations, camera, frame, kind, second)
                if not sets_agree(a, b):
                    reasons.add(Reason.SOURCES_DISAGREE)
                    details.append(
                        f"{kind}: {first.source_version} {len(a)}, {second.source_version} {len(b)}"
                    )
        low_conf = [
            float(i.confidence)
            for i in annotations.current_items(camera=camera, frame=frame, type=kind)
            if i.source != "human" and i.confidence is not None and i.confidence < LOW_CONFIDENCE
        ]
        if low_conf:
            reasons.add(Reason.LOW_CONFIDENCE)
            details.append(f"{kind}: confidence {min(low_conf):.2f}")
    ball_state = store.frame_state(annotations, camera, frame, "ball")
    if ball_state is FrameState.NOT_EXAMINED:
        labels = [
            i for i in annotations.current_items(camera=camera, frame=frame) if i.type in KINDS
        ]
        if not labels:
            reasons.add(Reason.NO_LABEL)
    elif ball_state is FrameState.SOURCE_ONLY:
        reasons.add(Reason.NOT_CHECKED)
    return sorted(reasons), "; ".join(details)


# ---------------------------------------------------------------- records


def record_frames(folder: Path) -> list[tuple[str, int]]:
    """The frames of a shot record with an image (camera A first). Of a stream window: only the
    frames with a flash (``CameraRecord.frames_to_examine``)."""
    from flopshot.storage.reader import read_shot

    record = read_shot(folder, load_images=False)
    return [
        (camera, f.frame)
        for camera, data in sorted(record.cameras.items())
        for f in sorted(data.frames_to_examine(), key=lambda f: f.frame)
        if f.status == "ok" and f.file
    ]


def record_entries(
    summary: Any, annotations: Annotations, frames: Iterable[tuple[str, int]]
) -> list[Entry]:
    out: list[Entry] = []
    for camera, frame in frames:
        reasons, detail = frame_reasons(annotations, camera, frame)
        if reasons:
            out.append(
                Entry(
                    Path(summary.session_folder),
                    str(getattr(summary, "session_name", "")),
                    int(summary.number),
                    Path(summary.folder),
                    camera,
                    frame,
                    tuple(reasons),
                    detail,
                )
            )
    return out


@dataclass
class Queue:
    entries: list[Entry]
    records: int
    problems: list[str]

    def counts(self) -> dict[Reason, int]:
        out = {r: 0 for r in Reason}
        for entry in self.entries:
            out[entry.reason] += 1
        return out

    @property
    def text(self) -> str:
        counts = ", ".join(f"{REASON_TEXT[r]} {n}" for r, n in self.counts().items() if n)
        text = f"{len(self.entries)} frames to look at in {self.records} records"
        return text + (f": {counts}." if counts else ".")


def build_queue(
    summaries: Sequence[Any],
    *,
    reasons: Iterable[Reason] = tuple(Reason),
    read: Callable[[Path], store.ReadResult] = store.read_annotations,
    stop: threading.Event | None = None,
) -> Queue:
    """The queue of the shot records of ``summaries`` (worker thread). ``reasons``: only the
    frames with one of these reasons (an entry keeps all its reasons)."""
    wanted = set(reasons)
    entries: list[Entry] = []
    problems: list[str] = []
    count = 0
    for summary in summaries:
        if stop is not None and stop.is_set():
            break
        if getattr(summary, "kind", "shot") != "shot":
            continue
        count += 1
        folder = Path(summary.folder)
        try:
            frames = record_frames(folder)
            result = read(folder)
        except Exception as exc:
            problems.append(f"#{int(summary.number):04d}: {type(exc).__name__}: {exc}")
            continue
        problems.extend(f"#{int(summary.number):04d}: {p}" for p in result.problems)
        for entry in record_entries(summary, result.annotations, frames):
            if wanted.intersection(entry.reasons):
                entries.append(entry)
    entries.sort(key=lambda e: e.sort_key)
    return Queue(entries, count, problems)
