"""The compiled kernels (``flopshot.native``, issue #572) give the bits of the NumPy code.

The tests that need the library are skipped if nobody built it (README, section "The compiled
kernels"). With ``FLOPSHOT_TEST_NATIVE=require`` (the job ``kernels`` of the workflow
``host.yml``), a library that is not there is a failure.

The tests that compare the bits use the library that the app would use: also the one in the store
of the user (``native_store``), as each other test of the suite in a worktree. They also use a
library that was built with other NumPy code, which the app does not use: the comparison must find
the difference. The tests of the loading and of the store have their own store (``store``) or
none (``no_store``): they do not read or write the store of the user.
"""

from __future__ import annotations

import ast
import builtins
import dataclasses
import functools
import logging
import math
import os
import runpy
import shutil
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import core_set
import numpy as np
import pytest
import test_analysis_detect_dimball as dim
import test_analysis_detect_synth as synth

from flopshot import native, native_sources, native_store
from flopshot.analysis import geometry
from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import classic, clublight, dimball, dimfit, shading

NUMPY = native.Status(None, "NumPy (the reference of the test)")
LENS = CameraModel(
    fx_px=1400.0,
    fy_px=1405.0,
    cx_px=635.0,
    cy_px=405.0,
    width_px=1280,
    height_px=800,
    dist=(-0.31, 0.12, 0.0008, -0.0011, -0.02),
)
NO_DISTORTION = dataclasses.replace(LENS, dist=(0.0, 0.0, 0.0, 0.0, 0.0))
LENSES = pytest.mark.parametrize("model", [NO_DISTORTION, LENS], ids=["pinhole", "distortion"])


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> native.Status:
    """The library, also if ``FLOPSHOT_NATIVE`` is 0 for this run of the tests."""
    monkeypatch.delenv(native.VARIABLE, raising=False)
    found = native.load(any_reference=True)
    if found.library is None:
        if os.environ.get("FLOPSHOT_TEST_NATIVE", "").strip() == "require":
            pytest.fail(f"FLOPSHOT_TEST_NATIVE is require, but: {found.text}")
        pytest.skip(f"no compiled kernels: {found.text}")
    return found


@pytest.fixture
def current_library(library: native.Status) -> native.Status:
    """The library, if it is from the Rust sources and from the NumPy code of this checkout. After a
    change of only the NumPy code, the comparisons run and these tests wait for the next build."""
    if native_sources.text_in(library.library) != native_sources.built_text():
        text = f"the library is from different NumPy code: {native.BUILD_COMMAND}"
        if os.environ.get("FLOPSHOT_TEST_NATIVE", "").strip() == "require":
            pytest.fail(text)
        pytest.skip(text)
    return library


@pytest.fixture
def no_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(native_store.VARIABLE, "off")


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The folder of an empty store for one test. It does not exist yet."""
    folder = tmp_path / "cache" / "store"
    monkeypatch.setenv(native_store.VARIABLE, str(folder))
    return folder


def _with(status: native.Status, calculate: Callable[[], Any]) -> Any:
    """The result of a calculation with this code."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(native._STATE, "status", status)
        with np.errstate(all="ignore"):  # NumPy warns of a NaN, the library does not
            return calculate()


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    """The same bits: 0.0 is not -0.0. A NaN is the same as each other NaN: the bits of a NaN are
    not a result."""

    def bits(v: np.ndarray) -> np.ndarray:
        return np.where(np.isnan(v), math.nan, v).view(np.uint64)

    return a.shape == b.shape and a.dtype == b.dtype and np.array_equal(bits(a), bits(b))


def test_the_comparison_sees_each_bit() -> None:
    a = np.array([0.0, 1.0, math.nan, math.inf])
    assert _same(a, a.copy())
    assert _same(a, np.array([0.0, 1.0, -math.nan, math.inf]))
    for index, value in ((0, -0.0), (1, math.nextafter(1.0, 2.0)), (2, 0.0), (3, -math.inf)):
        b = a.copy()
        b[index] = value
        assert not _same(a, b)
    assert not _same(a, a[:-1]) and not _same(a, a.astype(np.float32))


# ------------------------------------------------------------------------------ undistort


def _points(shape: tuple[int, ...], seed: int = 1) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    return rng.uniform(-0.46, 0.46, shape), rng.uniform(-0.3, 0.3, shape)


def _undistort_both(library: native.Status, model: CameraModel, x: Any, y: Any) -> None:
    want = _with(NUMPY, lambda: geometry.undistort(model, x, y))
    got = _with(library, lambda: geometry.undistort(model, x, y))
    base = _with(
        library, lambda: native.undistort(model.dist, x, y, geometry._NEWTON_ITERATIONS, 0)
    )
    for other in (got, base):
        assert other is not None
        assert _same(want[0], other[0]) and _same(want[1], other[1])


@pytest.mark.parametrize(
    "shape", [(0,), (1,), (3,), (511,), (512,), (513,), (9000,), (70, 33), (0, 4), ()]
)
def test_undistort_has_the_bits_of_numpy(library: native.Status, shape: tuple[int, ...]) -> None:
    for seed in range(5):
        x, y = _points(shape, seed)
        _undistort_both(library, LENS, np.asarray(x), np.asarray(y))
    small = np.asarray(x, dtype=np.float32), np.asarray(y, dtype=np.float32)
    _undistort_both(library, LENS, *small)


def test_undistort_far_from_the_axis_and_with_values_that_are_not_numbers(
    library: native.Status,
) -> None:
    """There the iterations do not converge, or the result is not a number."""
    x, y = _points((600,))
    for scale in (3.0, 30.0, 1e80, 1e200):
        _undistort_both(library, LENS, x * scale, y * scale)
    for bad in (math.nan, math.inf, -math.inf):
        for column in (0, 1):
            xy = [x.copy(), y.copy()]
            xy[column][[5, 550]] = bad
            _undistort_both(library, LENS, *xy)
            _undistort_both(library, LENS, np.array([xy[0][5]]), np.array([xy[1][5]]))


def test_undistort_with_a_nan_only_in_the_step_of_y(library: native.Status) -> None:
    """``max(a, NaN)`` of Python is ``a``: with a step of x of zero, NumPy stops there. The library
    has the same rule. On the axis x = 0 of a lens without tangential distortion, each step of x is
    zero. For the first point the step of y is infinity / infinity."""
    lens = dataclasses.replace(LENS, dist=(0.1, 0.0, 0.0, 0.0, 0.0))
    for size in (2, 600):  # the two points in one block of the library, and in two blocks
        x, y = np.zeros(size), np.full(size, 0.3)
        y[0] = 1e100
        _undistort_both(library, lens, x, y)
        _, together = _with(NUMPY, lambda x=x, y=y: geometry.undistort(lens, x, y))
        _, alone = _with(NUMPY, lambda x=x, y=y: geometry.undistort(lens, x[1:], y[1:]))
        assert math.isnan(together[0])
        assert np.all(np.abs(together[1:] - alone) > 1e-9)  # stopped before the end


def test_undistort_uses_numpy_for_an_array_that_is_not_contiguous(library: native.Status) -> None:
    x, y = _points((40, 30))
    k, n = LENS.dist, 12
    for a, b in ((x[:, ::2], y[:, ::2]), (x.T, y.T), (x, y[:20]), (x, y[0])):
        assert _with(library, lambda a=a, b=b: native.undistort(k, a, b, n)) is None
    got = _with(library, lambda: geometry.undistort(LENS, x[:, ::2], y[:, ::2]))
    want = _with(NUMPY, lambda: geometry.undistort(LENS, x[:, ::2], y[:, ::2]))
    assert _same(got[0], want[0]) and _same(got[1], want[1])


