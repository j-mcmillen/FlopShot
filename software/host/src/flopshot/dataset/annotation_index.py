"""A small summary of the image labels of a record, for the index (format section 5.9.9).

The dataset index reads ``annotations.json`` of each shot record that has it, and keeps this
summary in ``RecordSummary.image_labels``. The review queue (task V9-T4) and the export (task
V9-T5) use it to find the frames that need a person:

- ``FrameLabels``: one frame that the file names. The state of the frame for each kind
  (section 5.9.6), the number of current ball and club items of each source, and the current
  tags.
- ``ImageLabelSummary``: all the frames of a record, the number of items, the problems of the
  reader, or the error if the file cannot be read. A damaged file does not skip the record.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flopshot.storage import annotations as an
from flopshot.storage.annotations import FrameState


@dataclass(frozen=True, slots=True)
class FrameLabels:
    """One frame. ``ball``, ``club``: the ``FrameState`` value of the kind. ``human``,
    ``finder``, ``vlm``: the current ball circles and club boxes of each source. ``tags``: the
    names of the current tags of all sources (sorted, each name one time)."""

    camera: str
    frame: int
    ball: str
    club: str
    human: int = 0
    finder: int = 0
    vlm: int = 0
    tags: tuple[str, ...] = ()

    @property
    def examined_by_person(self) -> bool:
        """A person examined both kinds of the frame."""
        human = (FrameState.HUMAN_WITH_LABELS.value, FrameState.HUMAN_NO_OBJECT.value)
        return self.ball in human and self.club in human

    @property
    def needs_person(self) -> bool:
        """A source examined a kind of the frame, and a person did not."""
        return FrameState.SOURCE_ONLY.value in (self.ball, self.club)


@dataclass(frozen=True, slots=True)
class ImageLabelSummary:
    """``present``: the record has ``annotations.json``. ``error``: the file cannot be read
    (the text for the user); then ``frames`` is empty. ``problems``: the number of problems of
    the reader (ignored items, a state that does not agree with the history)."""

    present: bool = False
    frames: tuple[FrameLabels, ...] = ()
    items: int = 0
    problems: int = 0
    error: str | None = None

    @property
    def needs_person(self) -> bool:
        return any(f.needs_person for f in self.frames)

    @property
    def human_items(self) -> int:
        return sum(f.human for f in self.frames)

    def frame(self, camera: str, frame: int) -> FrameLabels | None:
        return next((f for f in self.frames if (f.camera, f.frame) == (camera, frame)), None)

    def to_json(self) -> dict[str, Any] | None:
        """The object of the manifest (``image_labels``, dataset export section 6.7)."""
        if not self.present:
            return None
        return {
            "error": self.error,
            "items": self.items,
            "problems": self.problems,
            "frames": [
                {
                    "camera": f.camera,
                    "frame": f.frame,
                    "ball": f.ball,
                    "club": f.club,
                    "current": {"human": f.human, "finder": f.finder, "vlm": f.vlm},
                    "tags": list(f.tags),
                }
                for f in self.frames
            ],
        }


NO_IMAGE_LABELS = ImageLabelSummary()


def _frame_state_from(current: list[an.Item], kind: an.Kind) -> str:
    exams = [it for it in current if it.type == "examination" and it.kind == kind]
    if any(it.source == "human" for it in exams):
        has_human = any(it.type == kind and it.source == "human" for it in current)
        return FrameState.HUMAN_WITH_LABELS.value if has_human else FrameState.HUMAN_NO_OBJECT.value
    if exams:
        return FrameState.SOURCE_ONLY.value
    return FrameState.NOT_EXAMINED.value


def summarise(annotations: an.Annotations, problems: int = 0) -> ImageLabelSummary:
    """The summary of the content of one file."""
    by_frame: dict[tuple[str, int], list[an.Item]] = {}
    for it in annotations.items:
        by_frame.setdefault((it.camera, it.frame), []).append(it)
    frames = []
    for camera, frame in sorted(by_frame):
        current = [it for it in by_frame[(camera, frame)] if it.state == "active"]
        counts = {"human": 0, "finder": 0, "vlm": 0}
        for it in current:
            if it.type in an.KINDS and it.source in counts:
                counts[it.source] += 1
        tags = tuple(sorted({it.tag for it in current if it.type == "tag" and it.tag}))
        frames.append(
            FrameLabels(
                camera,
                frame,
                _frame_state_from(current, "ball"),
                _frame_state_from(current, "club"),
                tags=tags,
                **counts,
            )
        )
    return ImageLabelSummary(True, tuple(frames), len(annotations.items), problems)


@dataclass(frozen=True, slots=True)
class LabelFile:
    """One read of ``annotations.json``, for a caller that needs the summary and the content.
    ``result`` None: no file (``error`` None), or a file that cannot be read (``error``)."""

    result: an.ReadResult | None = None
    error: OSError | ValueError | None = None

    def summary(self) -> ImageLabelSummary:
        if self.error is not None:
            return ImageLabelSummary(True, error=f"{type(self.error).__name__}: {self.error}")
        if self.result is None:
            return NO_IMAGE_LABELS
        return summarise(self.result.annotations, len(self.result.problems))


def read_label_file(record_dir: Path, shot: Mapping[str, Any] | None = None) -> LabelFile:
    """Read ``annotations.json`` of a record. Never raises for a damaged file. ``shot``: the
    JSON object of ``shot.json``, if the caller has it: the function does not read it again.
    None if the file is not plain UTF-8 (``is_plain_utf8``): ``read_annotations`` does not read
    such a file, and its result must not depend on the caller."""
    record_dir = Path(record_dir)
    if not (record_dir / an.FILE_NAME).exists():
        return LabelFile()
    try:
        return LabelFile(
            an.read_annotations(record_dir, shot=shot, plain_files=_plain_files(record_dir))
        )
    except (OSError, ValueError) as exc:  # FormatError is a ValueError
        return LabelFile(error=exc)


def _plain_files(folder: Path) -> frozenset[str]:
    """The names of the files of a folder that are not links (empty if it cannot be listed)."""
    try:
        with os.scandir(folder) as entries:
            return frozenset(e.name for e in entries if e.is_file(follow_symlinks=False))
    except OSError:
        return frozenset()


def read_summary(record_dir: Path, shot: Mapping[str, Any] | None = None) -> ImageLabelSummary:
    """The summary of ``annotations.json`` of a record; ``NO_IMAGE_LABELS`` without the file.
    Never raises for a damaged file: ``error`` gives the reason. ``shot``: ``read_label_file``."""
    return read_label_file(record_dir, shot).summary()
