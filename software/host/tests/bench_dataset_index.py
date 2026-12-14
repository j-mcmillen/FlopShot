"""Time of the dataset index for a large data root (not a test: run it by hand).

    uv run python tests/bench_dataset_index.py [SESSIONS] [RECORDS] [THREADS] [RESULTS]

Makes SESSIONS x RECORDS records (default 50 x 500) in a temporary folder with the JSON files
of the example session (no images: the index does not read them), then measures the first
read of all records, a second call (cache) and one ``refresh`` of one session.

RESULTS (default 1): 1 gives each record the ``analysis.json`` of the example session, so that
the index reads the shot data of each record (issue #92); 0 gives no analysis result file.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

from flopshot.dataset import DataIndex, Filter, apply, stats_by_session

EXAMPLE = (
    Path(__file__).resolve().parents[2] / "docs/examples/shot-record/2026-12-20_143005_example"
)


def make_root(root: Path, sessions: int, records: int, results: bool = True) -> None:
    shot = (EXAMPLE / "records/0001_shot/shot.json").read_bytes()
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


def main() -> None:
    sessions = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    records = int(sys.argv[2]) if len(sys.argv) > 2 else 500
    threads = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    results = (int(sys.argv[4]) if len(sys.argv) > 4 else 1) != 0
    root = Path(tempfile.mkdtemp(prefix="flopshot-bench-"))
    try:
        t0 = time.perf_counter()
        make_root(root, sessions, records, results)
        with_results = "with" if results else "without"
        print(
            f"made {sessions} x {records} records {with_results} analysis results "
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
