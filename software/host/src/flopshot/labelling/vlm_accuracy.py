"""Accuracy report of the VLM labels against the human labels (task V10-T3, issue #113).

Shot record format section 5.9.5: the accuracy of a source is the difference between its
items and the human items that replace them. A confirmation has the difference 0. This module
reads ``annotations.json`` of shot records (only through ``read_annotations``) and compares,
for each model (``source_version``) and prompt version (``prompt_version``), the items of each
VLM examination with the human labels of the same frame. The rules are in
``software/docs/vision-plan.md``, Vision 10, "The accuracy report (task V10-T3)".

It never reads ``truth.json``: the reference is the human labels. The session tells if the
images are synthetic (the synthetic mark of ``session.json``, format section 6.1).

Command: ``python -m flopshot.labelling.vlm_accuracy <folders> --json <file> --text <file>``.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flopshot.storage import names
from flopshot.storage.annotations import Annotations, Item, read_annotations
from flopshot.storage.model import synthetic_mark
from flopshot.storage.reader import list_records

SOURCE = "vlm"
KINDS = ("ball", "club")
#: The first target of the milestone Vision 10: a report for 200 images.
TARGET_FRAMES = 200
REPORT_FORMAT = "flopshot-vlm-accuracy"
REPORT_VERSION = 1

GroupKey = tuple[str, str, str]  # (model, prompt version, "synthetic" or "real")


# ---------------------------------------------------------------- the values


def percentile(values: Sequence[float], q: float) -> float | None:
    """The percentile ``q`` (0 to 100) with linear interpolation. None for no value."""
    data = sorted(values)
    if not data:
        return None
    pos = (len(data) - 1) * q / 100.0
    low = math.floor(pos)
    high = math.ceil(pos)
    return data[low] + (data[high] - data[low]) * (pos - low)


def stats(values: Sequence[float]) -> dict[str, Any]:
    def rounded(v: float | None) -> float | None:
        return None if v is None else round(v, 3)

    return {
        "n": len(values),
        "median": rounded(percentile(values, 50)),
        "p90": rounded(percentile(values, 90)),
        "max": rounded(max(values)) if values else None,
    }


@dataclass
class KindCounts:
    matched: int = 0  # VLM items with a current human item (confirmed or corrected)
    confirmed: int = 0  # of these: the person accepted the geometry (difference 0)
    missed: int = 0  # current human items that no VLM item of the examination gave
    false: int = 0  # VLM items that the person removed (the object is not there)
    errors: dict[str, list[float]] = field(default_factory=dict)

    def add_error(self, name: str, value: float) -> None:
        self.errors.setdefault(name, []).append(float(value))

    def to_json(self) -> dict[str, Any]:
        return {
            "matched": self.matched,
            "confirmed": self.confirmed,
            "missed": self.missed,
            "false": self.false,
            "errors_px": {name: stats(v) for name, v in sorted(self.errors.items())},
        }


@dataclass
class TagCounts:
    confirmed: int = 0  # a VLM tag that a person accepted
    false: int = 0  # a VLM tag that a person removed
    missed: int = 0  # a human tag of a reviewed frame that the VLM did not give
    open: int = 0  # a VLM tag that nobody decided yet

    @property
    def agreement(self) -> float | None:
        total = self.confirmed + self.false + self.missed
        return None if total == 0 else round(self.confirmed / total, 4)

    def to_json(self) -> dict[str, Any]:
        return {
            "confirmed": self.confirmed,
            "false": self.false,
            "missed": self.missed,
            "open": self.open,
            "agreement": self.agreement,
        }


@dataclass
class Group:
    """The result of one model, one prompt version and one type of images."""

    model: str
    prompt_version: str
    images: str  # "synthetic" or "real"
    frames: set[tuple[str, str, int]] = field(default_factory=set)  # reviewed frames
    frames_not_reviewed: set[tuple[str, str, int]] = field(default_factory=set)
    records: set[str] = field(default_factory=set)
    sessions: set[str] = field(default_factory=set)
    kinds: dict[str, KindCounts] = field(default_factory=lambda: {k: KindCounts() for k in KINDS})
    tags: dict[str, TagCounts] = field(default_factory=dict)

    def tag(self, name: str) -> TagCounts:
        return self.tags.setdefault(name, TagCounts())

    def to_json(self) -> dict[str, Any]:
        all_tags = TagCounts(
            confirmed=sum(t.confirmed for t in self.tags.values()),
            false=sum(t.false for t in self.tags.values()),
            missed=sum(t.missed for t in self.tags.values()),
            open=sum(t.open for t in self.tags.values()),
        )
        return {
            "model": self.model,
            "prompt_version": self.prompt_version,
            "images": self.images,
            "frames_reviewed": len(self.frames),
            "frames_not_reviewed": len(self.frames_not_reviewed - self.frames),
            "records": len(self.records),
            "sessions": len(self.sessions),
            "ball": self.kinds["ball"].to_json(),
            "club": self.kinds["club"].to_json(),
            "tags": {
                "all": all_tags.to_json(),
                **{name: t.to_json() for name, t in sorted(self.tags.items())},
            },
        }


# ---------------------------------------------------------------- one record


def _replacement_map(annotations: Annotations) -> dict[int, Item]:
    """Map each item id to the newest human item that directly replaces it."""
    by_replaced: dict[int, Item] = {}
    for it in annotations.items:
        if it.source == "human":
            for old in it.replaces:
                # The newest human item wins if two replace the same id (an undo and a redo).
                if old not in by_replaced or it.id > by_replaced[old].id:
                    by_replaced[old] = it
    return by_replaced


def _final_human(by_replaced: dict[int, Item], item: Item) -> Item | None:
    """The last human item in the chain of replacements of ``item``, or None if no human item
    replaced it. The chain follows each human item that replaces the one before."""
    seen: set[int] = set()
    current = by_replaced.get(item.id)
    while current is not None and current.id not in seen:
        seen.add(current.id)
        nxt = by_replaced.get(current.id)
        if nxt is None:
            return current
        current = nxt
    return current


def _ball_errors(vlm: Item, human: Item, counts: KindCounts) -> None:
    assert vlm.x is not None and vlm.y is not None and vlm.r is not None
    assert human.x is not None and human.y is not None and human.r is not None
    counts.add_error("centre", math.hypot(vlm.x - human.x, vlm.y - human.y))
    counts.add_error("radius", abs(vlm.r - human.r))


def _club_errors(vlm: Item, human: Item, counts: KindCounts) -> None:
    assert vlm.x is not None and vlm.y is not None and human.x is not None and human.y is not None
    edges = ("box_x_min", "box_y_min", "box_x_max", "box_y_max")
    counts.add_error(
        "box_edge_max", max(abs(float(getattr(vlm, e)) - float(getattr(human, e))) for e in edges)
    )
    counts.add_error("club_point", math.hypot(vlm.x - human.x, vlm.y - human.y))


def _history_index(annotations: Annotations) -> dict[int, list[Any]]:
    by_id: dict[int, list[Any]] = {}
    for entry in annotations.history:
        by_id.setdefault(entry.id, []).append(entry)
    return by_id


def _outdated_utc(history_by_id: dict[int, list[Any]], item: Item) -> str | None:
    """When the item became "outdated" (a newer examination of the same source), or None."""
    times = [h.utc for h in history_by_id.get(item.id, ()) if h.new == "outdated"]
    return min(times) if times else None


def _current_at(history_by_id: dict[int, list[Any]], item: Item, utc: str) -> bool:
    """True if ``item`` was made at or before ``utc`` and was current at ``utc`` (the last
    history entry of the item at or before ``utc`` gives "active")."""
    if item.created_utc > utc:
        return False
    state = None
    for h in history_by_id.get(item.id, ()):
        if h.utc <= utc:
            state = h.new
    return state == "active"


def _reviewed(
    annotations: Annotations, history_by_id: dict[int, list[Any]], exam: Item, kind: str
) -> bool:
    """True if a person examined the frame for ``kind`` after the VLM examination ``exam``,
    and before a newer examination of the same source outdated it (then the person did not
    see its items)."""
    end = _outdated_utc(history_by_id, exam)
    return any(
        e.kind == kind
        and e.created_utc >= exam.created_utc
        and (end is None or e.created_utc < end)
        for e in annotations.current_items(
            camera=exam.camera, frame=exam.frame, type="examination", source="human"
        )
    )


def add_record(
    groups: dict[GroupKey, Group],
    annotations: Annotations,
    *,
    images: str,
    session: str,
    record: str,
) -> None:
    """Add the VLM examinations of one record to ``groups`` (see the module text and the
    vision plan for the rules)."""
    items = annotations.items
    by_replaced = _replacement_map(annotations)
    history_by_id = _history_index(annotations)
    # The newest VLM examination of each model, prompt version, frame and kind. Its items are
    # the items of the same command: the same source version, frame and time.
    newest: dict[tuple[str, str, str, int, str], Item] = {}
    for it in items:
        if it.source != SOURCE or it.type != "examination" or it.kind not in KINDS:
            continue
        key = (str(it.source_version), str(it.prompt_version), it.camera, it.frame, it.kind)
        if key not in newest or it.id > newest[key].id:
            newest[key] = it
    tag_runs: dict[tuple[str, str, str, int], list[Item]] = {}
    for (model, prompt, camera, frame, kind), exam in sorted(newest.items()):
        group = groups.setdefault((model, prompt, images), Group(model, prompt, images))
        frame_id = (f"{session}/{record}", camera, frame)
        run = [
            it
            for it in items
            if it.source == SOURCE
            and it.type == kind
            and it.source_version == exam.source_version
            and it.prompt_version == exam.prompt_version
            and it.camera == camera
            and it.frame == frame
            and it.created_utc == exam.created_utc
        ]
        tag_key = (model, prompt, camera, frame)
        tag_runs.setdefault(tag_key, []).append(exam)
        if not _reviewed(annotations, history_by_id, exam, kind):
            group.frames_not_reviewed.add(frame_id)
            continue
        group.frames.add(frame_id)
        group.records.add(f"{session}/{record}")
        group.sessions.add(session)
        counts = group.kinds[kind]
        humans = {
            h.id: h
            for h in annotations.current_items(
                camera=camera, frame=frame, type=kind, source="human"
            )
        }
        used: set[int] = set()
        for vlm in run:
            human = _final_human(by_replaced, vlm)
            if human is None and vlm.state == "outdated":
                continue  # not expected: the examination was reviewed before it was outdated
            if human is None or human.state != "active" or human.id not in humans:
                counts.false += 1
                continue
            if human.id in used:  # a second VLM item for one object
                counts.false += 1
                continue
            used.add(human.id)
            counts.matched += 1
            counts.confirmed += int(human.confirmed_from == vlm.id)
            if kind == "ball":
                _ball_errors(vlm, human, counts)
            else:
                _club_errors(vlm, human, counts)
        counts.missed += len(set(humans) - used)
    _add_tags(groups, annotations, by_replaced, history_by_id, images, tag_runs)


def _add_tags(
    groups: dict[GroupKey, Group],
    annotations: Annotations,
    by_replaced: dict[int, Item],
    history_by_id: dict[int, list[Any]],
    images: str,
    runs: dict[tuple[str, str, str, int], list[Item]],
) -> None:
    """Tags: a frame is reviewed for tags if a person examined it (any kind) after the run.
    A tag that nobody decided is "open"."""
    for (model, prompt, camera, frame), exams in runs.items():
        utc = exams[0].created_utc
        group = groups[(model, prompt, images)]
        # The tags of the run: the tags that it wrote, and the tags of the same model that were
        # current when the run was made (the store does not write a tag again, section 5.9.9).
        tags = [
            it
            for it in annotations.items
            if it.source == SOURCE
            and it.type == "tag"
            and str(it.source_version) == model
            and str(it.prompt_version) == prompt
            and it.camera == camera
            and it.frame == frame
            and (it.created_utc == utc or _current_at(history_by_id, it, utc))
        ]
        reviewed = any(_reviewed(annotations, history_by_id, e, str(e.kind)) for e in exams)
        given: set[str] = set()
        for tag in tags:
            name = str(tag.tag)
            given.add(name)
            human = _final_human(by_replaced, tag)
            if human is not None and human.state == "active" and human.tag == name:
                group.tag(name).confirmed += 1
            elif tag.state == "removed" or human is not None:
                group.tag(name).false += 1
            else:
                group.tag(name).open += 1
        if not reviewed:
            continue
        for human in annotations.current_items(
            camera=camera, frame=frame, type="tag", source="human"
        ):
            if human.tag not in given:
                group.tag(str(human.tag)).missed += 1


# ---------------------------------------------------------------- folders


def session_folders(paths: Iterable[Path]) -> list[Path]:
    """The session folders of the paths: a session folder (with session.json) or a folder
    that contains session folders (a data root)."""
    out: list[Path] = []
    for path in paths:
        path = Path(path)
        if (path / names.SESSION_JSON).is_file():
            out.append(path)
        elif path.is_dir():
            out.extend(p for p in sorted(path.iterdir()) if (p / names.SESSION_JSON).is_file())
    return list(dict.fromkeys(out))


def session_images(session: Path) -> str:
    """``"synthetic"`` if session.json has the synthetic mark (format section 6.1), else
    ``"real"``."""
    try:
        data = json.loads((session / names.SESSION_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "real"
    if not isinstance(data, dict):
        return "real"
    return "synthetic" if synthetic_mark(data) is not None else "real"


@dataclass
class Report:
    groups: dict[GroupKey, Group] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    sessions: dict[str, str] = field(default_factory=dict)  # folder -> images

    def to_json(self) -> dict[str, Any]:
        groups = [g.to_json() for _k, g in sorted(self.groups.items())]
        reviewed = sum(g["frames_reviewed"] for g in groups)
        kinds = sorted(set(self.sessions.values()))
        return {
            "format": REPORT_FORMAT,
            "format_version": REPORT_VERSION,
            "reference": "human image labels (annotations.json); truth.json is not read",
            "images": kinds[0] if len(kinds) == 1 else ("mixed" if kinds else "none"),
            "sessions": {
                "synthetic": sum(1 for v in self.sessions.values() if v == "synthetic"),
                "real": sum(1 for v in self.sessions.values() if v == "real"),
            },
            "target_frames": TARGET_FRAMES,
            "frames_reviewed": reviewed,
            "target_met": any(g["frames_reviewed"] >= TARGET_FRAMES for g in groups),
            "groups": groups,
            "problems": self.problems,
        }


def build_report(paths: Iterable[Path]) -> Report:
    report = Report()
    for session in session_folders(paths):
        images = session_images(session)
        report.sessions[str(session)] = images
        try:
            refs = list_records(session)
        except (OSError, ValueError) as exc:
            report.problems.append(f"{session.name}: {exc}")
            continue
        for ref in refs:
            if ref.kind != names.SHOT:
                continue
            try:
                read = read_annotations(ref.path)
            except (OSError, ValueError) as exc:
                report.problems.append(f"{session.name}/{ref.path.name}: {exc}")
                continue
            report.problems.extend(f"{session.name}/{ref.path.name}: {p}" for p in read.problems)
            add_record(
                report.groups,
                read.annotations,
                images=images,
                session=str(session),  # the folder: two roots can have the same name
                record=ref.path.name,
            )
    return report


# ---------------------------------------------------------------- text


def _fmt(value: Any) -> str:
    return "-" if value is None else f"{value:g}" if isinstance(value, float) else str(value)


def report_text(data: dict[str, Any]) -> str:
    """The report as Markdown."""
    lines = [
        "# VLM accuracy report",
        "",
        f"Reference: {data['reference']}.",
        f"Images: **{data['images']}** (sessions: {data['sessions']['synthetic']} synthetic, "
        f"{data['sessions']['real']} real).",
        f"Frames reviewed by a person: {data['frames_reviewed']} "
        f"(target {data['target_frames']} for one model: "
        f"{'met' if data['target_met'] else 'not met'}).",
        "",
    ]
    if not data["groups"]:
        lines.append("No VLM examination found.")
    for g in data["groups"]:
        lines += [
            f"## {g['model']}, prompt version {g['prompt_version']}, {g['images']} images",
            "",
            f"Frames reviewed: {g['frames_reviewed']} (not reviewed yet: "
            f"{g['frames_not_reviewed']}), records: {g['records']}, sessions: {g['sessions']}.",
            "",
            "| Kind | Matched | Confirmed | Missed | False | Error | n | Median px | P90 px "
            "| Max px |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for kind in KINDS:
            k = g[kind]
            errors = k["errors_px"] or {"-": {"n": 0, "median": None, "p90": None, "max": None}}
            for i, (name, s) in enumerate(errors.items()):
                head = (
                    f"| {kind} | {k['matched']} | {k['confirmed']} | {k['missed']} | {k['false']}"
                    if i == 0
                    else "| | | | |"
                )
                lines.append(
                    f"{head} | {name} | {s['n']} | {_fmt(s['median'])} | {_fmt(s['p90'])} "
                    f"| {_fmt(s['max'])} |"
                )
        lines += [
            "",
            "| Tag | Confirmed | False | Missed | Open | Agreement |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for name, t in g["tags"].items():
            lines.append(
                f"| {name} | {t['confirmed']} | {t['false']} | {t['missed']} | {t['open']} "
                f"| {_fmt(t['agreement'])} |"
            )
        lines.append("")
    if data["problems"]:
        lines += ["## Problems", ""] + [f"- {p}" for p in data["problems"][:50]] + [""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m flopshot.labelling.vlm_accuracy",
        description="Accuracy of the VLM labels against the human labels (task V10-T3).",
    )
    parser.add_argument("folders", nargs="+", type=Path, help="session folders or data roots")
    parser.add_argument("--json", type=Path, help="write the report as JSON to this file")
    parser.add_argument("--text", type=Path, help="write the report as Markdown to this file")
    args = parser.parse_args(argv)
    data = build_report(args.folders).to_json()
    text = report_text(data)
    if args.json:
        args.json.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if args.text:
        args.text.write_text(text, encoding="utf-8")
    if not args.json and not args.text:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
