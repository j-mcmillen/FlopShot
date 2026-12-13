"""The condition of issue #87 (task V4-T5, vision-design.md section 10.4): on the sets of
difficult images, no value with a good confidence (``quality.GOOD_CONFIDENCE`` or more) has an
error of more than 3 times its target (``flopshot.benchmark.targets.TARGETS``).

The sets: ``difficult-glare``, ``difficult-round``, ``difficult-out``, ``club-cover`` and
``two-images`` (vision-plan.md section 4.8.1). The test compares with ``truth.json``; the
analysis does not read it. The club speed counts only for a shot with the object ``club`` in
its truth (as the benchmark, vision-design.md section 12.5).

The size runs in the test suite by default: the size ``ci`` (320 x 200), the profile ``study``,
0.5 m and 0.7 m. The environment changes it, for the measurement on the larger size:

- ``FLOPSHOT_DIFFICULT_SIZE``: ``ci`` or ``full``.
- ``FLOPSHOT_DIFFICULT_COUNT``: the number of shots of each session (default: the count of
  the size).
- ``FLOPSHOT_DIFFICULT_PROFILES``: for example ``study,study-7``.
- ``FLOPSHOT_DIFFICULT_DISTANCES``: for example ``0.5,0.6,0.7``.
- ``FLOPSHOT_DIFFICULT_SESSIONS``: a folder that keeps the written sessions between runs.

Run with ``pytest -s`` to see the numbers: for each set, the number of values and of good values.

**What the test does not show.** The condition is shown only for ``difficult-glare``,
``difficult-round`` and ``difficult-out``: on these sets the test asserts a smallest number of
good values (``GOOD_MIN``). The detector of the base (pull request #207) finds few or no fits on
``club-cover`` and ``two-images`` (open item 18 of #207), thus these two sets give almost no
values, on ``ci`` and on ``full`` (vision-design.md section 10.4, the table). Measured
(12 and 13 December 2026), values / good values:

- ``ci``, the default case of this test: ``club-cover`` 0 / 0, ``two-images`` 1 / 0 (the three
  other sets: 8 / 6 each).
- ``ci``, ``study`` and ``study-7``, 0.5 m, 0.6 m, 0.7 m: ``club-cover`` 1 / 0,
  ``two-images`` 2 / 0.
- ``ci``, the same with 4 records for each case (the reviewer): 17 / 0 and 17 / 4.
- ``full``, ``study``, 0.5 m and 0.7 m, 3 shots: 0 / 0 and 0 / 0.
- ``full``, ``study-7``, 0.7 m, 5 shots: 12 / 3 and 5 / 2.

For these two sets the test asserts only that no good value has an error of more than 3
targets; with 0 good values that is not a proof.
"""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import pytest

from flopshot.analysis import analyse_record, record_input
from flopshot.analysis.quality import GOOD_CONFIDENCE
from flopshot.benchmark.targets import PERCENT, TARGETS
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job
from flopshot.synth.truth import read_truth

