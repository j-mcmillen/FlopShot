"""The replay tool of the radar bench: the C code of the detectors on I/Q data (issue #413).

The tests compile ``software/firmware/test/radar_replay.c`` with the detectors of
``software/firmware/main``. With no C compiler they are skipped. Detection v0 of the C code is
compared with an independent calculation from the method text of ``radar_dsp.h``.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np
import pytest
from helpers import EXAMPLE

from flopshot.radarbench import replay
from flopshot.radarbench.format import BenchCase, write_set
from flopshot.radarbench.replay import (
    CACHE_VARIABLE,
    FIRMWARE,
    NoCompilerError,
    ParameterError,
    Replayer,
    ReplayError,
    Run,
    RunResult,
    block_phases,
)
from flopshot.radarbench.replay_grid import GridOptions, points
from flopshot.radarbench.replay_inputs import InputError, ReplayInput, flash_blanks, load
from flopshot.sim.radar import SyntheticRadar
from flopshot.storage.model import AppInfo, ControllerInfo, MissedRecord, RadarInfo

FS = 48_000
BLOCK = 240
FRAME_US = 1e6 / FS


def make_replayer(cache: Path, firmware: Path = FIRMWARE) -> Replayer:
    """The compiled program, or a skipped test on a computer with no C compiler."""
    try:
        return Replayer(firmware, cache)
    except NoCompilerError as exc:
        pytest.skip(f"the C code of the detectors needs a C compiler: {exc}")


@pytest.fixture(scope="module")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("radar-replay")


@pytest.fixture(scope="module")
def replayer(cache: Path) -> Replayer:
    return make_replayer(cache)


def tone(n: int, hz: float, amplitude: float, start: int = 0, seed: int = 1) -> np.ndarray:
    """Noise (sigma 900) with a tone from the frame ``start``: positive frequency of Q + jI."""
    k = np.arange(n)
    phase = 2 * np.pi * hz * k / FS
    out = np.random.default_rng(seed).normal(0.0, 900.0, size=(n, 2))
    out[:, 0] += amplitude * (k >= start) * np.cos(phase)
    out[:, 1] += amplitude * (k >= start) * np.sin(phase)
    return np.rint(out).astype(np.int32)


def swing(impact: int, n: int, seed: int = 7) -> np.ndarray:
    """The swing signal of the simulated controller: the club from 15 ms before the impact."""
    radar = SyntheticRadar(seed)
    radar.add_swing(impact)
    return radar.samples(0, n)


def run_v0(
    replayer: Replayer,
    samples: np.ndarray,
    phases: Sequence[int] = (0,),
    threshold: float | None = None,
    blocks: int | None = None,
    **options,
) -> list[RunResult]:
    v0 = replayer.detector("v0")
    params = v0.params(threshold, blocks)
    return replayer.run(samples, [Run(v0, params, p) for p in phases], **options)


# ---------------------------------------------------------------- v0 against its method text


def independent_v0(
    samples: np.ndarray, threshold: float, blocks: int, blanked: np.ndarray
) -> tuple[list[float], list[int]]:
    """Detection v0 from the text at the top of ``radar_dsp.h``, in single precision: the value
    of each block and the blocks with a detection."""
    f = np.float32
    count = len(samples) // BLOCK
    x = samples[: count * BLOCK].reshape(count, BLOCK, 2)
    ac = (x.astype(f) - x.mean(axis=1, keepdims=True).astype(f)) / f(2**23)  # steps 1 and 2
    power = np.square(ac).sum(axis=2, dtype=f).mean(axis=1, dtype=f)
    floor = None
    in_sequence = 0
    values, found = [], []
    for k, p in enumerate(power):
        if blanked[k]:  # step 5
            values.append(0.0)
            in_sequence = 0
            continue
        if floor is None:  # the first block makes the floor
            values.append(0.0)
            floor = max(p, f(1e-12))
            continue
        values.append(float(p / floor))
        over = p > f(threshold) * floor  # step 4
        weight = f(1) / f(2000 if over else 200)  # step 3: 10 s or 1 s of blocks of 5 ms
        floor = max(floor + (p - floor) * weight, f(1e-12))
        in_sequence = in_sequence + 1 if over else 0
        if in_sequence == blocks:
            found.append(k)
            in_sequence = 0
    return values, found


@pytest.mark.parametrize(("threshold", "blocks"), [(6.0, 3), (2.5, 1), (1.05, 2), (40.0, 5)])
def test_v0_agrees_with_an_independent_calculation(
    replayer: Replayer, threshold: float, blocks: int
) -> None:
    signals = [
        swing(FS // 2 + 77, FS),
        tone(FS, 80.0, 6000.0, FS // 3),
        tone(FS // 2, 700.0, 1500.0, 9000) + np.array([200_000, -90_000], np.int32),
        np.random.default_rng(5).integers(-(2**23), 2**23, (FS // 4, 2), dtype=np.int32),
        np.zeros((2400, 2), np.int32),
    ]
    blank = ((200_000.0, 212_500.0), (510_001.0, 510_002.0))
    for samples in signals:
        (r,) = run_v0(
            replayer, samples, threshold=threshold, blocks=blocks, blank_us=blank, per_block=True
        )
        starts = np.arange(len(samples) // BLOCK) * 5000.0
        blanked = np.zeros(len(starts), bool)
        for lo, hi in blank:
            blanked |= (starts + 5000.0 >= lo) & (starts <= hi)
        values, found = independent_v0(samples, threshold, blocks, blanked)
        assert r.n_blocks == len(starts)
        assert np.array_equal(r.blanked, blanked)
        np.testing.assert_allclose(r.value, values, rtol=2e-4)
        assert list(r.detection_blocks) == found
        assert list(np.flatnonzero(r.detected)) == found
        assert not r.freq_hz.any() and not r.aux.any()


# ---------------------------------------------------------------- times, phases, blanks


def test_the_time_of_a_detection_is_the_end_of_its_block(replayer: Replayer) -> None:
    samples = tone(FS // 2, 6000.0, 60_000.0, start=50 * BLOCK)
    a, b = run_v0(replayer, samples, phases=(0, 100), first_us=1_000_000.0, per_block=True)
    # Blocks 50, 51 and 52 are over the threshold: the end of block 52.
    assert a.detection_blocks[0] == 52
    assert a.first_us == pytest.approx(1_000_000.0 + 53 * 5000.0)
    # Phase 100: block 49 has 100 frames of the tone.
    assert b.detection_blocks[0] == 51
    assert b.first_us == pytest.approx(1_000_000.0 + (100 + 52 * BLOCK) * FRAME_US)
    assert b.block_end_us[51] == pytest.approx(b.first_us)
    assert (a.n_blocks, b.n_blocks) == (100, 99)


def test_a_block_phase_is_the_data_from_a_later_frame(replayer: Replayer) -> None:
    samples = swing(FS // 4, FS // 2)
    phases = [1, 119, 239]
    for r in run_v0(replayer, samples, phases, first_us=500.0, per_block=True):
        p = r.run.phase
        (same,) = run_v0(replayer, samples[p:], first_us=500.0 + p * FRAME_US, per_block=True)
        assert np.array_equal(r.value, same.value)
        np.testing.assert_allclose(r.detection_us, same.detection_us)


def test_a_blank_interval_starts_the_count_again(replayer: Replayer) -> None:
    samples = tone(FS // 2, 6000.0, 60_000.0, start=50 * BLOCK)
    # A part of block 51 only, near its end.
    (r,) = run_v0(replayer, samples, blank_us=[(259_800.0, 259_900.0)], per_block=True)
    assert list(np.flatnonzero(r.blanked)) == [51]
    assert r.value[51] == 0
    assert r.detection_blocks[0] == 54


@pytest.mark.parametrize(
    ("interval", "blocks"),
    [
        ((260_000.0, 261_000.0), [51, 52]),  # the end of block 51 is the start of the interval
        ((261_000.0, 265_000.0), [52, 53]),  # the start of block 53 is the end of the interval
        ((260_001.0, 264_999.0), [52]),
        ((260_000.0, 265_000.0), [51, 52, 53]),
    ],
)
def test_a_block_that_touches_a_blank_interval_is_blanked(
    replayer: Replayer, interval: tuple[float, float], blocks: list[int]
) -> None:
    """The edge rule of ``blank_overlaps()`` in ``main/blank.c``: t1 >= from and t0 <= end."""
    samples = tone(FS // 2, 6000.0, 0.0)
    (r,) = run_v0(replayer, samples, blank_us=[interval], per_block=True)
    assert list(np.flatnonzero(r.blanked)) == blocks


def test_the_warm_up_of_each_detector(replayer: Replayer) -> None:
    assert {d.name: d.warmup_blocks for d in replayer.detectors} == {"v0": 1, "v1": 20}


def test_an_input_that_is_shorter_than_a_block(replayer: Replayer) -> None:
    for n in (0, 100, BLOCK):
        results = run_v0(replayer, np.zeros((n, 2), np.int32), (0, 239), per_block=True)
        assert [r.n_blocks for r in results] == [n // BLOCK, 0]
        assert results[0].first_us is None


def test_the_block_phases() -> None:
    assert block_phases(4) == [0, 60, 120, 180]
    assert block_phases(240) == list(range(240))
    with pytest.raises(ParameterError):
        block_phases(0)


# ---------------------------------------------------------------- the numbers of the issue


def test_v0_at_its_defaults_is_late_on_the_swing_of_the_simulator(replayer: Replayer) -> None:
    """Issue #413: the detection came 0.0 to 4.8 ms before the impact."""
    impact = FS
    results = run_v0(replayer, swing(impact, impact + 4800), range(0, 240, 5))
    leads = [impact / FS * 1000 - r.first_us / 1000 for r in results]
    assert -0.2 < min(leads) < 0.5
    assert 4.5 < max(leads) <= 5.0


