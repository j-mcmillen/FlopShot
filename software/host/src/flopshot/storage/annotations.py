"""Image label store: reads and writes ``annotations.json`` (task V9-T1, issue #106).

The format is in ``software/docs/shot-record-format.md``, section 5.9. Only this module writes
the file. The other code (the labelling tool, the finder labels, the review queue, the VLM batch
run, the export) reads the file with ``read_annotations`` and changes it with a ``Command``.

CONTRACT (V9/V10 build): the names and the signatures in this file are the interface that the
build agents share. The bodies that raise ``NotImplementedError`` are made by task V9-T1. A change
of a signature needs the agreement of the main session.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

FILE_NAME = "annotations.json"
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
        raise NotImplementedError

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
        raise NotImplementedError


@dataclass(frozen=True)
class ReadResult:
    annotations: Annotations
    problems: tuple[str, ...]  # texts for the user: ignored items, state/history mismatch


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
    """

    action: Literal["confirm", "correct", "remove"]
    item_ids: tuple[int, ...]
    selected: int | None = None
    geometry: NewGeometry | None = None
    flash: int | None = None
    at_rest: bool | None = None
    partial: bool | None = None


@dataclass(frozen=True)
class Command:
    """One command: one write, all or nothing (section 5.9.9). Make it with the builders below.

    ``new_items``: the items to add, without an id (the store gives the ids, in sequence).
    ``state_changes``: (id, old state expected on the disk, new state).
    """

    source: str
    utc: str
    new_items: tuple[Mapping[str, Any], ...]
    state_changes: tuple[tuple[int, str, str], ...]


class ConflictError(RuntimeError):
    """The file on the disk is not in the state that the command expects. Nothing is written."""


class FrameState(StrEnum):
    NOT_EXAMINED = "not_examined"
    SOURCE_ONLY = "source_only"  # examined by "finder" or "vlm", not by a person
    HUMAN_WITH_LABELS = "human_with_labels"
    HUMAN_NO_OBJECT = "human_no_object"


# ---------------------------------------------------------------- reading


def read_annotations(record_dir: Path) -> ReadResult:
    """Read the file of a record. An absent file gives empty ``Annotations`` and no problem.

    Applies the reader rules of section 5.9.9 (the checks against ``shot.json`` and the image
    files included).
    """
    raise NotImplementedError


def frame_state(annotations: Annotations, camera: str, frame: int, kind: Kind) -> FrameState:
    raise NotImplementedError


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
    raise NotImplementedError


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
    raise NotImplementedError


def correct(
    annotations: Annotations, item_ids: Sequence[int], geometry: NewGeometry, utc: str
) -> Command:
    raise NotImplementedError


def confirm(
    annotations: Annotations,
    item_ids: Sequence[int],
    selected: int,
    utc: str,
    *,
    flash: int | None = None,
    at_rest: bool | None = None,
    partial: bool | None = None,
) -> Command:
    raise NotImplementedError


def remove(annotations: Annotations, item_ids: Sequence[int], utc: str) -> Command:
    raise NotImplementedError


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
    raise NotImplementedError


def undo(annotations: Annotations, utc: str) -> Command:
    """Undo (or redo) the last human change (section 5.9.7). Raises ``ConflictError`` when the
    rules refuse it, ``LookupError`` when there is no human change."""
    raise NotImplementedError


def can_undo(annotations: Annotations) -> bool:
    raise NotImplementedError


# ---------------------------------------------------------------- applying and writing


def apply_command(annotations: Annotations, command: Command) -> Annotations:
    """Apply a command in memory. Raises ``ConflictError`` if an ``old`` state does not agree."""
    raise NotImplementedError


def write_command(record_dir: Path, command: Command) -> Annotations:
    """Read the file from the disk, apply the command, write it safely (temporary file
    ``annotations.json.<id>.tmp``, then replace). Refuses a ``.partial`` folder (ValueError).
    The caller holds the session lock or is the storage writer thread. Gives the new content."""
    raise NotImplementedError


def annotations_to_json(annotations: Annotations) -> dict[str, Any]:
    raise NotImplementedError