# ------------------------------------------------------------------------------ the light


def _shades(
    status: native.Status, lens: shading.Lens, s: shading.Samples, p: np.ndarray
) -> list[np.ndarray]:
    """The light and its derivatives, from the different calls of the detector."""

    def calculate() -> list[np.ndarray]:
        work = shading.ShadeWork()
        later: list = []
        first = shading._shade_pixels(lens, s, p, work=work, later=later)
        assert first[1] is None and first[2] is None
        out = [first[0]]
        if later:
            jl, jg = later[0]()
        else:  # no lit sample, or NumPy with more than one part
            _, jl, jg = shading._shade_pixels(lens, s, p, light_jac=True, geom_jac=True, work=work)
        assert jl is not None and jg is not None
        out += [*jl, *jg]
        for light, geom in ((True, True), (True, False), (False, True)):
            val, jl, jg = shading._shade_pixels(lens, s, p, light_jac=light, geom_jac=geom)
            assert (jl is not None) == light and (jg is not None) == geom
            out += [val, *(jl or ()), *(jg or ())]
        return out

    return _with(status, calculate)


def _baseline(lens: shading.Lens, s: shading.Samples, p: np.ndarray) -> list[np.ndarray]:
    """As ``_shades``, with the code for each processor."""
    shade = native.shade_pixels
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(native, "shade_pixels", lambda *a: shade(*a, code=native.BASELINE_CODE))
        return _shades(native.load(any_reference=True), lens, s, p)


def _samples(lens: shading.Lens, p: np.ndarray, half: int) -> shading.Samples:
    x0, y0 = round(float(p[0])), round(float(p[1]))
    ys, xs = np.mgrid[y0 - half : y0 + half + 1, x0 - half : x0 + half + 1].astype(np.float64)
    return shading.make_samples(lens, xs.ravel(), ys.ravel(), p)


def _light_both(library: native.Status, lens: shading.Lens, s: Any, p: np.ndarray) -> np.ndarray:
    want = _shades(NUMPY, lens, s, p)
    for got in (_shades(library, lens, s, p), _baseline(lens, s, p)):
        assert len(got) == len(want)
        assert all(_same(a, b) for a, b in zip(want, got, strict=True))
    return want[0]


@LENSES
def test_the_light_has_the_bits_of_numpy(library: native.Status, model: CameraModel) -> None:
    lens = shading.Lens.of(model, (800, 1280))
    rng = np.random.default_rng(7)
    parts: set[bool] = set()
    for k in range(40):
        r = float(rng.uniform(4.0, 90.0))
        light = rng.normal(0.0, (1.5, 1.5, 1.0)) * (0.1 if k % 3 else 1.0)
        x, y = rng.uniform(150, 1130), rng.uniform(150, 650)
        p = np.array([x, y, r, *light, 180.0, 12.0, 0.0, 0.0])
        s = _samples(lens, p, math.ceil(r) + 4)
        parts.add(s.owner.size > shading.SHADE_CHUNK)
        light_dn = _light_both(library, lens, s, p)
        # The fit moves the sphere and keeps the samples.
        moved = p + np.array([0.7, -0.4, 0.5, 0.02, -0.01, 0.03, 0.0, 0.0, 0.0, 0.0])
        _light_both(library, lens, s, moved)
        if k % 3:
            assert np.count_nonzero(light_dn) > 10
    assert parts == {False, True}


def test_the_light_of_the_edge_cases(library: native.Status) -> None:
    lens = shading.Lens.of(LENS, (800, 1280))
    p = np.array([640.0, 400.0, 30.0, -0.2, -0.15, -0.1, 180.0, 12.0, 0.0, 0.0])
    s = _samples(lens, p, 36)
    away = p.copy()
    away[3:6] = (0.0, 0.0, 50.0)  # the light is behind the ball: no sample is lit
    assert not _light_both(library, lens, s, away).any()
    beside = p.copy()
    beside[0] = 900.0  # the samples do not see the sphere
    assert not _light_both(library, lens, s, beside).any()
    for index, value in ((2, 1e-4), (2, 0.0), (2, 5000.0), (3, math.nan), (4, math.inf), (0, 1e9)):
        odd = p.copy()
        odd[index] = value
        _light_both(library, lens, s, odd)
    at_surface = p.copy()
    at_surface[3:6] = np.array(shading._sphere(lens, p)[0]) / shading._sphere(lens, p)[1]
    _light_both(library, lens, s, at_surface)  # the light is in the ball
    none = np.empty(0, dtype=np.float64)
    empty = shading.Samples((none, none, none), np.empty(0, dtype=np.intp), none, 0)
    assert _light_both(library, lens, empty, p).size == 0
    rays = [a.copy() for a in s.rays]
    rays[0][100], rays[1][2000], rays[2][3000] = math.nan, math.inf, 0.0
    _light_both(library, lens, dataclasses.replace(s, rays=tuple(rays)), p)


def test_the_limb_has_the_bits_of_numpy(library: native.Status) -> None:
    """Rays that touch the sphere: there the chord is zero or almost zero."""
    lens = shading.Lens.of(NO_DISTORTION, (800, 1280))
    p = np.array([635.0, 405.0, 40.0, -0.1, 0.2, -0.05, 180.0, 12.0, 0.0, 0.0])
    _, dist, alpha = shading._sphere(lens, p)
    turn = np.linspace(0.0, 2.0 * np.pi, 4000, endpoint=False)
    angle = alpha + np.resize([0.0, 1e-16, -1e-16, 1e-12, -1e-12, 1e-6, -1e-6, 3e-4], turn.size)
    sin = np.sin(angle)
    rays = (sin * np.cos(turn), sin * np.sin(turn), np.cos(angle))
    owner = np.arange(turn.size) // 16
    s = shading.Samples(rays, owner, np.full(turn.size, 1 / 16), 250)
    assert np.count_nonzero(_light_both(library, lens, s, p)) > 50
    assert dist > 1.0


def test_the_kernel_examines_its_arrays(library: native.Status) -> None:
    lens = shading.Lens.of(LENS, (800, 1280))
    p = np.array([640.0, 400.0, 20.0, -0.2, -0.15, -0.1, 180.0, 12.0, 0.0, 0.0])
    s = _samples(lens, p, 25)
    twice = np.repeat(s.weight, 2)[::2]  # not contiguous: NumPy does the work
    _light_both(library, lens, dataclasses.replace(s, weight=twice), p)
    sphere = tuple([1.0] * native.SPHERE_VALUES)

    def call(**change: Any) -> Any:
        given = {"rays": s.rays, "weight": s.weight, "owner": s.owner, **change}
        return _with(
            library,
            lambda: native.shade_pixels(
                change.get("sphere", sphere),
                given["rays"],
                given["weight"],
                given["owner"],
                s.n_pixels,
            ),
        )

    assert call() is not None
    assert call(weight=twice) is None
    assert call(weight=s.weight.astype(np.float32)) is None
    assert call(owner=s.owner.astype(np.int32)) is None
    assert call(owner=s.owner[:-1]) is None
    assert call(rays=(s.rays[0], s.rays[1], s.rays[2][:-1])) is None
    with pytest.raises(ValueError, match="23 values"):
        call(sphere=sphere[:-1])


