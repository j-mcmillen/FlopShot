"""The review queue and the finder batch do not repeat their work, and their result is the same
as before (issue #358). ``PlainAnnotations`` has the old search: all the items for each call."""

from __future__ import annotations

import itertools
import random
import shutil
from pathlib import Path
from typing import Any

import pytest
from label_rig import StoreEditor, copy_session, summary

from flopshot.analysis.types import BallObservation, FrameDetections
from flopshot.labelling import finder_labels as fl
from flopshot.labelling import review
from flopshot.storage import annotations as an
from flopshot.storage.annotations import Annotations, Item

FRAMES = [(camera, frame) for camera in "ab" for frame in range(6)]
VERSIONS = {"finder": ("classic 1.0", "classic 1.1"), "vlm": ("m",), "human": (None,)}


class PlainAnnotations(Annotations):
    def current_items(self, **filters: Any) -> tuple[Item, ...]:
        wanted = {k: v for k, v in filters.items() if v is not None}
        return tuple(
            it
            for it in self.items
            if it.state == "active" and all(getattr(it, k) == v for k, v in wanted.items())
        )


def random_annotations(seed: int) -> Annotations:
    """Items of all sources, states and types; some frames have none."""
    rnd = random.Random(seed)
    items: list[Item] = []
    for item_id in range(1, rnd.randint(2, 160)):
        camera, frame = rnd.choice(FRAMES[: rnd.choice((3, 12))])
        source = rnd.choice(("finder", "finder", "vlm", "human"))
        common: dict[str, Any] = {
            "id": item_id,
            "camera": camera,
            "frame": frame,
            "source": source,
            "source_version": rnd.choice(VERSIONS[source]),
            "created_utc": "t",
            "state": rnd.choice(("active", "active", "active", "replaced", "removed", "outdated")),
        }
        confidence = None if source == "human" else rnd.choice((None, 0.2, 0.45, 0.9))
        x = rnd.choice((100.0, 102.0, 400.0))
        kind = rnd.choice(("ball", "club", "tag", "examination", "examination"))
        if kind == "ball":
            common |= {"x": x, "y": 50.0, "r": 40.0, "confidence": confidence}
        elif kind == "club":
            box = {"box_x_min": x, "box_y_min": 1.0, "box_x_max": x + 90, "box_y_max": 80.0}
            common |= {**box, "x": x + 45, "y": 40.0, "confidence": confidence}
        elif kind == "tag":
            common |= {"tag": "glare", "note": ""}
        else:
            common |= {"kind": rnd.choice(("ball", "club"))}
        items.append(Item(type=kind, **common))
    return Annotations(tuple(items))


def test_the_queue_has_the_same_entries_as_with_the_search_in_all_the_items() -> None:
    record = summary(Path("session"))
    reasons: set[review.Reason] = set()
    for seed in range(150):
        annotations = random_annotations(seed)
        entries = review.record_entries(record, annotations, FRAMES)
        assert entries == review.record_entries(record, PlainAnnotations(annotations.items), FRAMES)
        reasons.update(r for e in entries for r in e.reasons)
    assert reasons == set(review.Reason)  # the data has each reason


def test_the_current_items_are_the_same_for_each_filter() -> None:
    annotations = random_annotations(3)
    plain = PlainAnnotations(annotations.items)
    for camera, frame, type_, source, version in itertools.product(
        (None, "a", "c"), (None, 0, 99), (None, "ball"), (None, "finder"), (None, "classic 1.0")
    ):
        filters: dict[str, Any] = {
            "camera": camera,
            "frame": frame,
            "type": type_,
            "source": source,
            "source_version": version,
        }
        assert annotations.current_items(**filters) == plain.current_items(**filters)


