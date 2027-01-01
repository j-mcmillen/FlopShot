"""The stored detections of the evaluations (``flopshot.analysis.detectstore``, issue #582).

The main risk is a wrong hit. Thus most tests change one thing (the image, a field of the context,
a source file, a loaded value, the environment) and make sure that the store does not give the old
detection. The other tests: a hit has the same bits, and each fault of the folder gives a normal
calculation. No test uses the folder of the user (``conftest.py`` sets ``FLOPSHOT_DETECTIONS``)."""

from __future__ import annotations

import ast
import concurrent.futures
import ctypes
import dataclasses
import functools
import logging
import math
import multiprocessing
import os
import pickle
import shutil
import struct
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import core_set
import cv2
import numpy as np
import pytest
from threadpoolctl import threadpool_limits

import flopshot
from flopshot import native, native_sources
from flopshot.analysis import analyse_record, detectstore, geometry
from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import ClassicDetector, DetectContext, Detector, classic, shading
from flopshot.analysis.detectstore import StoredDetector
from flopshot.analysis.types import BallObservation, Circle, ClubObservation, FrameDetections
from flopshot.storage.reader import read_session, read_shot
from flopshot.workerprocess import prepare_worker

CONTEXT = DetectContext("a", 0, 3, 12.0, 24.0, Circle(80.0, 60.0, 30.0), CameraModel())


def _image() -> np.ndarray:
    """A lit ball on a dark ground: a small image, for a fast calculation."""
    yy, xx = np.mgrid[0:120, 0:160].astype(np.float64)
    u, v = (xx - 80.0) / 17.0, (yy - 60.0) / 17.0
    inside = u * u + v * v < 1.0
    light = np.clip(0.5 * u + 0.3 * v + 0.8 * np.sqrt(np.clip(1 - u * u - v * v, 0, 1)), 0, 1)
    return (10.0 + inside * 160.0 * light).astype(np.uint8)


IMAGE = _image()


def _bits(v: Any) -> Any:
    """A value whose equality is the equality of the types and of all the bits."""
    if isinstance(v, float):
        return type(v), struct.pack("<d", v)
    if isinstance(v, np.ndarray | np.generic):
        return type(v), v.dtype.str, v.shape, v.tobytes()
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return type(v), [(f.name, _bits(getattr(v, f.name))) for f in dataclasses.fields(v)]
    if isinstance(v, Mapping):
        return type(v), [(_bits(k), _bits(item)) for k, item in v.items()]
    if isinstance(v, tuple | list):
        return type(v), [_bits(item) for item in v]
    return type(v), v


def _counts(detector: StoredDetector) -> tuple[int, int, int]:
    return detector.hits, detector.misses, detector.not_kept


@pytest.fixture
def filled(tmp_path: Path) -> StoredDetector:
    """A detector with the result of ``IMAGE`` and ``CONTEXT`` in its folder."""
    detector = StoredDetector(tmp_path / "s")
    assert detector.detect(IMAGE, CONTEXT).balls
    assert _counts(detector) == (0, 1, 0)
    return detector


def _is_calculated(detector: StoredDetector, image: Any = IMAGE, context: Any = CONTEXT) -> bool:
    hits, misses = detector.hits, detector.misses
    detector.detect(image, context)
    assert detector.hits + detector.misses == hits + misses + 1
    return detector.misses == misses + 1


def _key(detector: StoredDetector) -> str:
    """The key of ``IMAGE`` and ``CONTEXT`` now, without a calculation."""
    place = detector._place(IMAGE, CONTEXT)
    assert place is not None
    return place[1]


# --------------------------------------------------------------------------- the same bits


def test_a_miss_and_a_hit_give_the_bits_of_the_detector(tmp_path: Path) -> None:
    contexts = {
        "club-d05-7i": DetectContext("a", 0, 3, 32.0, 56.0),
        "study7-d05-0": DetectContext("b", 0, 7, 32.0, 56.0),
    }
    for name, context in contexts.items():
        image = core_set.scene(name).images[context.camera]
        direct = _bits(ClassicDetector().detect(image, context))
        first, second = StoredDetector(tmp_path), StoredDetector(tmp_path)
        assert _bits(first.detect(image, context)) == direct
        one, two = second.detect(image, context), second.detect(image, context)
        assert _bits(one) == _bits(two) == direct
        assert (_counts(first), _counts(second)) == ((0, 1, 0), (2, 0, 0))
        assert one is not two and one.balls[0] is not two.balls[0]


