"""The image label store (annotations.json, shot record format section 5.9, task V9-T1)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import add_missed, add_shot, make_session

from flopshot.storage import annotations as an
from flopshot.storage.annotations import (
    Annotations,
    ConflictError,
    FrameState,
    NewBall,
    NewClub,
    NewTag,
    Resolution,
)
from flopshot.storage.reader import FormatError

FORMAT_DOC = Path(__file__).resolve().parents[2] / "docs" / "shot-record-format.md"

T_FINDER_A = "2026-12-21T09:00:00.104211Z"
T_FINDER_B = "2026-12-21T09:00:00.131870Z"
T_VLM = "2026-12-21T09:05:12.550031Z"
T_CORRECT = "2026-12-21T10:12:10.020400Z"
T_TAG = "2026-12-21T10:12:18.731002Z"
T_CONFIRM = "2026-12-21T10:12:24.118530Z"
T_COMPLETE = "2026-12-21T10:12:30.442918Z"
FINDER = "classic 0.1.0"
VLM = "claude-sonnet-4-5"


def doc_example() -> dict[str, Any]:
    """The JSON example of section 5.9.11."""
    text = FORMAT_DOC.read_text("utf-8")
    start = text.index("#### 5.9.11 Example")
    block = re.search(r"```json\n(.*?)```", text[start:], re.S)
    assert block is not None
    return json.loads(block.group(1))


@pytest.fixture
def record(tmp_path: Path) -> Path:
    session = make_session(tmp_path)
    return add_shot(session, 1, payload=True)


def build_example(record: Path) -> Annotations:
    """The sequence of section 5.9.11, with the builders and ``write_command``."""

    def run(command: an.Command) -> Annotations:
        return an.write_command(record, command)

    a = an.read_annotations(record).annotations
    a = run(
        an.examine(
            a,
            source="finder",
            source_version=FINDER,
            camera="a",
            frame=0,
            kinds=["ball"],
            items=[
                NewBall(300.2, 560.4, 48.1, confidence=0.98),
                NewBall(533.1, 519.1, 47.1, confidence=0.95),
                NewBall(770.8, 475.8, 42.8, confidence=0.41),
            ],
            utc=T_FINDER_A,
        )
    )
    a = run(
        an.examine(
            a,
            source="finder",
            source_version=FINDER,
            camera="b",
            frame=0,
            kinds=["ball"],
            items=[
                NewBall(372.6, 571.2, 46.6, confidence=0.97),
                NewBall(603.6, 531.3, 46.0, confidence=0.93),
                NewBall(834.6, 491.4, 45.8, confidence=0.91),
            ],
            utc=T_FINDER_B,
        )
    )
    a = run(
        an.examine(
            a,
            source="vlm",
            source_version=VLM,
            prompt_version="1",
            camera="a",
            frame=0,
            kinds=["ball"],
            items=[
                NewBall(534.1, 519.8, 46.5, at_rest=False, confidence=0.8),
                NewBall(765.5, 479.3, 46.0, at_rest=False, partial=True, confidence=0.6),
                NewBall(301.0, 561.0, 48.5, at_rest=True, confidence=0.9),
                NewClub(160.5, 520.5, 249.5, 620.5, 205.3, 571.8, confidence=0.7),
            ],
            utc=T_VLM,
        )
    )
    a = run(an.correct(a, [4, 11], NewBall(766.9, 477.8, 47.3, flash=3, partial=True), T_CORRECT))
    a = run(
        an.add_items(
            a,
            source="human",
            source_version=None,
            camera="a",
            frame=0,
            items=[NewTag("glare")],
            utc=T_TAG,
        )
    )
    a = run(an.confirm(a, [13], 13, T_CONFIRM, flash=1))
    a = run(
        an.complete_frame(
            a,
            "a",
            0,
            ["ball"],
            [
                Resolution("confirm", (2, 12), selected=2, at_rest=True),
                Resolution("confirm", (3, 10), selected=3, flash=2),
            ],
            T_COMPLETE,
        )
    )
    return a


def test_the_builders_give_the_example_of_the_format(record: Path) -> None:
    build_example(record)
    written = json.loads((record / an.FILE_NAME).read_text("utf-8"))
    expected = doc_example()
    assert written["format"] == expected["format"]
    assert written["format_version"] == expected["format_version"]
    assert len(written["items"]) == len(expected["items"])
    for got, want in zip(written["items"], expected["items"], strict=True):
        assert got == want, f"item {want['id']}"
        assert list(got) == list(want), f"field sequence of item {want['id']}"
    assert written["history"] == expected["history"]


def test_the_example_reads_back_with_the_states_of_the_text(record: Path) -> None:
    build_example(record)
    result = an.read_annotations(record)
    assert result.problems == ()
    a = result.annotations
    assert an.frame_state(a, "a", 0, "ball") is FrameState.HUMAN_WITH_LABELS
    assert an.frame_state(a, "a", 0, "club") is FrameState.NOT_EXAMINED
    assert an.frame_state(a, "b", 0, "ball") is FrameState.SOURCE_ONLY
    assert an.frame_state(a, "b", 0, "club") is FrameState.NOT_EXAMINED
    human = a.current_items(camera="a", frame=0, source="human")
    assert [it.id for it in human] == [14, 15, 16, 17, 18, 19]
    assert a.item(14).confirmed_from is None  # a correction
    assert a.item(17).replaces == (2, 12)


def test_undo_after_the_completion_and_redo(record: Path) -> None:
    a = build_example(record)
    assert an.can_undo(a)
    a = an.write_command(record, an.undo(a, "2026-12-21T10:13:00.000000Z"))
    states = {it.id: it.state for it in a.items}
    assert all(states[i] == "active" for i in (2, 3, 10, 12))
    assert all(states[i] == "removed" for i in (17, 18, 19))
    assert an.frame_state(a, "a", 0, "ball") is FrameState.SOURCE_ONLY
    undo_entries = a.history[-7:]
    assert {e.source for e in undo_entries} == {"human"}
    assert {e.utc for e in undo_entries} == {"2026-12-21T10:13:00.000000Z"}
    # A second undo is a redo.
    a = an.write_command(record, an.undo(a, "2026-12-21T10:13:01.000000Z"))
    states = {it.id: it.state for it in a.items}
    assert all(states[i] == "replaced" for i in (2, 3, 10, 12))
    assert all(states[i] == "active" for i in (17, 18, 19))


def test_an_absent_file_gives_empty_annotations(record: Path) -> None:
    result = an.read_annotations(record)
    assert result.annotations == Annotations()
    assert result.problems == ()
    assert not an.can_undo(result.annotations)
    with pytest.raises(LookupError):
        an.undo(result.annotations, T_TAG)
    assert an.frame_state(result.annotations, "a", 0, "ball") is FrameState.NOT_EXAMINED


def _write_raw(record: Path, items: list[dict[str, Any]], **extra: Any) -> None:
    history = [
        {
            "utc": T_TAG,
            "id": it["id"],
            "old": None,
            "new": it.get("state", "active"),
            "source": "human",
        }
        for it in items
        if isinstance(it.get("id"), int)
    ]
    data = {
        "format": an.FORMAT,
        "format_version": 1,
        "items": items,
        "history": history,
        **extra,
    }
    (record / an.FILE_NAME).write_text(json.dumps(data), encoding="utf-8")


def _ball(item_id: int, **changes: Any) -> dict[str, Any]:
    item = {
        "id": item_id,
        "type": "ball",
        "camera": "a",
        "frame": 0,
        "source": "human",
        "source_version": None,
        "confidence": None,
        "created_utc": T_TAG,
        "state": "active",
        "replaces": [],
        "confirmed_from": None,
        "x": 100.0,
        "y": 200.0,
        "r": 40.0,
        "flash": None,
        "at_rest": None,
        "partial": False,
    }
    item.update(changes)
    return item


def test_bad_items_are_ignored_told_and_kept_at_the_next_write(record: Path) -> None:
    items = [
        _ball(1, future_field={"a": 1}),
        _ball(2, x=None),
        _ball(3, y="near"),
        {"id": 4, "type": "outline", "camera": "a", "frame": 0, "points": [1, 2]},
        _ball(5, camera="b", frame=7),
        _ball(6, replaces=[99]),
        _ball(7, r=0),
    ]
    _write_raw(record, items, future_top=True)
    result = an.read_annotations(record)
    assert [it.id for it in result.annotations.items] == [1, 6]
    text = "\n".join(result.problems)
    for needle in ("item 2", "item 3", "unknown type 'outline'", "frame 7", "99", "item 7"):
        assert needle in text
    assert result.annotations.item(1).extra == {"future_field": {"a": 1}}
    assert result.annotations.item(6).replaces == (99,)

    a = an.write_command(
        record,
        an.add_items(
            result.annotations,
            source="human",
            source_version=None,
            camera="a",
            frame=0,
            items=[NewBall(10, 20, 30)],
            utc=T_CONFIRM,
        ),
    )
    assert a.items[-1].id == 8  # the next id counts the ignored items
    written = json.loads((record / an.FILE_NAME).read_text("utf-8"))
    assert [it["id"] for it in written["items"]] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert written["items"][3] == items[3]
    assert written["items"][0]["future_field"] == {"a": 1}
    assert written["future_top"] is True


def test_an_item_on_a_frame_without_image_file_is_ignored(record: Path) -> None:
    (record / "cam_b_0.png").unlink()
    _write_raw(record, [_ball(1), _ball(2, camera="b")])
    result = an.read_annotations(record)
    assert [it.id for it in result.annotations.items] == [1]
    assert any("no image file" in p for p in result.problems)


def test_a_state_that_does_not_agree_with_the_history_is_told(record: Path) -> None:
    _write_raw(record, [_ball(1)])
    data = json.loads((record / an.FILE_NAME).read_text("utf-8"))
    data["items"][0]["state"] = "removed"
    (record / an.FILE_NAME).write_text(json.dumps(data), encoding="utf-8")
    result = an.read_annotations(record)
    assert result.annotations.item(1).state == "removed"
    assert any("history gives 'active'" in p for p in result.problems)


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps([1, 2]),
        json.dumps({"format": "flopshot-labels", "format_version": 1}),
        json.dumps({"format": an.FORMAT, "format_version": 2, "items": [], "history": []}),
        json.dumps({"format": an.FORMAT, "format_version": 1, "items": {}, "history": []}),
        json.dumps({"format": an.FORMAT, "format_version": 1, "items": [], "history": [3]}),
    ],
)
def test_a_damaged_file_is_refused_and_not_overwritten(record: Path, content: str) -> None:
    path = record / an.FILE_NAME
    path.write_text(content, encoding="utf-8")
    with pytest.raises(FormatError):
        an.read_annotations(record)
    command = an.add_items(
        Annotations(),
        source="human",
        source_version=None,
        camera="a",
        frame=0,
        items=[NewTag("dark")],
        utc=T_TAG,
    )
    with pytest.raises(FormatError):
        an.write_command(record, command)
    assert path.read_text("utf-8") == content


def test_a_stale_command_is_refused_and_the_file_does_not_change(record: Path) -> None:
    a = build_example(record)
    before = (record / an.FILE_NAME).read_bytes()
    # A different program undid the completion after this read.
    an.write_command(record, an.undo(a, "2026-12-21T11:00:00.000000Z"))
    after_undo = (record / an.FILE_NAME).read_bytes()
    assert after_undo != before
    with pytest.raises(ConflictError):
        an.write_command(record, an.remove(a, [17], "2026-12-21T11:00:01.000000Z"))
    assert (record / an.FILE_NAME).read_bytes() == after_undo
    assert not list(record.glob("*.tmp"))


def test_completion_without_a_decision_for_each_item_is_refused(record: Path) -> None:
    a = build_example(record)
    with pytest.raises(ConflictError, match="6, 7, 8"):
        an.complete_frame(a, "b", 0, ["ball"], [], "2026-12-21T11:00:00.000000Z")
    command = an.complete_frame(
        a,
        "b",
        0,
        ["ball", "club"],
        [
            Resolution("remove", (6,)),
            Resolution("correct", (7,), geometry=NewBall(600, 530, 46, flash=2)),
            Resolution("confirm", (8,), selected=8, partial=True),
        ],
        "2026-12-21T11:00:00.000000Z",
    )
    a = an.write_command(record, command)
    assert an.frame_state(a, "b", 0, "ball") is FrameState.HUMAN_WITH_LABELS
    assert an.frame_state(a, "b", 0, "club") is FrameState.HUMAN_NO_OBJECT
    assert a.item(6).state == "removed"
    new = a.current_items(camera="b", source="human", type="ball")
    assert [(it.replaces, it.confirmed_from, it.flash, it.partial) for it in new] == [
        ((7,), None, 2, False),
        ((8,), 8, None, True),
    ]


def test_a_new_examination_outdates_only_its_own_source_version(record: Path) -> None:
    a = build_example(record)
    t = "2026-12-21T12:00:00.000000Z"
    a = an.write_command(
        record,
        an.examine(
            a,
            source="finder",
            source_version="classic 0.2.0",
            camera="b",
            frame=0,
            kinds=["ball"],
            items=[NewBall(372, 571, 46)],
            utc=t,
        ),
    )
    assert [it.id for it in a.current_items(camera="b", type="ball")] == [6, 7, 8, 21]
    a = an.write_command(
        record,
        an.examine(
            a,
            source="finder",
            source_version=FINDER,
            camera="b",
            frame=0,
            kinds=["ball"],
            items=[],
            utc="2026-12-21T12:00:01.000000Z",
        ),
    )
    assert {it.id: it.state for it in a.items if it.id in (5, 6, 7, 8)} == dict.fromkeys(
        (5, 6, 7, 8), "outdated"
    )
    assert [it.id for it in a.current_items(camera="b", type="ball")] == [21]
    # The empty result is a result: the frame is examined.
    assert an.frame_state(a, "b", 0, "ball") is FrameState.SOURCE_ONLY
    # The human items of camera A did not change.
    assert {it.state for it in a.items if it.source == "human"} == {"active"}


def test_a_new_examination_after_a_person_keeps_the_frame_examined_by_a_person(
    record: Path,
) -> None:
    a = build_example(record)
    a = an.write_command(
        record,
        an.examine(
            a,
            source="finder",
            source_version=FINDER,
            camera="a",
            frame=0,
            kinds=["ball"],
            items=[NewBall(300, 560, 48)],
            utc="2026-12-21T12:00:00.000000Z",
        ),
    )
    assert a.item(1).state == "outdated"
    assert a.item(2).state == "replaced"  # not current: not outdated
    assert an.frame_state(a, "a", 0, "ball") is FrameState.HUMAN_WITH_LABELS


def test_undo_sets_outdated_when_the_source_has_a_newer_examination(record: Path) -> None:
    a = build_example(record)
    a = an.write_command(
        record,
        an.examine(
            a,
            source="finder",
            source_version=FINDER,
            camera="a",
            frame=0,
            kinds=["ball"],
            items=[],
            utc="2026-12-21T12:00:00.000000Z",
        ),
    )
    # The last human change is still the completion (the finder entries are ignored).
    a = an.write_command(record, an.undo(a, "2026-12-21T12:00:01.000000Z"))
    assert a.item(2).state == "outdated"
    assert a.item(3).state == "outdated"
    assert a.item(10).state == "active"  # the VLM has no newer examination
    assert a.item(12).state == "active"


def test_undo_is_refused_when_an_item_that_replaced_it_is_current(record: Path) -> None:
    # Item 2 replaced item 1, but the last human change (written by a different command) is
    # only the state change of item 1. Its undo would make item 1 current beside item 2.
    finder = _ball(1, source="finder", source_version=FINDER, state="replaced")
    human = _ball(2, replaces=[1])
    data = {
        "format": an.FORMAT,
        "format_version": 1,
        "items": [finder, human],
        "history": [
            {"utc": T_FINDER_A, "id": 1, "old": None, "new": "active", "source": "finder"},
            {"utc": T_CORRECT, "id": 2, "old": None, "new": "active", "source": "human"},
            {"utc": T_CONFIRM, "id": 1, "old": "active", "new": "replaced", "source": "human"},
        ],
    }
    (record / an.FILE_NAME).write_text(json.dumps(data), encoding="utf-8")
    a = an.read_annotations(record).annotations
    assert not an.can_undo(a)
    with pytest.raises(ConflictError, match="item 1"):
        an.undo(a, T_COMPLETE)
    with pytest.raises(ConflictError):
        an.write_command(record, an.Command("human", T_COMPLETE, (), ((1, "replaced", "active"),)))


def test_undo_of_a_second_correction(record: Path) -> None:
    a = an.write_command(
        record,
        an.add_items(
            Annotations(),
            source="finder",
            source_version=FINDER,
            camera="a",
            frame=0,
            items=[NewBall(10, 10, 5)],
            utc=T_FINDER_A,
        ),
    )
    a = an.write_command(record, an.correct(a, [1], NewBall(11, 11, 5), T_CORRECT))
    a = an.write_command(record, an.correct(a, [2], NewBall(12, 12, 5), T_CONFIRM))
    command = an.undo(a, T_COMPLETE)
    assert sorted(command.state_changes) == [(2, "replaced", "active"), (3, "active", "removed")]
    a = an.write_command(record, command)
    assert [it.id for it in a.current_items()] == [2]


def test_the_write_refuses_a_partial_folder_a_missed_record_and_a_bad_frame(
    tmp_path: Path,
) -> None:
    session = make_session(tmp_path)
    record = add_shot(session, 1, payload=True)
    command = an.add_items(
        Annotations(),
        source="human",
        source_version=None,
        camera="a",
        frame=0,
        items=[NewTag("dark")],
        utc=T_TAG,
    )
    partial = record.rename(record.with_name(record.name + ".partial"))
    with pytest.raises(ValueError, match="finished"):
        an.write_command(partial, command)
    assert not (partial / an.FILE_NAME).exists()
    missed = add_missed(session, 2)
    with pytest.raises(ValueError, match="no frames"):
        an.write_command(missed, command)
    record = add_shot(session, 3, payload=True)
    bad = an.add_items(
        Annotations(),
        source="human",
        source_version=None,
        camera="a",
        frame=5,
        items=[NewTag("dark")],
        utc=T_TAG,
    )
    with pytest.raises(ValueError, match="frame 5"):
        an.write_command(record, bad)
    assert not (record / an.FILE_NAME).exists()


def test_a_club_box_out_of_the_frame_is_refused(record: Path) -> None:
    def box(x_max: float) -> an.Command:
        return an.add_items(
            Annotations(),
            source="human",
            source_version=None,
            camera="a",
            frame=0,
            items=[NewClub(-0.5, -0.5, x_max, 10, 5, 5)],
            utc=T_TAG,
        )

    width = json.loads((record / "shot.json").read_text("utf-8"))["cameras"]["a"]["frames"][0][
        "width"
    ]
    with pytest.raises(ValueError, match="not in the frame"):
        an.write_command(record, box(width - 0.4))
    a = an.write_command(record, box(width - 0.5))
    assert a.items[0].box_x_max == width - 0.5


@pytest.mark.parametrize(
    "geometry",
    [
        NewBall(1, 2, 0),
        NewBall(float("nan"), 2, 3),
        NewBall(1, float("inf"), 3),
        NewBall(1, 2, 3, flash=-1),
        NewClub(10, 10, 10, 20, 10, 15),
        NewTag("Glare"),
        NewTag("my_tag"),
        NewTag("x" * 33),
    ],
)
def test_bad_geometry_is_refused_by_the_builders(geometry: an.NewGeometry) -> None:
    with pytest.raises(ValueError):
        an.add_items(
            Annotations(),
            source="human",
            source_version=None,
            camera="a",
            frame=0,
            items=[geometry],
            utc=T_TAG,
        )


def test_source_rules_of_the_builders() -> None:
    empty = Annotations()
    kw: dict[str, Any] = {"camera": "a", "frame": 0, "items": [], "utc": T_TAG}
    with pytest.raises(ValueError):  # a human has no confidence
        an.add_items(
            empty,
            source="human",
            source_version=None,
            **{**kw, "items": [NewBall(1, 1, 1, confidence=0.5)]},
        )
    with pytest.raises(ValueError):  # a finder needs a version
        an.examine(empty, source="finder", source_version="", kinds=["ball"], **kw)
    with pytest.raises(ValueError):  # only the VLM has a prompt version
        an.examine(
            empty, source="finder", source_version=FINDER, prompt_version="1", kinds=["ball"], **kw
        )
    with pytest.raises(ValueError):
        an.examine(empty, source="human", source_version=FINDER, kinds=["ball"], **kw)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        an.examine(empty, source="vlm", source_version=VLM, kinds=["tee"], **kw)  # type: ignore[list-item]
    assert an.add_items(
        empty, source="human", source_version=None, **{**kw, "items": [NewTag("user_wet_ball")]}
    )


def test_a_tag_of_the_same_source_is_not_added_two_times(record: Path) -> None:
    def vlm(a: Annotations, utc: str) -> Annotations:
        return an.write_command(
            record,
            an.examine(
                a,
                source="vlm",
                source_version=VLM,
                prompt_version="1",
                camera="a",
                frame=0,
                kinds=["ball"],
                items=[NewTag("glare", confidence=0.7)],
                utc=utc,
            ),
        )

    a = vlm(an.read_annotations(record).annotations, T_VLM)
    a = vlm(a, "2026-12-21T09:06:00.000000Z")
    assert len(a.current_items(type="tag")) == 1


def test_the_safe_write_uses_a_temporary_file_in_the_record_folder(
    record: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Path] = []
    import flopshot.storage.fileio as fileio

    original = fileio.write_bytes_durable

    def spy(path: Path, data: bytes) -> None:
        seen.append(Path(path))
        original(path, data)

    monkeypatch.setattr(fileio, "write_bytes_durable", spy)
    build_example(record)
    assert seen
    for path in seen:
        assert path.parent == record
        assert re.fullmatch(r"annotations\.json\.[0-9a-f]+\.tmp", path.name)
    assert not list(record.glob("*.tmp"))


def test_an_empty_command_does_not_make_the_file(record: Path) -> None:
    command = an.examine(
        Annotations(),
        source="finder",
        source_version=FINDER,
        camera="a",
        frame=0,
        kinds=[],
        items=[],
        utc=T_TAG,
    )
    an.write_command(record, command)
    assert not (record / an.FILE_NAME).exists()


def _finder_balls(a: Annotations, utc: str, *balls: NewBall, version: str = FINDER) -> an.Command:
    return an.examine(
        a,
        source="finder",
        source_version=version,
        camera="a",
        frame=0,
        kinds=["ball"],
        items=list(balls),
        utc=utc,
    )


def test_completion_with_a_stale_read_is_refused_by_the_store(record: Path) -> None:
    """Fix B-1: an item that a different program added after the read makes the write fail."""
    a = an.write_command(
        record,
        an.add_items(
            Annotations(),
            source="finder",
            source_version=FINDER,
            camera="a",
            frame=0,
            items=[NewBall(100, 100, 40)],
            utc=T_FINDER_A,
        ),
    )
    stale = a
    an.write_command(
        record,
        an.add_items(
            a,
            source="vlm",
            source_version=VLM,
            prompt_version="p1",
            camera="a",
            frame=0,
            items=[NewBall(300, 300, 40)],
            utc=T_VLM,
        ),
    )
    before = (record / an.FILE_NAME).read_bytes()
    command = an.complete_frame(
        stale, "a", 0, ["ball"], [Resolution("confirm", (1,), selected=1)], T_COMPLETE
    )
    assert command.completes == (("a", 0, ("ball",)),)
    with pytest.raises(ConflictError, match="items 2 have no decision"):
        an.write_command(record, command)
    assert (record / an.FILE_NAME).read_bytes() == before
    # A tag of the other source does not block the completion of the kind "ball".
    fresh = an.read_annotations(record).annotations
    command = an.complete_frame(
        fresh,
        "a",
        0,
        ["ball"],
        [Resolution("confirm", (1,), selected=1), Resolution("remove", (2,))],
        T_COMPLETE,
    )
    a = an.write_command(record, command)
    assert an.frame_state(a, "a", 0, "ball") == FrameState.HUMAN_WITH_LABELS


def test_a_new_examination_with_a_stale_read_outdates_the_items_added_after_the_read(
    record: Path,
) -> None:
    a = an.read_annotations(record).annotations
    stale = a
    a = an.write_command(record, _finder_balls(a, T_FINDER_A, NewBall(100, 100, 40)))
    a = an.write_command(record, _finder_balls(a, T_FINDER_B, NewBall(101, 100, 40), version="x"))
    command = _finder_balls(stale, T_VLM, NewBall(102, 100, 40))
    assert command.state_changes == ()
    a = an.write_command(record, command)
    current = a.current_items(camera="a", frame=0, source="finder")
    # The items of FINDER from the first run are outdated; the other version stays current.
    assert sorted((it.source_version, it.type, it.x) for it in current) == [
        (FINDER, "ball", 102.0),
        (FINDER, "examination", None),
        ("x", "ball", 101.0),
        ("x", "examination", None),
    ]
    assert [it.state for it in a.items[:2]] == ["outdated", "outdated"]
    outdated = [h for h in a.history if h.new == "outdated"]
    assert sorted(h.id for h in outdated) == [1, 2]
    assert an.read_annotations(record).problems == ()


def test_the_keep_value_and_none_in_confirm_correct_and_resolution(record: Path) -> None:
    """Fix B-2: ``KEEP`` copies the old value, ``None`` is "not known", False is used."""
    a = an.write_command(
        record,
        an.add_items(
            Annotations(),
            source="finder",
            source_version=FINDER,
            camera="a",
            frame=0,
            items=[
                NewBall(100, 100, 40, flash=2, at_rest=True, partial=True),
                NewBall(300, 100, 40, flash=3, at_rest=False, partial=True),
                NewBall(500, 100, 40, flash=4, at_rest=True, partial=True),
                NewBall(700, 100, 40, flash=5, at_rest=True, partial=True),
            ],
            utc=T_FINDER_A,
        ),
    )
    a = an.write_command(record, an.confirm(a, [1], 1, T_CONFIRM))
    kept = a.items[-1]
    assert (kept.flash, kept.at_rest, kept.partial) == (2, True, True)
    command = an.confirm(a, [2], 2, T_CONFIRM, flash=None, at_rest=None, partial=False)
    a = an.write_command(record, command)
    cleared = a.items[-1]
    assert (cleared.flash, cleared.at_rest, cleared.partial) == (None, None, False)
    a = an.write_command(record, an.correct(a, [3], NewBall(501, 100, 40), T_CORRECT))
    kept = a.items[-1]
    assert (kept.flash, kept.at_rest, kept.partial) == (4, True, True)
    command = an.correct(
        a, [kept.id], NewBall(502, 100, 40), T_CORRECT, flash=None, at_rest=None, partial=False
    )
    a = an.write_command(record, command)
    cleared = a.items[-1]
    assert (cleared.flash, cleared.at_rest, cleared.partial) == (None, None, False)
    command = an.complete_frame(
        a,
        "a",
        0,
        ["ball"],
        [Resolution("correct", (4,), geometry=NewBall(701, 100, 40), flash=None, partial=False)],
        T_COMPLETE,
    )
    a = an.write_command(record, command)
    item = next(it for it in a.items if it.replaces == (4,))
    assert (item.flash, item.at_rest, item.partial) == (None, True, False)
    assert Resolution("confirm", (1,)).flash is an.KEEP


def test_a_tag_of_a_new_prompt_version_is_added(record: Path) -> None:
    """Fix of finding 5: the same tag from a different prompt version is a new tag."""

    def vlm(a: Annotations, prompt: str) -> Annotations:
        return an.write_command(
            record,
            an.examine(
                a,
                source="vlm",
                source_version=VLM,
                prompt_version=prompt,
                camera="a",
                frame=0,
                kinds=["ball"],
                items=[NewTag("glare")],
                utc=T_VLM,
            ),
        )

    a = vlm(an.read_annotations(record).annotations, "p1")
    a = vlm(a, "p1")
    assert len(a.current_items(type="tag")) == 1
    a = vlm(a, "p2")
    assert sorted(it.prompt_version for it in a.current_items(type="tag")) == ["p1", "p2"]


@pytest.mark.parametrize("name", ["../0001_shot/cam_a_0.png", "sub/cam_a_0.png", "..", "C:x.png"])
def test_a_frame_file_out_of_the_record_folder_is_refused(
    record: Path, name: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Fix of finding 7: shot.json must not point to a file out of the record folder."""
    from flopshot.storage import reader

    (record / "sub").mkdir()
    (record / "sub" / "cam_a_0.png").write_bytes((record / "cam_a_0.png").read_bytes())
    data = json.loads((record / "shot.json").read_text("utf-8"))
    data["cameras"]["a"]["frames"][0]["file"] = name
    (record / "shot.json").write_text(json.dumps(data), "utf-8")
    assert reader.frame_file_problem(record, name)
    assert reader.frame_file_problem(record, "cam_a_0.png") == ""
    with pytest.raises(ValueError, match="not in shot.json"):
        an.write_command(
            record,
            an.add_items(
                Annotations(),
                source="human",
                source_version=None,
                camera="a",
                frame=0,
                items=[NewTag("dark")],
                utc=T_TAG,
            ),
        )
    shot = reader.read_shot(record, load_images=True)
    frame = shot.cameras["a"].frames[0]
    assert frame.file is None and frame.image is None
    assert "not" in shot.frame_problems[("a", 0)]
    assert "ignored" in caplog.text
    frame.file = name
    assert reader.load_frame_image(record, frame) is None


