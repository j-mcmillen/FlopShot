"""The club flashes of the simulated controller are those of ``club_logic.c`` (issue #546).

The test compiles ``club_logic.c`` with a loop that follows ``club_flashes`` of ``shot.c``
(``club_plan_loop.c``), and compares its result with ``records.plan_flashes`` for random shots. With
no C compiler, the test is skipped. The limit: ``shot.c`` itself does not run. A change of the order
of its steps needs the same change in ``club_plan_loop.c``.
"""

from __future__ import annotations

import random
import subprocess
from pathlib import Path
from typing import Any

import pytest

from flopshot.radarbench.replay import NoCompilerError, find_compiler
from flopshot.sim import records
from flopshot.sim import settings as cfg
from flopshot.sim.records import Estimate, ShotRun

HOST_TESTS = Path(__file__).resolve().parent
FIRMWARE = HOST_TESTS.parents[1] / "firmware"
#: club_logic.c, and what it needs directly or indirectly.
SOURCES = ("club_logic", "radar_speed", "strobe_logic", "settings_logic", "watch_logic", "jsonw")
SHOTS = 4000
TRIGGER = 1_000_000


def random_shot(rng: random.Random) -> ShotRun:
    s: dict[str, Any] = cfg.default_settings(10)
    s.update(
        camera_sync="delay",
        club_auto=rng.choice((0, 1, 2, 2, 2, 2)),
        club_flash_count=rng.choice((0, 1, 4, 8, 16)),
        club_delay_us=rng.choice((0, 5000, 30_000)),
        mic_enable=rng.choice((0, 1, 1, 1)),
        mic_wait_ms=rng.choice((50, 80, 110, 150, 200, 250)),
        ball_predict_us=rng.choice((0, 40_000, 62_000, 120_000)),
        impact_margin_us=rng.choice((0, 1500, 5000, 10_000)),
        impact_offset_mm=rng.randint(-300, 200),
        mic_early_us=rng.choice((0, 2000, 7000, 20_000)),
    )
    if not s["club_auto"]:  # else the shot has no club flashes and no wait
        s["club_flash_count"] = max(1, s["club_flash_count"])
    passed, mps = rng.randint(20_000, 159_000), round(rng.uniform(3.68, 31.28), 2)
    estimates, at = [], rng.randint(10_000, 40_000)
    for _ in range(rng.choice((0, 1, 2, 5, 12))):
        error = rng.gauss(0, 1) * rng.choice((500, 3000, 20_000))
        estimates.append(Estimate(at, max(10_000, round(passed + error)), mps))
        mps = round(min(31.28, max(3.68, mps + rng.gauss(0, 1))), 2)
        at += 5000
    if rng.random() < 0.03 and estimates:  # a speed with no row in the table changes nothing
        estimates[-1] = Estimate(estimates[-1].known_us, passed, 40.0)
    if rng.random() < 0.1 and estimates:  # at the end of the table: no window (firmware 0.16.0)
        estimates[-1] = Estimate(estimates[-1].known_us, estimates[-1].pass_us, 31.28)
    impact = passed + rng.randint(-3000, 12_000)
    edges = [rng.randint(1000, 160_000) for _ in range(rng.choice((0, 0, 1, 3)))]
    if rng.random() < 0.5:
        edges += [impact - 9000, impact - 8000]
    mic = rng.choice((None, impact, impact, rng.randint(1000, 300_000)))
    return ShotRun(
        1, "radar", TRIGGER, TRIGGER, None if mic is None or not s["mic_enable"] else TRIGGER + mic,
        0, s, 15_000, proto=10, club_speed_mps=round(rng.uniform(4.0, 30.0), 2),
        early_edges_us=tuple(TRIGGER + t for t in edges), club_estimates=tuple(estimates),
    )  # fmt: skip


NAMES = (
    "flash_count", "flash_width_us", "flash_period_us", "mic_enable", "mic_wait_ms",
    "club_flash_count", "club_flash_period_us", "club_delay_us", "ball_predict_us", "club_auto",
    "impact_margin_us", "impact_offset_mm", "mic_early_us", "radar_detector",
)  # fmt: skip


def line_of(run: ShotRun) -> str:
    s = run.settings
    # The simulated controller has the early edges only with the curve.
    edges = [run.mic_us, *(run.early_edges_us if s["club_auto"] == 2 else ())]
    edges = sorted(t - TRIGGER for t in edges if t is not None) if s["mic_enable"] else []
    estimates = run.estimates()
    values: list[object] = [s[n] for n in NAMES]
    values += [records.CAMERA_DELAY_US, records.SPEED_KNOWN_US, run.club_speed_mps, len(estimates)]
    for e in estimates:
        values += [e.known_us, e.pass_us, e.speed_mps]
    return " ".join(str(v) for v in [*values, len(edges), *edges])


