"""One decode for each user of a camera frame (issue #603): the picture of a ``JpegImage`` with a
turn is the turned picture for each module, and no module has its own decode."""

from __future__ import annotations

import ast
import json
import pickle
import queue
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from dataset_rig import add_shot, make_session
from frame_payloads import BALLS, pair, scene
from test_storage_annotations import build_example
from test_storage_factory import shot_record

import flopshot
from flopshot.analysis.frames import grey
from flopshot.calibration import capture
from flopshot.cameras.interface import Frame
from flopshot.cameras.jpeg import JpegImage, rotation_of
from flopshot.cameras.test_layer import ReaderFrames, SyntheticImages, TestCameraLayer
from flopshot.core import ballfind, calibration, frame_pictures, tee
from flopshot.core.checks import FrameInput, check_ball_seen
from flopshot.dataset.export import export_manifest, read_manifest
from flopshot.dataset.index import DataIndex
from flopshot.dataset.label_export import COCO_FILE
from flopshot.labelling.vlm_batch import record_frames
from flopshot.storage.model import (
    CalibrationRecord,
    CameraRecord,
    FrameRecord,
    OrphanFrame,
    ShotRecord,
)
from flopshot.storage.reader import FormatError, load_frame_image, read_shot
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter
from flopshot.teewatch import TeeWatcher
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.triage.sources import frame_image as triage_image
from flopshot.vlm.interface import LabelRequest

SOURCE = Path(flopshot.__file__).parent

#: The modules that may decode a picture themselves, and why.
OWN_DECODE = {
    "cameras/jpeg.py": "the one decode",
    "cameras/rotation.py": "the DirectShow path turns the pixels before there is a frame",
    "cameras/test_layer.py": "the picture files of the test camera",
    "calibration/capture.py": "picture files of a folder, which the app writes as PNG",
    "calibration/store.py": "the reference pictures, which are PNG files",
    "storage/reader.py": "the PNG files of a record",
    "synth/sets/manifest.py": "the check values of the synthetic sets",
}
#: The modules that may change frame data to plain bytes.
PLAIN_BYTES = {
    "cameras/rotation.py": "the data of the camera, before there is a frame",
    "storage/payload.py": "the file; the turn is a field of the record",
}


def _sources() -> list[tuple[str, str]]:
    files = sorted(SOURCE.rglob("*.py"))
    out = [(p.relative_to(SOURCE).as_posix(), p.read_text("utf-8")) for p in files]
    return [(n, t) for n, t in out if not n.startswith("cameras/probe/")]  # raw camera data


def test_no_module_decodes_a_frame_itself() -> None:
    found = set()
    for name, text in _sources():
        for node in ast.walk(ast.parse(text)):
            called = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")
            if called in ("imdecode", "imread", "imdecodeWithMetadata", "fromData", "loadFromData"):
                found.add(name)
    found.discard("ui/images.py")  # ``fromData`` only for data that ``decode_grey`` cannot read
    assert found == set(OWN_DECODE), "use flopshot.cameras.jpeg.decode_grey: it does the turn"


def test_no_module_makes_plain_bytes_of_a_frame() -> None:
    lost = re.compile(r"\bbytes\([\w.]*(payload|image)\)")
    found = {name for name, text in _sources() if lost.search(text)}
    assert found == set(PLAIN_BYTES), "bytes(payload) loses the turn of a JpegImage"


@pytest.fixture(params=[0, 180])
def both(request: pytest.FixtureRequest) -> tuple[JpegImage, np.ndarray]:
    return pair(scene(), request.param)


def frame_of(payload: Any, sequence: int = 1, t_ns: int = 0) -> Frame:
    encoding = "png-gray8" if isinstance(payload, np.ndarray) else "jpeg"
    height, width = scene().shape
    return Frame("a", sequence, t_ns, payload, encoding, width, height)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "decode",
    [
        frame_pictures.grey_picture,
        lambda p: tee.frame_image(frame_of(p)),
        ballfind.decode_image,
        calibration._decode_payload_u8,
        lambda p: capture.frame_image(frame_of(p)),
        grey,
        lambda p: grey(pickle.loads(pickle.dumps(p))),  # to a worker process
    ],
)
def test_the_picture_is_the_turned_one(decode: Any, both: tuple[JpegImage, np.ndarray]) -> None:
    data, expected = both
    np.testing.assert_array_equal(decode(data), expected)
    np.testing.assert_array_equal(decode(expected), expected)


