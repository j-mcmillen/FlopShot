"""First image labels from the detector (flopshot/labelling/finder_labels.py, V9-T3, issue
#108), with the real image label store on a copy of the example record."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading
from pathlib import Path
from typing import Any

import pytest
from label_rig import StoreEditor, copy_session, current, make_panel, summary
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from ui_rig import qapp

from flopshot.analysis.types import BallObservation, ClubObservation, FrameDetections
from flopshot.labelling import finder_labels as fl
from flopshot.storage import annotations as store
from flopshot.storage.annotations import FrameState, NewBall, NewClub, NewTag

SIZE = (1280, 800)


def ball(x: float, y: float, r: float = 45.0, confidence: float = 0.9, merged: bool = False) -> Any:
    return BallObservation(
        camera="a",
        frame=0,
        x=x,
        y=y,
        r=r,
        confidence=confidence,
        centre_sigma_px=0.3,
        r_sigma_px=0.3,
        brightness=200.0,
        saturated_fraction=0.0,
        arc_deg=360.0,
        merged=merged,
    )


def club(box: tuple[float, float, float, float], confidence: float = 0.6) -> Any:
    return ClubObservation(
        camera="a",
        frame=0,
        x=(box[0] + box[2]) / 2,
        y=(box[1] + box[3]) / 2,
        box_x_min=box[0],
        box_y_min=box[1],
        box_x_max=box[2],
        box_y_max=box[3],
        confidence=confidence,
    )


def detections(balls: tuple[Any, ...] = (), clubs: tuple[Any, ...] = (), status: str = "ok") -> Any:
    return FrameDetections("a", 0, status, balls, clubs, 10.0, "fake", "0.1")  # type: ignore[arg-type]


class FakeDetector:
    """Gives the same observations for each frame (the camera and frame of the context)."""

    name = "fake"
    version = "0.1"

    def __init__(self, balls: tuple[Any, ...] = (), clubs: tuple[Any, ...] = ()) -> None:
        self.balls, self.clubs = balls, clubs
        self.calls: list[tuple[str, int]] = []

    def detect(self, image: Any, context: Any) -> FrameDetections:
        self.calls.append((context.camera, context.frame))
        balls = tuple(
            BallObservation(**{**_fields(b), "camera": context.camera, "frame": context.frame})
            for b in self.balls
        )
        return FrameDetections(
            context.camera, context.frame, "ok", balls, self.clubs, 10.0, self.name, self.version
        )


def _fields(obj: Any) -> dict[str, Any]:
    return {name: getattr(obj, name) for name in obj.__slots__}


pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def session(tmp_path: Path) -> Path:
    qapp()
    return copy_session(tmp_path, numbers=(1, 2))


def record(session: Path, number: int = 1) -> Path:
    return session / "records" / f"{number:04d}_shot"


# ---------------------------------------------------------------- observations to items


def test_a_merged_observation_gives_the_tag_balls_overlap_not_a_ball_circle() -> None:
    items = fl.frame_items(
        detections(
            (
                ball(300, 500),
                ball(600, 480, 70, 0.4, merged=True),
                ball(650, 470, 60, 0.7, merged=True),
            )
        ),
        SIZE,
    )
    assert items == [
        NewBall(300, 500, 45, flash=None, at_rest=None, partial=False, confidence=0.9),
        NewTag("balls_overlap", confidence=0.7),
    ]


def test_a_club_observation_gives_a_club_box_with_its_point() -> None:
    (item,) = fl.frame_items(detections(clubs=(club((99.5, 200.5, 180.5, 290.5)),)), SIZE)
    assert item == NewClub(
        99.5, 200.5, 180.5, 290.5, 140.0, 245.5, flash=None, partial=False, confidence=0.6
    )


def test_partial_is_true_for_a_circle_or_a_box_out_of_the_frame() -> None:
    items = fl.frame_items(detections((ball(20, 400, 45),), (club((-0.5, 10, 40, 60)),)), SIZE)
    assert [i.partial for i in items] == [True, True]  # type: ignore[union-attr]


def test_a_frame_without_an_image_gets_no_examination_and_a_dark_frame_an_empty_one() -> None:
    empty = store.Annotations()
    assert (
        fl.frame_command(
            empty, detections(status="no_image"), "fake 0.1", "2026-12-21T09:00:00.000000Z"
        )
        is None
    )
    command = fl.frame_command(
        empty, detections(status="dark"), "fake 0.1", "2026-12-21T09:00:00.000000Z"
    )
    assert command is not None
    assert sorted(i["kind"] for i in command.new_items) == ["ball", "club"]


def test_the_source_version_is_the_name_and_the_version_of_the_detector() -> None:
    assert fl.source_version(FakeDetector()) == "fake 0.1"
    detector = fl.default_detector()
    assert fl.source_version(detector) == f"classic {detector.version}"


# ---------------------------------------------------------------- one record


def test_label_record_writes_an_examination_of_each_kind_for_each_frame(session: Path) -> None:
    detector = FakeDetector(
        (ball(300, 500), ball(600, 480, merged=True)), (club((100, 600, 180, 690)),)
    )
    outcome = fl.label_record(StoreEditor(), summary(session), detector=detector)
    assert (outcome.examined, outcome.balls, outcome.clubs, outcome.tags) == (2, 2, 2, 2)
    assert outcome.error == ""
    annotations = store.read_annotations(record(session)).annotations
    for camera in ("a", "b"):
        assert store.frame_state(annotations, camera, 0, "ball") is FrameState.SOURCE_ONLY
        assert store.frame_state(annotations, camera, 0, "club") is FrameState.SOURCE_ONLY
    items = current(record(session), source="finder")
    assert {i.source_version for i in items} == {"fake 0.1"}
    assert [i.tag for i in items if i.type == "tag"] == ["balls_overlap", "balls_overlap"]


def test_a_second_run_skips_the_frames_and_again_outdates_the_older_items(session: Path) -> None:
    editor = StoreEditor()
    fl.label_record(editor, summary(session), detector=FakeDetector((ball(300, 500),)))
    second = fl.label_record(editor, summary(session), detector=FakeDetector((ball(300, 500),)))
    assert (second.examined, second.skipped) == (0, 2)
    again = fl.label_record(
        editor, summary(session), detector=FakeDetector((ball(310, 500),)), again=True
    )
    assert again.examined == 2
    balls = current(record(session), type="ball")
    assert sorted(b.x for b in balls) == [310, 310]
    outdated = [
        i
        for i in store.read_annotations(record(session)).annotations.items
        if i.state == "outdated"
    ]
    assert len(outdated) == 6  # per frame: 2 examinations and 1 ball


def test_a_newer_detector_version_does_not_outdate_the_first(session: Path) -> None:
    editor = StoreEditor()
    fl.label_record(editor, summary(session), detector=FakeDetector((ball(300, 500),)))
    newer = FakeDetector((ball(300, 500),))
    newer.version = "0.2"
    fl.label_record(editor, summary(session), detector=newer, frames=[("a", 0)])
    versions = sorted(b.source_version for b in current(record(session), type="ball", camera="a"))
    assert versions == ["fake 0.1", "fake 0.2"]


def test_the_human_items_stay_and_the_frame_stays_examined_by_a_person(session: Path) -> None:
    panel = make_panel(session)
    panel.add(NewBall(300, 500, 45))
    QTest.keyClick(panel.canvas, Qt.Key.Key_Return)
    fl.label_record(StoreEditor(), summary(session), detector=FakeDetector((ball(300, 500),)))
    annotations = store.read_annotations(record(session)).annotations
    assert store.frame_state(annotations, "a", 0, "ball") is FrameState.HUMAN_WITH_LABELS
    assert len(annotations.current_items(camera="a", type="ball", source="human")) == 1


def test_the_first_detector_runs_on_the_example_record(session: Path) -> None:
    outcome = fl.label_record(StoreEditor(), summary(session))
    assert outcome.error == "" and outcome.examined == 2
    exams = current(record(session), type="examination")
    assert {e.source_version for e in exams} == {fl.source_version(fl.default_detector())}


def test_a_missed_shot_record_is_not_labelled(session: Path) -> None:
    from types import SimpleNamespace

    missed = SimpleNamespace(folder=session, session_folder=session, number=3, kind="missed")
    assert "missed" in fl.label_record(StoreEditor(), missed, detector=FakeDetector()).error


# ---------------------------------------------------------------- several records and the view


def test_label_records_reports_each_record_and_stops(session: Path) -> None:
    seen: list[int] = []
    stop = threading.Event()

    def progress(n: int, total: int, outcome: Any) -> None:
        seen.append(outcome.number)
        stop.set()

    batch = fl.label_records(
        StoreEditor(),
        [summary(session, 1), summary(session, 2)],
        detector=FakeDetector((ball(300, 500),)),
        stop=stop,
        progress=progress,
    )
    assert seen == [1] and batch.stopped
    assert "2 frames in 1 records" in batch.text
    assert not current(record(session, 2))


def test_key_r_runs_the_finder_on_the_shown_frame(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    qapp()
    detector = FakeDetector((ball(300, 500), ball(520, 470)))
    monkeypatch.setattr(fl, "default_detector", lambda: detector)
    panel = make_panel(session)
    QTest.keyClick(panel.canvas, Qt.Key.Key_R)
    assert detector.calls == [("a", 0)]
    assert len(panel.items()) == 2 and "Finder" in panel.message.text()
    QTest.keyClick(panel.canvas, Qt.Key.Key_Return)
    assert len(current(record(session), type="ball", source="human")) == 2


def test_the_button_labels_the_selected_records(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    qapp()
    monkeypatch.setattr(fl, "default_detector", lambda: FakeDetector((ball(300, 500),)))
    panel = make_panel(session)
    panel.selected_records = lambda: [summary(session, 1), summary(session, 2)]
    panel.finder_records_button.click()
    assert "4 frames in 2 records" in panel.message.text()
    assert len(panel.items()) == 1  # the shown record was read again
    assert len(current(record(session, 2), type="ball")) == 2