def test_a_changed_copy_has_its_own_groups() -> None:
    ball = an.NewBall(1.0, 2.0, 3.0)
    where: dict[str, Any] = {"camera": "a", "frame": 0}
    command = an.add_items(
        Annotations(), source="human", source_version=None, items=[ball], utc="t", **where
    )
    first = an.apply_command(Annotations(), command)
    assert len(first.current_items(**where)) == 1
    second = an.apply_command(first, an.remove(first, [1], "u"))
    assert second.current_items(**where) == ()
    assert len(first.current_items(**where)) == 1


# ---------------------------------------------------------------- the finder batch


class Detector:
    """One ball. Its radius is the smallest radius of the context, thus it depends on the
    session data that the detector gets."""

    name = "fake"
    version = "1"

    def detect(self, image: Any, context: Any) -> FrameDetections:
        ball = BallObservation(
            camera=context.camera,
            frame=context.frame,
            x=300.0,
            y=400.0,
            r=float(context.ball_r_min_px),
            confidence=0.9,
            centre_sigma_px=0.3,
            r_sigma_px=0.3,
            brightness=200.0,
            saturated_fraction=0.0,
            arc_deg=360.0,
            merged=False,
        )
        frame = (context.camera, context.frame)
        return FrameDetections(*frame, "ok", (ball,), (), 1.0, self.name, self.version)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The name of the session folder of each read of a session and of its calibration."""
    out: list[str] = []
    read, provider = fl.read_session, fl.calibration_provider
    monkeypatch.setattr(fl, "read_session", lambda f: out.append(f"s {f.name}") or read(f))
    monkeypatch.setattr(
        fl, "calibration_provider", lambda s: out.append(f"c {s.folder.name}") or provider(s)
    )
    monkeypatch.setattr(fl, "utc_now", lambda: "2026-12-21T09:00:00.000000Z")
    return out


def files(session: Path) -> list[bytes]:
    return [p.read_bytes() for p in sorted(session.glob("records/*/annotations.json"))]


def test_the_batch_reads_a_session_one_time_and_writes_the_same_labels(
    tmp_path: Path, calls: list[str]
) -> None:
    session = copy_session(tmp_path / "one", numbers=(1, 2, 3))
    other = session.with_name("2026-12-21_100000_other")
    shutil.copytree(session, other)
    records = [summary(session, n) for n in (1, 2, 3)] + [summary(other, n) for n in (1, 2)]

    batch = fl.label_records(StoreEditor(), records, detector=Detector())
    assert [r.error for r in batch.records] == [""] * 5
    assert calls == [f"{what} {s.name}" for s in (session, other) for what in "sc"]

    # One record at a time, as before: a read of the session for each record.
    single = copy_session(tmp_path / "two", numbers=(1, 2, 3))
    calls.clear()
    for number in (1, 2, 3):
        fl.label_record(StoreEditor(), summary(single, number), detector=Detector())
    assert len(calls) == 6
    assert len(files(single)) == 3
    assert files(session) == files(single)


def test_the_batch_reads_the_session_again_after_a_new_session_calibration(
    tmp_path: Path, calls: list[str]
) -> None:
    session = copy_session(tmp_path, numbers=(1, 2, 3))

    def progress(_n: int, _total: int, outcome: Any) -> None:
        if outcome.number == 1:
            (session / "calibrations").mkdir()
            (session / "calibrations" / "sc-1.json").write_text("{}", encoding="utf-8")

    records = [summary(session, n) for n in (1, 2, 3)]
    fl.label_records(StoreEditor(), records, detector=Detector(), progress=progress)
    assert len(calls) == 4  # the record 1; then the records 2 and 3


def test_a_session_that_cannot_be_read_gives_an_error_for_each_record(tmp_path: Path) -> None:
    session = copy_session(tmp_path, numbers=(1, 2))
    (session / "session.json").unlink()
    records = [summary(session, n) for n in (1, 2)]
    batch = fl.label_records(StoreEditor(), records, detector=Detector())
    assert [r.error.split(":")[0] for r in batch.records] == ["FileNotFoundError"] * 2