def test_a_payload_that_is_no_picture_gives_none() -> None:
    for bad in (JpegImage(b"", 180), JpegImage(b"\xff\xd8 no", 180), b"", b"text"):
        assert frame_pictures.grey_picture(bad) is None
        assert frame_pictures.mean_level(bad) is None
        assert ballfind.decode_image(bad) is None and grey(bad) is None
        assert calibration._decode_payload_u8(bad) is None


def test_a_frame_is_decoded_once(
    both: tuple[JpegImage, np.ndarray], monkeypatch: pytest.MonkeyPatch
) -> None:
    data, expected = both
    calls: list[int] = []
    real = frame_pictures.decode_grey
    monkeypatch.setattr(frame_pictures, "decode_grey", lambda p, r=1: calls.append(r) or real(p, r))
    first = tee.frame_image(frame_of(data))
    assert first is ballfind.decode_image(data) and calls == [1]
    assert first is not None and not first.flags.writeable
    assert frame_pictures.mean_level(data) == frame_pictures.mean_level(data)
    assert calls == [1, 8]
    # The same data in another object has its own turn.
    other = JpegImage(data, 180 - data.rotation)
    np.testing.assert_array_equal(tee.frame_image(frame_of(other)), expected[::-1, ::-1])
    # An array is never kept: the app can use its memory again.
    assert frame_pictures.grey_picture(expected) is expected
    kept = frame_pictures._pictures
    for k in range(2 * frame_pictures.PICTURES_MAX):
        frame_pictures.grey_picture(JpegImage(data, 0 if k % 2 else 180))
    assert len(kept._entries) == frame_pictures.PICTURES_MAX


def test_the_level_of_a_jpeg_frame_agrees_with_the_array(
    both: tuple[JpegImage, np.ndarray],
) -> None:
    data, expected = both
    level = frame_pictures.mean_level(data)
    assert level == pytest.approx(expected.mean(), abs=0.1)


def test_the_ball_check(both: tuple[JpegImage, np.ndarray]) -> None:
    data, expected = both
    results = [check_ball_seen("a", [FrameInput("ok", p)]) for p in (data, expected)]
    assert results[0] == results[1] and results[0]["value"] == 3


@pytest.mark.parametrize("rotation", [0, 180])
def test_the_tee_watcher_sees_the_ball_at_its_place(rotation: int) -> None:
    x, y, _ = BALLS[0]
    views = []
    for payload in pair(scene(balls=1), rotation):
        config = TeeWatchConfig(zones={"a": TeeZone(x, y, 60)})
        watcher = TeeWatcher(config)
        for k in range(12):
            view = watcher.feed("a", 0.1 * k, frame_of(payload, k), None)
        views.append(view)
    assert views[0].state == views[1].state and views[0].ball == views[1].ball
    ball = views[0].ball
    assert ball is not None and abs(ball.x - x) < 2 and abs(ball.y - y) < 2


# ---------------------------------------------------------------- the record


@pytest.fixture
def session(tmp_path: Path) -> Any:
    s = Session.create(tmp_path, "turned frames", computer="PC")
    yield s
    s.close()


def write(session: Session, item: Any) -> Any:
    writer = StorageWriter(session.folder, session.events).start()
    writer.submit(item)
    assert writer.close(timeout=20)
    try:
        return writer.results.get_nowait()
    except queue.Empty:
        raise AssertionError("no result") from None