# ---------------------------------------------------------------- reference.json (issue #138)
# These tests read sections 5.10 and 6.1 of shot-record-format.md for ``reference.json`` and
# compare them with ``flopshot.storage.reference``. They are in this file because this file has
# the entry of the document in ``READ_BY_TESTS``, and the task of issue #138 must not change
# ``tests/tiers.py``. Move them to their own test file when ``tiers.py`` gets the entry.

from flopshot.storage import reference as rf  # noqa: E402

REFERENCE_UNITS = sorted({unit for units in rf.UNITS.values() for unit in units})


def reference_section(start: str, end: str) -> str:
    text = FORMAT_DOC.read_text("utf-8")
    _, found, rest = text.partition(f"\n{start} ")
    assert found, start
    body, found, _ = rest.partition(f"\n{end} ")
    assert found, end
    return body


def reference_table(text: str) -> list[dict[str, str]]:
    """The first table of a text: one dict for each row, with the names of the columns."""
    lines = [line for line in text.split("\n\n| ", 1)[1].split("\n\n", 1)[0].splitlines()]
    rows = [[cell.strip() for cell in line.strip("| ").split(" | ")] for line in lines]
    head, _, *body = rows
    assert all(len(row) == len(head) for row in body)
    return [dict(zip(head, row, strict=True)) for row in body]