@pytest.mark.parametrize("bad", [10**6, -1])
def test_a_pixel_out_of_the_image_is_an_error(library: native.Status, bad: int) -> None:
    """The library examines each index: it does not write out of the array."""
    lens = shading.Lens.of(LENS, (800, 1280))
    p = np.array([640.0, 400.0, 20.0, -0.2, -0.15, -0.1, 180.0, 12.0, 0.0, 0.0])
    s = _samples(lens, p, 25)
    owner = s.owner.copy()
    owner[:] = bad
    with pytest.raises(native.NativeError):
        _with(library, lambda: shading._shade_pixels(lens, dataclasses.replace(s, owner=owner), p))


def test_two_threads_use_the_kernels_at_the_same_time(library: native.Status) -> None:
    lens = shading.Lens.of(LENS, (800, 1280))
    spheres = [
        np.array([400.0 + 60 * k, 300.0 + 20 * k, 20.0 + 5 * k, -0.2, -0.1 * k, -0.1, 1, 0, 0, 0])
        for k in range(8)
    ]

    def light(p: np.ndarray) -> list[np.ndarray]:
        work, out = shading.ShadeWork(), []
        s = _samples(lens, p, 60)
        for _ in range(20):
            later: list = []
            val, _, _ = shading._shade_pixels(lens, s, p, work=work, later=later)
            jl, jg = later[0]()
            out = [val, *jl, *jg]
        return out

    want = _with(NUMPY, lambda: [light(p) for p in spheres])

    def together() -> list[list[np.ndarray]]:
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(light, spheres))

    for a, b in zip(want, _with(library, together), strict=True):
        assert all(_same(x, y) for x, y in zip(a, b, strict=True))


# ------------------------------------------------------------------------------ step 14


def _codes(library: native.Status, name: str, calculate: Callable[[], Any]) -> tuple[Any, Any]:
    """The results of the library: the best code, and the code for each processor. The calculation
    uses the kernel ``name`` and not NumPy."""
    kernel, out = getattr(native, name), []
    for code in (native.BEST_CODE, native.BASELINE_CODE):
        used: list[bool] = []

        def call(*args: Any, code: int = code, used: list[bool] = used) -> Any:
            done = kernel(*args, code=code)
            used.append(done is not None)
            return done

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(native, name, call)
            out.append(_with(library, calculate))
        assert used and all(used)
    return out[0], out[1]