def test_v0_detects_a_slow_movement(replayer: Replayer) -> None:
    """Issue #413: 0.5 m/s (approximately 80 Hz) is not a swing, but v0 detects it."""
    (r,) = run_v0(replayer, tone(2 * FS, 80.0, 6000.0, FS))
    assert r.detection_us.size > 10


# ---------------------------------------------------------------- the build


def test_the_build_is_made_one_time(cache: Path, replayer: Replayer, monkeypatch) -> None:
    def no_run(*args, **kwargs):
        raise AssertionError("the compiler started again")

    monkeypatch.setattr(replay.subprocess, "run", no_run)
    assert replay.build(FIRMWARE, cache) == replayer.program
    assert not list(replayer.program.parent.glob("build-*"))


@pytest.fixture
def firmware_copy(tmp_path: Path) -> Path:
    firmware = tmp_path / "firmware"
    (firmware / "main").mkdir(parents=True)
    (firmware / "test").mkdir()
    for path in [*replay.c_sources(), *(FIRMWARE / "main").glob("radar*.h")]:
        shutil.copy(path, firmware / path.parent.name / path.name)
    return firmware


FAKE = """
#include "radar_detector.h"
static const radar_det_extra_t EXTRA[] = {
    { "gain", "", "A \\"factor\\" of the value", 0.1f, 0.0f, 10.0f },
    { "min_hz", "Hz", "Text", 50.0f, 1.0f, 24000.0f },
};
typedef struct { uint32_t calls; } fake_t;
static void reset(radar_det_state_t *s) { ((fake_t *)(void *)s)->calls = 0; }
static void step(radar_det_state_t *s, const int32_t *q, const int32_t *i, size_t n,
                 const radar_det_params_t *p, bool blanked, radar_det_result_t *out)
{
    fake_t *f = (fake_t *)(void *)s;
    f->calls++;
    out->value = (float)q[0] * p->extra[0];
    out->freq_hz = -p->extra[1];
    out->aux = (float)f->calls;
    out->detected = !blanked && out->value > p->threshold && f->calls >= p->blocks;
    (void)i;
    WRITE
    (void)n;
}
const radar_detector_t radar_detector_fake = {
    .name = "fake", .aux_name = "calls", .state_size = sizeof(fake_t), .n_extra = 2,
    .extra = EXTRA, .threshold_def = 2.5f, .blocks_def = 4, .warmup_blocks = 0,
    .reset = reset, .step = step,
};
"""