def reference_value(key: str, unit: str | None, side: str | None = None) -> rf.ReferenceValue:
    number: float | str = "Draw" if rf.FIELDS[key].group == "text" else 2.0
    return rf.ReferenceValue(number, unit, "measured", side)


def reference_accepts(key: str, val: rf.ReferenceValue) -> bool:
    try:
        rf.set_values(
            rf.EMPTY,
            {key: val},
            utc="2026-12-27T15:04:05.123456Z",
            source="manual",
            device=rf.Device(),
            ball=None,
        )
    except ValueError:
        return False
    return True


def test_the_reference_table_of_the_fields() -> None:
    rows = reference_table(reference_section("#### 5.10.3", "#### 5.10.4"))
    assert [row["Field key"] for row in rows] == [f"`{key}`" for key in rf.FIELD_KEYS]
    for key, row in zip(rf.FIELD_KEYS, rows, strict=True):
        spec = rf.FIELDS[key]
        assert row["Value of the device"].removesuffix(" (text)") == spec.title
        units = [json.loads(unit) for unit in re.findall(r"`([^`]+)`", row["Units"])]
        assert units, key
        for unit in (None, *REFERENCE_UNITS):
            assert reference_accepts(key, reference_value(key, unit)) == (unit in units), (
                key,
                unit,
            )
        offered = rf.UNITS[spec.group]
        assert units[0] == (offered[0] if offered else None)
        assert set(offered) <= set(units)
        assert spec.direction == {"Yes": True, "No": False}[row["Side letter"]]
        assert reference_accepts(key, reference_value(key, units[0], "R")) == spec.direction
        less = {"Yes": True, "No": False, "-": False}[row["Number less than 0"]]
        assert spec.signed == less
        if spec.group != "text":
            assert reference_accepts(key, rf.ReferenceValue(-2.0, units[0], "measured")) == less
        kinds = (rf.default_kind(key, "rpt"), rf.default_kind(key, None))
        expected = {
            "measured": ("measured", "measured"),
            "calculated": ("calculated", "calculated"),
            'measured only with `ball` `"rpt"`, else calculated': ("measured", "calculated"),
        }
        assert kinds == expected[row["Kind"]], key