def _fit_both(
    library: native.Status, px: dimfit.FitPixels, p: Any, use: np.ndarray, move: bool = True
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    def fit() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        return dimfit.minimise(px, start, use, move=move)

    start = np.array(p, dtype=np.float64).reshape(-1, dimfit.PARAMETERS)
    before = start.copy()
    want = _with(NUMPY, fit)
    for got in _codes(library, "dim_minimise", fit):
        assert all(_same(a, b) for a, b in zip(want, got, strict=True))
    assert _same(start, before)
    return want


def _fit_pixels(n: int, balls: list[list[float]], seed: int = 1) -> dimfit.FitPixels:
    """``n`` pixels around the ball images, with their light and with noise."""
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(560.0, 760.0, n), rng.uniform(330.0, 470.0, n)
    lens = shading.Lens.of(LENS, (800, 1280))
    background = rng.uniform(0.0, 9.0, n)
    m = lens.model
    px = dimfit.FitPixels(
        *lens.rays(x, y),
        np.zeros(n),
        background,
        background / 3.0,
        (m.fx_px, m.fy_px, m.cx_px, m.cy_px),
    )
    light = background + sum(dimfit.sphere_part(px, p).part for p in balls)
    grey = np.clip(np.rint(light - dimfit.BLACK_DN + rng.normal(0.0, 1.0, n)), 0.0, 255.0)
    return dataclasses.replace(px, grey=grey)


BALLS = [
    [640.0, 400.0, 46.0, 0.2, -0.1, 34.0],
    [712.0, 392.0, 45.0, 0.2, -0.1, 28.0],
    [600.0, 380.0, 47.0, 0.1, 0.3, 45.0],
    [660.0, 440.0, 44.0, -0.3, 0.1, 25.0],
]


@pytest.mark.parametrize("n", [0, 1, 63, 64, 65, 130, 2000])
@pytest.mark.parametrize("count", [1, 2, 4])
def test_the_fit_of_the_dim_balls_has_the_bits_of_numpy(
    library: native.Status, n: int, count: int
) -> None:
    px = _fit_pixels(n, BALLS[:count])
    start = np.array(BALLS[:count])
    start[:, 0:3] += [[4.0, -3.0, 2.0]]
    start[:, 3:5] = 0.0
    everything = np.ones(n, dtype=bool)
    p, res, _ = _fit_both(library, px, start, everything)
    if n == 2000:  # it is a good test: the fit finds the balls
        assert np.max(np.abs(p[:, :3] - np.array(BALLS[:count])[:, :3])) < 1.0
        assert np.median(np.abs(res)) < 1.2
    part = np.random.default_rng(2).random(n) < 0.7
    _fit_both(library, px, start, part)
    _fit_both(library, px, start, ~everything)
    q, _, _ = _fit_both(library, px, start, everything, move=False)
    assert np.array_equal(q[:, :3], start[:, :3])


def test_the_fit_from_bad_starts_has_the_bits_of_numpy(library: native.Status) -> None:
    """Starts far from the image, too small, too large, without light, and values that are not
    numbers."""
    px, use = _fit_pixels(700, BALLS[:1]), np.ones(700, dtype=bool)
    good = BALLS[0]
    for k in range(dimfit.PARAMETERS):
        for value in (0.0, -40.0, 1e4, 9e8, -9e8):
            _fit_both(library, px, [*good[:k], value, *good[k + 1 :]], use)
            _fit_both(library, px, [good, [*good[:k], value, *good[k + 1 :]]], use)
        for value in (1e9, 1e200, math.nan, math.inf, -math.inf):
            for status in (NUMPY, library):
                start = np.array([[*good[:k], value, *good[k + 1 :]]])
                with pytest.raises(ValueError, match="finite"):
                    _with(status, functools.partial(dimfit.minimise, px, start, use))
    _fit_both(library, px, [good, good], use)  # the normal matrix is singular


@pytest.mark.parametrize("name", ["grey", "background", "hidden", "right", "forward"])
def test_the_fit_with_pixels_that_are_not_possible(library: native.Status, name: str) -> None:
    """The same bits for each finite pixel to 1e150. A pixel that is not finite, or whose square is
    not finite, gives no promise of the same bits: only that the two give a result and no error.
    (The library does not calculate a block of 64 pixels that adds only zeros. In NumPy, a value
    that is not finite makes the sum of such a block NaN.)"""
    px = _fit_pixels(2000, BALLS[:1])
    order = np.argsort(px.down)  # as in an image: there are blocks without the ball
    arrays = ("right", "down", "forward", "grey", "background", "hidden")
    px = dataclasses.replace(px, **{a: getattr(px, a)[order] for a in arrays})
    everything, part = np.ones(2000, dtype=bool), np.ones(2000, dtype=bool)
    part[:400] = False
    start = [642.0, 401.0, 47.0, 0.0, 0.0, 30.0]

    def with_value(place: int, value: float) -> dimfit.FitPixels:
        values = getattr(px, name).copy()
        values[place] = value
        return dataclasses.replace(px, **{name: values})

    for use in (everything, part):
        for place in (3, 500, 1000, 1999):
            for value in (0.0, 1e9, -1e9, 1e150, -1e150):
                _fit_both(library, with_value(place, value), start, use)
            for value in (math.nan, math.inf, -math.inf, 1e200):
                bad = with_value(place, value)
                fit = functools.partial(dimfit.minimise, bad, np.array([start]), use)
                for status in (NUMPY, library):
                    p, res, matrix = _with(status, fit)
                    assert (p.shape, res.shape, matrix.shape) == ((1, 6), (2000,), (6, 6))


def _circle_both(library: native.Status, edges: clublight.EdgePixels, start: Any) -> Any:
    def circle() -> Any:
        return dimfit.edge_circle(edges, *start)

    want = _with(NUMPY, circle)
    for got in _codes(library, "dim_circle", circle):
        assert (got is None) == (want is None)
        assert got is None or _same(np.array(got), np.array(want))
    return want


def test_the_circle_of_the_edge_has_the_bits_of_numpy(library: native.Status) -> None:
    rng = np.random.default_rng(8)
    circles = 0
    for n in (0, 5, 15, 16, 17, 64, 65, 127, 128, 400, 1001):
        for arc in (0.3, 2.0, 6.3):
            for noise in (0.0, 0.3, 1.5):
                turn = rng.uniform(0.0, arc, n)
                dx, dy = -np.cos(turn), -np.sin(turn)
                far = 25.0 + rng.normal(0.0, noise, n)
                far[::9] += 3.0  # points that the fit removes
                edges = clublight.EdgePixels(200.0 - far * dx, 150.0 - far * dy, dx, dy)
                got = _circle_both(library, edges, (201.0, 149.0, 24.0))
                circles += got is not None
                if got is not None and arc > 6.0 and noise < 1.0 and n > 100:
                    assert got[:3] == pytest.approx((200.0, 150.0, 25.0), abs=0.5)
                    assert got[3] > 0.7
    assert circles > 30


def test_the_circle_of_bad_points_has_the_bits_of_numpy(library: native.Status) -> None:
    """Points on a line, at one place and that are not numbers, and starts that are not possible."""
    k = np.arange(40.0)
    down = np.full(40, -1.0)
    line = clublight.EdgePixels(180.0 + k, np.full(40, 175.0), 0.0 * k, down)
    one = clublight.EdgePixels(np.full(40, 200.0), np.full(40, 175.0), 0.0 * k, down)
    turn = k * 0.15
    dx, dy = -np.cos(turn), -np.sin(turn)
    ring = clublight.EdgePixels(200.0 - 25.0 * dx, 150.0 - 25.0 * dy, dx, dy)
    for start in ((200.0, 150.0, 25.0), (200.0, 150.0, 25.0 + 1e-9)):
        for edges in (line, one, ring):
            _circle_both(library, edges, start)
    for value in (math.nan, math.inf, 1e200, 0.0, -25.0):
        for i in range(3):
            start = [200.0, 150.0, 25.0]
            start[i] = value
            _circle_both(library, ring, start)
        for name in ("x", "y", "dx", "dy"):
            values = getattr(ring, name).copy()
            values[[0, 7]] = value
            _circle_both(library, dataclasses.replace(ring, **{name: values}), (200, 150, 25))


@pytest.mark.parametrize("name", dim.fixed_pictures())
def test_the_dim_balls_are_the_same(library: native.Status, name: str) -> None:
    image, lens, known = dim.fixed_pictures()[name]

    def find() -> str:
        return repr(dimball.find_dim_balls(image, dim.R_MIN, dim.R_MAX, 4, lens, known))

    assert _with(library, find) == _with(NUMPY, find)


def test_the_kernels_of_step_14_examine_their_arrays(library: native.Status) -> None:
    px, use = _fit_pixels(200, BALLS[:1]), np.ones(200, dtype=bool)
    arrays = (px.right, px.down, px.forward, px.grey, px.background, px.hidden)
    p = np.array(BALLS[:1])

    def fit(arrays: Any = arrays, use: Any = use, table: Any = dimfit._POWER_TABLE) -> Any:
        settings = dimfit._settings(px.lens)
        return _with(
            library, lambda: native.dim_minimise(settings, table, 3, 3, True, arrays, use, p)
        )

    assert fit() is not None
    twice = np.repeat(px.grey, 2)[::2]
    assert fit((*arrays[:3], twice, *arrays[4:])) is None
    assert fit((*arrays[:3], px.grey.astype(np.float32), *arrays[4:])) is None
    assert fit((*arrays[:3], px.grey[:-1], *arrays[4:])) is None
    assert fit(use=use.astype(np.uint8)) is None
    with pytest.raises(native.NativeError):
        fit(table=dimfit._POWER_TABLE[:, :-1].copy())
    want = _with(NUMPY, lambda: dimfit.minimise(px, p, use))
    got = _with(library, lambda: dimfit.minimise(dataclasses.replace(px, grey=twice), p, use))
    assert all(_same(a, b) for a, b in zip(want, got, strict=True))
    x = np.zeros(20)
    settings, shape = dimfit._circle_settings(), dimfit._circle_shape()
    edges = (x, x, x, x[:-1])
    call = _with(library, lambda: native.dim_circle(settings, shape, 20, edges, (1, 1, 1)))
    assert call is None


@pytest.mark.parametrize("shape", [(6,), (4, 5), (1, 5), (1, 7), (2, 3), (1, 1, 6), ()])
def test_a_wrong_shape_of_the_parameters_is_an_error(
    library: native.Status, shape: tuple[int, ...]
) -> None:
    """The library reads and writes 6 values for each ball image: it must not get this array."""
    px, use = _fit_pixels(70, BALLS[:1]), np.ones(70, dtype=bool)
    arrays = (px.right, px.down, px.forward, px.grey, px.background, px.hidden)
    p, settings, table = np.ones(shape), dimfit._settings(px.lens), dimfit._POWER_TABLE
    # A small object in place of the library: a fault of this test must not damage the memory.
    called: list[Any] = []
    fake = SimpleNamespace(flopshot_dim_minimise=lambda *a: called.append(a) or 0)
    for status in (native.Status(fake, "in place of a library"), library):  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="6 parameters for each ball image"):
            _with(status, lambda: native.dim_minimise(settings, table, 3, 3, True, arrays, use, p))
        assert not called