def add_fake(firmware: Path, write: str = "") -> None:
    """A detector in a new file and in the list, as in section 3 of the document."""
    source = FAKE.replace("WRITE", write)
    (firmware / "main" / "radar_det_fake.c").write_text(source, encoding="utf-8")
    path = firmware / "main" / "radar_detector.c"
    text = path.read_text(encoding="utf-8")
    head = "static const radar_detector_t *const s_detectors[]"
    assert head in text
    text = text.replace(head, f"extern const radar_detector_t radar_detector_fake;\n{head}")
    text = text.replace("&radar_detector_v0,", "&radar_detector_v0, &radar_detector_fake,", 1)
    path.write_text(text, encoding="utf-8")


def test_a_new_detector_needs_no_change_of_the_tool(
    cache: Path, replayer: Replayer, firmware_copy: Path
) -> None:
    add_fake(firmware_copy)
    other = make_replayer(cache, firmware_copy)
    assert other.program != replayer.program  # a change of the sources gives a new build
    assert other.source_hash != replayer.source_hash
    fake = other.detector("fake")
    assert (fake.threshold, fake.blocks, fake.aux_name) == (2.5, 4, "calls")
    assert [(x.name, x.unit) for x in fake.extra] == [("gain", ""), ("min_hz", "Hz")]
    assert fake.extra[0].help == 'A "factor" of the value'
    assert fake.params().to_json() == {
        "threshold": 2.5,
        "blocks": 4,
        "extra": {"gain": 0.1, "min_hz": 50.0},
    }

    samples = np.full((BLOCK * 6, 2), 100, np.int32)
    runs = [
        Run(fake, fake.params()),
        Run(fake, fake.params(blocks=1, extra={"gain": 0.01, "min_hz": 7})),
        Run(other.detector("v0"), other.detector("v0").params()),
    ]
    a, b, v0 = other.run(samples, runs, per_block=True)
    np.testing.assert_allclose(a.value, 10.0)
    assert list(a.aux) == [1, 2, 3, 4, 5, 6]
    assert list(a.detection_blocks) == [3, 4, 5]
    assert list(b.detection_blocks) == []  # 100 x 0.01 is not more than 2.5
    assert set(b.freq_hz) == {-7.0}
    assert list(b.aux) == [1, 2, 3, 4, 5, 6]  # each run starts with reset()
    assert not v0.detection_us.size

    with pytest.raises(ParameterError, match="gain must be 0 to 10"):
        fake.params(extra={"gain": 11})
    with pytest.raises(ParameterError, match="has no parameter 'x'"):
        fake.params(extra={"x": 1})
    with pytest.raises(ParameterError, match="fake"):
        replayer.detector("fake")

    detectors = [other.detector("v0"), fake]
    grid = points(
        detectors,
        GridOptions(["4,8", "fake:1"], ["2"], ["gain=1,2", "fake:min_hz=60"]),
        default_grid=True,
    )
    assert [p.text() for p in grid["v0"]] == [
        "threshold 6, blocks 3",
        "threshold 4, blocks 2",
        "threshold 8, blocks 2",
    ]
    assert [p.text() for p in grid["fake"]] == [
        "threshold 2.5, blocks 4, gain 0.1, min_hz 50",
        "threshold 1, blocks 2, gain 1, min_hz 60",
        "threshold 1, blocks 2, gain 2, min_hz 60",
    ]
    with pytest.raises(ParameterError, match="v0 does not have the parameter 'gain'"):
        points(detectors, GridOptions(param=["v0:gain=1"]), default_grid=False)