def turned_record(session: Session, data: JpegImage) -> ShotRecord:
    record = shot_record(session.allocate_record("shot"))
    record.session_id = session.session_id
    height, width = scene().shape
    frame = FrameRecord(0, "ok", "jpeg", width, height, image=data)
    frame.frame_utc = "2026-12-30T10:00:00.020000Z"
    frame.frame_time_utc = "2026-12-30T10:00:00.004000Z"
    frame.frame_time_source = "frame_clock"
    record.cameras["a"] = CameraRecord("ok", None, [frame])
    return record


def test_the_record_keeps_the_jpeg_data_and_the_turn(
    session: Session, both: tuple[JpegImage, np.ndarray]
) -> None:
    data, expected = both
    result = write(session, turned_record(session, data))
    assert result.ok, result.error
    assert (result.path / "cam_a_0.jpg").read_bytes() == bytes(data)
    stored = json.loads((result.path / "shot.json").read_text("utf-8"))
    frame = stored["cameras"]["a"]["frames"][0]
    assert frame["frame_time_source"] == "frame_clock"
    if data.rotation:
        assert stored["format_version"] == 3 and frame["file_rotation"] == 180
    else:
        assert stored["format_version"] == 1 and "file_rotation" not in frame
    record = read_shot(result.path, load_images=True)
    (f,) = record.cameras["a"].frames
    assert rotation_of(f.image) == data.rotation == f.file_rotation
    assert (f.frame_time_utc, f.frame_utc) == (
        "2026-12-30T10:00:00.004000Z",
        "2026-12-30T10:00:00.020000Z",
    )
    np.testing.assert_array_equal(grey(f.image), expected)
    image, problem = triage_image(result.path, f)
    np.testing.assert_array_equal(image, expected)
    assert not problem
    # A model gets the picture the right way up.
    (task,) = [t for t in record_frames(result.path, record) if t.camera == "a"]
    assert task.image is not None and task.rotation == data.rotation
    request = LabelRequest(task.image, "a", 0, task.width, task.height, rotation=task.rotation)
    sent = request.image_bytes()
    seen = cv2.imdecode(np.frombuffer(sent, np.uint8), cv2.IMREAD_GRAYSCALE)
    np.testing.assert_array_equal(seen, expected)
    assert request.media_type() == ("image/png" if data.rotation else "image/jpeg")


def test_a_bad_turn_is_refused_and_a_turned_png_is_read(session: Session) -> None:
    result = write(session, turned_record(session, pair(scene())[0]))
    path = result.path / "shot.json"
    text = path.read_text("utf-8")
    path.write_text(text.replace('"file_rotation": 180', '"file_rotation": 90'), "utf-8")
    with pytest.raises(FormatError, match="file_rotation must be 0 or 180"):
        read_shot(result.path)
    image = scene()
    ok, png = cv2.imencode(".png", image)
    assert ok
    (result.path / "x.png").write_bytes(png.tobytes())
    f = FrameRecord(0, "ok", "png-gray8", 640, 400, file="x.png", file_rotation=180)
    np.testing.assert_array_equal(load_frame_image(result.path, f), image[::-1, ::-1])


def test_a_frame_that_cannot_be_written_has_no_turn(session: Session) -> None:
    record = turned_record(session, pair(scene())[0])
    record.cameras["a"].frames[0].encoding = "png-gray8"  # not the encoding of the data
    result = write(session, record)
    stored = json.loads((result.path / "shot.json").read_text("utf-8"))
    assert stored["cameras"]["a"]["frames"][0]["status"] == "error"
    assert stored["format_version"] == 1


def test_an_orphan_frame_is_the_right_way_up(
    session: Session, both: tuple[JpegImage, np.ndarray]
) -> None:
    data, expected = both
    result = write(session, OrphanFrame("a", "2026-12-30T10:00:00.000001Z", "jpeg", data))
    assert result.ok and result.path.suffix == (".png" if data.rotation else ".jpg")
    seen = cv2.imread(str(result.path), cv2.IMREAD_GRAYSCALE)
    np.testing.assert_array_equal(seen, expected)
    bad = write(
        session, OrphanFrame("a", "2026-12-30T10:00:01.000001Z", "jpeg", JpegImage(b"x", 180))
    )
    assert not bad.ok and "cannot be turned" in bad.error


