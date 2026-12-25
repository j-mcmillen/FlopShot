r"""Time of the dataset index for a large data root (not a test: run it by hand).

    uv run python tests/bench_dataset_index.py [SESSIONS] [RECORDS] [THREADS] [RESULTS] \
        [LABELS] [REFERENCE]

Makes SESSIONS x RECORDS records (default 50 x 500) in a temporary folder with the JSON files
of the example session (no images: the index does not read them), then measures the first
read of all records, a second call (cache) and one ``refresh`` of one session.

RESULTS (default 1): 1 gives each record the ``analysis.json`` of the example session, so that
the index reads the shot data of each record (issue #92); 0 gives no analysis result file.
LABELS (default 0): 1 gives each record 4 frames for each camera (with empty image files) and an
``annotations.json`` with the items of two sources for each frame (issue #357).
REFERENCE (default 0): 1 gives each record a ``reference.json`` with all the fields, entered and
corrected one time (issue #144). The values are made.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from flopshot.dataset import DataIndex, Filter, apply, stats_by_session
from flopshot.storage import annotations as an
from flopshot.storage import reference as ref

EXAMPLE = (
    Path(__file__).resolve().parents[2] / "docs/examples/shot-record/2026-12-20_143005_example"
)


LABEL_FRAMES = 4


def label_files(shot: bytes) -> dict[str, bytes]:
    """The files of a record with image labels: shot.json with ``LABEL_FRAMES`` frames for
    each camera, the (empty) image files and annotations.json."""
    data = json.loads(shot)
    files: dict[str, bytes] = {}
    labels = an.Annotations()
    for camera in an.CAMERAS:
        first = data["cameras"][camera]["frames"][0]
        frames = [
            {**first, "frame": n, "file": f"cam_{camera}_{n}.png"} for n in range(LABEL_FRAMES)
        ]
        data["cameras"][camera]["frames"] = frames
        for n, frame in enumerate(frames):
            files[frame["file"]] = b""
            for source, version in (("finder", "classic 1.0"), ("vlm", "model-x")):
                command = an.examine(
                    labels,
                    source=source,
                    source_version=version,
                    camera=camera,
                    frame=n,
                    kinds=("ball", "club"),
                    items=[
                        *(an.NewBall(x, 400.0, 45.0, confidence=0.9) for x in (200, 500, 800)),
                        an.NewClub(100.0, 600.0, 190.0, 700.0, 145.0, 650.0, confidence=0.7),
                    ],
                    utc="2026-12-21T09:00:00.000000Z",
                )
                labels = an.apply_command(labels, command)
    files["shot.json"] = json.dumps(data, indent=1).encode()
    files[an.FILE_NAME] = json.dumps(an.annotations_to_json(labels), indent=1).encode()
    return files


def reference_file() -> bytes:
    """A reference.json with a made value in each field and two history entries."""
    reference = ref.EMPTY
    for n in (1.0, 2.0):
        values = {}
        for key, spec in ref.FIELDS.items():
            unit = (ref.UNITS[spec.group] or (None,))[0]
            value = "Straight" if spec.group == "text" else n
            values[key] = ref.ReferenceValue(value, unit, ref.default_kind(key, "rpt"))
        command = ref.set_values(
            reference,
            values,
            utc="2026-12-21T09:00:00.000000Z",
            source="manual",
            device=ref.Device(ref.DEFAULT_MODEL),
            ball="rpt",
        )
        reference = ref.apply_command(reference, command)
    return json.dumps(ref.reference_to_json(reference), indent=1).encode()


def make_root(
    root: Path,
    sessions: int,
    records: int,
    results: bool = True,
    image_labels: bool = False,
    reference: bool = False,
) -> None:
    shot = (EXAMPLE / "records/0001_shot/shot.json").read_bytes()
    more = label_files(shot) if image_labels else {}
    if reference:
        more[ref.REFERENCE_FILE] = reference_file()
    labels = (EXAMPLE / "records/0001_shot/labels.json").read_bytes()
    session = (EXAMPLE / "session.json").read_bytes()
    analysis = (EXAMPLE / "records/0001_shot/analysis.json").read_bytes()
    for s in range(sessions):
        folder = root / f"2026-12-{1 + s % 28:02d}_{100000 + s:06d}_bench-{s}"
        (folder / "records").mkdir(parents=True)
        (folder / "session.json").write_bytes(session)
        for n in range(1, records + 1):
            rec = folder / "records" / f"{n:04d}_shot"
            rec.mkdir()
            (rec / "shot.json").write_bytes(shot)
            (rec / "labels.json").write_bytes(labels)
            if results:
                (rec / "analysis.json").write_bytes(analysis)
            for name, content in more.items():
                (rec / name).write_bytes(content)


def main() -> None:
    sessions = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    records = int(sys.argv[2]) if len(sys.argv) > 2 else 500
    threads = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    results = (int(sys.argv[4]) if len(sys.argv) > 4 else 1) != 0
    image_labels = (int(sys.argv[5]) if len(sys.argv) > 5 else 0) != 0
    reference = (int(sys.argv[6]) if len(sys.argv) > 6 else 0) != 0
    root = Path(tempfile.mkdtemp(prefix="flopshot-bench-"))
    try:
        t0 = time.perf_counter()
        make_root(root, sessions, records, results, image_labels, reference)
        with_results = "with" if results else "without"
        print(
            f"made {sessions} x {records} records {with_results} analysis results "
            f"{'with' if image_labels else 'without'} image labels "
            f"{'with' if reference else 'without'} reference data "
            f"in {time.perf_counter() - t0:.1f} s"
        )
        index = DataIndex(root, read_threads=threads)
        t0 = time.perf_counter()
        found = index.sessions()
        t1 = time.perf_counter()
        recs = index.records([s.folder for s in found])
        t2 = time.perf_counter()
        index.records([s.folder for s in found])
        t3 = time.perf_counter()
        index.refresh(found[0].folder)
        t4 = time.perf_counter()
        apply(recs, Filter(verdicts={"pass"}, clubs={"7i"}, text="x"))
        t5 = time.perf_counter()
        stats_by_session(recs)
        t6 = time.perf_counter()
        print(f"sessions(): {t1 - t0:.3f} s for {len(found)} sessions")
        print(f"records() first read: {t2 - t1:.3f} s for {len(recs)} records ({threads} threads)")
        print(f"records() again (cache): {t3 - t2:.3f} s")
        print(f"refresh() of one session ({records} records): {t4 - t3:.3f} s")
        print(f"apply() of a filter: {t5 - t4:.3f} s")
        print(f"stats_by_session(): {t6 - t5:.3f} s")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