def test_a_detector_that_writes_after_its_state_is_an_error(
    cache: Path, replayer: Replayer, firmware_copy: Path
) -> None:
    add_fake(firmware_copy, "s->bytes[sizeof(fake_t)] = 1;")
    other = make_replayer(cache, firmware_copy)
    fake = other.detector("fake")
    with pytest.raises(ReplayError, match="wrote after its state_size"):
        other.run(np.zeros((BLOCK, 2), np.int32), [Run(fake, fake.params())])


def test_an_error_of_the_compiler_is_shown(
    tmp_path: Path, replayer: Replayer, firmware_copy: Path
) -> None:
    (firmware_copy / "main" / "radar_det_bad.c").write_text("this is not C;\n", encoding="utf-8")
    with pytest.raises(ReplayError, match="radar_det_bad.c"):
        make_replayer(tmp_path / "cache", firmware_copy)


def test_no_compiler_is_a_clear_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(replay.shutil, "which", lambda name: None)
    monkeypatch.delenv("CC", raising=False)
    with pytest.raises(NoCompilerError, match="no C compiler was found"):
        replay.build(cache=tmp_path)
    monkeypatch.setenv("CC", "no-such-compiler")
    with pytest.raises(NoCompilerError, match="CC was not found: no-such-compiler"):
        replay.build(cache=tmp_path)
    monkeypatch.setenv("CC", "'gcc")
    with pytest.raises(NoCompilerError, match="CC cannot be read: 'gcc"):
        replay.build(cache=tmp_path)


def test_the_cache_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(CACHE_VARIABLE, str(tmp_path))
    assert replay.cache_folder() == tmp_path
    monkeypatch.delenv(CACHE_VARIABLE)
    assert replay.cache_folder().name == "radar-replay"


# ---------------------------------------------------------------- the inputs


@pytest.fixture
def messages() -> Iterator[list[str]]:
    yield []


def _load(path: Path, messages: list[str]) -> list[ReplayInput]:
    return list(load(path, messages.append))


