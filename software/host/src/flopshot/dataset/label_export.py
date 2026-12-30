"""Export of the image labels in the COCO format (task V9-T5, issue #110).

Specification: ``software/docs/dataset-export.md``, section 7. The data set export
(``export.export_manifest``) calls this module when the user selects the image labels. The
file ``image_labels_coco.json`` is a standard COCO object detection file: a training script
reads the boxes with a usual COCO loader (``pycocotools``, ``torchvision.datasets.
CocoDetection`` and others). The data of FlopShot that COCO does not have (the ball circle, the
club point, the source, the state, the replaced items, the examinations and the tags) is in
the extra field ``flopshot`` of each image and annotation. A COCO reader ignores it.

The selection (shot record format, section 5.9.10) is in ``ImageLabelOptions``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Literal

from flopshot.dataset.annotation_index import LabelFile, read_label_file
from flopshot.storage import annotations as an
from flopshot.storage.annotations import Annotations, FrameState, Item
from flopshot.storage.fields import FLASH_KEY

COCO_FILE = "image_labels_coco.json"
FLOPSHOT_COCO_VERSION = 1
BALL_CATEGORY = 1
CLUB_CATEGORY = 2
CATEGORIES = (
    {"id": BALL_CATEGORY, "name": "ball", "supercategory": "golf"},
    {
        "id": CLUB_CATEGORY,
        "name": "club_head",
        "supercategory": "golf",
        "keypoints": ["club_point"],
        "skeleton": [],
    },
)
FrameChoice = Literal["examined", "labelled", "all"]
StateChoice = Literal["current", "all"]


@dataclass(frozen=True)
class ImageLabelOptions:
    """What the COCO file contains (dataset export, section 7.2).

    ``sources``: the sources of the items (``"human"``, ``"finder"``, ``"vlm"``).
    ``source_versions``: for ``"finder"`` and ``"vlm"``, only these ``source_version`` values
    (empty: all). ``states``: ``"current"`` (state ``"active"``) or ``"all"`` (for a comparison of
    the sources). ``frames``: ``"examined"`` (a frame with a current examination of a selected
    source, also with no object: an example without a ball), ``"labelled"`` (an examined frame
    or a frame with an exported item), ``"all"`` (each image of the records).
    ``exclude_tags``: a frame with a current tag of this name (of a selected source) is left
    out.
    """

    sources: tuple[str, ...] = ("human",)
    source_versions: tuple[str, ...] = ()
    states: StateChoice = "current"
    frames: FrameChoice = "examined"
    exclude_tags: tuple[str, ...] = ("not_usable",)

    def __post_init__(self) -> None:
        sources = tuple(self.sources)
        if not sources or any(s not in an.SOURCES for s in sources):
            raise ValueError(f"bad sources {self.sources!r}: use 'human', 'finder', 'vlm'")
        if self.states not in ("current", "all"):
            raise ValueError(f"bad states {self.states!r}: use 'current' or 'all'")
        if self.frames not in ("examined", "labelled", "all"):
            raise ValueError(f"bad frames {self.frames!r}: use 'examined', 'labelled', 'all'")
        object.__setattr__(self, "sources", sources)
        object.__setattr__(self, "source_versions", tuple(self.source_versions))
        object.__setattr__(self, "exclude_tags", tuple(self.exclude_tags))

    @classmethod
    def from_value(cls, value: ImageLabelOptions | Mapping[str, Any]) -> ImageLabelOptions:
        if isinstance(value, ImageLabelOptions):
            return value
        known = {f.name for f in fields(cls)}
        unknown = set(value) - known
        if unknown:
            raise ValueError(f"unknown image label options: {', '.join(sorted(unknown))}")
        data = {k: tuple(v) if isinstance(v, list) else v for k, v in value.items()}
        return cls(**data)

    def to_json(self) -> dict[str, Any]:
        return {
            "sources": list(self.sources),
            "source_versions": list(self.source_versions),
            "states": self.states,
            "frames": self.frames,
            "exclude_tags": list(self.exclude_tags),
        }

    def selects_source(self, item: Item) -> bool:
        """True for an item of a selected source (and version)."""
        if item.source not in self.sources:
            return False
        return not (
            item.source != "human"
            and self.source_versions
            and item.source_version not in self.source_versions
        )

    def selects(self, item: Item) -> bool:
        """True for an item of a selected source (and version) and state."""
        return self.selects_source(item) and (self.states == "all" or item.state == "active")


Upright = Callable[[Mapping[str, Any], Mapping[str, Any]], str]


class CocoBuilder:
    """Collects the images and the annotations of the records of one export."""

    def __init__(self, options: ImageLabelOptions, upright: Upright | None = None) -> None:
        """``upright(entry, image)`` writes a turned copy of an image file with a
        ``file_rotation`` and gives its path text. Without it, such an image is left out."""
        self.options = options
        self._upright = upright
        self.images: list[dict[str, Any]] = []
        self.annotations: list[dict[str, Any]] = []
        self.left_out: dict[str, int] = {"tag": 0, "not_examined": 0, "no_file": 0}
        self.problems: list[str] = []

    def add_record(
        self, entry: Mapping[str, Any], annotations: Annotations, problems: Sequence[str] = ()
    ) -> None:
        """Add the frames of one manifest line (``entry``: the object of the line; its image
        paths are the ``file_name`` values). ``annotations``: the content of annotations.json of
        the same folder (empty if the record has no file)."""
        session = entry["session"]["folder"]
        number = entry["record"]
        for text in problems:
            self.problems.append(f"{session} record {number}: {text}")
        for image in entry["files"].get("images") or []:
            self._add_frame(entry, image, annotations)

    def _add_frame(
        self, entry: Mapping[str, Any], image: Mapping[str, Any], annotations: Annotations
    ) -> None:
        options = self.options
        camera, frame = image.get("camera"), image.get("frame")
        if not isinstance(frame, int) or camera not in an.CAMERAS:
            return
        in_frame = [it for it in annotations.items if (it.camera, it.frame) == (camera, frame)]
        current = [it for it in in_frame if it.state == "active"]
        # Only the current examinations and tags count, also with ``states`` "all".
        examinations = [
            it for it in current if it.type == "examination" and options.selects_source(it)
        ]
        tags = [it for it in current if it.type == "tag" and options.selects_source(it)]
        if any(t.tag in options.exclude_tags for t in tags):
            self.left_out["tag"] += 1
            return
        labels = [it for it in in_frame if it.type in an.KINDS and options.selects(it)]
        if options.frames == "examined" and not examinations:
            self.left_out["not_examined"] += 1
            return
        if options.frames == "labelled" and not examinations and not labels:
            self.left_out["not_examined"] += 1
            return
        width, height = image.get("width"), image.get("height")
        if not isinstance(width, int) or not isinstance(height, int):
            self.left_out["no_file"] += 1
            return
        file_name = image.get("path")
        if image.get("file_rotation"):
            try:
                if self._upright is None:
                    raise ValueError("the image file needs a turn")
                file_name = self._upright(entry, image)
            except (OSError, ValueError) as exc:
                self.left_out["no_file"] += 1
                where = f"{entry['session']['folder']} record {entry['record']}"
                self.problems.append(f"{where}: camera {camera} frame {frame}: {exc}")
                return
        image_id = len(self.images) + 1
        examined = {
            kind: sorted({_source_name(e) for e in examinations if e.kind == kind})
            for kind in an.KINDS
        }
        states = {kind: an.frame_state(annotations, camera, frame, kind) for kind in an.KINDS}
        self.images.append(
            {
                "id": image_id,
                "file_name": file_name,
                "width": width,
                "height": height,
                "flopshot": {
                    "session": entry["session"]["folder"],
                    "synthetic": bool(entry["session"].get("synthetic")),
                    "record": entry["record"],
                    "camera": camera,
                    "frame": frame,
                    "examined": examined,
                    "frame_state": {kind: states[kind].value for kind in an.KINDS},
                    "complete": {
                        kind: states[kind]
                        in (FrameState.HUMAN_WITH_LABELS, FrameState.HUMAN_NO_OBJECT)
                        for kind in an.KINDS
                    },
                    "tags": [
                        {
                            "tag": t.tag,
                            "note": t.note or "",
                            "source": t.source,
                            "source_version": t.source_version,
                            "confidence": t.confidence,
                        }
                        for t in tags
                    ],
                },
            }
        )
        for item in labels:
            self.annotations.append(self._annotation(item, image_id, annotations))

    def _annotation(self, item: Item, image_id: int, annotations: Annotations) -> dict[str, Any]:
        extra = _extra(item)
        replaced = [annotations.item(i) for i in item.replaces]
        extra["replaced"] = [_extra(r) for r in replaced if r is not None]
        out: dict[str, Any] = {
            "id": len(self.annotations) + 1,
            "image_id": image_id,
            "iscrowd": 0,
        }
        if item.type == "ball":
            assert item.x is not None and item.y is not None and item.r is not None
            d = 2 * item.r
            out["category_id"] = BALL_CATEGORY
            out["bbox"] = [item.x - item.r + 0.5, item.y - item.r + 0.5, d, d]
            out["area"] = math.pi * item.r * item.r
        else:
            assert item.box_x_min is not None and item.box_x_max is not None
            assert item.box_y_min is not None and item.box_y_max is not None
            assert item.x is not None and item.y is not None
            w = item.box_x_max - item.box_x_min
            h = item.box_y_max - item.box_y_min
            out["category_id"] = CLUB_CATEGORY
            out["bbox"] = [item.box_x_min + 0.5, item.box_y_min + 0.5, w, h]
            out["area"] = w * h
            out["keypoints"] = [item.x + 0.5, item.y + 0.5, 2]
            out["num_keypoints"] = 1
        out["flopshot"] = extra
        return out

    def to_json(self, created_utc: str, description: str) -> dict[str, Any]:
        return {
            "info": {
                "description": "FlopShot image labels",
                "version": str(FLOPSHOT_COCO_VERSION),
                "date_created": created_utc,
                "flopshot": {
                    "format": "flopshot-coco",
                    "format_version": FLOPSHOT_COCO_VERSION,
                    "filter": description,
                    "options": self.options.to_json(),
                    "coordinates": "COCO: the origin is the top-left corner of the top-left "
                    "pixel; flopshot.circle and flopshot.point use the image coordinates of "
                    "the shot record format (section 5.9.3)",
                    "left_out": dict(self.left_out),
                    "problems": list(self.problems),
                },
            },
            "licenses": [],
            "categories": [dict(c) for c in CATEGORIES],
            "images": self.images,
            "annotations": self.annotations,
        }


def _source_name(item: Item) -> str:
    if item.source == "human" or not item.source_version:
        return item.source
    return f"{item.source} {item.source_version}"


def _extra(item: Item) -> dict[str, Any]:
    """The FlopShot fields of one item (``flopshot`` of an annotation)."""
    out: dict[str, Any] = {
        "item_id": item.id,
        "type": item.type,
        "source": item.source,
        "source_version": item.source_version,
        "prompt_version": item.prompt_version,
        "state": item.state,
        "confidence": item.confidence,
        "replaces": list(item.replaces),
        "confirmed_from": item.confirmed_from,
        FLASH_KEY: item.flash,
        "partial": item.partial,
    }
    if item.type == "ball":
        out["circle"] = [item.x, item.y, item.r]
        out["at_rest"] = item.at_rest
    elif item.type == "club":
        out["box"] = [item.box_x_min, item.box_y_min, item.box_x_max, item.box_y_max]
        out["point"] = [item.x, item.y]
    return out


def read_for_export(
    folder: Path, file: LabelFile | None = None
) -> tuple[Annotations, tuple[str, ...]]:
    """The image labels of a record folder for the export. A damaged file gives empty labels
    and one problem: the record stays in the export. A file that cannot be read now raises its
    ``OSError``. ``file``: the read of the file, if the caller has it."""
    file = read_label_file(folder) if file is None else file
    if isinstance(file.error, OSError):
        raise file.error
    if file.error is not None:  # FormatError: the file is damaged
        return Annotations(), (f"annotations.json is not used: {file.error}",)
    if file.result is None:
        return Annotations(), ()
    return file.result.annotations, file.result.problems
