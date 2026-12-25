"""The format of a radar bench set (radar-detector-bench.md, section 4; issue #413)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from flopshot.radarbench.format import (
    BenchCase,
    BenchSetError,
    read_set,
    write_set,
)


def _samples(n: int, seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).integers(-5000, 5000, size=(n, 2), dtype=np.int32)


def _cases() -> list[tuple[BenchCase, np.ndarray]]:
    swing = BenchCase(
        name="swing_001",
        kind="swing",
        n=480,
        impact_us=9000.0,
        motion_from_us=2000.0,
        swing_from_us=4000.0,
        blank_us=((9000.0, 9500.0),),
        params={"club_speed_mps": 40.0, "seed": 3},
    )
    return [
        (swing, _samples(480)),
        (BenchCase(name="walk_001", kind="walk", n=240), _samples(240, 2)),
    ]


def test_a_set_is_read_as_it_was_written(tmp_path: Path) -> None:
    cases = _cases()
    written = write_set(tmp_path / "set", {"name": "test", "seed": 7}, cases)
    back = read_set(tmp_path / "set")
    assert back.cases == written.cases == tuple(c for c, _ in cases)
    assert back.generator == {"name": "test", "seed": 7}
    for case, samples in cases:
        got = back.samples(case)
        assert got.dtype == np.int32 and np.array_equal(got, samples)
    assert back.cases[0].swing and not back.cases[1].swing
    obj = json.loads((tmp_path / "set" / "set.json").read_text(encoding="utf-8"))
    assert (
        obj["format"] == "flopshot-radar-bench-set" and obj["version"] == 1 and obj["fs"] == 48000
    )
    assert obj["cases"][0]["file"] == "cases/swing_001.npy" and obj["cases"][0]["swing"] is True


@pytest.mark.parametrize(
    "case",
    [
        BenchCase(name="Bad Name", kind="walk", n=4),
        BenchCase(name="a", kind="jump", n=4),
        BenchCase(name="a", kind="swing", n=4),  # a swing with no impact time
        BenchCase(name="a", kind="walk", n=4, impact_us=1.0),
        BenchCase(name="a", kind="walk", n=4, swing_from_us=1.0),
        BenchCase(name="a", kind="walk", n=4, blank_us=((2.0, 1.0),)),
        BenchCase(name="a", kind="swing", n=4, impact_us=float("nan")),
        BenchCase(name="a", kind="walk", n=4, first_us=float("inf")),
        BenchCase(name="a", kind="walk", n=4, motion_from_us=float("nan")),
        BenchCase(name="a", kind="swing", n=4, impact_us=1.0, swing_from_us=float("nan")),
        BenchCase(name="a", kind="walk", n=4, blank_us=((1.0, float("inf")),)),
        BenchCase(name="a", kind="walk", n=4, params={"speed": float("nan")}),
        BenchCase(name="a", kind="walk", n=5),  # n does not agree with the samples
    ],
)
def test_a_bad_case_is_refused(tmp_path: Path, case: BenchCase) -> None:
    with pytest.raises(BenchSetError):
        write_set(tmp_path / "set", {}, [(case, _samples(4))])


def test_bad_samples_and_a_used_folder_are_refused(tmp_path: Path) -> None:
    case = BenchCase(name="a", kind="noise", n=4)
    with pytest.raises(BenchSetError):
        write_set(tmp_path / "s1", {}, [(case, _samples(4).astype(np.int64))])
    big = _samples(4)
    big[0, 0] = 2**23
    with pytest.raises(BenchSetError):
        write_set(tmp_path / "s2", {}, [(case, big)])
    with pytest.raises(BenchSetError):
        write_set(tmp_path / "s3", {}, [(case, _samples(4)), (case, _samples(4))])
    write_set(tmp_path / "s4", {}, [(case, _samples(4))])
    with pytest.raises(BenchSetError):
        write_set(tmp_path / "s4", {}, [(case, _samples(4))])


def test_a_folder_that_is_not_a_set_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BenchSetError):
        read_set(tmp_path)
    (tmp_path / "set.json").write_text('{"format": "other"}', encoding="utf-8")
    with pytest.raises(BenchSetError):
        read_set(tmp_path)
    write_set(tmp_path / "set", {}, _cases())
    np.save(tmp_path / "set" / "cases" / "walk_001.npy", _samples(100))
    with pytest.raises(BenchSetError):
        read_set(tmp_path / "set").samples(read_set(tmp_path / "set").cases[1])


def _damage(folder: Path, old: str, new: str) -> None:
    path = folder / "set.json"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999", '"nan"'])
def test_a_time_of_set_json_that_is_not_finite_is_refused(tmp_path: Path, value: str) -> None:
    write_set(tmp_path / "set", {}, _cases())
    _damage(tmp_path / "set", '"impact_us": 9000.0', f'"impact_us": {value}')
    with pytest.raises(BenchSetError, match="finite"):
        read_set(tmp_path / "set")


def test_a_generator_value_that_is_not_finite_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BenchSetError, match="finite"):
        write_set(tmp_path / "set", {"x": float("nan")}, _cases())
    assert not (tmp_path / "set").exists()  # nothing is written