def test_the_example_record_gives_the_detection_of_the_firmware(
    replayer: Replayer, messages: list[str]
) -> None:
    (item,) = _load(EXAMPLE, messages)
    (same,) = _load(EXAMPLE / "records" / "0001_shot", messages)
    assert messages == []
    assert np.array_equal(item.samples, same.samples)
    shot = json.loads((EXAMPLE / "records" / "0001_shot" / "shot.json").read_text("utf-8"))
    record = shot["controller_record"]
    assert (item.reference_us, item.reference) == (record["mic_us"], "microphone")
    assert item.blank_us[0] == (record["flash_us"][0], record["flash_us"][0] + 1512)
    (r,) = run_v0(replayer, item.samples, first_us=item.first_us, blank_us=item.blank_us)
    assert r.first_us == pytest.approx(record["radar_us"], abs=1)


def _missed(session: Path, number: int, radar: RadarInfo, dump: dict | None) -> Path:
    folder = session / "records" / f"{number:04d}_missed"
    folder.mkdir(parents=True)
    record = MissedRecord(
        number=number,
        session_id="x",
        created_utc="2026-12-20T19:30:35Z",
        app=AppInfo("0"),
        controller=ControllerInfo("0.6.1", 3, 1, 1),
        clock=None,
        press_utc="2026-12-20T19:30:35Z",
        dump_record=dump,
        radar=radar,
    )
    (folder / "missed.json").write_text(json.dumps(record.to_json()), encoding="utf-8")
    shutil.copy(EXAMPLE / "records" / "0001_shot" / "labels.json", folder)
    if radar.samples is not None:
        np.save(folder / "radar.npy", radar.samples)
    return folder


def test_the_records_of_a_session_with_dumps(tmp_path: Path, messages: list[str]) -> None:
    samples = tone(4800, 100.0, 0.0)
    good = RadarInfo("ok", fs=FS, first_us=10_000, n=4800, missing=0, samples=samples)
    dump = _missed(tmp_path, 1, good, {"mic_us": [20_000, 60_000], "shots": [4]})
    _missed(tmp_path, 2, RadarInfo("none"), None)
    damaged = _missed(tmp_path, 3, good, None)
    (damaged / "radar.npy").write_bytes(b"no array")
    _missed(tmp_path, 4, RadarInfo("ok", fs=8000, first_us=0, n=4800, samples=samples), None)
    _missed(tmp_path, 5, RadarInfo("incomplete", FS, 0, 4800, 9, samples=samples), {"mic_us": []})

    items = _load(tmp_path, messages)
    assert [i.name for i in items] == ["0001_missed", "0005_missed"]
    assert (items[0].reference_us, items[0].first_us) == (60_000.0, 10_000.0)
    assert items[0].reference == "last microphone event"
    assert items[1].reference_us is None
    text = "\n".join(messages)
    for part in (
        "0001_missed: shots started",
        "0002_missed: skipped, the record has no radar data",
        "0003_missed: skipped, the record cannot be read",
        "0004_missed: skipped, the sample rate",
        "0005_missed: some radar samples are lost",
    ):
        assert part in text
    assert len(_load(dump, messages)) == 1


def test_the_other_inputs(tmp_path: Path, messages: list[str]) -> None:
    samples = tone(480, 100.0, 0.0)
    np.save(tmp_path / "data.npy", samples)
    (item,) = _load(tmp_path / "data.npy", messages)
    assert (item.name, item.first_us, item.reference_us) == ("data", 0.0, None)
    assert np.array_equal(item.samples, samples)

    case = BenchCase("a", "swing", 480, 5.0, impact_us=9000.0, blank_us=((1.0, 2.0),))
    write_set(tmp_path / "set", {}, [(case, samples)])
    (item,) = _load(tmp_path / "set", messages)
    assert (item.case, item.blank_us, item.reference_us) == (case, ((1.0, 2.0),), 9000.0)

    np.save(tmp_path / "bad.npy", samples.astype(float))
    (tmp_path / "empty").mkdir()
    for name in ("bad.npy", "empty", "nothing"):
        with pytest.raises(InputError, match=name):
            _load(tmp_path / name, messages)


def test_the_blank_intervals_of_the_flashes() -> None:
    record = {"flash_us": [1000, 9000], "flash": {"width_us": 12}}
    assert flash_blanks(record) == ((1000, 2512), (9000, 10512))
    assert flash_blanks({"flash_us": None, "flash": None}) == ()
    # Protocol 8: the club flashes come before the ball flashes (controller link 13).
    record["club_flash_us"] = [100, 500]
    assert flash_blanks(record) == ((100, 1612), (500, 2012), (1000, 2512), (9000, 10512))
