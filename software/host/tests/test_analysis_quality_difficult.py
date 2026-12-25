"""The condition of issue #87 (task V4-T5, vision-design.md section 10.4): on the sets of
difficult images, no value with a good confidence (``quality.GOOD_CONFIDENCE`` or more) has an
error of more than 3 times its target (``flopshot.benchmark.targets.TARGETS``).

The sets: ``difficult-glare``, ``difficult-round``, ``difficult-out``, ``club-cover``,
``two-images`` and ``difficult-player`` (vision-plan.md section 4.8.1). The test compares with
``truth.json``; the analysis does not read it. The club speed counts only for a shot with the
object ``club`` in its truth (as the benchmark, vision-design.md section 12.5).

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

**The flash spacing (issue #415).** On ``difficult-player`` the detector loses ball images in front
of the legs. With two moving images left, wrong flash numbers give a ball speed that is wrong by a
whole factor, with a small confidence: the condition of issue #87 does not see it. A second test
asserts for ``difficult-player`` that no ball speed with a status other than ``none`` has an error
of more than 12 % (the smallest error of a wrong flash spacing of 8 flashes is 1/7 or 1/6). Its
default case is ``PLAYER_CASE``: a part of the set with two shots that analysis 0.10.1 gave wrong.
Measured with analysis 0.10.1 (``ci``, ``study`` and ``study-7``, 0.5 m, 0.6 m, 0.7 m, 40 shots for
each case, 240 shots): 118 ball speeds, 20 of them wrong by 59 % to 200 %, all ``estimated`` with a
confidence of 0.19 to 0.45. One of the 20 has a fit of 3 positions (``study-7``, 0.7 m, record 33,
+59 %): the examination of the spacing of 2 positions does not see that one.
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
from flopshot.synth.sets.build import Job, jobs, write_job
from flopshot.synth.truth import read_truth

#: The mark of a test of the corrected behaviour. At the join of the parts of issue #415:
#: ``NEEDS_JOIN = ()``.
NEEDS_JOIN = (
    pytest.mark.xfail(
        strict=True, raises=AssertionError, reason="issue #415: needs the join of the parts"
    ),
)

PLAYER_SET = "difficult-player"
SETS = [
    "difficult-glare",
    "difficult-round",
    "difficult-out",
    "club-cover",
    "two-images",
    PLAYER_SET,
]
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

#: The largest error of a ball speed of ``difficult-player`` (a part of the true value).
SPEED_ERROR_MAX = 0.12
#: The default case of the test of the flash spacing (profiles, distances, shots). Analysis 0.10.1:
#: record 5 gave 55.1 m/s for 27.6 m/s (confidence 0.40), record 8 gave 80.7 m/s for 26.9 m/s
#: (confidence 0.39).
PLAYER_CASE = (["study-7"], [0.5], 8)


def _error_in_targets(key: str, value: float, truth: float) -> float:
    target = TARGETS[key]
    if target.kind == PERCENT:
        return 100.0 * (value - truth) / truth / target.limit
    d = (value - truth + 180.0) % 360.0 - 180.0
    return d / target.limit


@pytest.fixture(scope="module")
def folder_of_the_sessions(tmp_path_factory: pytest.TempPathFactory) -> Path:
    given = os.environ.get("FLOPSHOT_DIFFICULT_SESSIONS")
    return Path(given) if given else tmp_path_factory.mktemp("difficult")


@pytest.fixture(scope="module")
def values(folder_of_the_sessions: Path) -> list[dict]:
    todo = jobs(sets=SETS, profiles=PROFILES, distances=DISTANCES, size=SIZE, count=COUNT)
    return _values(todo, folder_of_the_sessions)


def _values(todo: list[Job], root: Path) -> list[dict]:
    """The values with a status other than ``none`` of the sessions of ``todo``."""
    provider = SyntheticCalibrationProvider()
    out: list[dict] = []
    for job in todo:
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
                        "value": v.value,
                        "truth": t,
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
        shown = "condition shown" if name in GOOD_MIN else "condition NOT shown"
        print(f"  set {name}: {len(rows)} values, {len(g)} good ({shown})")
    bad = [v for v in good if abs(v["error"]) > TARGETS_MAX]
    assert not bad, bad
    # The sets that show the condition give enough good values.
    for name, n in GOOD_MIN.items():
        g = [v for v in good if v["set"] == name]
        assert len(g) >= (n if DEFAULT_CASE else 1), (name, len(g))


@pytest.fixture(scope="module")
def player_values(folder_of_the_sessions: Path, values: list[dict]) -> list[dict]:
    """The values of ``difficult-player``: of ``PLAYER_CASE``, or of the case of the
    environment."""
    rows = values
    if DEFAULT_CASE:
        profiles, distances, count = PLAYER_CASE
        todo = jobs(
            sets=[PLAYER_SET], profiles=profiles, distances=distances, size=SIZE, count=count
        )
        rows = _values(todo, folder_of_the_sessions)
    return [v for v in rows if v["set"] == PLAYER_SET]


@pytest.mark.parametrize("limit", [pytest.param(SPEED_ERROR_MAX, marks=NEEDS_JOIN)])
def test_no_ball_speed_with_the_player_is_wrong_by_a_flash_spacing(
    player_values: list[dict], limit: float
) -> None:
    """Issue #415: with any confidence, a ball speed that the result gives is not wrong by the
    ratio of two flash spacings."""
    speeds = [v for v in player_values if v["key"] == "ball_speed_mps"]
    bad = [v for v in speeds if abs(v["value"] / v["truth"] - 1.0) > limit]
    print(f"\n{PLAYER_SET}: {len(speeds)} ball speeds, {len(bad)} wrong by > {limit:.0%}")
    assert not bad, bad


def test_the_shots_with_the_player_have_a_fit(player_values: list[dict]) -> None:
    """The test above does not pass because the analysis finds no ball: some shots have a fit,
    and thus a VLA. The VLA does not depend on the flash spacing."""
    assert any(v["key"] == "vla_deg" for v in player_values)
