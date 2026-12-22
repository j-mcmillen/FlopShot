"""The review queue and the finder batch do not repeat their work, and their result is the same
as before (issue #358). ``PlainAnnotations`` has the old search: all the items for each call."""

from __future__ import annotations

import itertools
import json
import os
import random
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from label_rig import StoreEditor, copy_session, current, summary
from test_calibration_camera import _exact

from flopshot.analysis.types import BallObservation, FrameDetections
from flopshot.calibration import store as cs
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
    # One read of each session; a new calibration provider for each record.
    a, b = session.name, other.name
    assert calls == [f"s {a}", *[f"c {a}"] * 3, f"s {b}", *[f"c {b}"] * 2]

    # One record at a time, as before: a read of the session for each record.
    single = copy_session(tmp_path / "two", numbers=(1, 2, 3))
    calls.clear()
    for number in (1, 2, 3):
        fl.label_record(StoreEditor(), summary(single, number), detector=Detector())
    assert len(calls) == 6
    assert len(files(single)) == 3
    assert files(session) == files(single)


#: An identifier with no file in the store: the detector then uses the default lens.
CAMERA_CALIBRATION = "cam-0123456789abcdef"


def save_session_calibration(session: Path, calibration_id: str, distance_m: float) -> None:
    """The file of a session calibration that is valid for the records of the example session."""
    value = cs.SessionCalibration(
        session_calibration_id="sc-2026-12-20-1",
        calibration_id=calibration_id,
        fixture_id="f",
        created_utc=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        status="ok",
        reasons=(),
        R_unit_fixture=np.eye(3),
        t_unit_fixture=np.zeros(3),
        t_unit_cam_b=np.zeros(3),
        distance_m=distance_m,
        aim_sigma_deg=0.1,
        level_sigma_deg=0.1,
        pointing_sigma_deg=0.1,
        level_reference="mat",
        scale_error_ratio=0.0,
        scale_error_ratio_sigma=None,
    )
    folder = session / "calibrations"
    folder.mkdir(exist_ok=True)
    text = json.dumps(cs.session_calibration_to_json(value))
    (folder / f"{value.session_calibration_id}.json").write_text(text, encoding="utf-8")


def radii(session: Path) -> list[float]:
    """The radius of the ball of camera A for each record: it shows the calibration that the
    detector got."""
    out = []
    for n in range(1, 4):
        (ball,) = current(summary(session, n).folder, type="ball", camera="a", frame=0)
        out.append(ball.r)
    return out


def batch_of(session: Path, change: Any = None) -> list[float]:
    """The batch of the records 1 to 3. ``change``: a function that runs after the record 1."""

    def progress(_n: int, _total: int, outcome: Any) -> None:
        if change is not None and outcome.number == 1:
            change()

    records = [summary(session, n) for n in (1, 2, 3)]
    batch = fl.label_records(StoreEditor(), records, detector=Detector(), progress=progress)
    assert [r.error for r in batch.records] == [""] * 3
    return radii(session)


def test_the_batch_does_not_keep_a_failed_read_of_the_session_calibration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    default = batch_of(copy_session(tmp_path / "default", numbers=(1, 2, 3)))
    session = copy_session(tmp_path / "data", numbers=(1, 2, 3))
    save_session_calibration(session, CAMERA_CALIBRATION, 0.5)
    failed: list[str] = []
    real = Path.read_text

    def read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.name.startswith("sc-") and not failed:
            failed.append(self.name)
            raise PermissionError(13, "a different program uses the file")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    first, second, third = batch_of(session)
    assert len(failed) == 1
    assert first == default[0]  # the read failed: the default distance
    assert second == third == pytest.approx(43.924, abs=0.01)
    assert second != first


def test_the_batch_uses_a_new_session_calibration_from_the_next_record(
    tmp_path: Path, calls: list[str]
) -> None:
    session = copy_session(tmp_path, numbers=(1, 2, 3))
    first, second, third = batch_of(
        session, lambda: save_session_calibration(session, CAMERA_CALIBRATION, 0.5)
    )
    assert first != second
    assert second == third
    assert [c[0] for c in calls] == list("sccc")  # one read of the session


def test_the_batch_uses_a_camera_calibration_that_arrives_in_the_store(tmp_path: Path) -> None:
    result = _exact()
    session = copy_session(tmp_path / "data", numbers=(1, 2, 3))
    save_session_calibration(session, result.calibration_id, 0.5)
    store = cs.calibration_root_for(session.parent)
    first, second, third = batch_of(session, lambda: cs.save_camera_calibration(result, store))
    assert first == pytest.approx(43.924, abs=0.01)  # the default lens
    assert second == third == pytest.approx(42.669, abs=0.01)


@pytest.mark.parametrize("name", ["session.json", "events.jsonl", "records", "orphans"])
def test_the_batch_reads_the_session_again_after_a_change(
    tmp_path: Path, calls: list[str], name: str
) -> None:
    session = copy_session(tmp_path, numbers=(1, 2, 3))

    def change() -> None:
        path = session / name
        if path.suffix:
            path.write_bytes(path.read_bytes() + b"\n")
        else:
            path.mkdir(exist_ok=True)
            (path / "new.txt").touch()
            os.utime(path, ns=(1, 1))  # not dependent on the time resolution of the disk

    batch_of(session, change)
    assert [c[0] for c in calls] == list("scscc")


def test_the_batch_does_not_keep_a_session_that_cannot_be_read(tmp_path: Path) -> None:
    session = copy_session(tmp_path, numbers=(1, 2, 3))
    (session / "session.json").rename(session / "x")

    def progress(_n: int, _total: int, outcome: Any) -> None:
        if outcome.number == 1:
            (session / "x").rename(session / "session.json")

    records = [summary(session, n) for n in (1, 2, 3)]
    batch = fl.label_records(StoreEditor(), records, detector=Detector(), progress=progress)
    assert [r.error.split(":")[0] for r in batch.records] == ["FileNotFoundError", "", ""]


def test_a_session_that_cannot_be_read_gives_an_error_for_each_record(tmp_path: Path) -> None:
    session = copy_session(tmp_path, numbers=(1, 2))
    (session / "session.json").unlink()
    records = [summary(session, n) for n in (1, 2)]
    batch = fl.label_records(StoreEditor(), records, detector=Detector())
    assert [r.error.split(":")[0] for r in batch.records] == ["FileNotFoundError"] * 2