SETS = ["difficult-glare", "difficult-round", "difficult-out", "club-cover", "two-images"]
SIZE = os.environ.get("FLOPSHOT_DIFFICULT_SIZE", "ci")
COUNT = (
    int(os.environ["FLOPSHOT_DIFFICULT_COUNT"])
    if "FLOPSHOT_DIFFICULT_COUNT" in os.environ
    else None
)
PROFILES = os.environ.get("FLOPSHOT_DIFFICULT_PROFILES", "study").split(",")
DISTANCES = [float(d) for d in os.environ.get("FLOPSHOT_DIFFICULT_DISTANCES", "0.5,0.7").split(",")]
#: The error of a value with a good confidence must be at most this number of targets.
TARGETS_MAX = 3.0
#: The sets on which the test shows the condition: the smallest number of good values in the
#: default case (``ci``, ``study``, 0.5 m and 0.7 m, 1 shot for each case). The measured number
#: (13 December 2026, analysis 0.4.0) is MEASURED_GOOD; the minimum is half of it, rounded down:
#: a change of the detector or of a factor can change some values, but a set that loses half of
#: its good values no longer shows the condition and must be examined again. In another case
#: (the environment) the minimum is 1 for each of these sets.
MEASURED_GOOD = {"difficult-glare": 6, "difficult-round": 6, "difficult-out": 6}
GOOD_MIN = {name: n // 2 for name, n in MEASURED_GOOD.items()}
DEFAULT_CASE = (
    SIZE == "ci"
    and PROFILES == ["study"]
    and DISTANCES == [0.5, 0.7]
    and "FLOPSHOT_DIFFICULT_COUNT" not in os.environ
)


def _error_in_targets(key: str, value: float, truth: float) -> float:
    target = TARGETS[key]
    if target.kind == PERCENT:
        return 100.0 * (value - truth) / truth / target.limit
    d = (value - truth + 180.0) % 360.0 - 180.0
    return d / target.limit


@pytest.fixture(scope="module")
def values(tmp_path_factory: pytest.TempPathFactory) -> list[dict]:
    given = os.environ.get("FLOPSHOT_DIFFICULT_SESSIONS")
    root = Path(given) if given else tmp_path_factory.mktemp("difficult")
    provider = SyntheticCalibrationProvider()
    out: list[dict] = []
    for job in jobs(sets=SETS, profiles=PROFILES, distances=DISTANCES, size=SIZE, count=COUNT):
        folder = root / job.key.replace("/", "_")
        done = folder / "session.txt"
        if not done.exists():
            folder.mkdir(parents=True, exist_ok=True)
            done.write_text(str(write_job(job, folder).folder))
        session = read_session(Path(done.read_text()))
        for ref in session.records:
            res = analyse_record(
                record_input(session, ref.path, read_shot(ref.path, load_images=True), provider)
            )
            truth = read_truth(ref.path)
            has_club = isinstance((truth.get("objects") or {}).get("club"), dict)
            for key, v in res.quality.values.items():
                t = truth["shot"].get(key)
                if v.status == "none" or t is None or (key == "club_speed_mps" and not has_club):
                    continue
                out.append(
                    {
                        "set": job.set_name,
                        "where": f"{job.key} record {ref.number}",
                        "key": key,
                        "status": v.status,
                        "confidence": v.confidence,
                        "error": _error_in_targets(key, v.value, t),
                        "flags": [f.name for f in res.quality.flags],
                    }
                )
    return out


def test_no_value_with_a_good_confidence_has_an_error_of_more_than_3_targets(values):
    good = [v for v in values if v["confidence"] >= GOOD_CONFIDENCE]
    print(
        f"\n{SIZE} {','.join(PROFILES)} {DISTANCES}: {len(values)} values, {len(good)} with a "
        f"confidence of {GOOD_CONFIDENCE} or more"
    )
    for key in TARGETS:
        rows = [v for v in values if v["key"] == key]
        if not rows:
            continue
        g = [v for v in rows if v["confidence"] >= GOOD_CONFIDENCE]
        large = [v for v in rows if abs(v["error"]) > TARGETS_MAX]
        print(
            f"  {key}: {len(rows)} values ({dict(Counter(v['status'] for v in rows))}), "
            f"{len(g)} good, the largest |error| of a good one "
            f"{max((abs(v['error']) for v in g), default=0.0):.2f} targets; "
            f"{len(large)} with more than {TARGETS_MAX:g} targets, their confidence "
            f"{sorted(round(v['confidence'], 2) for v in large)}"
        )
    for name in SETS:
        rows = [v for v in values if v["set"] == name]
        g = [v for v in rows if v["confidence"] >= GOOD_CONFIDENCE]
        shown = "condition shown" if name in GOOD_MIN else "condition NOT shown (open item 18)"
        print(f"  set {name}: {len(rows)} values, {len(g)} good ({shown})")
    bad = [v for v in good if abs(v["error"]) > TARGETS_MAX]
    assert not bad, bad
    # The sets that show the condition give enough good values.
    for name, n in GOOD_MIN.items():
        g = [v for v in good if v["set"] == name]
        assert len(g) >= (n if DEFAULT_CASE else 1), (name, len(g))
