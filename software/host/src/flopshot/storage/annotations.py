"""Image label store: reads and writes ``annotations.json`` (task V9-T1, issue #106).

The format is in ``software/docs/shot-record-format.md``, section 5.9. Only this module writes
the file. The other code (the labelling tool, the finder labels, the review queue, the VLM batch
run, the export) reads the file with ``read_annotations`` and changes it with a ``Command``.

CONTRACT (V9/V10 build): the names and the signatures in this file are the interface that the
build agents share. The bodies that raise ``NotImplementedError`` are made by task V9-T1. A change
of a signature needs the agreement of the main session.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, NamedTuple

from flopshot.storage import names
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.fileio import FormatTexts, read_format_json, write_json_atomic
from flopshot.storage.reader import FormatError, frame_file_problem, frame_name_problem

FILE_NAME = names.ANNOTATIONS_JSON
FORMAT = "flopshot-annotations"
FORMAT_VERSION = 1

Source = Literal["finder", "human", "vlm"]
ItemType = Literal["ball", "club", "tag", "examination"]
Kind = Literal["ball", "club"]
State = Literal["active", "replaced", "removed", "outdated"]

STANDARD_TAGS = (
    "glare",
    "club_covers_ball",
    "balls_overlap",
    "ball_at_edge",
    "player_visible",
    "dark",
    "not_usable",
)


@dataclass(frozen=True)
class Item:
    """One item of the file (section 5.9.2). Fields that do not apply to the type are None.

    ``extra`` keeps the fields that this code does not know (section 5.9.9, unknown fields).
    """

    id: int
    type: str
    camera: str
    frame: int
    source: str
    source_version: str | None
    created_utc: str
    state: str
    prompt_version: str | None = None
    confidence: float | None = None
    replaces: tuple[int, ...] = ()
    confirmed_from: int | None = None
    # ball
    x: float | None = None
    y: float | None = None
    r: float | None = None
    at_rest: bool | None = None
    # ball and club
    flash: int | None = None
    partial: bool | None = None
    # club (x, y are the club point)
    box_x_min: float | None = None
    box_y_min: float | None = None
    box_x_max: float | None = None
    box_y_max: float | None = None
    # tag
    tag: str | None = None
    note: str | None = None
    # examination
    kind: str | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    @property
    def current(self) -> bool:
        return self.state == "active"


@dataclass(frozen=True)
class HistoryEntry:
    utc: str
    id: int
    old: str | None
    new: str
    source: str
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Annotations:
    """The content of one file. An absent file gives an empty object."""

    items: tuple[Item, ...] = ()
    history: tuple[HistoryEntry, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict)
    # The items that a reader ignored (section 5.9.9), kept to write them back. Not for use.
    ignored: tuple[Mapping[str, Any], ...] = ()

    def item(self, item_id: int) -> Item | None:
        for it in self.items:
            if it.id == item_id:
                return it
        return None

    @cached_property
    def _current_by_frame(self) -> dict[tuple[str, int], tuple[Item, ...]]:
        """The current items of each (camera, frame), in the sequence of ``items``. Made at the
        first use: the object never changes."""
        groups: dict[tuple[str, int], list[Item]] = {}
        for it in self.items:
            if it.state == "active":
                groups.setdefault((it.camera, it.frame), []).append(it)
        return {key: tuple(items) for key, items in groups.items()}

    def current_items(
        self,
        *,
        camera: str | None = None,
        frame: int | None = None,
        type: str | None = None,
        source: str | None = None,
        source_version: str | None = None,
    ) -> tuple[Item, ...]:
        """The items with the state "active" that match each given filter."""
        items = self.items
        if camera is not None and frame is not None:
            items = self._current_by_frame.get((camera, frame), ())
        return tuple(
            it
            for it in items
            if it.state == "active"
            and (camera is None or it.camera == camera)
            and (frame is None or it.frame == frame)
            and (type is None or it.type == type)
            and (source is None or it.source == source)
            and (source_version is None or it.source_version == source_version)
        )


@dataclass(frozen=True)
class ReadResult:
    annotations: Annotations
    problems: tuple[str, ...]  # texts for the user: ignored items, state/history mismatch


class _Keep(Enum):
    KEEP = "keep"

    def __repr__(self) -> str:
        return "KEEP"


#: The value "keep" of ``flash``, ``at_rest`` and ``partial`` in ``confirm``, ``correct`` and
#: ``Resolution``: the new item copies the old value. ``None`` is a different value: "not known".
KEEP = _Keep.KEEP


# ---------------------------------------------------------------- new geometry (no id yet)


@dataclass(frozen=True)
class NewBall:
    x: float
    y: float
    r: float
    flash: int | None = None
    at_rest: bool | None = None
    partial: bool = False
    confidence: float | None = None


@dataclass(frozen=True)
class NewClub:
    box_x_min: float
    box_y_min: float
    box_x_max: float
    box_y_max: float
    x: float  # club point
    y: float
    flash: int | None = None
    partial: bool = False
    confidence: float | None = None


@dataclass(frozen=True)
class NewTag:
    tag: str
    note: str = ""
    confidence: float | None = None


NewGeometry = NewBall | NewClub | NewTag


@dataclass(frozen=True)
class Resolution:
    """What a person does with one current item from a different source (complete a frame).

    action "confirm": ``geometry`` None (copy of the old geometry), ``flash``/``at_rest``/
    ``partial`` can change. action "correct": ``geometry`` is the new geometry.
    action "remove": the object is not there. ``item_ids``: all the items of the same object
    (section 5.9.5, two sources); for "confirm", ``selected`` is the id whose geometry is kept.
    ``flash``/``at_rest``/``partial``: ``KEEP`` copies the old value (as ``confirm`` and
    ``correct``); any other value is used, also ``None`` ("not known") and ``partial`` False.
    """

    action: Literal["confirm", "correct", "remove"]
    item_ids: tuple[int, ...]
    selected: int | None = None
    geometry: NewGeometry | None = None
    flash: int | None | _Keep = KEEP
    at_rest: bool | None | _Keep = KEEP
    partial: bool | _Keep = KEEP


@dataclass(frozen=True)
class Command:
    """One command: one write, all or nothing (section 5.9.9). Make it with the builders below.

    ``new_items``: the items to add, without an id (the store gives the ids, in sequence).
    ``state_changes``: (id, old state expected on the disk, new state).
    ``completes``: (camera, frame, kinds) of each frame that a person completes. When the
    command is applied, each current item of these kinds in that frame from a different source
    must be resolved by the command, else ``ConflictError`` (section 5.9.6, "Completion fails").
    ``outdates``: (source, source_version, camera, frame, kinds) of a new examination. When the
    command is applied, each current item of that source, version and kinds in that frame that
    is not in ``state_changes`` also gets the state "outdated" (an item that a different
    program added after the read).
    """

    source: str
    utc: str
    new_items: tuple[Mapping[str, Any], ...]
    state_changes: tuple[tuple[int, str, str], ...]
    completes: tuple[tuple[str, int, tuple[str, ...]], ...] = ()
    outdates: tuple[tuple[str, str | None, str, int, tuple[str, ...]], ...] = ()


class ConflictError(RuntimeError):
    """The file on the disk is not in the state that the command expects. Nothing is written."""


class FrameState(StrEnum):
    NOT_EXAMINED = "not_examined"
    SOURCE_ONLY = "source_only"  # examined by "finder" or "vlm", not by a person
    HUMAN_WITH_LABELS = "human_with_labels"
    HUMAN_NO_OBJECT = "human_no_object"


ITEM_TYPES = ("ball", "club", "tag", "examination")
SOURCES = ("finder", "human", "vlm")
STATES = ("active", "replaced", "removed", "outdated")
KINDS = ("ball", "club")
CAMERAS = ("a", "b")
#: A tag name: lower-case letters, digits and underscores, 1 to 32 characters (section 5.9.8).
TAG_PATTERN = re.compile(r"^[a-z0-9_]{1,32}$")
USER_TAG_PREFIX = "user_"

_BALL_GEOMETRY = ("x", "y", "r")
_CLUB_GEOMETRY = ("x", "y", "box_x_min", "box_y_min", "box_x_max", "box_y_max")
# The fields of each item type, in the sequence of the file (section 5.9.11).
_COMMON_HEAD = ("id", "type", "camera", "frame", "source", "source_version")
_LABEL_TAIL = ("confidence", "created_utc", "state", "replaces", "confirmed_from")
_FIELDS: dict[str, tuple[str, ...]] = {
    "ball": (*_LABEL_TAIL, "x", "y", "r", FLASH_KEY, "at_rest", "partial"),
    "club": (*_LABEL_TAIL, *_CLUB_GEOMETRY, FLASH_KEY, "partial"),
    "tag": (*_LABEL_TAIL, "tag", "note"),
    "examination": ("created_utc", "state", "kind"),
}
_KNOWN = {t: frozenset((*_COMMON_HEAD, "prompt_version", *fields)) for t, fields in _FIELDS.items()}
_TOP_KNOWN = frozenset(("format", "format_version", "items", "history"))
_HISTORY_KNOWN = frozenset(("utc", "id", "old", "new", "source"))


# ---------------------------------------------------------------- reading


def read_annotations(
    record_dir: Path,
    *,
    shot: Mapping[str, Any] | None = None,
    plain_files: Collection[str] | None = None,
) -> ReadResult:
    """Read the file of a record. An absent file gives empty ``Annotations`` and no problem.

    Applies the reader rules of section 5.9.9 (the checks against ``shot.json`` and the image
    files included).

    A file that is not JSON, of another format or of a later format version, or with a damaged
    list (``items`` or ``history``), gives ``FormatError``: a write must not replace such a
    file. A bad item gives a problem: the item is ignored and kept for the next write.

    For a caller that reads many records and has this data already (the result is the same):
    ``shot``: the JSON object of ``shot.json`` of the record, only if the file is plain UTF-8
    (``fileio.is_plain_utf8``); else the function reads the file.
    ``plain_files``: the names of the files in the record folder that are not links. The
    function does not look for these image files on the disk again; it always checks the text of
    the name. It does the full check of the path for each other name. ``write_command`` always
    does the full check.
    """
    record_dir = Path(record_dir)
    path = record_dir / FILE_NAME
    if not path.exists():
        return ReadResult(Annotations(), ())
    data = _read_file(path)
    return _parse_file(data, _frame_table(record_dir, shot, plain_files or ()), path)


def frame_state(annotations: Annotations, camera: str, frame: int, kind: Kind) -> FrameState:
    """The state of a frame for one kind (section 5.9.6)."""
    exams = [
        it
        for it in annotations.current_items(camera=camera, frame=frame, type="examination")
        if it.kind == kind
    ]
    if any(it.source == "human" for it in exams):
        human = annotations.current_items(camera=camera, frame=frame, type=kind, source="human")
        return FrameState.HUMAN_WITH_LABELS if human else FrameState.HUMAN_NO_OBJECT
    if exams:
        return FrameState.SOURCE_ONLY
    return FrameState.NOT_EXAMINED


# ---------------------------------------------------------------- command builders (pure)
# Each builder reads ``annotations`` (a recent read) and gives a Command. Nothing is written.


def examine(
    annotations: Annotations,
    *,
    source: Literal["finder", "vlm"],
    source_version: str,
    camera: str,
    frame: int,
    kinds: Sequence[Kind],
    items: Sequence[NewGeometry],
    utc: str,
    prompt_version: str | None = None,
) -> Command:
    """A source examined a frame: one examination for each kind, its items, and "outdated" for
    the older current examinations and items of the same source and kind (section 5.9.6).
    ``items`` can also contain tags (a tag has no examination)."""
    if source not in ("finder", "vlm"):
        raise ValueError(f"examine: bad source {source!r}: use 'finder' or 'vlm'")
    _check_source_fields(source, source_version, prompt_version)
    _check_frame_ref(camera, frame)
    kinds = _check_kinds(kinds)
    base = _base(source, source_version, prompt_version, camera, frame, utc)
    state_changes: list[tuple[int, str, str]] = []
    for kind in kinds:
        for it in annotations.current_items(
            camera=camera, frame=frame, source=source, source_version=source_version
        ):
            if it.type == kind or (it.type == "examination" and it.kind == kind):
                state_changes.append((it.id, "active", "outdated"))
    # A tag that the same source (same version and prompt version) already gave in the frame
    # is not added again.
    known_tags = {
        it.tag
        for it in annotations.current_items(
            camera=camera, frame=frame, type="tag", source=source, source_version=source_version
        )
        if it.prompt_version == prompt_version
    }
    new_items: list[dict[str, Any]] = []
    rest = list(items)
    for kind in kinds:
        new_items.append({**base, "type": "examination", "kind": kind})
        for geometry in list(rest):
            if _geometry_type(geometry) == kind:
                new_items.append(_label_item(base, geometry, source))
                rest.remove(geometry)
    for geometry in rest:
        if isinstance(geometry, NewTag):
            if geometry.tag in known_tags:
                continue
            known_tags.add(geometry.tag)
        new_items.append(_label_item(base, geometry, source))
    outdates = ((source, source_version, camera, frame, kinds),) if kinds else ()
    return Command(source, utc, tuple(new_items), tuple(sorted(state_changes)), outdates=outdates)


def add_items(
    annotations: Annotations,
    *,
    source: Source,
    source_version: str | None,
    camera: str,
    frame: int,
    items: Sequence[NewGeometry],
    utc: str,
    prompt_version: str | None = None,
) -> Command:
    """New items without an examination (for a person: a new ball circle, club box or tag)."""
    if source not in SOURCES:
        raise ValueError(f"add_items: bad source {source!r}")
    _check_source_fields(source, source_version, prompt_version)
    _check_frame_ref(camera, frame)
    base = _base(source, source_version, prompt_version, camera, frame, utc)
    new_items = tuple(_label_item(base, g, source) for g in items)
    return Command(source, utc, new_items, ())


def correct(
    annotations: Annotations,
    item_ids: Sequence[int],
    geometry: NewGeometry,
    utc: str,
    *,
    flash: int | None | _Keep = KEEP,
    at_rest: bool | None | _Keep = KEEP,
    partial: bool | _Keep = KEEP,
) -> Command:
    """A person corrects one object (section 5.9.5): one new human item with ``geometry``,
    ``replaces`` = ``item_ids``; each old item gets the state "replaced".

    ``item_ids``: all the current items of the object (one, or one for each source), of the
    same camera, frame and type. ``geometry`` has the type of the old items.

    Values that the new item copies (section 5.9.5, "unless the person changes them"):
    ``flash`` and ``at_rest`` come from the geometry; if they are None, from the first old item
    (in the sequence of ``item_ids``) that has a value. ``partial`` is True if the geometry or
    the first old item has True.

    ``flash``, ``at_rest``, ``partial``: a value that is not ``KEEP`` wins over these rules,
    also ``None`` ("not known") and ``partial`` False.
    """
    old = _current_object(annotations, item_ids)
    if _geometry_type(geometry) != old[0].type:
        raise ValueError(
            f"correct: the geometry is a {_geometry_type(geometry)}, the items are {old[0].type}"
        )
    item = _correction_item(old, geometry, utc)
    _set_flags(item, flash, at_rest, partial)
    return Command("human", utc, (item,), _replace_changes(old))


def confirm(
    annotations: Annotations,
    item_ids: Sequence[int],
    selected: int,
    utc: str,
    *,
    flash: int | None | _Keep = KEEP,
    at_rest: bool | None | _Keep = KEEP,
    partial: bool | _Keep = KEEP,
) -> Command:
    """A person confirms one object (section 5.9.5): one new human item with a copy of the
    geometry (or the tag) of ``selected``; ``replaces`` = ``item_ids``, ``confirmed_from`` =
    ``selected``. ``flash`` and ``at_rest``: ``KEEP`` copies the value of ``selected``, else the
    first value that is not None of the other items. ``partial``: ``KEEP`` copies ``selected``.
    Any other value is used, also ``None`` ("not known")."""
    old = _current_object(annotations, item_ids)
    item = _confirmation_item(old, selected, utc, flash, at_rest, partial)
    return Command("human", utc, (item,), _replace_changes(old))


def remove(annotations: Annotations, item_ids: Sequence[int], utc: str) -> Command:
    """A person removes items: each gets the state "removed". Each item must be current."""
    if not item_ids:
        raise ValueError("remove: no item")
    changes = []
    for item_id in _unique_ids(item_ids):
        it = _current(annotations, item_id)
        changes.append((it.id, "active", "removed"))
    return Command("human", utc, (), tuple(changes))


def complete_frame(
    annotations: Annotations,
    camera: str,
    frame: int,
    kinds: Sequence[Kind],
    resolutions: Sequence[Resolution],
    utc: str,
) -> Command:
    """Human examinations for ``kinds`` and the resolution of each current item of these kinds
    from a different source. Raises ``ConflictError`` if a current item has no resolution."""
    _check_frame_ref(camera, frame)
    kinds = _check_kinds(kinds)
    if not kinds:
        raise ValueError("complete_frame: no kind")
    resolved: set[int] = set()
    new_items: list[dict[str, Any]] = []
    changes: list[tuple[int, str, str]] = []
    for res in resolutions:
        ids = _unique_ids(res.item_ids)
        if not ids:
            raise ValueError("complete_frame: a resolution has no item")
        if resolved.intersection(ids):
            raise ValueError("complete_frame: an item is in two resolutions")
        resolved.update(ids)
        old = _current_object(annotations, ids)
        if old[0].camera != camera or old[0].frame != frame:
            raise ValueError("complete_frame: a resolution is for a different frame")
        if res.action == "remove":
            changes.extend((it.id, "active", "removed") for it in old)
        elif res.action == "confirm":
            if res.selected is None:
                raise ValueError("complete_frame: a confirmation needs 'selected'")
            new_items.append(
                _confirmation_item(old, res.selected, utc, res.flash, res.at_rest, res.partial)
            )
            changes.extend(_replace_changes(old))
        elif res.action == "correct":
            if res.geometry is None:
                raise ValueError("complete_frame: a correction needs 'geometry'")
            if _geometry_type(res.geometry) != old[0].type:
                raise ValueError("complete_frame: the geometry has a different type")
            geometry = res.geometry
            item = _correction_item(old, geometry, utc)
            # A resolution gives the flags explicitly; they win over the copied values.
            _set_flags(item, res.flash, res.at_rest, res.partial)
            new_items.append(item)
            changes.extend(_replace_changes(old))
        else:
            raise ValueError(f"complete_frame: bad action {res.action!r}")
    missing = [
        it.id
        for it in annotations.current_items(camera=camera, frame=frame)
        if it.type in kinds and it.source != "human" and it.id not in resolved
    ]
    if missing:
        raise ConflictError(
            f"camera {camera} frame {frame}: the items {_ids_text(missing)} have no decision. "
            "Read the file again and decide each item."
        )
    base = _base("human", None, None, camera, frame, utc)
    new_items.extend({**base, "type": "examination", "kind": kind} for kind in kinds)
    return Command(
        "human", utc, tuple(new_items), tuple(changes), completes=((camera, frame, kinds),)
    )


def undo(annotations: Annotations, utc: str) -> Command:
    """Undo (or redo) the last human change (section 5.9.7). Raises ``ConflictError`` when the
    rules refuse it, ``LookupError`` when there is no human change."""
    group = _last_human_group(annotations)
    if not group:
        raise LookupError("there is no change of a person to undo")
    states = {it.id: it.state for it in annotations.items}
    by_id = {it.id: it for it in annotations.items}
    target: dict[int, str] = {}
    for entry in reversed(group):
        it = by_id.get(entry.id)
        if it is None:
            raise ConflictError(f"undo: the item {entry.id} is not in the file (or is ignored)")
        new = entry.old if entry.old is not None else "removed"
        if new == "active" and it.source != "human" and _newer_examination(annotations, it):
            new = "outdated"
        target[it.id] = new
    result = dict(states)
    result.update(target)
    _check_no_active_replaced(annotations, result, [i for i, s in target.items() if s == "active"])
    changes = tuple(
        (item_id, states[item_id], new) for item_id, new in target.items() if states[item_id] != new
    )
    return Command("human", utc, (), changes)


def can_undo(annotations: Annotations) -> bool:
    """True if ``undo`` gives a command (a human change exists and the rules accept it)."""
    try:
        undo(annotations, "")
    except (LookupError, ConflictError):
        return False
    return True


# ---------------------------------------------------------------- applying and writing


def apply_command(annotations: Annotations, command: Command) -> Annotations:
    """Apply a command in memory. Raises ``ConflictError`` if an ``old`` state does not agree."""
    if command.source not in SOURCES:
        raise ValueError(f"bad command source {command.source!r}")
    by_id = {it.id: it for it in annotations.items}
    changed: dict[int, Item] = {}
    seen: set[int] = set()
    for item_id, old, new in command.state_changes:
        if item_id in seen:
            raise ValueError(f"the item {item_id} is changed two times in one command")
        seen.add(item_id)
        if new not in STATES or old not in STATES:
            raise ValueError(f"bad state change {old!r} -> {new!r} of item {item_id}")
        it = by_id.get(item_id)
        if it is None:
            raise ConflictError(f"the item {item_id} is not in the file")
        if it.state != old:
            raise ConflictError(
                f"the item {item_id} has the state {it.state!r}, not {old!r}: a different "
                "program changed it. Nothing was written. Read the file again."
            )
        changed[item_id] = dataclasses.replace(it, state=new)
    order = [change[0] for change in command.state_changes]
    # A new examination outdates the older items in the content at apply time, also the items
    # that a different program added after the read (section 5.9.6, "New examination").
    for source, version, camera, frame, kinds in command.outdates:
        for it in annotations.items:
            if (
                it.state == "active"
                and it.id not in changed
                and (it.source, it.source_version, it.camera, it.frame)
                == (
                    source,
                    version,
                    camera,
                    frame,
                )
                and _kind_of(it) in kinds
            ):
                changed[it.id] = dataclasses.replace(it, state="outdated")
                order.append(it.id)
    # Completion fails (section 5.9.6): each current item of a completed kind from a different
    # source must be resolved by this command, in the content at apply time.
    for camera, frame, kinds in command.completes:
        missing = [
            it.id
            for it in annotations.items
            if changed.get(it.id, it).state == "active"
            and (it.camera, it.frame) == (camera, frame)
            and it.type in kinds
            and it.source != "human"
        ]
        if missing:
            raise ConflictError(
                f"camera {camera} frame {frame}: the items {_ids_text(missing)} have no "
                "decision: a different program added them. Nothing was written. Read the file "
                "again and decide each item."
            )
    next_id = _next_id(annotations)
    new_items: list[Item] = []
    for raw in command.new_items:
        if "id" in raw or "state" in raw:
            raise ValueError("a new item must not have 'id' or 'state'")
        data = {**raw, "id": next_id, "state": "active"}
        data.setdefault("created_utc", command.utc)
        item = _parse_item(data)
        if isinstance(item, _Problem):
            raise ValueError(f"bad new item: {item.text}")
        if item.source != command.source:
            raise ValueError("a new item must have the source of the command")
        for ref in item.replaces:
            if ref not in by_id:
                raise ConflictError(f"the new item replaces the item {ref}: not in the file")
        new_items.append(item)
        next_id += 1
    items = [changed.get(it.id, it) for it in annotations.items] + new_items
    result = {it.id: it.state for it in items}
    _check_no_active_replaced_items(items, result, [i for i, it in changed.items() if it.current])
    history = list(annotations.history)
    history.extend(_history_entries(command, new_items, changed, by_id, order))
    return Annotations(tuple(items), tuple(history), annotations.extra, annotations.ignored)


def write_command(record_dir: Path, command: Command) -> Annotations:
    """Read the file from the disk, apply the command, write it safely (temporary file
    ``annotations.json.<id>.tmp``, then replace). Refuses a ``.partial`` folder (ValueError).
    The caller holds the session lock or is the storage writer thread. Gives the new content."""
    record_dir = Path(record_dir)
    parsed = names.parse_record_folder(record_dir.name)
    if parsed is None or parsed.partial:
        raise ValueError(f"not a finished record folder: {record_dir.name}")
    if parsed.kind != names.SHOT:
        raise ValueError(f"the record {record_dir.name} has no frames: no image labels")
    if not record_dir.is_dir():
        raise FileNotFoundError(f"the record {record_dir.name} is not there")
    frames = _frame_table(record_dir)
    path = record_dir / FILE_NAME
    if path.exists():
        data = _read_file(path)
        current = _parse_file(data, frames, path).annotations
    else:
        current = Annotations()
    _check_new_items(command, frames, record_dir.name)
    if not command.new_items and not command.state_changes and not command.outdates:
        return current
    new = apply_command(current, command)
    write_json_atomic(path, annotations_to_json(new))
    return new


def annotations_to_json(annotations: Annotations) -> dict[str, Any]:
    """The JSON object of the file. The ignored items are written again, at their place in the
    sequence of the ids; unknown fields are kept."""
    keyed: list[tuple[tuple[int, int], dict[str, Any]]] = [
        ((it.id, 0), item_to_json(it)) for it in annotations.items
    ]
    for n, raw in enumerate(annotations.ignored):
        item_id = raw.get("id") if isinstance(raw, Mapping) else None
        key = item_id if _is_int(item_id) else 1 << 62
        keyed.append(((key, 1 + n), _json_copy(raw)))
    keyed.sort(key=lambda pair: pair[0])
    out: dict[str, Any] = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "items": [obj for _, obj in keyed],
        "history": [_history_to_json(h) for h in annotations.history],
    }
    for key, value in annotations.extra.items():
        if key not in _TOP_KNOWN:
            out[key] = _json_copy(value)
    return out


def item_to_json(item: Item) -> dict[str, Any]:
    """The JSON object of one item, with the fields of its type (section 5.9.2)."""
    out: dict[str, Any] = {name: getattr(item, name) for name in _COMMON_HEAD}
    if item.source == "vlm" or item.prompt_version is not None:
        out["prompt_version"] = item.prompt_version
    for name in _FIELDS[item.type]:
        value = getattr(item, name)
        out[name] = list(value) if name == "replaces" else value
    if item.type == "tag" and out.get("note") is None:
        out["note"] = ""
    for key, value in item.extra.items():
        if key not in out:
            out[key] = _json_copy(value)
    return out


# ---------------------------------------------------------------- private: reading


_TEXTS = FormatTexts(bad_version="{where}: format_version {found!r} cannot be read by this app")


def _read_file(path: Path) -> dict[str, Any]:
    return read_format_json(
        path, FORMAT, FORMAT_VERSION, error=FormatError, texts=_TEXTS, where=path.name
    )


@dataclass(frozen=True)
class _Frame:
    width: int | None
    height: int | None


def _frame_table(
    record_dir: Path, shot: Mapping[str, Any] | None = None, plain_files: Collection[str] = ()
) -> dict[tuple[str, int], _Frame] | None:
    """The frames of ``shot.json`` that have an image file. None if there is no shot.json.
    ``shot``, ``plain_files``: see ``read_annotations``."""
    data: Any = shot
    if data is None:
        try:
            data = json.loads((record_dir / names.SHOT_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    table: dict[tuple[str, int], _Frame] = {}
    cameras = data.get("cameras") if isinstance(data, dict) else None
    if not isinstance(cameras, dict):
        return table
    for camera in CAMERAS:
        cam = cameras.get(camera)
        frames = cam.get("frames") if isinstance(cam, dict) else None
        if not isinstance(frames, list):
            continue
        for fr in frames:
            if not isinstance(fr, dict) or not _is_int(fr.get("frame")):
                continue
            file = fr.get("file")
            if frame_name_problem(file):
                continue  # not a plain file name (ignored)
            # A name from the list of the folder is a file of this folder. Any other name (no
            # list, a link, no file) gets the full check on the disk.
            if file not in plain_files and (
                frame_file_problem(record_dir, file) or not (record_dir / file).is_file()
            ):
                continue  # no image file, or a name out of the record folder (ignored)
            width = fr.get("width") if _is_int(fr.get("width")) else None
            height = fr.get("height") if _is_int(fr.get("height")) else None
            table[(camera, fr["frame"])] = _Frame(width, height)
    return table


def _parse_file(
    data: Mapping[str, Any], frames: dict[tuple[str, int], _Frame] | None, path: Path
) -> ReadResult:
    raw_items = data.get("items", [])
    raw_history = data.get("history", [])
    if not isinstance(raw_items, list):
        raise FormatError(f"{path.name}: 'items' is not a list")
    if not isinstance(raw_history, list):
        raise FormatError(f"{path.name}: 'history' is not a list")
    problems: list[str] = []
    items: list[Item] = []
    ignored: list[Mapping[str, Any]] = []
    ids: set[int] = set()
    if frames is None and raw_items:
        problems.append("the record has no readable shot.json: each item is ignored")
    for n, raw in enumerate(raw_items):
        where = f"item {raw.get('id')!r}" if isinstance(raw, dict) else f"item number {n + 1}"
        if not isinstance(raw, dict):
            problems.append(f"{where}: not a JSON object; ignored")
            ignored.append(raw)  # type: ignore[arg-type]
            continue
        item = _parse_item(raw)
        if isinstance(item, _Problem):
            problems.append(f"{where}: {item.text}; ignored")
            ignored.append(raw)
            continue
        if item.id in ids:
            problems.append(f"{where}: a second item with this id; ignored")
            ignored.append(raw)
            continue
        if frames is not None and (item.camera, item.frame) not in frames:
            problems.append(
                f"{where}: camera {item.camera} frame {item.frame} is not in shot.json or has "
                "no image file; ignored"
            )
            ignored.append(raw)
            ids.add(item.id)
            continue
        if frames is None:
            ignored.append(raw)
            ids.add(item.id)
            continue
        ids.add(item.id)
        items.append(item)
    for raw in ignored:
        if isinstance(raw, dict) and _is_int(raw.get("id")):
            ids.add(raw["id"])
    history: list[HistoryEntry] = []
    last_state: dict[int, str] = {}
    for n, raw in enumerate(raw_history):
        entry = _parse_history(raw)
        if entry is None:
            raise FormatError(f"{path.name}: history entry {n + 1} is damaged")
        history.append(entry)
        last_state[entry.id] = entry.new
    known_ids = {it.id for it in items} | ids
    for it in items:
        new = last_state.get(it.id)
        if new is None:
            problems.append(f"item {it.id}: no history entry; the state {it.state!r} is used")
        elif new != it.state:
            problems.append(
                f"item {it.id}: the state is {it.state!r} but the history gives {new!r}; "
                "the state is used"
            )
        lost = [ref for ref in it.replaces if ref not in known_ids]
        if lost:
            problems.append(f"item {it.id}: replaces {_ids_text(lost)}, not in the file; ignored")
    items.sort(key=lambda it: it.id)
    extra = {k: v for k, v in data.items() if k not in _TOP_KNOWN}
    annotations = Annotations(tuple(items), tuple(history), extra, tuple(ignored))
    return ReadResult(annotations, tuple(problems))


class _Problem(NamedTuple):
    """The reason for which ``_parse_item`` refuses an item. ``rule``: the name of the rule (a
    field, or "number", "radius", "box"). ``name``: the coordinate of the rule "number"."""

    rule: str
    text: str
    name: str = ""


def _parse_item(raw: Mapping[str, Any]) -> Item | _Problem:
    """An ``Item`` from its JSON object, or the reason why it is not one.

    This is the one place with the rules of an item (section 5.9.2). The reader uses it for
    each item of the file, and the builders use it for each new item (``_check_new_item``).
    """
    item_id = raw.get("id")
    if not _is_int(item_id) or item_id < 1:
        return _Problem("id", "the id is not a positive integer")
    type_ = raw.get("type")
    if type_ not in ITEM_TYPES:
        return _Problem("type", f"unknown type {type_!r}")
    camera = raw.get("camera")
    if camera not in CAMERAS:
        return _Problem("camera", f"bad camera {camera!r}")
    frame = raw.get("frame")
    if not _is_int(frame) or frame < 0:
        return _Problem("frame", f"bad frame {frame!r}")
    source = raw.get("source")
    if source not in SOURCES:
        return _Problem("source", f"bad source {source!r}")
    state = raw.get("state")
    if state not in STATES:
        return _Problem("state", f"bad state {state!r}")
    created = raw.get("created_utc")
    if not isinstance(created, str):
        return _Problem("created_utc", "created_utc is not a text")
    source_version = raw.get("source_version")
    if source_version is not None and not isinstance(source_version, str):
        return _Problem("source_version", "source_version is not a text")
    prompt_version = raw.get("prompt_version")
    if prompt_version is not None and not isinstance(prompt_version, str):
        return _Problem("prompt_version", "prompt_version is not a text")
    values: dict[str, Any] = {
        "id": item_id,
        "type": type_,
        "camera": camera,
        "frame": frame,
        "source": source,
        "source_version": source_version,
        "created_utc": created,
        "state": state,
        "prompt_version": prompt_version,
    }
    if type_ == "examination":
        kind = raw.get("kind")
        if kind not in KINDS:
            return _Problem("kind", f"bad kind {kind!r}")
        values["kind"] = kind
    else:
        confidence = raw.get("confidence")
        if confidence is not None and not (_is_number(confidence) and 0 <= confidence <= 1):
            return _Problem("confidence", f"bad confidence {confidence!r}")
        values["confidence"] = None if confidence is None else float(confidence)
        replaces = raw.get("replaces", [])
        if replaces is None:
            replaces = []
        if not isinstance(replaces, list) or not all(_is_int(r) for r in replaces):
            return _Problem("replaces", "replaces is not a list of ids")
        values["replaces"] = tuple(replaces)
        confirmed = raw.get("confirmed_from")
        if confirmed is not None and not _is_int(confirmed):
            return _Problem("confirmed_from", "confirmed_from is not an id")
        values["confirmed_from"] = confirmed
    if type_ in ("ball", "club"):
        geometry = _BALL_GEOMETRY if type_ == "ball" else _CLUB_GEOMETRY
        for name in geometry:
            value = raw.get(name)
            if not _is_number(value):
                return _Problem("number", f"the coordinate {name} is not a finite number", name)
            values[name] = float(value)
        flash = raw.get(FLASH_KEY)
        if flash is not None and (not _is_int(flash) or flash < 0):
            return _Problem(FLASH_KEY, f"bad flash {flash!r}")
        values[FLASH_KEY] = flash
        partial = raw.get("partial", False)
        if partial is None:
            partial = False
        if not isinstance(partial, bool):
            return _Problem("partial", "partial is not true or false")
        values["partial"] = partial
        problem = _geometry_problem(values, type_)
        if problem is not None:
            return problem
    if type_ == "ball":
        at_rest = raw.get("at_rest")
        if at_rest is not None and not isinstance(at_rest, bool):
            return _Problem("at_rest", "at_rest is not true, false or null")
        values["at_rest"] = at_rest
    if type_ == "tag":
        tag = raw.get("tag")
        if not isinstance(tag, str) or not tag:
            return _Problem("tag", "the tag name is not a text")
        note = raw.get("note", "")
        if note is None:
            note = ""
        if not isinstance(note, str):
            return _Problem("note", "the note is not a text")
        values["tag"] = tag
        values["note"] = note
    extra = {k: v for k, v in raw.items() if k not in _KNOWN[type_]}
    return Item(**values, extra=extra)


def _geometry_problem(values: Mapping[str, Any], type_: str) -> _Problem | None:
    if type_ == "ball" and values["r"] <= 0:
        return _Problem("radius", "the radius r is not more than 0")
    if type_ == "club":
        if values["box_x_min"] >= values["box_x_max"]:
            return _Problem("box", "box_x_min is not less than box_x_max")
        if values["box_y_min"] >= values["box_y_max"]:
            return _Problem("box", "box_y_min is not less than box_y_max")
    return None


def _parse_history(raw: Any) -> HistoryEntry | None:
    if not isinstance(raw, dict):
        return None
    utc, item_id, old, new, source = (
        raw.get("utc"),
        raw.get("id"),
        raw.get("old"),
        raw.get("new"),
        raw.get("source"),
    )
    if not isinstance(utc, str) or not _is_int(item_id) or not isinstance(new, str):
        return None
    if old is not None and not isinstance(old, str):
        return None
    if not isinstance(source, str):
        return None
    extra = {k: v for k, v in raw.items() if k not in _HISTORY_KNOWN}
    return HistoryEntry(utc, item_id, old, new, source, extra)


# ---------------------------------------------------------------- private: builders


#: The texts of the builders for the rules of ``_parse_item`` (``{text}``: the text of the rule).
_NEW_ITEM_TEXTS = {
    "kind": "{text}: use 'ball' or 'club'",
    "prompt_version": "prompt_version must be a text",
    "confidence": "{text}: 0 to 1, or None",
    "number": "the coordinate {name} must be a finite number",
    "radius": "the radius r must be more than 0",
    "box": "the club box must have min < max on each axis",
    FLASH_KEY: "{text}: an index from 0, or None",
    "at_rest": "at_rest must be True, False or None",
    "partial": "partial must be True or False",
    "note": "the note of a tag must be a text",
}


def _check_new_item(**fields: Any) -> Item:
    """Check the fields of a new item with ``_parse_item``: the ``Item``, or ``ValueError``. A
    call can check only some fields: the default values below are those of an examination."""
    raw = {"type": "examination", "kind": "ball", "camera": "a", "frame": 0, "source": "human"}
    # ``apply_command`` gives the id and the state, and checks ``created_utc``.
    raw |= {**fields, "id": 1, "state": "active", "created_utc": ""}
    item = _parse_item(raw)
    for name in ("partial", "note"):
        # In a file, null is the default value. A new item must have a value.
        if isinstance(item, Item) and raw.get(name, "") is None:
            item = _Problem(name, f"{name} is null")
    if isinstance(item, _Problem):
        text = _NEW_ITEM_TEXTS.get(item.rule, "{text}")
        raise ValueError(text.format(text=item.text, name=item.name))
    return item


def _check_source_fields(source: str, source_version: str | None, prompt: str | None) -> None:
    if source == "human":
        if source_version is not None or prompt is not None:
            raise ValueError("a human item has no source_version and no prompt_version")
        return
    if not isinstance(source_version, str) or not source_version.strip():
        raise ValueError(f"the source {source!r} needs a source_version")
    if prompt is not None and source != "vlm":
        raise ValueError("only a 'vlm' item has a prompt_version")
    _check_new_item(prompt_version=prompt)


def _check_frame_ref(camera: str, frame: int) -> None:
    _check_new_item(camera=camera, frame=frame)


def _check_kinds(kinds: Sequence[str]) -> tuple[Kind, ...]:
    if isinstance(kinds, str):
        raise ValueError("kinds must be a list of kinds, not a text")
    out: list[Kind] = []
    for kind in kinds:
        _check_new_item(kind=kind)
        if kind not in out:
            out.append(kind)  # type: ignore[arg-type]
    return tuple(out)


def _base(
    source: str,
    source_version: str | None,
    prompt_version: str | None,
    camera: str,
    frame: int,
    utc: str,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "camera": camera,
        "frame": frame,
        "source": source,
        "source_version": source_version,
        "created_utc": utc,
    }
    if source == "vlm":
        base["prompt_version"] = prompt_version
    return base


def _geometry_type(geometry: NewGeometry) -> str:
    if isinstance(geometry, NewBall):
        return "ball"
    if isinstance(geometry, NewClub):
        return "club"
    if isinstance(geometry, NewTag):
        return "tag"
    raise TypeError(f"not a geometry: {type(geometry).__name__}")


def _label_item(base: Mapping[str, Any], geometry: NewGeometry, source: str) -> dict[str, Any]:
    """A new ball, club or tag item (without id and state). ValueError for a bad value.

    ``_parse_item`` has the rules. Only a new item has these rules too: a person gives no
    confidence, the tag name is a known name (``_check_tag``), and ``partial`` and ``note`` have
    a value (``_check_new_item``).
    """
    type_ = _geometry_type(geometry)
    if geometry.confidence is not None and source == "human":
        raise ValueError("a human item has no confidence")
    if isinstance(geometry, NewTag):
        _check_tag(geometry.tag)
    names_of_type = [f for f in _FIELDS[type_] if hasattr(geometry, f)]
    item: dict[str, Any] = {
        **base,
        "type": type_,
        "replaces": [],
        "confirmed_from": None,
        **{name: getattr(geometry, name) for name in names_of_type},
    }
    checked = _check_new_item(**item)
    # The values of the item: the numbers are ``float``.
    return item | {name: getattr(checked, name) for name in names_of_type}


def _check_tag(tag: str) -> None:
    if not isinstance(tag, str) or not TAG_PATTERN.match(tag):
        raise ValueError(
            f"bad tag name {tag!r}: lower-case letters, digits and underscores, 1 to 32"
        )
    if tag not in STANDARD_TAGS and not tag.startswith(USER_TAG_PREFIX):
        raise ValueError(f"unknown tag {tag!r}: a user tag starts with {USER_TAG_PREFIX!r}")


def _check_flags(flash: Any, at_rest: Any, partial: Any) -> None:
    """Check the flags with the rules of a ball, which has each of them."""
    flags = {FLASH_KEY: flash, "at_rest": at_rest, "partial": partial}
    _check_new_item(type="ball", x=0.0, y=0.0, r=1.0, **flags)


def _unique_ids(item_ids: Sequence[int]) -> tuple[int, ...]:
    out: list[int] = []
    for item_id in item_ids:
        if not _is_int(item_id):
            raise ValueError(f"bad item id {item_id!r}")
        if item_id not in out:
            out.append(item_id)
    return tuple(out)


def _current(annotations: Annotations, item_id: int) -> Item:
    it = annotations.item(item_id)
    if it is None:
        raise ConflictError(f"the item {item_id} is not in the file. Read the file again.")
    if it.state != "active":
        raise ConflictError(
            f"the item {item_id} is not current (state {it.state!r}). Read the file again."
        )
    if it.type == "examination":
        raise ValueError(f"the item {item_id} is an examination: it cannot be changed here")
    return it


def _current_object(annotations: Annotations, item_ids: Sequence[int]) -> list[Item]:
    """The current items of one object: same camera, frame and type."""
    ids = _unique_ids(item_ids)
    if not ids:
        raise ValueError("no item")
    old = [_current(annotations, i) for i in ids]
    first = old[0]
    for it in old[1:]:
        if (it.camera, it.frame, it.type) != (first.camera, first.frame, first.type):
            raise ValueError("the items of one object must have the same camera, frame and type")
    return old


def _replace_changes(old: Sequence[Item]) -> tuple[tuple[int, str, str], ...]:
    return tuple((it.id, "active", "replaced") for it in old)


def _first(values: Sequence[Any]) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def _correction_item(old: Sequence[Item], geometry: NewGeometry, utc: str) -> dict[str, Any]:
    first = old[0]
    base = _base("human", None, None, first.camera, first.frame, utc)
    if isinstance(geometry, NewBall):
        geometry = dataclasses.replace(
            geometry,
            flash=geometry.flash if geometry.flash is not None else _first([o.flash for o in old]),
            at_rest=(
                geometry.at_rest
                if geometry.at_rest is not None
                else _first([o.at_rest for o in old])
            ),
            partial=geometry.partial or bool(first.partial),
        )
    elif isinstance(geometry, NewClub):
        geometry = dataclasses.replace(
            geometry,
            flash=geometry.flash if geometry.flash is not None else _first([o.flash for o in old]),
            partial=geometry.partial or bool(first.partial),
        )
    item = _label_item(base, geometry, "human")
    item["replaces"] = [o.id for o in old]
    return item


def _confirmation_item(
    old: Sequence[Item],
    selected: int,
    utc: str,
    flash: int | None | _Keep,
    at_rest: bool | None | _Keep,
    partial: bool | _Keep,
) -> dict[str, Any]:
    chosen = next((o for o in old if o.id == selected), None)
    if chosen is None:
        raise ValueError(f"the selected item {selected} is not one of the items of the object")
    # A value that the person does not give: the selected item, else the first other item
    # that has a value (two sources for one object, section 5.9.5).
    ordered = [chosen, *(o for o in old if o.id != chosen.id)]
    flashes = [o.flash for o in ordered]
    geometry: NewGeometry
    if chosen.type == "ball":
        assert chosen.x is not None and chosen.y is not None and chosen.r is not None
        geometry = NewBall(
            chosen.x,
            chosen.y,
            chosen.r,
            flash=flash if flash is not KEEP else _first(flashes),
            at_rest=at_rest if at_rest is not KEEP else _first([o.at_rest for o in ordered]),
            partial=partial if partial is not KEEP else bool(chosen.partial),
        )
    elif chosen.type == "club":
        assert chosen.box_x_min is not None and chosen.box_y_min is not None
        assert chosen.box_x_max is not None and chosen.box_y_max is not None
        assert chosen.x is not None and chosen.y is not None
        geometry = NewClub(
            chosen.box_x_min,
            chosen.box_y_min,
            chosen.box_x_max,
            chosen.box_y_max,
            chosen.x,
            chosen.y,
            flash=flash if flash is not KEEP else _first(flashes),
            partial=partial if partial is not KEEP else bool(chosen.partial),
        )
    else:
        geometry = NewTag(chosen.tag or "", chosen.note or "")
    base = _base("human", None, None, chosen.camera, chosen.frame, utc)
    item = _label_item(base, geometry, "human") if chosen.type != "tag" else _tag_copy(base, chosen)
    item["replaces"] = [o.id for o in old]
    item["confirmed_from"] = chosen.id
    return item


def _set_flags(
    item: dict[str, Any],
    flash: int | None | _Keep,
    at_rest: bool | None | _Keep,
    partial: bool | _Keep,
) -> None:
    """Put the values that are not ``KEEP`` in a new ball or club item (a tag has no flags)."""
    if item["type"] == "tag":
        return
    _check_flags(
        None if flash is KEEP else flash,
        None if at_rest is KEEP else at_rest,
        False if partial is KEEP else partial,
    )
    if flash is not KEEP:
        item[FLASH_KEY] = flash
    if at_rest is not KEEP and item["type"] == "ball":
        item["at_rest"] = at_rest
    if partial is not KEEP:
        item["partial"] = partial


def _tag_copy(base: Mapping[str, Any], chosen: Item) -> dict[str, Any]:
    """A confirmation copies the tag as it is (also a tag that this version does not know)."""
    return {
        **base,
        "type": "tag",
        "confidence": None,
        "replaces": [],
        "confirmed_from": None,
        "tag": chosen.tag,
        "note": chosen.note or "",
    }


def _last_human_group(annotations: Annotations) -> tuple[HistoryEntry, ...]:
    history = annotations.history
    end = len(history)
    while end > 0 and history[end - 1].source != "human":
        end -= 1
    if end == 0:
        return ()
    last = history[end - 1]
    start = end - 1
    while start > 0 and history[start - 1].utc == last.utc and history[start - 1].source == "human":
        start -= 1
    return tuple(history[start:end])


def _kind_of(item: Item) -> str | None:
    if item.type == "examination":
        return item.kind
    return item.type if item.type in KINDS else None


def _newer_examination(annotations: Annotations, item: Item) -> bool:
    """A current examination of the same source (and version) and kind in the frame, newer
    than ``item`` (section 5.9.7)."""
    kind = _kind_of(item)
    if kind is None:
        return False
    return any(
        ex.id > item.id and ex.kind == kind
        for ex in annotations.current_items(
            camera=item.camera,
            frame=item.frame,
            type="examination",
            source=item.source,
            source_version=item.source_version,
        )
    )


def _check_no_active_replaced(
    annotations: Annotations, states: Mapping[int, str], activated: Sequence[int]
) -> None:
    _check_no_active_replaced_items(annotations.items, states, activated)


def _check_no_active_replaced_items(
    items: Sequence[Item], states: Mapping[int, str], activated: Sequence[int]
) -> None:
    """An item that becomes current must not have a current item that replaced it."""
    if not activated:
        return
    wanted = set(activated)
    for it in items:
        if states.get(it.id) != "active":
            continue
        hit = wanted.intersection(it.replaces)
        if hit:
            raise ConflictError(
                f"the item {min(hit)} cannot become current: the current item {it.id} replaced "
                "it. A different command changed these items. Read the file again."
            )


def _history_entries(
    command: Command,
    new_items: Sequence[Item],
    changed: Mapping[int, Item],
    before: Mapping[int, Item],
    order: Sequence[int],
) -> list[HistoryEntry]:
    """One entry for each item. The sequence: each new item, then the items that it replaces;
    then the other changes (section 5.9.11)."""
    entries: list[HistoryEntry] = []
    done: set[int] = set()

    def change_entry(item_id: int) -> None:
        if item_id in done or item_id not in changed:
            return
        done.add(item_id)
        entries.append(
            HistoryEntry(
                command.utc,
                item_id,
                before[item_id].state,
                changed[item_id].state,
                command.source,
            )
        )

    for it in new_items:
        entries.append(HistoryEntry(command.utc, it.id, None, "active", command.source))
        for ref in it.replaces:
            change_entry(ref)
    for item_id in order:
        change_entry(item_id)
    return entries


def _check_new_items(
    command: Command, frames: dict[tuple[str, int], _Frame] | None, record: str
) -> None:
    """The frame of each new item must be in shot.json with an image file; a club box stays in
    the frame (section 5.9.3)."""
    for raw in command.new_items:
        camera, frame_no = raw.get("camera"), raw.get("frame")
        frame = (
            frames.get((camera, frame_no))
            if frames is not None and isinstance(camera, str) and _is_int(frame_no)
            else None
        )
        if frame is None:
            raise ValueError(
                f"{record}: camera {camera} frame {frame_no} is not in shot.json or has no image"
            )
        if raw.get("type") != "club" or frame.width is None or frame.height is None:
            continue
        x_max, y_max = frame.width - 0.5, frame.height - 0.5
        box = [raw.get(n) for n in ("box_x_min", "box_y_min", "box_x_max", "box_y_max")]
        if not all(_is_number(v) for v in box):
            continue  # apply_command gives the error
        if box[0] < -0.5 or box[1] < -0.5 or box[2] > x_max or box[3] > y_max:
            raise ValueError(
                f"{record}: the club box is not in the frame (-0.5 to {x_max}, -0.5 to {y_max})"
            )


# ---------------------------------------------------------------- private: small helpers


def _next_id(annotations: Annotations) -> int:
    ids = [it.id for it in annotations.items]
    ids.extend(h.id for h in annotations.history)
    for raw in annotations.ignored:
        if isinstance(raw, Mapping) and _is_int(raw.get("id")):
            ids.append(raw["id"])
    return max(ids, default=0) + 1


def _history_to_json(entry: HistoryEntry) -> dict[str, Any]:
    out: dict[str, Any] = {
        "utc": entry.utc,
        "id": entry.id,
        "old": entry.old,
        "new": entry.new,
        "source": entry.source,
    }
    for key, value in entry.extra.items():
        if key not in out:
            out[key] = _json_copy(value)
    return out


def _json_copy(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _json_copy(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_copy(v) for v in value]
    return value


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return math.isfinite(value)


def _ids_text(ids: Sequence[int]) -> str:
    return ", ".join(str(i) for i in ids)