def test_the_reference_table_of_the_conversion() -> None:
    text = reference_section("#### 5.10.6", "#### 5.10.7")
    rows = reference_table(text)
    assert [row["Field key"] for row in rows] == [f"`{key}`" for key in rf.FIELD_KEYS]
    for key, row in zip(rf.FIELD_KEYS, rows, strict=True):
        assert row["FlopShot key"] == f"`{rf.FLOPSHOT_KEYS[key]}`"
        rule = rf.SIGN_RULES.get(key)
        signed, letter = row["Number with a sign"], row["Side letter"]
        assert (rule is not None) == (signed != "-") == (row["Source of the sign rule"] != "-")
        if rule is None:
            assert letter == "-"
            continue
        absolute = signed == "The number without its sign"
        opposite = signed.startswith("**Opposite sign**")
        assert absolute or opposite or signed.startswith("Same sign"), key
        assert rule.absolute == absolute
        assert rule.factor == (-1 if opposite else 1)
        right = re.match(r"(?:(R positive, L negative)|(L positive, R negative)|-$)", letter)
        assert right is not None, key
        assert rule.right == (1 if right[1] else -1 if right[2] else None)
        assert ("ssumption" in row["Source of the sign rule"] + letter) == (
            "ssumption" in rule.source
        )
        assert not rule.confirmed  # the text above the table
    assert "**No rule of this table is confirmed on the device.**" in text
    factors = dict(re.findall(r"1 (mph|yd|ft) = ([\d.]+) m", text))
    assert set(factors) == {"mph", "yd", "ft"}
    for unit, factor in factors.items():
        key = "ball_speed" if unit == "mph" else "carry"
        result = rf.to_flopshot(key, rf.ReferenceValue(1.0, unit, "measured"))
        assert result == pytest.approx(float(factor))
    assert "1 m/s = 3.6 km/h" in text
    assert rf.to_flopshot(
        "ball_speed", rf.ReferenceValue(3.6, "km/h", "measured")
    ) == pytest.approx(1)


