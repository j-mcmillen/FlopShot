"""The logic of the labelling view (task V9-T2, issue #107), without Qt.

The view shows one frame of one camera with its current image labels (``annotations.json``,
shot record format section 5.9). Each change of the person is one ``Command`` of the image
label store (``flopshot.storage.annotations``). This module makes these commands from the
state of the view; it does not read or write a file.

Words:

- **Draft.** A change of the geometry or of ``flash``, ``at_rest`` or ``partial`` of one item
  that the person made in the view (with the keys or the mouse) and that is not written yet.
  The view writes a draft when the person confirms the item (Space), selects another item,
  goes to another frame or completes the frame. A draft of a changed geometry gives a
  correction; a draft without a change of the geometry gives a confirmation (section 5.9.5).
- **Object.** The current items of the different sources for one ball image or one club head
  image (section 5.9.5, "two sources"). Two items are of the same object if they agree
  (``agree``). A confirmation or a correction replaces all the items of the object.

Complete a frame (section 5.9.6): the person tells that the items in the view are correct and
complete. Each current item of a different source that the person did not remove gets a
confirmation (or a correction, if it has a draft of a changed geometry). Thus a frame with
correct items of the finder needs one key (Enter).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from flopshot.storage import annotations as store
from flopshot.storage.annotations import (
    Annotations,
    Command,
    FrameState,
    Item,
    NewBall,
    NewClub,
    NewTag,
    Resolution,
)

#: Two ball circles agree if their centres are within this distance (pixels) ...
BALL_CENTRE_AGREE_PX = 3.0
#: ... and their radii within this difference (section 5.9.5, first values).
BALL_RADIUS_AGREE_PX = 2.0
#: Two club boxes agree if each edge and the club point are within this distance (pixels).
#: First value; the review queue (task V9-T4) can change it.
CLUB_AGREE_PX = 3.0
#: The smallest radius of a ball circle and the smallest side of a club box (pixels).
MIN_RADIUS = 2.0
MIN_BOX_SIDE = 2.0
#: The kinds that Enter completes, and Shift+Enter.
KINDS_ALL: tuple[str, ...] = ("ball", "club")
KINDS_BALL: tuple[str, ...] = ("ball",)

Geometry = NewBall | NewClub


@dataclass(frozen=True)
class FrameRef:
    """One frame of a record that the view can show: camera, frame number and size."""

    camera: str
    frame: int
    width: int
    height: int
    flashes: int = 0  # the number of values in flash_us

    @property
    def key(self) -> tuple[str, int]:
        return (self.camera, self.frame)

    @property
    def name(self) -> str:
        return f"camera {self.camera.upper()}, frame {self.frame}"


def frames_of(record: Any) -> list[FrameRef]:
    """The frames of a shot record that have an image: camera A first, in the frame order."""
    cameras = getattr(record, "cameras", None) or {}
    out: list[FrameRef] = []
    for camera in sorted(cameras):
        for frame in sorted(getattr(cameras[camera], "frames", []) or [], key=lambda f: f.frame):
            if frame.status != "ok" or frame.width is None or frame.height is None:
                continue
            out.append(
                FrameRef(
                    camera,
                    int(frame.frame),
                    int(frame.width),
                    int(frame.height),
                    len(frame.flash_us or ()),
                )
            )
    return out


# ---------------------------------------------------------------- items of a frame


def frame_items(annotations: Annotations, camera: str, frame: int) -> list[Item]:
    """The current ball circles and club boxes of the frame, from left to right (the order of
    Tab). Ties: balls first, then the item id."""
    items = [
        i
        for i in annotations.current_items(camera=camera, frame=frame)
        if i.type in ("ball", "club") and _has_geometry(i)
    ]
    return sorted(items, key=lambda i: (_left(i), i.type != "ball", i.id))


def frame_tags(annotations: Annotations, camera: str, frame: int) -> list[Item]:
    return sorted(
        annotations.current_items(camera=camera, frame=frame, type="tag"), key=lambda i: i.id
    )


def _has_geometry(item: Item) -> bool:
    if item.type == "ball":
        return None not in (item.x, item.y, item.r)
    return None not in (item.box_x_min, item.box_y_min, item.box_x_max, item.box_y_max)


def _left(item: Item) -> float:
    if item.type == "club" and item.box_x_min is not None:
        return float(item.box_x_min)
    return float((item.x or 0.0) - (item.r or 0.0))


def geometry_of(item: Item) -> Geometry:
    if item.type == "ball":
        return NewBall(
            float(item.x or 0.0),
            float(item.y or 0.0),
            float(item.r or 0.0),
            flash=item.flash,
            at_rest=item.at_rest,
            partial=bool(item.partial),
        )
    box = (item.box_x_min, item.box_y_min, item.box_x_max, item.box_y_max)
    x_min, y_min, x_max, y_max = (float(v or 0.0) for v in box)
    x = float(item.x) if item.x is not None else (x_min + x_max) / 2
    y = float(item.y) if item.y is not None else (y_min + y_max) / 2
    return NewClub(x_min, y_min, x_max, y_max, x, y, flash=item.flash, partial=bool(item.partial))


def same_shape(a: Geometry, b: Geometry) -> bool:
    """True if the geometry (not flash, at_rest, partial) is the same."""
    if isinstance(a, NewBall) and isinstance(b, NewBall):
        return (a.x, a.y, a.r) == (b.x, b.y, b.r)
    if isinstance(a, NewClub) and isinstance(b, NewClub):
        return _club_values(a) == _club_values(b)
    return False


def _club_values(c: NewClub) -> tuple[float, ...]:
    return (c.box_x_min, c.box_y_min, c.box_x_max, c.box_y_max, c.x, c.y)


# ---------------------------------------------------------------- changes of the geometry


def move(geometry: Geometry, dx: float, dy: float, frame: FrameRef | None = None) -> Geometry:
    if isinstance(geometry, NewBall):
        return replace(geometry, x=geometry.x + dx, y=geometry.y + dy)
    if frame is not None:  # the box stays in the frame (section 5.9.3)
        low_x, high_x = -0.5 - geometry.box_x_min, frame.width - 0.5 - geometry.box_x_max
        low_y, high_y = -0.5 - geometry.box_y_min, frame.height - 0.5 - geometry.box_y_max
        dx = min(max(dx, low_x), high_x)
        dy = min(max(dy, low_y), high_y)
    return replace(
        geometry,
        box_x_min=geometry.box_x_min + dx,
        box_x_max=geometry.box_x_max + dx,
        box_y_min=geometry.box_y_min + dy,
        box_y_max=geometry.box_y_max + dy,
        x=geometry.x + dx,
        y=geometry.y + dy,
    )


def move_point(geometry: Geometry, dx: float, dy: float) -> Geometry:
    """Move the club point only; it stays in its box. A ball does not change."""
    if not isinstance(geometry, NewClub):
        return geometry
    x = min(max(geometry.x + dx, geometry.box_x_min), geometry.box_x_max)
    y = min(max(geometry.y + dy, geometry.box_y_min), geometry.box_y_max)
    return replace(geometry, x=x, y=y)


def resize(geometry: Geometry, step: float, frame: FrameRef | None = None) -> Geometry:
    """A ball: the radius changes by ``step``. A club: each edge moves out by ``step``."""
    if isinstance(geometry, NewBall):
        return replace(geometry, r=max(MIN_RADIUS, geometry.r + step))
    cx = (geometry.box_x_min + geometry.box_x_max) / 2
    cy = (geometry.box_y_min + geometry.box_y_max) / 2
    half_w = max(MIN_BOX_SIDE / 2, (geometry.box_x_max - geometry.box_x_min) / 2 + step)
    half_h = max(MIN_BOX_SIDE / 2, (geometry.box_y_max - geometry.box_y_min) / 2 + step)
    return club_box(cx - half_w, cy - half_h, cx + half_w, cy + half_h, frame, geometry)


def club_box(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    frame: FrameRef | None = None,
    old: NewClub | None = None,
) -> NewClub:
    """A club box from two corners, in the frame. The club point: the old point if it is in
    the new box, else the centre of the box (section 5.9.3: the tool puts it at the centre)."""
    x_min, x_max = sorted((x0, x1))
    y_min, y_max = sorted((y0, y1))
    if frame is not None:
        x_min, x_max = max(x_min, -0.5), min(x_max, frame.width - 0.5)
        y_min, y_max = max(y_min, -0.5), min(y_max, frame.height - 0.5)
    if x_max - x_min < MIN_BOX_SIDE:
        x_max = x_min + MIN_BOX_SIDE
    if y_max - y_min < MIN_BOX_SIDE:
        y_max = y_min + MIN_BOX_SIDE
    x, y = (x_min + x_max) / 2, (y_min + y_max) / 2
    flash, partial = None, False
    if old is not None:
        flash, partial = old.flash, old.partial
        if x_min <= old.x <= x_max and y_min <= old.y <= y_max:
            x, y = old.x, old.y
    return NewClub(x_min, y_min, x_max, y_max, x, y, flash=flash, partial=partial)


def ball_circle(cx: float, cy: float, r: float) -> NewBall:
    return NewBall(cx, cy, max(MIN_RADIUS, r))


def with_attributes(
    geometry: Geometry,
    *,
    flash: int | None | str = "keep",
    at_rest: bool | None | str = "keep",
    partial: bool | str = "keep",
) -> Geometry:
    values: dict[str, Any] = {}
    if flash != "keep":
        values.update(flash=flash)
    if partial != "keep":
        values.update(partial=partial)
    if at_rest != "keep" and isinstance(geometry, NewBall):
        values.update(at_rest=at_rest)
    return replace(geometry, **values) if values else geometry


# ---------------------------------------------------------------- objects of two sources


def agree(a: Item, b: Item) -> bool:
    """True if two items with geometry are for the same object (section 5.9.5)."""
    if a.type != b.type:
        return False
    ga, gb = geometry_of(a), geometry_of(b)
    if isinstance(ga, NewBall) and isinstance(gb, NewBall):
        return (
            math.hypot(ga.x - gb.x, ga.y - gb.y) <= BALL_CENTRE_AGREE_PX
            and abs(ga.r - gb.r) <= BALL_RADIUS_AGREE_PX
        )
    if isinstance(ga, NewClub) and isinstance(gb, NewClub):
        return all(
            abs(u - v) <= CLUB_AGREE_PX
            for u, v in zip(_club_values(ga), _club_values(gb), strict=True)
        )
    return False


def same_source(a: Item, b: Item) -> bool:
    if a.source == "human" or b.source == "human":
        return a.source == b.source
    return (a.source, a.source_version) == (b.source, b.source_version)


def object_of(item: Item, items: Iterable[Item]) -> list[Item]:
    """The item and the current items of other sources that agree with it: for each other
    source, the nearest item that agrees. The item is first."""
    out = [item]
    best: dict[tuple[str, str | None], tuple[float, Item]] = {}
    for other in items:
        if other.id == item.id or same_source(other, item) or not agree(item, other):
            continue
        key = (other.source, None if other.source == "human" else other.source_version)
        distance = _distance(item, other)
        if key not in best or distance < best[key][0]:
            best[key] = (distance, other)
    out += [entry[1] for entry in sorted(best.values(), key=lambda e: e[1].id)]
    return out


def _distance(a: Item, b: Item) -> float:
    return math.hypot((a.x or 0.0) - (b.x or 0.0), (a.y or 0.0) - (b.y or 0.0))


def objects(items: Sequence[Item]) -> list[list[Item]]:
    """The items of one frame and one kind as objects: each item is in one object only.
    The human items come first (they decide the object), then the other items by id."""
    order = sorted(items, key=lambda i: (i.source != "human", i.id))
    used: set[int] = set()
    out: list[list[Item]] = []
    for item in order:
        if item.id in used:
            continue
        group = object_of(item, [o for o in order if o.id not in used])
        used.update(i.id for i in group)
        out.append(group)
    return out


# ---------------------------------------------------------------- drafts and commands


@dataclass(frozen=True)
class Draft:
    """The not written change of one item (see the module text)."""

    item_id: int
    geometry: Geometry

    def changes_shape(self, item: Item) -> bool:
        return not same_shape(self.geometry, geometry_of(item))

    def changes_anything(self, item: Item) -> bool:
        return self.geometry != geometry_of(item)


def item_command(
    annotations: Annotations, item: Item, draft: Draft | None, utc: str
) -> Command | None:
    """Space on an item: a correction (draft of a changed geometry) or a confirmation of the
    item and of the items of other sources of the same object. None: nothing to write (a
    human item without a change)."""
    geometry = draft.geometry if draft is not None else geometry_of(item)
    if item.source == "human" and (draft is None or not draft.changes_anything(item)):
        return None
    group = object_of(item, frame_items(annotations, item.camera, item.frame))
    ids = [i.id for i in group]
    if draft is not None and draft.changes_shape(item):
        return store.correct(annotations, ids, geometry, utc, **flags_of(geometry))
    # Without a draft, the confirmation keeps the old values (store.KEEP); with a draft, the
    # values of the draft are used, also None ("not known") and partial False.
    flags = flags_of(geometry) if draft is not None else {}
    return store.confirm(annotations, ids, item.id, utc, **flags)


def flags_of(geometry: Geometry) -> dict[str, Any]:
    """``flash``, ``at_rest`` and ``partial`` of a geometry as values that the store uses as
    they are (not ``store.KEEP``). A club has no ``at_rest``."""
    at_rest = geometry.at_rest if isinstance(geometry, NewBall) else None
    return {"flash": geometry.flash, "at_rest": at_rest, "partial": geometry.partial}


def complete_resolutions(
    annotations: Annotations,
    camera: str,
    frame: int,
    kinds: Sequence[str],
    drafts: dict[int, Draft],
) -> list[Resolution]:
    """The resolution of each current item of ``kinds`` from a source that is not "human":
    confirm (or correct, with a draft of a changed geometry) the item and the items of the
    same object, also a human item of the same object (it is replaced too: no copy)."""
    items = [i for i in frame_items(annotations, camera, frame) if i.type in kinds]
    out: list[Resolution] = []
    for group in objects(items):
        if all(i.source == "human" for i in group):
            continue
        # The item that decides: a human item, else an item with a draft, else the item
        # with the highest confidence.
        with_draft = [i for i in group if i.id in drafts]
        human = [i for i in group if i.source == "human"]
        lead = (human or with_draft or sorted(group, key=lambda i: -(i.confidence or 0.0)))[0]
        draft = drafts.get(lead.id)
        ids = tuple(i.id for i in group)
        if draft is not None and draft.changes_shape(lead):
            out.append(
                Resolution("correct", ids, geometry=draft.geometry, **flags_of(draft.geometry))
            )
            continue
        # Without a draft: the old values (store.KEEP). With a draft: its values.
        flags = flags_of(draft.geometry) if draft is not None else {}
        out.append(Resolution("confirm", ids, selected=lead.id, **flags))
    return out


def unresolved(
    annotations: Annotations, camera: str, frame: int, kinds: Sequence[str], command: Command
) -> list[int]:
    """The current items of ``kinds`` from a different source that a completion command does
    not resolve, in ``annotations`` (a newer read of the file). Not empty: a different program
    added an item after the view read the file (section 5.9.6, "Completion fails").

    The view checks this in the write job, because ``write_command`` compares only the states
    that the command changes (see the report of task V9-T2)."""
    changed = {item_id for item_id, _old, _new in command.state_changes}
    return [
        i.id
        for i in annotations.current_items(camera=camera, frame=frame)
        if i.type in kinds and i.source != "human" and i.id not in changed
    ]


def tag_command(
    annotations: Annotations, camera: str, frame: int, tag: str, utc: str
) -> tuple[Command, str]:
    """A tag key: remove the human tag of that name; else confirm the tag of another source;
    else add a human tag. Also gives a text for the message line."""
    current = [t for t in frame_tags(annotations, camera, frame) if t.tag == tag]
    human = [t for t in current if t.source == "human"]
    if human:
        return store.remove(annotations, [t.id for t in human], utc), f"Tag {tag} removed."
    if current:
        ids = [t.id for t in current]
        return store.confirm(annotations, ids, current[0].id, utc), f"Tag {tag} confirmed."
    command = store.add_items(
        annotations,
        source="human",
        source_version=None,
        camera=camera,
        frame=frame,
        items=[NewTag(tag)],
        utc=utc,
    )
    return command, f"Tag {tag} added."


def add_command(annotations: Annotations, frame: FrameRef, geometry: Geometry, utc: str) -> Command:
    return store.add_items(
        annotations,
        source="human",
        source_version=None,
        camera=frame.camera,
        frame=frame.frame,
        items=[geometry],
        utc=utc,
    )


def new_item_ids(before: Annotations, after: Annotations) -> list[int]:
    old = {i.id for i in before.items}
    return [i.id for i in after.items if i.id not in old]


# ---------------------------------------------------------------- texts

STATE_TEXT = {
    FrameState.NOT_EXAMINED: "not examined",
    FrameState.SOURCE_ONLY: "examined by a source, not by a person",
    FrameState.HUMAN_WITH_LABELS: "complete",
    FrameState.HUMAN_NO_OBJECT: "complete, no object",
}


def frame_state_text(annotations: Annotations, camera: str, frame: int) -> str:
    parts = []
    for kind in KINDS_ALL:
        state = store.frame_state(annotations, camera, frame, kind)  # type: ignore[arg-type]
        parts.append(f"{kind}: {STATE_TEXT.get(state, str(state))}")
    return "; ".join(parts)


def frame_done(annotations: Annotations, camera: str, frame: int, kind: str = "ball") -> bool:
    """True if a person completed the frame for the kind."""
    state = store.frame_state(annotations, camera, frame, kind)  # type: ignore[arg-type]
    return state in (FrameState.HUMAN_WITH_LABELS, FrameState.HUMAN_NO_OBJECT)


def source_text(item: Item) -> str:
    if item.source == "human":
        return "person"
    version = f" {item.source_version}" if item.source_version else ""
    return f"{item.source}{version}"


def item_text(item: Item, draft: Draft | None = None) -> str:
    """One line of the item list: type, values, source and confidence."""
    geometry = draft.geometry if draft is not None else geometry_of(item)
    if isinstance(geometry, NewBall):
        values = f"ball ({geometry.x:.1f}, {geometry.y:.1f}) r {geometry.r:.1f}"
        if geometry.at_rest:
            values += ", at rest"
    else:
        width = geometry.box_x_max - geometry.box_x_min
        height = geometry.box_y_max - geometry.box_y_min
        values = f"club ({geometry.x:.1f}, {geometry.y:.1f}) box {width:.0f} x {height:.0f}"
    flash = "-" if geometry.flash is None else str(geometry.flash)
    values += f", flash {flash}"
    if geometry.partial:
        values += ", partial"
    confidence = "" if item.confidence is None else f" {item.confidence:.2f}"
    changed = (
        " (changed, not written)" if draft is not None and draft.changes_anything(item) else ""
    )
    return f"#{item.id} {values}  [{source_text(item)}{confidence}]{changed}"


def tag_text(item: Item) -> str:
    confidence = "" if item.confidence is None else f" {item.confidence:.2f}"
    return f"{item.tag} [{source_text(item)}{confidence}]"