def test_the_analysis_of_a_record_is_the_same_with_the_store(tmp_path: Path) -> None:
    from flopshot.analysis import record_input
    from flopshot.synth.calibration import SyntheticCalibrationProvider

    folder = Path(__file__).resolve().parents[2] / "docs" / "examples" / "shot-record"
    folder = folder / "2026-12-20_143005_example"
    record = folder / "records" / "0001_shot"
    inp = record_input(
        read_session(folder), record, read_shot(record), SyntheticCalibrationProvider()
    )
    direct = _bits(analyse_record(inp))
    stored = StoredDetector(tmp_path)
    assert _bits(analyse_record(inp, stored)) == direct
    calls = stored.misses
    assert calls >= 1 and stored.hits == stored.not_kept == 0
    assert _bits(analyse_record(inp, stored)) == direct
    assert _counts(stored) == (calls, calls, 0)


def _special_result() -> FrameDetections:
    nan = struct.unpack("<d", struct.pack("<Q", 0xFFF8_0000_0000_1234))[0]
    ball = BallObservation("a", 3, -0.0, nan, math.inf, 5e-324, 0.1, -math.inf, 1.0, 0.0, 9.0, True)
    other = dataclasses.replace(
        ball, image_frame=2**70, other_frames=(ball,), x=np.float64(-0.0), refined=np.bool_(True)
    )
    club = ClubObservation("b", -1, 1.0, 2, 3.0, np.float32(0.1), 5.0, 6.0, 0.5, None)
    return FrameDetections("a", 3, "ok", (ball, other), (club,), -0.0, "é\ud800", "1", None)


def test_the_file_keeps_each_bit() -> None:
    modules = frozenset(detectstore.detector_modules())
    result = _special_result()
    array = np.arange(6, dtype=np.float32).reshape(2, 3)
    array.flags.writeable = False
    result = dataclasses.replace(result, occluders=(array, ()))  # type: ignore[arg-type]
    key = "0" * 64
    data = detectstore.pack(key, result, modules)
    found = detectstore.unpack(key, data, modules)
    assert _bits(found) == _bits(result)
    assert not found.occluders[0].flags.writeable  # type: ignore[index]
    assert detectstore.pack(key, found, modules) == data


def test_a_result_of_a_type_that_the_reader_does_not_know_is_not_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    strange = dataclasses.replace(_special_result(), balls=[])  # type: ignore[arg-type]
    detector = StoredDetector(tmp_path)
    key = detector._place(IMAGE, CONTEXT)
    assert key is not None
    assert not detector._store(key[0], key[1], key[2], strange)
    assert detectstore.usage(tmp_path).files == 0


# --------------------------------------------------------------------------- the key


def _changed(value: Any) -> Any:
    """A different value of the same kind."""
    if value is None:
        return Circle(1.0, 2.0, 3.0)
    if value == "a":
        return "b"
    if type(value) is int:
        return value + 1
    if type(value) is float:
        return math.nextafter(value, math.inf)
    if type(value) is tuple:
        return (*value[:-1], _changed(value[-1]))
    first = dataclasses.fields(value)[0].name
    return dataclasses.replace(value, **{first: _changed(getattr(value, first))})


@pytest.mark.parametrize("name", [f.name for f in dataclasses.fields(DetectContext)])
def test_each_field_of_the_context_is_in_the_key(filled: StoredDetector, name: str) -> None:
    other = dataclasses.replace(CONTEXT, **{name: _changed(getattr(CONTEXT, name))})
    assert _is_calculated(filled, context=other)
    assert not _is_calculated(filled)