def test_the_example_of_reference_json(tmp_path: Path) -> None:
    text = reference_section("#### 5.10.7", "## 6.")
    example = json.loads(text.split("```json\n", 1)[1].split("```", 1)[0])
    record = add_shot(make_session(tmp_path), 1)
    path = record / rf.REFERENCE_FILE
    path.write_text(json.dumps(example), encoding="utf-8")
    result = rf.read_reference(record)
    assert result.problems == () and rf.can_undo(result.reference)
    assert rf.reference_to_json(result.reference) == example
    # The numbers of the sentence below the example.
    told = {k: float(v) for k, v in re.findall(r"`(\w+)` (\d+(?:\.\d+)?)", text)}
    assert len(told) == len(example["values"])
    given = {k: v for k, v in rf.flopshot_values(result.reference.state).items() if v is not None}
    assert given == pytest.approx(told)
    # The commands give the same file for the same data.
    path.unlink()
    state = result.reference.state
    assert state.entry_utc is not None
    rf.write_command(
        record,
        rf.set_values(
            rf.EMPTY,
            state.values,
            utc=state.entry_utc,
            source="manual",
            device=state.device,
            ball=state.ball,
        ),
    )
    assert json.loads(path.read_text("utf-8")) == example


def test_the_example_of_the_reference_settings() -> None:
    text = reference_section("### 6.1", "### 6.2")
    block = text[text.index('    "mode": "capture",\n    "reference": {') :].split("\n\n", 1)[0]
    example: dict[str, Any] = json.loads("{" + block + "}")
    assert set(example) == {rf.MODE_KEY, rf.REFERENCE_SETTINGS_KEY}
    assert rf.session_mode(example) == ("capture", None)
    data = example["reference"]
    settings, problems = rf.reference_settings_from_json(data)
    assert problems == []
    assert settings.behind_ball_m == 2.3 and settings.fields == tuple(data["fields"])
    assert rf.reference_settings_to_json(settings) == data
