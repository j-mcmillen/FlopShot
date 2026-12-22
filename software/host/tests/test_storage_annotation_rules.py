"""The rules of an annotation item (issue #363): one table for the two paths, the reader of
``annotations.json`` and the builders of a new item. The table was made on the code that had the
rules two times. The accepted and the refused items, the type of the error and, for an item with
one fault, the text do not change. For a new item with two faults the text names one of them: the
sequence of the checks is not a part of the interface."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from label_rig import copy_session

from flopshot.storage import annotations as an

UTC = "2026-12-21T09:00:00.000000Z"
OK = ""  # accepted
SOURCE = {"source": "finder", "source_version": "classic 1.0"}
BALL = {"x": 300.0, "y": 400.0, "r": 45.0, "flash": None, "at_rest": None, "partial": False}
CLUB = {
    "box_x_min": 100.0,
    "box_y_min": 200.0,
    "box_x_max": 190.0,
    "box_y_max": 290.0,
    "x": 145.0,
    "y": 245.0,
    "flash": None,
    "partial": False,
}
TAG = {"tag": "glare", "note": ""}
NAN, INF = math.nan, math.inf

#: type, changed fields, the text of the reader, the text of the builder (OK: accepted).
#: The rows of the first part have the same decision in the two paths.
SAME = [
    ("ball", {}, OK, OK),
    ("ball", {"x": 300, "r": 1}, OK, OK),
    ("ball", {"x": -5000.0}, OK, OK),
    ("ball", {"flash": 0, "at_rest": False, "partial": True}, OK, OK),
    ("ball", {"confidence": 0}, OK, OK),
    ("ball", {"confidence": 1.0}, OK, OK),
    ("ball", {"confidence": None}, OK, OK),
    ("club", {"flash": 3, "partial": True, "confidence": 0.5}, OK, OK),
    ("tag", {"tag": "user_a1", "note": "a text"}, OK, OK),
    *(
        (
            kind,
            {name: value},
            f"the coordinate {name} is not a finite number",
            f"the coordinate {name} must be a finite number",
        )
        for kind, names in (("ball", ("x", "y", "r")), ("club", tuple(CLUB)[:6]))
        for name in names
        for value in (None, "1", True, NAN, INF, -INF)
    ),
    *(
        ("ball", {"r": r}, "the radius r is not more than 0", "the radius r must be more than 0")
        for r in (0, 0.0, -1.5)
    ),
    *(
        (
            "club",
            {f"box_{axis}_min": value},
            f"box_{axis}_min is not less than box_{axis}_max",
            "the club box must have min < max on each axis",
        )
        for axis, value in (("x", 190.0), ("x", 191), ("y", 290.0), ("y", 500.0))
    ),
    *(
        (kind, {"flash": v}, f"bad flash {v!r}", f"bad flash {v!r}: an index from 0, or None")
        for kind in ("ball", "club")
        for v in (-1, 1.0, "0", True)
    ),
    *(
        ("ball", {"at_rest": v}, "at_rest is not true, false or null", "at_rest must be " + t)
        for t in ("True, False or None",)
        for v in (0, 1, "true")
    ),
    *(
        (kind, {"partial": v}, "partial is not true or false", "partial must be True or False")
        for kind in ("ball", "club")
        for v in (0, 1, "false")
    ),
    *(
        (kind, {"confidence": v}, f"bad confidence {v!r}", f"bad confidence {v!r}: 0 to 1, or None")
        for kind in ("ball", "club", "tag")
        for v in (-0.1, 1.1, "0.5", True, NAN, INF)
    ),
    ("tag", {"tag": ""}, "the tag name is not a text", "bad tag name ''"),
    ("tag", {"tag": None}, "the tag name is not a text", "bad tag name None"),
    ("tag", {"tag": 5}, "the tag name is not a text", "bad tag name 5"),
    ("tag", {"note": 5}, "the note is not a text", "the note of a tag must be a text"),
]
#: The builder refuses these items and the reader accepts them (a newer program, or a person,
#: can write them in the file). The two paths keep this difference.
BUILDER_ONLY = [
    ("ball", {"partial": None}, OK, "partial must be True or False"),
    ("club", {"partial": None}, OK, "partial must be True or False"),
    ("tag", {"note": None}, OK, "the note of a tag must be a text"),
    ("tag", {"tag": "Glare"}, OK, "bad tag name 'Glare'"),
    ("tag", {"tag": "a" * 33}, OK, "bad tag name"),
    ("tag", {"tag": "new_name"}, OK, "unknown tag 'new_name': a user tag starts with 'user_'"),
]
DEFAULTS = {"ball": BALL, "club": CLUB, "tag": TAG}
GEOMETRY: dict[str, Any] = {"ball": an.NewBall, "club": an.NewClub, "tag": an.NewTag}


@pytest.fixture(scope="module")
def record(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_session(tmp_path_factory.mktemp("rules")) / "records" / "0001_shot"


def read_problem(record: Path, item: dict[str, Any]) -> str:
    """The reason for which the reader ignores the item (OK: it does not)."""
    history = [{"utc": UTC, "id": item["id"], "old": None, "new": item["state"], "source": "x"}]
    data = {"format": an.FORMAT, "format_version": 1, "items": [item], "history": history}
    (record / an.FILE_NAME).write_text(json.dumps(data), encoding="utf-8")
    result = an.read_annotations(record)
    if len(result.annotations.items) == 1:
        assert result.problems == ()
        return OK
    (problem,) = result.problems
    return problem.removeprefix(f"item {item['id']}: ").removesuffix("; ignored")


def file_item(kind: str, fields: dict[str, Any]) -> dict[str, Any]:
    head = {"id": 1, "type": kind, "camera": "a", "frame": 0, **SOURCE, "created_utc": UTC}
    return {**head, "state": "active", **DEFAULTS[kind], **fields}


@pytest.mark.parametrize(("kind", "fields", "read", "build"), [*SAME, *BUILDER_ONLY])
def test_the_two_paths_accept_and_refuse_the_same_items_as_before(
    record: Path, kind: str, fields: dict[str, Any], read: str, build: str
) -> None:
    assert read_problem(record, file_item(kind, fields)) == read

    geometry = GEOMETRY[kind](**{**DEFAULTS[kind], **fields})
    where: dict[str, Any] = {**SOURCE, "camera": "a", "frame": 0, "utc": UTC}
    if build == OK:
        command = an.add_items(an.Annotations(), items=[geometry], **where)
        (item,) = an.apply_command(an.Annotations(), command).items
        for name, value in {**DEFAULTS[kind], **fields}.items():
            assert getattr(item, name) == value
        return
    for call in (
        lambda: an.add_items(an.Annotations(), items=[geometry], **where),
        lambda: an.examine(an.Annotations(), kinds=["ball", "club"], items=[geometry], **where),
    ):
        with pytest.raises(ValueError) as error:
            call()
        if kind == "tag" and "tag" in fields:
            assert str(error.value).startswith(build)
        else:
            assert str(error.value) == build


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        ("ball", {"r": {}, "partial": ""}),
        ("ball", {"confidence": 2.0, "x": NAN}),
        ("ball", {"flash": -1, "at_rest": 1}),
        ("club", {"box_x_min": 500.0, "partial": 1}),
        ("tag", {"tag": "", "confidence": -1}),
    ],
)
def test_the_text_for_a_new_item_with_two_faults_names_one_of_them(
    kind: str, fields: dict[str, Any]
) -> None:
    """Refused with ``ValueError``, as before. The old code possibly named the other fault."""
    where: dict[str, Any] = {**SOURCE, "camera": "a", "frame": 0, "utc": UTC}

    def text(changed: dict[str, Any]) -> str:
        geometry = GEOMETRY[kind](**{**DEFAULTS[kind], **changed})
        with pytest.raises(ValueError) as error:
            an.add_items(an.Annotations(), items=[geometry], **where)
        assert type(error.value) is ValueError
        return str(error.value)

    one_fault = {text({name: value}) for name, value in fields.items()}
    assert len(one_fault) == 2
    assert text(fields) in one_fault


@pytest.mark.parametrize(
    ("fields", "text"),
    [
        ({"id": 0}, "the id is not a positive integer"),
        ({"type": "line"}, "unknown type 'line'"),
        ({"camera": "c"}, "bad camera 'c'"),
        ({"frame": -1}, "bad frame -1"),
        ({"frame": True}, "bad frame True"),
        ({"source": "x"}, "bad source 'x'"),
        ({"state": "x"}, "bad state 'x'"),
        ({"created_utc": 5}, "created_utc is not a text"),
        ({"source_version": 5}, "source_version is not a text"),
        ({"prompt_version": 5}, "prompt_version is not a text"),
        ({"replaces": [True]}, "replaces is not a list of ids"),
        ({"replaces": None}, OK),
        ({"confirmed_from": "1"}, "confirmed_from is not an id"),
        # The builder refuses these two; the reader accepts them.
        ({"source": "human", "source_version": None, "confidence": 0.5}, OK),
        ({"source_version": None}, OK),
        # The first problem of an item with two problems.
        ({"flash": -1, "x": None}, "the coordinate x is not a finite number"),
    ],
)
def test_the_reader_checks_the_common_fields(
    record: Path, fields: dict[str, Any], text: str
) -> None:
    assert read_problem(record, file_item("ball", fields)) == text


def test_the_reader_checks_the_kind_of_an_examination(record: Path) -> None:
    item = {k: v for k, v in file_item("ball", {}).items() if k not in BALL}
    assert read_problem(record, {**item, "type": "examination", "kind": "ball"}) == OK
    assert read_problem(record, {**item, "type": "examination", "kind": "tag"}) == "bad kind 'tag'"


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"camera": "c"}, "bad camera 'c'"),
        ({"frame": -1}, "bad frame -1"),
        ({"frame": True}, "bad frame True"),
        ({"kinds": ["tag"]}, "bad kind 'tag': use 'ball' or 'club'"),
        ({"kinds": "ball"}, "kinds must be a list of kinds, not a text"),
        ({"source": "vlm", "prompt_version": 5}, "prompt_version must be a text"),
        ({"prompt_version": "1"}, "only a 'vlm' item has a prompt_version"),
        ({"source_version": " "}, "the source 'finder' needs a source_version"),
        ({"source": "human"}, "examine: bad source 'human': use 'finder' or 'vlm'"),
    ],
)
def test_the_builder_checks_the_common_fields(change: dict[str, Any], text: str) -> None:
    call: dict[str, Any] = {**SOURCE, "camera": "a", "frame": 0, "kinds": ["ball"], "items": []}
    with pytest.raises(ValueError) as error:
        an.examine(an.Annotations(), utc=UTC, **{**call, **change})
    assert str(error.value) == text


def test_a_person_gives_no_confidence_and_the_flags_of_a_correction_are_checked() -> None:
    human: dict[str, Any] = {"source": "human", "source_version": None, "camera": "a", "frame": 0}
    with pytest.raises(ValueError, match="^a human item has no confidence$"):
        an.add_items(
            an.Annotations(), items=[an.NewBall(1, 2, 3, confidence=0.5)], utc=UTC, **human
        )
    items = [an.NewBall(1.0, 2.0, 3.0), an.NewClub(1.0, 2.0, 3.0, 4.0, 2.0, 3.0)]
    command = an.add_items(an.Annotations(), items=items, utc=UTC, **human)
    current = an.apply_command(an.Annotations(), command)
    for item_id, geometry in enumerate(items, start=1):
        for flags, text in (
            ({"flash": -1}, "bad flash -1: an index from 0, or None"),
            ({"at_rest": 1}, "at_rest must be True, False or None"),  # also for a club
            ({"partial": None}, "partial must be True or False"),
        ):
            with pytest.raises(ValueError) as error:
                an.correct(current, [item_id], geometry, UTC, **flags)
            assert str(error.value) == text