@pytest.mark.parametrize("name", [f.name for f in dataclasses.fields(CameraModel)])
def test_each_value_of_the_lens_is_in_the_key(filled: StoredDetector, name: str) -> None:
    lens = CameraModel()
    lens = dataclasses.replace(lens, **{name: _changed(getattr(lens, name))})
    assert _is_calculated(filled, context=dataclasses.replace(CONTEXT, camera_model=lens))


def test_a_field_that_this_module_does_not_know_is_in_the_key(tmp_path: Path) -> None:
    # As ``stream_flashes`` of issue #562: the fields come from the class, not from a list.
    def digest(value: Any, modules: frozenset[str]) -> str:
        feed = detectstore._Feed(modules)
        feed.value(value)
        return feed.h.hexdigest()

    here = frozenset({__name__})
    assert digest(_Longer(1.0, 0), here) != digest(_Longer(1.0, 1), here)
    assert digest(_Longer(0.0, 0), here) != digest(_Longer(-0.0, 0), here)
    assert digest(_Longer(1.0, 0), here) != digest(_Longer(1.0, False), here)
    with pytest.raises(detectstore.NoKey):
        digest(_Longer(1.0, 0), frozenset())  # a class out of the modules of the detector
    with pytest.raises(detectstore.NoKey):
        digest(_Longer(1.0, object()), here)


@dataclasses.dataclass(frozen=True)
class _Longer:
    a: float
    new_field: Any


def test_a_value_of_an_unknown_type_gives_no_store(
    filled: StoredDetector, caplog: pytest.LogCaptureFixture
) -> None:
    context = dataclasses.replace(CONTEXT, tee_zone=object())  # type: ignore[arg-type]
    for _ in range(2):
        assert _is_calculated(filled, context=context)
    assert filled.not_kept == 2
    assert len([r for r in caplog.records if "no stored detections" in r.message]) == 1


def test_the_image_is_in_the_key(filled: StoredDetector) -> None:
    other = IMAGE.copy()
    other[5, 5] ^= 1
    assert _is_calculated(filled, other)
    assert _is_calculated(filled, IMAGE.reshape(160, 120))
    assert _is_calculated(filled, IMAGE.view(np.int8))
    assert not _is_calculated(filled, IMAGE.copy())


def test_the_threads_of_blas_and_the_kernels_are_in_the_key(
    filled: StoredDetector, monkeypatch: pytest.MonkeyPatch
) -> None:
    if any(p["num_threads"] != 1 for p in detectstore._threadpools().info()):
        with threadpool_limits(limits=1, user_api="blas"):
            assert _is_calculated(filled)
    threads = cv2.getNumThreads()
    try:
        cv2.setNumThreads(threads + 1)
        if cv2.getNumThreads() != threads:
            assert _is_calculated(filled)
    finally:
        cv2.setNumThreads(threads)
    assert not _is_calculated(filled)

    class Library:
        _name = detectstore.__file__  # in place of the file of a library

        def flopshot_native_avx2(self) -> int:
            return 7

    now = detectstore._kernels()
    monkeypatch.setattr(native_sources, "text_in", lambda library: "")
    monkeypatch.setattr(native._STATE, "status", native.Status(None, "a test"))
    assert detectstore._kernels() == "NumPy"
    monkeypatch.setattr(native._STATE, "status", native.Status(Library(), "a test"))  # type: ignore[arg-type]
    assert detectstore._kernels() not in ("NumPy", now)