def simulated(run: ShotRun) -> str:
    plan = records.plan_flashes(run, cameras=False)
    mic_us = plan.mic_us
    if run.settings["club_auto"] != 2 and plan.ball_start != "mic" and mic_us is not None:
        # The controller of the simulator removes an edge after the end of the wait before this.
        mic_us = mic_us if mic_us <= TRIGGER + run.settings["mic_wait_ms"] * 1000 else None

    def after(t: int | None) -> str:
        return "-" if t is None else str(t - TRIGGER)

    mps = plan.club_speed_mps
    start = {None: 0, "mic": 1, "predicted": 2}[plan.ball_start]
    first = plan.flash_us[0] if plan.flash_us else None
    head = [
        start,
        after(first),
        after(mic_us),
        plan.mic_early,
        "-" if mps is None else f"{mps:.3f}",
    ]
    head += [after(plan.pass_us), after(plan.impact_us), plan.count, plan.period_us, int(plan.fast)]
    return " ".join(str(v) for v in [*head, *(after(t) for t in plan.club_us)])


@pytest.fixture(scope="module")
def pairs(tmp_path_factory: pytest.TempPathFactory) -> list[tuple[ShotRun, str, str]]:
    """Random shots with the result of the firmware code and that of the simulator."""
    try:
        compiler = find_compiler()
    except NoCompilerError as exc:
        pytest.skip(f"the comparison with club_logic.c needs a C compiler: {exc}")
    folder = tmp_path_factory.mktemp("club-plan")
    program, shots = folder / "club_plan.exe", folder / "shots.txt"
    command = [*compiler, "-std=gnu17", "-O1", f"-I{FIRMWARE / 'test' / 'stubs'}"]
    command += [f"-I{FIRMWARE / 'main'}", str(HOST_TESTS / "club_plan_loop.c")]
    command += [str(FIRMWARE / "main" / f"{name}.c") for name in SOURCES]
    done = subprocess.run(
        [*command, "-lm", "-o", str(program)], capture_output=True, text=True, timeout=300
    )
    assert done.returncode == 0, f"the C compiler gave an error:\n{done.stderr}"
    rng = random.Random(546)
    runs = [random_shot(rng) for _ in range(SHOTS)]
    shots.write_text("\n".join(map(line_of, runs)) + "\n", encoding="ascii")
    done = subprocess.run([str(program), str(shots)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"the C program ended with {done.returncode}"
    lines = done.stdout.splitlines()
    assert len(lines) == SHOTS
    return [(r, " ".join(x.split()), simulated(r)) for r, x in zip(runs, lines, strict=True)]


def test_the_plan_of_the_simulator_is_that_of_the_firmware(
    pairs: list[tuple[ShotRun, str, str]],
) -> None:
    wrong = [
        f"{line_of(r)}\n  firmware  {fw}\n  simulator {sim}" for r, fw, sim in pairs if fw != sim
    ]
    assert not wrong, f"{len(wrong)} of {len(pairs)} shots differ, for example\n" + "\n".join(
        wrong[:5]
    )


def test_the_random_shots_have_the_important_cases(pairs: list[tuple[ShotRun, str, str]]) -> None:
    """Without these cases, the comparison above would prove too little."""
    curve = [(r, fw.split()) for r, fw, _ in pairs if r.settings["club_auto"] == 2]
    no_mic = [x for r, x in curve if not r.settings["mic_enable"]]
    margin = [(r, x) for r, x in curve if r.settings["impact_margin_us"] and x[6] != "-"]
    counts = {
        "an edge in the margin after the predicted impact": sum(
            x[0] == "1" and int(x[1]) > int(x[6]) for _, x in margin
        ),
        "a start by the microphone with an estimate": sum(
            x[0] == "1" and x[5] != "-" for _, x in curve
        ),
        "an edge before the first estimate": sum(
            x[0] == "1" and x[5] == "-" and bool(r.club_estimates) for r, x in curve
        ),
        "a predicted start before the last estimate": sum(
            x[0] == "2"
            and x[5] != "-"
            and int(x[1]) < max((e.known_us for e in r.club_estimates or ()), default=0)
            for r, x in curve
        ),
        "early edges": sum(int(x[3]) > 0 for _, x in curve),
        "no ball flash": sum(x[0] == "0" for _, x in curve),
        "no microphone, a start by an estimate": sum(x[0] == "2" and x[5] != "-" for x in no_mic),
        "no microphone and no ball flash": sum(x[0] == "0" for x in no_mic),
    }
    assert min(counts.values()) >= 20, counts