def test_a_calibration_record_keeps_the_turn(both: tuple[JpegImage, np.ndarray]) -> None:
    data, _ = both
    frame = FrameRecord(0, "ok", "jpeg", 640, 400, image=data, level=9.0)
    record = CalibrationRecord(
        number=1,
        session_calibration_id="sc",
        session_id="s",
        start_utc="t",
        created_utc="t",
        cameras={"a": CameraRecord("ok", None, [frame])},
    )
    out = record.to_json()
    assert out["format_version"] == (2 if data.rotation else 1)
    again = CalibrationRecord.from_json(out)
    assert again.cameras["a"].frames[0].file_rotation == data.rotation


@pytest.mark.parametrize("copy_files", [False, True])
def test_the_coco_file_names_turned_pictures(tmp_path: Path, copy_files: bool) -> None:
    root = tmp_path / "data"
    root.mkdir()
    folder = add_shot(make_session(root), 1, payload=True)
    build_example(folder)
    data, expected = pair(scene(1280, 800))
    shot = json.loads((folder / "shot.json").read_text("utf-8"))
    for camera in ("a", "b"):
        for f in shot["cameras"][camera]["frames"]:
            f.update(file=f"cam_{camera}_{f['frame']}.jpg", encoding="jpeg", file_rotation=180)
            f.update(width=1280, height=800)
            (folder / f["file"]).write_bytes(data)
    shot["format_version"] = 3
    (folder / "shot.json").write_text(json.dumps(shot), "utf-8")
    index = DataIndex(root)
    records = index.records([s.folder for s in index.sessions()])
    dest = tmp_path / "export"
    result = export_manifest(records, dest, copy_files, image_labels={"frames": "all"})
    assert not result.skipped
    (line,) = read_manifest(dest / "manifest.jsonl")
    assert all(i["file_rotation"] == 180 for i in line["files"]["images"])
    # A reader of version 1 would show these pictures upside down.
    assert json.loads((dest / "export.json").read_text("utf-8"))["format_version"] == 2
    images = json.loads((dest / COCO_FILE).read_text("utf-8"))["images"]
    assert images
    for image in images:
        path = dest / image["file_name"]
        assert path.suffix == ".png"
        np.testing.assert_array_equal(cv2.imread(str(path), cv2.IMREAD_GRAYSCALE), expected)


# ---------------------------------------------------------------- the test camera


@pytest.mark.parametrize("rotation", [0, 180])
def test_the_test_camera_gives_the_frames_of_the_reader(rotation: int) -> None:
    frames = {}
    for decoded in (False, True):
        now = [0]

        def clock(now: list[int] = now) -> int:
            now[0] += 1_000_000
            return now[0]

        reader = ReaderFrames(5_000_000, decoded=decoded, lose=lambda k: k in (2, 3))
        source = SyntheticImages(640, 400, blobs=[(100, 80)])
        layer = TestCameraLayer(source, fps=100.0, clock=clock, rotation=rotation, reader=reader)
        layer.open()
        frames[decoded] = [layer.read(1.0) for _ in range(4)]
    for jpeg, plain in zip(frames[False], frames[True], strict=True):
        assert jpeg is not None and plain is not None
        assert isinstance(jpeg.payload, JpegImage) and jpeg.payload.rotation == rotation
        np.testing.assert_array_equal(frame_pictures.grey_picture(jpeg.payload), plain.payload)
        assert jpeg.time_source == "frame_clock" and jpeg.arrival_ns == jpeg.t_ns + 5_000_000
        assert (jpeg.t_ns, jpeg.lost_before) == (plain.t_ns, plain.lost_before)
    assert [f.lost_before for f in frames[False] if f] == [0, 0, 2, 0]


def test_a_picture_that_is_set_later_keeps_its_turn() -> None:
    """The core sets the picture of a calibration frame after it made the record."""
    record = FrameRecord(0, "ok")
    record.encoding, record.image = "jpeg", JpegImage(b"\xff\xd8", 180)
    assert record.to_json("a")["file_rotation"] == 180