def test_the_key_has_the_hashes_that_are_in_the_library(
    filled: StoredDetector, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Not those of the files on the disk: a different build can change them after the load."""

    class Library:
        def __init__(self, text: str, file: Path) -> None:
            def sources(address: int, size: int) -> int:
                ctypes.memmove(address, text.encode(), len(text))
                return len(text)

            self.flopshot_native_sources = sources
            self._name = str(file)

        def flopshot_native_avx2(self) -> int:
            return 1

    def use(library: Library) -> None:
        monkeypatch.setattr(native._STATE, "status", native.Status(library, "a test"))  # type: ignore[arg-type]

    file = tmp_path / "library"
    file.write_bytes(b"1")
    keys = []
    for text in ("old-numpy", "new-numpy", "old-other", ""):  # empty: the hash of the file
        use(Library(text, file))
        keys.append(_key(filled))
    file.write_bytes(b"2")
    use(Library("", file))
    keys.append(_key(filled))
    assert len(set(keys)) == 5
    use(Library("old-numpy", file))
    assert _key(filled) == keys[0]


# --------------------------------------------------------------------------- the code


#: Modules of the later steps: a change of them must keep the stored detections.
LATER = (
    "flashes",
    "checks",
    "flight.engine",
    "quality",
    "settings",
    "pipeline",
    "spin",
    "club",
    "lenses",
    "result",
)


def test_the_modules_of_the_key() -> None:
    names = detectstore.detector_modules()
    assert {"flopshot.analysis.types", "flopshot.analysis.calibration"} <= set(names)
    assert {"flopshot.analysis.geometry", "flopshot.analysis.levenberg"} <= set(names)
    assert {"flopshot.native", "flopshot.analysis.detect.classic"} <= set(names)
    assert not {f"flopshot.analysis.{name}" for name in LATER} & set(names)
    # Each module of the folder of the detector that this process loaded is in the key.
    loaded = {n for n in sys.modules if n.startswith("flopshot.analysis.detect.")}
    assert loaded <= set(names)


def test_the_detector_runs_only_functions_of_the_modules_of_the_key() -> None:
    """The proof that the list of the modules is complete: a profile of a real detection."""
    package = Path(flopshot.__file__).parent
    permitted = {str(detectstore._module_path(n)[0]) for n in detectstore.detector_modules()}  # type: ignore[index]
    seen: set[tuple[str, str]] = set()

    def profile(frame: Any, event: str, arg: object) -> None:
        if event == "call":
            seen.add((frame.f_code.co_filename, frame.f_code.co_name))

    native.status()
    old = sys.getprofile()
    sys.setprofile(profile)
    try:
        for name in ("club-d05-7i", "marked-d05-0", "study7-d05-0"):
            for camera in ("a", "b"):
                image = core_set.scene(name).images[camera]
                context = DetectContext(camera, 0, 5, 32.0, 56.0, camera_model=CameraModel())  # type: ignore[arg-type]
                ClassicDetector().detect(image, context)
    finally:
        sys.setprofile(old)
    app = {file for file, _ in seen if Path(file).is_relative_to(package)}
    assert len(app) >= 8
    assert app <= permitted
    assert not {name for _, name in seen} & {name for _, name in detectstore.NOT_RUN}


def test_the_modules_of_the_detector_read_no_file() -> None:
    """A file that the detector reads must be in the key: only the files of its own folder are
    (``_data_files``). ``native`` and ``native_sources`` read the library and its sources
    (``_library``)."""
    for name in detectstore.detector_modules():
        if name in ("flopshot.native", "flopshot.native_sources"):
            continue
        path, _ = detectstore._module_path(name)  # type: ignore[misc]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            word = getattr(node, "attr", getattr(node, "id", None))
            assert word not in ("open", "read_text", "read_bytes", "load", "fromfile", "imread"), (
                f"{name}, line {getattr(node, 'lineno', 0)}"
            )


def test_the_search_for_the_imports() -> None:
    def found(text: str, name: str = "flopshot.analysis.detect.x", package: bool = False) -> set:
        return detectstore._imports(text, name, package)

    assert found("def f():\n    from flopshot.analysis.club import a") == {"flopshot.analysis.club"}
    assert found("import flopshot.analysis.club as f") == {"flopshot.analysis.club"}
    assert found("from ..club import a") == {"flopshot.analysis.club"}
    assert found("from .. import club") == {"flopshot.analysis.club"}
    assert found("from . import classic", "flopshot.analysis.detect", True) == {
        "flopshot.analysis.detect.classic"
    }
    # A name that is not a module comes from the package, and the package imports all the steps.
    assert found("from flopshot.analysis import analyse_record") == {"flopshot.analysis"}
    hidden = "if TYPE_CHECKING:\n    from flopshot.analysis import fit\nelse:\n    "
    assert found(hidden + "from flopshot.analysis import spin") == {"flopshot.analysis.spin"}
    known = "import cv2, numpy.linalg as l, os.path\nfrom concurrent import futures\nimport numpy"
    assert found(known) == set()
    for text in (
        "import flopshot.analysis.club",
        "import importlib",
        "from importlib import resources",
        "__import__('flopshot.analysis.club')",
        "def f():\n    exec('x')",
        "import scipy",
        "def f():\n    import scipy.linalg",
        "def f():\n    import numpy, scipy.linalg as linalg",
        "def f():\n    from scipy import linalg",
        "class C:\n    def f(self):\n        from torch.nn import Module",
    ):
        with pytest.raises(detectstore.NoKey):
            found(text)


@pytest.mark.parametrize("name", detectstore.detector_modules())
def test_the_source_of_each_module_is_in_the_key(
    filled: StoredDetector, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = detectstore._module_path(name)[0]  # type: ignore[index]
    source = detectstore._source
    before = detectstore._LoadedCode().digest
    monkeypatch.setattr(
        detectstore, "_source", lambda p: source(p) + (b"# a comment\n" if p == path else b"")
    )
    assert detectstore._LoadedCode().digest != before


def _digest_of(package_parent: Path) -> str:
    code = "from flopshot.analysis import detectstore as d; print(d._LoadedCode().digest)"
    env = dict(os.environ, PYTHONPATH=str(package_parent), PYTHONDONTWRITEBYTECODE="1")
    run = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120
    )
    assert run.returncode == 0, run.stderr
    return run.stdout.strip()


def test_an_edit_of_a_checkout_changes_the_state_only_for_the_detector(tmp_path: Path) -> None:
    """New processes with a copy of the app: the same state at a different place and with other
    line ends, after a change of the later steps, but not after a change of the detector."""
    copy = tmp_path / "src" / "flopshot"
    shutil.copytree(
        Path(flopshot.__file__).parent,
        copy,
        ignore=shutil.ignore_patterns("__pycache__", "_flopshot_native*"),
    )
    here = detectstore._LoadedCode().digest
    for name in ("flight/engine", "club", "settings"):
        path = copy / "analysis" / f"{name}.py"
        path.write_bytes(path.read_bytes() + b"\nNEW_CONSTANT = 1\n")
    regions = copy / "analysis" / "detect" / "regions.py"
    regions.write_bytes(regions.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert _digest_of(copy.parent) == here
    regions.write_bytes(regions.read_bytes() + b"NEW_CONSTANT = 1\r\n")
    changed = _digest_of(copy.parent)
    assert changed != here
    (copy / "analysis" / "detect" / "model.bin").write_bytes(b"1")
    assert _digest_of(copy.parent) not in (here, changed)


def _other_fit(*args: Any, **kwargs: Any) -> Any:
    return classic.fit_circle(*args, **kwargs)


def test_a_value_that_is_changed_at_run_time_is_in_the_key(filled: StoredDetector) -> None:
    changes: list[tuple[Any, str, Any]] = [
        (classic, "SATURATED_CORE_LEVEL", classic.SATURATED_CORE_LEVEL + 1),
        (classic, "DETECTOR_VERSION", "0"),
        (shading, "_OFFSETS", shading._OFFSETS.copy() + 1e-9),
        (shading, "_RULES", dataclasses.replace(shading._RULES, iterations=1)),
        (classic, "fit_circle", classic.circle_only),
        (classic, "fit_circle", _other_fit),
        (classic, "fit_circle", functools.partial(classic.fit_circle)),
        (classic, "a_new_name", 1),
        (ClassicDetector, "version", "0"),
        (ClassicDetector, "_result", lambda self, *a: None),
        (CameraModel, "__post_init__", lambda self: None),
    ]
    for target, name, value in changes:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(target, name, value, raising=False)
            place = filled._place(IMAGE, CONTEXT)
            assert place is None or not place[0].exists(), name
        assert not _is_calculated(filled), name  # the change is undone: the old key again


def test_an_array_that_is_changed_in_its_place_is_in_the_key(filled: StoredDetector) -> None:
    old = geometry._OUTLINE_COS[0, 0]
    geometry._OUTLINE_COS[0, 0] = 0.5
    try:
        assert _is_calculated(filled)
    finally:
        geometry._OUTLINE_COS[0, 0] = old
    assert not _is_calculated(filled)


def test_a_function_that_is_changed_in_its_place_is_in_the_key(filled: StoredDetector) -> None:
    """The same function object with other instructions or other default values."""
    first = _key(filled)
    for function in (
        classic.fit_circle,
        geometry.undistort,
        ClassicDetector._result,
        Circle.__init__,  # made by ``dataclass``
        CameraModel.__init__,
    ):
        code = function.__code__
        for name, value in (
            ("__code__", code.replace(co_consts=(*code.co_consts, -0.5))),
            ("__defaults__", (-0.5,)),
            ("__kwdefaults__", {"more": -0.5}),
        ):
            old = getattr(function, name)
            setattr(function, name, value)
            try:
                keys = {first, _key(filled)}
                if type(value) is dict:
                    value["more"] = 0.5
                    keys.add(_key(filled))
            finally:
                setattr(function, name, old)
            assert len(keys) == (3 if type(value) is dict else 2), (function, name)
            assert _key(filled) == first


@pytest.mark.parametrize("what", ["a constant", "a default value"])
def test_a_change_during_the_calculation_is_not_stored(tmp_path: Path, what: str) -> None:
    detector = StoredDetector(tmp_path)
    with pytest.MonkeyPatch.context() as patch:
        real = StoredDetector._place

        def place(self: StoredDetector, *args: Any) -> Any:
            found = real(self, *args)
            if what == "a constant":
                patch.setattr(classic, "SATURATED_CORE_LEVEL", 1)
            else:
                patch.setattr(classic.circle_only, "__kwdefaults__", {"other": 1})
            return found

        patch.setattr(StoredDetector, "_place", place)
        detector.detect(IMAGE, CONTEXT)
    assert _counts(detector) == (0, 1, 1)
    assert detectstore.usage(tmp_path).files == 0


# --------------------------------------------------------------------------- the detector


def test_the_attributes_are_those_of_the_detector_inside(tmp_path: Path) -> None:
    inner = ClassicDetector()
    stored = StoredDetector(tmp_path, inner)
    assert isinstance(stored, Detector)
    assert (stored.name, stored.version) == (inner.name, inner.version)
    assert getattr(stored, "occluders", "none") == getattr(inner, "occluders", "none")
    assert not hasattr(stored, "detect_all")
    inner.other = 5  # type: ignore[attr-defined]
    assert stored.other == 5
    digest = detectstore._LoadedCode().digest
    copy = pickle.loads(pickle.dumps(StoredDetector(tmp_path)))
    assert detectstore._LoadedCode().digest == digest  # ``pickle`` adds a name to the class
    assert (copy.folder, copy.name, copy.hits) == (tmp_path, inner.name, 0)


def test_a_different_detector_is_never_stored(tmp_path: Path) -> None:
    class Other(ClassicDetector):
        def detect_all(self, work: Any) -> Any:
            raise AssertionError("goes around the store")

    own = ClassicDetector()
    own.version = "mine"
    for inner in (Other(), own):
        stored = StoredDetector(tmp_path, inner)
        assert not hasattr(stored, "detect_all")
        assert stored.version == inner.version
        stored.detect(IMAGE, CONTEXT)
        stored.detect(IMAGE, CONTEXT)
        assert _counts(stored) == (0, 2, 2)
    assert detectstore.usage(tmp_path).files == 0


def test_an_error_of_the_detector_goes_to_the_caller(tmp_path: Path) -> None:
    stored = StoredDetector(tmp_path)
    with pytest.MonkeyPatch.context() as patch:

        def fails(*args: Any) -> Any:
            raise ZeroDivisionError

        patch.setattr(ClassicDetector, "detect", fails)
        with pytest.raises(ZeroDivisionError):
            stored.detect(IMAGE, CONTEXT)
    assert detectstore.usage(tmp_path).files == 0


# --------------------------------------------------------------------------- the files


def _file(detector: StoredDetector) -> Path:
    assert detector.folder is not None
    (path,) = detector.folder.rglob("*.bin")
    return path


def test_a_damaged_file_is_a_miss_and_is_written_again(filled: StoredDetector) -> None:
    path = _file(filled)
    good = path.read_bytes()
    other = detectstore.pack("1" * 64, _special_result(), filled._code.modules)  # type: ignore[union-attr]
    middle = bytearray(good)
    middle[-9] ^= 4
    for bad in (b"", good[:20], good[:-1], good + b"x", bytes(middle), other, b"\0" * 500):
        path.write_bytes(bad)
        assert _is_calculated(filled)
        assert path.read_bytes() == good
        assert not _is_calculated(filled)


def test_the_reader_makes_only_the_data_types_of_the_detector() -> None:
    modules = frozenset(detectstore.detector_modules())
    for value in (
        {"d": ["subprocess", "Popen", [], []]},
        {"d": ["flopshot.analysis.types", "Path", [], []]},
        {"d": ["flopshot.analysis.types", "Circle", ["x"], [1]]},
        {"d": ["flopshot.native", "ShadeBuffers", [], []]},
        {"e": ["flopshot.analysis.types", "Circle", "x"]},
        {"n": ["|O", "00"]},
        {"x": 1},
        {},
        1.5,
    ):
        with pytest.raises(ValueError):
            detectstore._unpack_value(value, modules)


def test_a_folder_that_cannot_be_written_gives_one_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "file").write_text("not a folder")
    detector = StoredDetector(tmp_path / "file")
    direct = _bits(ClassicDetector().detect(IMAGE, CONTEXT))
    for _ in range(detectstore.ERRORS_MAX + 2):
        assert _bits(detector.detect(IMAGE, CONTEXT)) == direct
    assert detector.not_kept == detector.misses == detectstore.ERRORS_MAX + 2
    lines = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(lines) == 1 and "cannot be written" in lines[0].getMessage()


def test_a_rename_that_windows_refuses_is_not_an_error(
    filled: StoredDetector, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refused(*args: Any) -> None:
        raise PermissionError(13, "sharing violation")

    monkeypatch.setattr(detectstore.os, "replace", refused)
    for k in range(detectstore.ERRORS_MAX + 1):
        filled.detect(IMAGE, dataclasses.replace(CONTEXT, frame=k + 1))
    assert detectstore.usage(filled.folder).files == 1  # type: ignore[arg-type]
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    monkeypatch.undo()
    assert _is_calculated(filled, context=dataclasses.replace(CONTEXT, frame=1))
    assert not _is_calculated(filled, context=dataclasses.replace(CONTEXT, frame=1))


def _work(folder: str) -> tuple[int, int, str]:
    detector = StoredDetector(Path(folder))
    out = [detector.detect(IMAGE, dataclasses.replace(CONTEXT, frame=k)) for k in range(6)]
    return detector.hits, detector.misses, repr([_bits(one) for one in out])


def test_more_than_one_process_and_thread_use_one_folder(tmp_path: Path) -> None:
    context = multiprocessing.get_context("spawn")  # as on Windows
    # The workers have the threads of a worker of ``flopshot-evaluate``, as this process
    # (``blas_rig``): the number of threads is in the key.
    with concurrent.futures.ProcessPoolExecutor(
        2, mp_context=context, initializer=prepare_worker
    ) as pool:
        answers = list(pool.map(_work, [str(tmp_path)] * 4))
    assert len({text for _, _, text in answers}) == 1
    assert sum(hits for hits, _, _ in answers) >= 6
    assert not list(tmp_path.rglob("*.tmp"))
    assert detectstore.usage(tmp_path).files == 6
    detector = StoredDetector(tmp_path)
    with concurrent.futures.ThreadPoolExecutor(4) as threads:
        list(threads.map(lambda _: detector.detect(IMAGE, CONTEXT), range(40)))
    assert _counts(detector) == (40, 0, 0)


# --------------------------------------------------------------------------- the folder


def test_the_default_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(detectstore.VARIABLE)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(sys, "platform", "win32")
    assert detectstore.default_folder() == tmp_path / "local" / "FlopShot" / "detections"
    monkeypatch.setattr(sys, "platform", "linux")
    assert detectstore.default_folder() == tmp_path / "cache" / "flopshot" / "detections"
    assert StoredDetector().folder == detectstore.default_folder()
    monkeypatch.setenv(detectstore.VARIABLE, str(tmp_path / "own"))
    assert StoredDetector().folder == detectstore.default_folder() == tmp_path / "own"
    monkeypatch.setenv(detectstore.VARIABLE, "OFF")
    off = StoredDetector()
    assert off.folder is None
    off.detect(IMAGE, CONTEXT)
    assert _counts(off) == (0, 1, 1)
    assert StoredDetector(tmp_path / "given").folder == tmp_path / "given"
    assert not list(tmp_path.iterdir())


def test_the_tests_do_not_use_the_folder_of_the_user() -> None:
    assert os.environ[detectstore.VARIABLE] == "off"
    assert StoredDetector().folder is None


def _add(folder: Path, state: str, count: int, used: float) -> list[Path]:
    paths = []
    for k in range(count):
        path = folder / (state * 20) / "ab" / f"{k:064x}.bin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 100)
        os.utime(path, (used + k, used + k))
        paths.append(path)
    mark = folder / (state * 20) / "used"
    mark.touch()
    os.utime(mark, (used, used))
    return paths


def test_old_states_go_first_then_the_oldest_files(tmp_path: Path) -> None:
    block = detectstore.BLOCK_BYTES
    now = _add(tmp_path, "a", 10, 1000.0)  # the oldest use, but the current state
    old, newer = _add(tmp_path, "b", 10, 2000.0), _add(tmp_path, "c", 10, 3000.0)
    (tmp_path / "notes.txt").write_text("of a person")
    stopped = now[0].with_name("0" * 32 + ".tmp")
    stopped.write_bytes(b"x")
    os.utime(stopped, (1.0, 1.0))
    current = "a" * 20
    assert detectstore.prune(tmp_path, current, limit=30 * block) == 30 * block
    assert not stopped.exists()
    assert detectstore.prune(tmp_path, current, limit=25 * block) == 20 * block
    assert not old[0].parents[1].exists() and all(p.exists() for p in now + newer)
    assert detectstore.prune(tmp_path, current, limit=9 * block) == 7 * block
    assert not newer[0].parents[1].exists()
    assert [p.exists() for p in now] == [False] * 3 + [True] * 7
    assert (tmp_path / "notes.txt").exists()


def test_the_first_write_looks_at_the_size_but_not_each_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    monkeypatch.setattr(detectstore, "prune", lambda *args: calls.append(args))
    for k in range(3):
        StoredDetector(tmp_path).detect(IMAGE, dataclasses.replace(CONTEXT, frame=k))
    assert len(calls) == 1
    os.utime(tmp_path / "pruned", (1.0, 1.0))
    StoredDetector(tmp_path).detect(IMAGE, dataclasses.replace(CONTEXT, frame=9))
    assert len(calls) == 2


def test_the_command(
    filled: StoredDetector, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = filled.folder
    assert folder is not None
    monkeypatch.setenv(detectstore.VARIABLE, str(folder))
    (folder / "notes.txt").write_text("of a person")
    assert detectstore.main(["info"]) == 0
    text = capsys.readouterr().out
    assert str(folder) in text and "Stored: 1 files" in text
    assert detectstore.main(["clear"]) == 0
    assert "Removed: 1 files" in capsys.readouterr().out
    assert [p.name for p in folder.iterdir()] == ["notes.txt"]
    assert _is_calculated(filled)  # the detector makes the folders again
    monkeypatch.setenv(detectstore.VARIABLE, "off")
    monkeypatch.setenv("XDG_CACHE_HOME", str(folder))
    monkeypatch.setenv("LOCALAPPDATA", str(folder))
    assert detectstore.main(["info"]) == 0
    assert "is off" in capsys.readouterr().out