def test_the_settings_of_the_circle_have_the_number_that_the_library_expects(
    library: native.Status, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``clublight.ARC_BINS`` and ``FIT_TOLERANCES_PX`` give the number of the settings, and the
    sizes of the arrays in ``native/src/dimcircle.rs`` are fixed."""
    turn = np.arange(200) * 0.05
    edges = (200 + 25 * np.cos(turn), 150 + 25 * np.sin(turn), -np.cos(turn), -np.sin(turn))
    settings, shape = dimfit._circle_settings(), dimfit._circle_shape()

    def circle(settings: np.ndarray = settings, shape: tuple[int, int] = shape) -> Any:
        return native.dim_circle(settings, shape, 20, edges, (201.0, 149.0, 24.0))

    assert _with(library, circle)
    longer = np.append(settings, 1.0)
    for bad in (
        (settings[:-1].copy(), shape),
        (longer, shape),
        (np.repeat(settings, 2)[::2], shape),  # not contiguous
        (settings.astype(np.float32), shape),
        (settings, (3, 48)),
        (settings, (5, 48)),  # the number 18 is correct
        (settings, (2, 64)),
    ):
        with pytest.raises(ValueError, match=r"dimcircle\.rs"):
            _with(library, functools.partial(circle, *bad))
    # The library examines the three numbers too.
    assert library.library is not None
    call = library.library.flopshot_dim_circle
    values = np.array([201.0, 149.0, 24.0, 0.0])
    for numbers, want in (
        ((settings.size, *shape), 1),
        ((settings.size - 1, *shape), -1),
        ((settings.size + 1, *shape), -1),
        ((settings.size, 5, 48), -1),
        ((settings.size, 3, 48), -1),
    ):
        start = values.copy()
        places = (a.ctypes.data for a in edges)
        args = (longer.ctypes.data, *numbers, 20, 200, *places, start.ctypes.data)
        assert call(native.BEST_CODE, *args) == want
        assert (want == 1) or _same(start, values)
    # Other constants in the NumPy code, and a library that does not know them.
    monkeypatch.setattr(clublight, "FIT_TOLERANCES_PX", (5.0, 4.0, 3.0, 2.0))
    with pytest.raises(ValueError, match="4 tolerances"):
        _with(library, lambda: dimfit.edge_circle(clublight.EdgePixels(*edges), 201.0, 149.0, 24.0))


def test_two_threads_fit_at_the_same_time(library: native.Status) -> None:
    pixels = [_fit_pixels(1500, BALLS[: 1 + k % 3], seed=k) for k in range(8)]
    use = np.ones(1500, dtype=bool)

    def fit(k: int) -> list[Any]:
        return [dimfit.minimise(pixels[k], np.array(BALLS[: 1 + k % 3]), use) for _ in range(5)]

    want = _with(NUMPY, lambda: [fit(k)[0] for k in range(8)])

    def together() -> list[Any]:
        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(fit, range(8)))

    for one, runs in zip(want, _with(library, together), strict=True):
        assert all(_same(a, b) for got in runs for a, b in zip(one, got, strict=True))


# ------------------------------------------------------------------------------ the detector


@pytest.mark.parametrize("name", core_set.names("shot"))
def test_the_detector_has_the_same_result(library: native.Status, name: str) -> None:
    """``detect()`` on the core set, with the lens of the frame and with a lens with distortion."""
    for frame in synth.core_frames([name]):
        lenses = [frame.context, dataclasses.replace(frame.context, camera_model=LENS)]
        for context in lenses:

            def detect(image: np.ndarray = frame.image, context: Any = context) -> str:
                return repr(classic.ClassicDetector().detect(image, context))

            assert _with(library, detect) == _with(NUMPY, detect)


# ------------------------------------------------------------------------------ the wheel


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        (None, None),
        ("undistort", "undistort does not give the bits of NumPy"),
        ("shade_pixels", "shade_pixels does not give the bits of NumPy .array 6"),
        ("dim_minimise", "dim_minimise does not give the bits of NumPy .array 0"),
        ("dim_circle", "dim_circle does not give the bits of NumPy .array 0"),
    ],
)
def test_the_check_of_the_wheel_compares_the_kernels(
    current_library: native.Status, tmp_path: Path, fault: str | None, error: str | None
) -> None:
    """``tools/wheel_smoke.py --kernels compiled``. A fault: one value has a different last bit."""
    smoke = runpy.run_path(str(Path(__file__).parents[1] / "tools" / "wheel_smoke.py"))
    code = f"""
import numpy as np
from flopshot import native
kernel = native.{fault}
def last_bit(values):
    k = np.argmax(np.abs(values))
    values.flat[k] = np.nextafter(values.flat[k], np.inf)
    return values
def undistort(*args):
    done = kernel(*args)
    return done and (last_bit(done[0]), done[1])
def shade_pixels(*args):
    done = kernel(*args)
    return done and (done[0], lambda: np.vstack([(d := done[1]())[:5], last_bit(d[5])]))
def dim_minimise(*args):
    done = kernel(*args)
    return done and (last_bit(done[0]), *done[1:])
def dim_circle(*args):
    done = kernel(*args)
    return done and tuple(last_bit(np.array(done)))
native.{fault} = {fault}
"""
    command = [sys.executable, "-c", (code if fault else "") + smoke["COMPARE_KERNELS"]]
    env = {k: v for k, v in os.environ.items() if k != native.VARIABLE}

    def check() -> str:
        return smoke["run"](command, cwd=tmp_path, env=env, limit_s=120)

    if error is None:
        assert "values of compiled library" in check()
    else:
        with pytest.raises(smoke["SmokeError"], match=error):
            check()


# ------------------------------------------------------------------------------ the loader


def test_the_app_uses_numpy_without_a_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_store: None
) -> None:
    monkeypatch.delenv(native.VARIABLE, raising=False)
    found = native.load(tmp_path / native.FILE_NAME)
    assert found.library is None and "no compiled library" in found.text
    (tmp_path / native.FILE_NAME).write_bytes(b"not a library")
    found = native.load(tmp_path / native.FILE_NAME)
    assert found.library is None and "not usable" in found.text
    assert str(tmp_path) not in found.text and tmp_path.name not in found.text
    monkeypatch.setenv(native.VARIABLE, "0")
    assert native.load().library is None
    x, y = _points((8,))
    assert _with(NUMPY, lambda: native.undistort(LENS.dist, x, y, 12)) is None
    none = _with(NUMPY, lambda: native.shade_pixels((), (x, x, x), x, x, 1))
    assert none is None


def test_the_build_gives_the_name_that_the_app_looks_for() -> None:
    builder = runpy.run_path(str(Path(__file__).parents[1] / "native" / "build_library.py"))
    assert builder["FILE_NAME"] == native.FILE_NAME
    assert builder["PACKAGE"] == Path(native.__file__).resolve().parent


def _file_of(library: native.Status) -> Path:
    assert library.library is not None
    return Path(library.library._name)


def test_a_library_with_a_different_interface_is_not_used(
    library: native.Status, monkeypatch: pytest.MonkeyPatch, no_store: None
) -> None:
    path = _file_of(library)
    monkeypatch.setattr(native, "ABI", native.ABI + 1)
    found = native.load(path)
    assert found.library is None
    assert f"the version {native.ABI - 1}, the app needs {native.ABI}" in found.text


@pytest.fixture
def crate(tmp_path: Path) -> Path:
    """A copy of the Rust sources."""
    copy = tmp_path / "native"
    shutil.copytree(native_sources.CRATE, copy, ignore=shutil.ignore_patterns("target"))
    _copy_reference(tmp_path)
    return copy


def _copy_reference(project: Path) -> Path:
    """A copy of the files with the NumPy code. Returns the folder of the package."""
    package = project / "src" / "flopshot"
    for file in native_sources.REFERENCE:
        (package / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(native.__file__).parent / file, package / file)
    return package


def _change(path: Path, old: bytes, new: bytes) -> None:
    data = path.read_bytes()
    assert old in data
    path.write_bytes(data.replace(old, new))


def test_the_hash_of_the_sources(crate: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    want = native_sources.sources_hash()
    assert want is not None and len(want) == 64
    assert native_sources.sources_hash(crate) == want
    # The files that decide the results.
    names = [".cargo/config.toml", "Cargo.toml", "src/kernels.rs", "src/lib.rs"]
    for name in names:
        data = (crate / name).read_bytes()
        lines = data.replace(b"\r\n", b"\n")
        for same in (lines, lines.replace(b"\n", b"\r\n")):  # the ends of the lines
            (crate / name).write_bytes(same)
            assert native_sources.sources_hash(crate) == want
        (crate / name).write_bytes(data + b"#")
        assert native_sources.sources_hash(crate) != want
        (crate / name).write_bytes(data)
    # The sequence of the files, and files that do not decide the results.
    glob = Path.glob
    with monkeypatch.context() as patch:
        patch.setattr(Path, "glob", lambda *a: sorted(glob(*a), reverse=True))
        assert native_sources.sources_hash(crate) == want
        patch.setattr(Path, "glob", lambda *a: sorted(glob(*a)))
        assert native_sources.sources_hash(crate) == want
    (crate / "target").mkdir()
    (crate / "target" / "made.rs").write_text("made", encoding="utf-8")
    assert native_sources.sources_hash(crate) == want
    # A new file, and text that moves from one file to a different file.
    (crate / "src" / "more.rs").write_text("", encoding="utf-8")
    assert native_sources.sources_hash(crate) != want
    assert native_sources.sources_hash(crate / "src") is None


def test_only_a_library_from_the_sources_of_the_checkout_is_used(
    crate: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_store: None
) -> None:
    """The rule, also without a library: a small object is in its place."""
    monkeypatch.delenv(native.VARIABLE, raising=False)
    path = tmp_path / native.FILE_NAME
    path.write_bytes(b"in place of a library")
    fake = SimpleNamespace(flopshot_native_avx2=lambda: 1)
    monkeypatch.setattr(native, "_open", lambda path: fake)
    built_from = [native_sources.built_text(crate)]
    monkeypatch.setattr(native_sources, "text_in", lambda library: built_from[0])
    assert native.load(path, crate).library is fake
    _change(crate / "src" / "kernels.rs", b"1e-12", b"2e-12")
    old = native.load(path, crate)
    assert old.library is None
    assert "is not from the Rust sources of this checkout" in old.text
    assert native.BUILD_COMMAND in old.text and "\n" not in old.text
    # An installed wheel has no sources.
    assert native.load(path, tmp_path / "no-crate").library is fake
    built_from[0] = ""
    unknown = native.load(path, crate)
    assert unknown.library is None
    assert "does not tell its Rust sources" in unknown.text
    assert native.BUILD_COMMAND in unknown.text


def test_the_library_tells_the_hash_of_its_sources(
    current_library: native.Status, crate: Path, no_store: None
) -> None:
    file = _file_of(current_library)
    assert native_sources.text_in(current_library.library) == native_sources.built_text()
    path = crate / "src" / "lib.rs"
    data = path.read_bytes().replace(b"\r\n", b"\n")
    path.write_bytes(data.replace(b"\n", b"\r\n"))  # a checkout on Windows
    assert native.load(file, crate).library is not None
    path.write_bytes(data + b"\n")
    assert native.load(file, crate).library is None
    assert native.load(file, crate / "no-crate").library is not None


SHADING = "analysis/detect/shading.py"


def test_the_library_does_not_hide_a_change_of_the_numpy_code(
    crate: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_store: None
) -> None:
    """The rule, with a small object in place of the library."""
    monkeypatch.delenv(native.VARIABLE, raising=False)
    path = tmp_path / native.FILE_NAME
    path.write_bytes(b"in place of a library")
    fake = SimpleNamespace(flopshot_native_avx2=lambda: 1)
    monkeypatch.setattr(native, "_open", lambda path: fake)
    built_from = native_sources.built_text()
    monkeypatch.setattr(native_sources, "text_in", lambda library: built_from)
    package = crate.parent / "src" / "flopshot"
    assert native.load(path, crate).library is fake
    shading_py, geometry_py = package / SHADING, package / "analysis" / "geometry.py"
    clublight_py = package / "analysis" / "detect" / "clublight.py"
    original = shading_py.read_bytes().replace(b"\r\n", b"\n")
    shading_py.write_bytes(original.replace(b"\n", b"\r\n"))  # a checkout on Windows
    assert native.load(path, crate).library is fake
    shading_py.write_bytes(original + b"\nMORE = 1\n")  # code that the library does not replace
    assert native.load(path, crate).library is fake
    for file, old, new in (
        (shading_py, b"\n_LIMB_SQ_MIN = 1e-12", b"\n_LIMB_SQ_MIN = 2e-12"),
        (shading_py, b"\ndef shade_samples(", b"\ndef shade_samples_of("),
        (geometry_py, b"g = 2.0 * k1", b"g = 3.0 * k1"),
        # They give the sizes of arrays in the library.
        (clublight_py, b"\nARC_BINS = 64", b"\nARC_BINS = 48"),
        (
            clublight_py,
            b"\nFIT_TOLERANCES_PX = (5.0, 3.0, 2.0)",
            b"\nFIT_TOLERANCES_PX = (5.0, 2.0)",
        ),
        # A decorator, and a second definition: the text of the first one does not change.
        (shading_py, b"\ndef shade_samples(", b"\n@decorated\ndef shade_samples("),
        (shading_py, original, original + b"\n\n_LIMB_SQ_MIN = 2e-12\n"),
        (shading_py, original, original + b"\n\nif FAST:\n    from fast import _shade_pixels\n"),
    ):
        data = file.read_bytes()
        _change(file, old, new)
        found = native.load(path, crate)
        assert found.library is None
        assert "different version of the NumPy code" in found.text and "\n" not in found.text
        assert native.BUILD_COMMAND in found.text
        assert native.load(path, crate, any_reference=True).library is fake
        file.write_bytes(data)
    geometry_py.unlink()  # a file that is not there is not the same code
    assert native.load(path, crate).library is None


#: Names of the top level that the NumPy code uses and that are not in ``REFERENCE``, because a
#: change of them does not make the library wrong.
NOT_OF_THE_REFERENCE = {
    "has_distortion",  # before the call of the library, thus for the two
    "_NEWTON_ITERATIONS",  # an argument of the library
    "_sphere_state",  # before the call of the library
    "Lens",
    "Samples",
    "ShadeWork",  # the workspace
    "Triple",  # a type
    "CameraModel",
    "_of_kernel",  # only for the library
    "_by_kernel",
    "FitPixels",  # the arguments of the fit
    "SpherePart",  # only a set of arrays
    "_circle_by_kernel",
    "_Circle",  # a type
    "_circle_shape",  # the arguments of the library
    "clublight",  # a module: the names that the code uses from it are here or in ``REFERENCE``
    "circlefit",
    "clublight.EdgePixels",  # the arguments of the circle
    # Arguments of the library.
    "clublight.DIRECTION_COS_MIN",
    "clublight.POINTS_MIN",
    "circlefit.HUBER_PX",
    "circlefit.ITERATIONS",
    "circlefit.MIN_POINTS",
    "circlefit.REJECT_MADS",
    "circlefit.REJECT_MIN_PX",
}
#: The modules of the detector whose names the NumPy code uses, and their files.
MODULES = {name: f"analysis/detect/{name}.py" for name in ("clublight", "circlefit")}


def test_the_hash_has_all_the_numpy_code_of_the_kernels() -> None:
    package = Path(native.__file__).parent
    for file, names in native_sources.REFERENCE.items():
        text = (package / file).read_text(encoding="utf-8")
        lines = text.split("\n")
        top: dict[str, ast.stmt] = {}
        for node in ast.parse(text).body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                top[node.name] = node
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                top |= {t.id: node for t in targets if isinstance(t, ast.Name)}
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("flopshot."):
                top |= {alias.asname or alias.name: node for alias in node.names}
        for name in names:
            node = top[name]
            want = "\n".join(lines[node.lineno - 1 : node.end_lineno])
            assert native_sources.statement(text, name) == want  # one definition, no decorator
            used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} - set(dir(builtins))
            assert used & set(top) <= {*names, *NOT_OF_THE_REFERENCE}
            for n in ast.walk(node):  # a name of a different module: ``clublight.ARC_BINS``
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                    module, name_there = n.value.id, n.attr
                    if module in MODULES and f"{module}.{name_there}" not in NOT_OF_THE_REFERENCE:
                        assert name_there in native_sources.REFERENCE.get(MODULES[module], ())


def test_the_text_of_a_statement() -> None:
    text = "A = (\n    1,\n)\n\n\n#: B\nB: int = 2\n\ndef f(\n    a,\n) -> int:\n    b = a\n"
    text += "\n# in f\n    return b\n\n# of g\n\ndef f2(): ...\n"
    assert native_sources.statement(text, "A") == "A = (\n    1,\n)"
    assert native_sources.statement(text, "B") == "B: int = 2"
    assert native_sources.statement(text, "f").endswith("# in f\n    return b")
    assert native_sources.statement(text, "f2") == "def f2(): ..."
    assert native_sources.statement(text, "g") == ""


def test_the_text_has_the_decorators_and_each_definition() -> None:
    """Without them the library hides a change of the NumPy code."""
    decorated = "@cache\n@other(\n    1,\n)\ndef f(a):\n    N = g = 1\n    return a"
    text = f"N = 1\n\n\n{decorated}\n\n\nother_N = f(2)\nM = N == 1\nf.M = 1\n"
    assert native_sources.statement(text, "f") == decorated
    assert native_sources.statement(text, "N") == "N = 1"
    for more in (
        "N = 2",
        "N: int = 2",
        "N += 1",
        "N //= 2",
        "M, N = 1, 2",
        "(N, M) = 1, 2",
        "M = N = 2",
        "M = 1; N = 2",
        "if M:\n    N = 2",
        "if M: N = 2",
        "try:\n    from a import N\nexcept ImportError:\n    pass",
        "from a import (\n    N,\n)",
        "def N():\n    return 2",
        "class N:\n    pass",
        "async def N(): ...",
        "if M:\n\n    @cache\n    def N():\n        return 2",
    ):
        for whole, want in (
            (f"{text}\n\n# more\n{more}\n", f"N = 1\n{more}"),
            (f"{more}\n\n{text}", f"{more}\nN = 1"),
        ):
            assert native_sources.statement(whole, "N") == want


# ------------------------------------------------------------------------------ the store


def test_the_folder_of_the_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(native_store.VARIABLE, " Off ")
    assert native_store.folder() is None
    assert native_store.find(native.FILE_NAME, "a-b", 2) == []
    assert native_store.share(tmp_path / "none", native.FILE_NAME, "a-b", 2) is None
    monkeypatch.setenv(native_store.VARIABLE, str(tmp_path))
    assert native_store.folder() == tmp_path
    monkeypatch.delenv(native_store.VARIABLE)
    name = "LOCALAPPDATA" if sys.platform == "win32" else "XDG_CACHE_HOME"
    monkeypatch.setenv(name, str(tmp_path / "of-the-user"))
    default = native_store.folder()
    assert default is not None and default.is_relative_to(tmp_path / "of-the-user")
    assert not default.exists()


def _share(tmp_path: Path, data: bytes, text: str, abi: int = 2) -> Path:
    made = tmp_path / "made"
    made.write_bytes(data)
    target = native_store.share(made, native.FILE_NAME, text, abi)
    assert target is not None
    return target


def test_the_store_has_a_version_for_each_source(store: Path, tmp_path: Path) -> None:
    rust, other, numpy_1, numpy_2 = "a" * 64, "b" * 64, "1" * 64, "2" * 64

    def find(text: str, abi: int = 2) -> list[Path]:
        return native_store.find(native.FILE_NAME, text, abi)

    assert find(f"{rust}-{numpy_1}") == [] and not store.exists()
    first = _share(tmp_path, b"1", f"{rust}-{numpy_1}")
    second = _share(tmp_path, b"2", f"{rust}-{numpy_2}")
    third = _share(tmp_path, b"3", f"{other}-{numpy_1}")
    assert [p.read_bytes() for p in (first, second, third)] == [b"1", b"2", b"3"]
    # First the same NumPy code, then the other: ``native.load`` tells the difference.
    assert find(f"{rust}-{numpy_1}") == [first, second]
    assert find(f"{rust}-{numpy_2}") == [second, first]
    assert find(f"{other}-{numpy_1}") == [third]
    assert find(f"{rust}-{numpy_1}", 3) == []
    # The same again, and a repair of a damaged file.
    assert _share(tmp_path, b"1", f"{rust}-{numpy_1}") == first
    first.write_bytes(b"")
    assert _share(tmp_path, b"1", f"{rust}-{numpy_1}").read_bytes() == b"1"
    assert len(list(store.iterdir())) == 3  # no file that is not complete


def test_the_store_removes_only_old_versions(store: Path, tmp_path: Path) -> None:
    now = time.time()
    count = native_store.KEEP + 3
    made = [_share(tmp_path, b"x", f"{k:064d}"[::-1] + "-n") for k in range(count)]
    assert all(p.is_file() for p in made)  # used in the last day
    for k, path in enumerate(made):
        os.utime(path, (now, now - 5 * 24 * 3600 - k))
    of_the_user = store / "notes"
    of_the_user.mkdir()
    rest, new_rest = store / ".new-old", store / ".new-now"
    rest.write_bytes(b"")
    new_rest.write_bytes(b"")
    os.utime(rest, (now, now - 5 * 24 * 3600))
    native_store.note_use(made[-1])  # the oldest is used again
    assert abs(made[-1].stat().st_mtime - now) < 60
    newest = _share(tmp_path, b"x", "new-n")
    stay = {newest, made[-1], *made[: native_store.KEEP - 2]}
    assert {p for p in (*made, newest) if p.is_file()} == stay
    assert {p.name for p in store.iterdir()} == {
        *(p.parent.name for p in stay),
        "notes",
        ".new-now",
    }


def test_more_than_one_build_shares_at_the_same_time(store: Path, tmp_path: Path) -> None:
    data = os.urandom(300_000)
    files = []
    for k in range(8):
        files.append(tmp_path / f"made-{k}")
        files[-1].write_bytes(data + bytes([k % 2]))

    def share(file: Path) -> Path | None:
        found = None
        for _ in range(10):
            found = native_store.share(file, native.FILE_NAME, "a-b", 2)
            assert found is not None and found.stat().st_size == len(data) + 1
        return found

    with ThreadPoolExecutor(8) as pool:
        (target,) = set(pool.map(share, files))
    assert target is not None and target.read_bytes()[:-1] == data
    assert [p.name for p in store.iterdir()] == [target.parent.name]


@pytest.mark.skipif(os.name != "posix", reason="Windows protects the cache folder of the user")
@pytest.mark.parametrize("which", ["store", "version", "file"])
def test_a_store_that_others_can_write_is_not_used(store: Path, tmp_path: Path, which: str) -> None:
    target = _share(tmp_path, b"1", "a-b")
    for path in (target, target.parent, store):
        assert not path.stat().st_mode & 0o077
    open_path = {"store": store, "version": target.parent, "file": target}[which]
    for mode in (0o020, 0o002):
        open_path.chmod(open_path.stat().st_mode & ~0o022 | mode)
        assert native_store.find(native.FILE_NAME, "a-b", 2) == []
    if which == "file":  # the next build replaces it
        _share(tmp_path, b"1", "a-b")
        assert native_store.find(native.FILE_NAME, "a-b", 2) == [target]
    else:
        with pytest.raises(PermissionError, match="different user"):
            _share(tmp_path, b"1", "a-b")


def test_a_checkout_uses_the_library_of_the_store(
    current_library: native.Status, store: Path, crate: Path, tmp_path: Path
) -> None:
    text = native_sources.text_in(current_library.library)
    shared = native_store.share(_file_of(current_library), native.FILE_NAME, text, native.ABI)
    assert shared is not None
    none = tmp_path / native.FILE_NAME
    found = native.load(none, crate)
    assert found.library is not None and _file_of(found) == shared
    assert found.text.startswith("compiled library")
    assert "of the store of this user" in found.text and str(store) not in found.text
    # A library in the package that is not usable does not stop the store.
    none.write_bytes(b"not a library")
    assert _file_of(native.load(none, crate)) == shared
    none.unlink()
    # First the library of the package.
    own = tmp_path / "own" / native.FILE_NAME
    own.parent.mkdir()
    shutil.copyfile(_file_of(current_library), own)
    assert _file_of(native.load(own, crate)) == own
    # An installed wheel has no crate: it does not look in the store.
    wheel = native.load(none, tmp_path / "no-crate")
    assert wheel.library is None and "no compiled library" in wheel.text
    # A second build. Windows does not replace the file that this process uses.
    again = tmp_path / "again"
    again.write_bytes(shared.read_bytes() + b"more")
    size = shared.stat().st_size
    assert native_store.share(again, native.FILE_NAME, text, native.ABI) == shared
    assert shared.stat().st_size == size + (0 if sys.platform == "win32" else 4)
    # Other NumPy code, then other Rust sources.
    _change(crate.parent / "src" / "flopshot" / SHADING, b"_LIMB_SQ_MIN = 1", b"_LIMB_SQ_MIN = 2")
    changed = native.load(none, crate)
    assert changed.library is None and "NumPy code of the kernels" in changed.text
    assert native.load(none, crate, any_reference=True).library is not None
    _change(crate / "src" / "kernels.rs", b"1e-12", b"2e-12")
    changed = native.load(none, crate)
    assert changed.library is None and "no compiled library" in changed.text


def test_the_variable_for_numpy_is_stronger_than_the_store(
    store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(native.VARIABLE, "0")
    monkeypatch.setattr(native_store, "find", lambda *a: pytest.fail("it looks in the store"))
    assert native.load().text == "NumPy (FLOPSHOT_NATIVE is 0)"


def test_a_damaged_library_of_the_store_is_not_used(
    store: Path, crate: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(native.VARIABLE, raising=False)
    text = native_sources.built_text(crate)
    assert text is not None
    _share(tmp_path, b"not a library", text, native.ABI)
    found = native.load(tmp_path / native.FILE_NAME, crate)
    assert found.library is None and "of the store of this user is not usable" in found.text
    assert str(store) not in found.text and store.name + os.sep not in found.text


@pytest.fixture
def builder(crate: Path) -> dict[str, Any]:
    """``build_library.py`` of a copy of the project. ``build`` is not changed."""
    package = crate.parent / "src" / "flopshot"
    for module in (native_sources, native_store):
        shutil.copy(str(module.__file__), package)
    tools = runpy.run_path(str(crate / "build_library.py"))["main"].__globals__
    tools["LIBRARIES"] = (tools["KERNELS"],)  # test_capture_lib.py has the other one
    return tools


def test_the_build_puts_the_library_into_the_package_and_into_the_store(
    current_library: native.Status,
    builder: dict[str, Any],
    store: Path,
    crate: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    file = _file_of(current_library)
    builder["build"] = lambda crate, target, what: file  # without cargo
    own = builder["PACKAGE"] / native.FILE_NAME
    assert own.parent == crate.parent / "src" / "flopshot"
    assert builder["main"](["--share"]) == 1  # nothing to share
    assert "without --share" in capsys.readouterr().err and not store.exists()
    assert builder["main"]([]) == 0
    text = native_sources.text_in(current_library.library)
    (shared,) = native_store.find(native.FILE_NAME, text, native.ABI)
    assert own.read_bytes() == shared.read_bytes() == file.read_bytes()
    out = capsys.readouterr().out
    assert "the store of the user has a copy" in out and "NOTE" not in out
    shutil.rmtree(shared.parent)
    assert builder["main"](["--share"]) == 0
    assert shared.is_file()
    # A library from other sources does not go into the store.
    shutil.rmtree(shared.parent)
    _change(crate / "src" / "kernels.rs", b"1e-12", b"2e-12")
    for args in (["--share"], []):
        assert builder["main"](args) == 1
        assert "not from the sources of this checkout" in capsys.readouterr().err
    assert not shared.exists()


def test_the_build_tells_that_only_the_numpy_code_changed(
    builder: dict[str, Any],
    store: Path,
    crate: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    made = tmp_path / "made"
    made.write_bytes(b"in place of a library")
    assert builder["share"](made, 2) and builder["share"](made, 2)
    assert "NOTE" not in capsys.readouterr().out
    _change(crate.parent / "src" / "flopshot" / SHADING, b"_LIMB_SQ_MIN = 1", b"_LIMB_SQ_MIN = 2")
    assert builder["share"](made, 2)
    assert "the Rust sources did not" in capsys.readouterr().out
    assert len(list(store.iterdir())) == 2


def test_the_build_is_good_without_a_store(
    current_library: native.Status,
    builder: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    file = _file_of(current_library)
    builder["build"] = lambda crate, target, what: file
    not_a_folder = tmp_path / "file"
    not_a_folder.write_bytes(b"")
    for value, text in (("off", "is off"), (str(not_a_folder / "store"), "WARNING")):
        monkeypatch.setenv(native_store.VARIABLE, value)
        assert builder["main"]([]) == 0
        done = capsys.readouterr()
        assert text in done.out + done.err


def test_the_build_command_in_the_text_is_there() -> None:
    script = native.BUILD_COMMAND.rsplit(" ", 1)[1]
    assert (Path(__file__).parents[1] / script).is_file()


def test_the_state_is_found_one_time_and_has_one_log_line(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(native, "_STATE", native._State())
    monkeypatch.setenv(native.VARIABLE, "0")
    with caplog.at_level(logging.INFO, logger=native.log.name):
        first = native.status()
        assert native.status() is first
    assert first.text == "NumPy (FLOPSHOT_NATIVE is 0)"
    assert [r.getMessage() for r in caplog.records] == [f"kernels of the analysis: {first.text}"]
