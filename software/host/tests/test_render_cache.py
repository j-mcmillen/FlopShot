"""The cache on the disk for the rendered frames of the tests (``render_cache.py``, issue #254).

The rules of the cache: the key has all the parameters of a scene and the renderer sources; a
frame with the cache has the same bits as a frame without it; a write is atomic; a damaged file
gives a new render; a test gets a new array each time; the tests of the renderer always render.
These tests use small frames (scale 0.25, 320 x 200) and a cache folder of their own.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib.metadata
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import Future
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pytest
import render_cache
import tiers
import yaml

from flopshot.synth import Renderer, RenderSettings, ShotSpec, render_frames, render_shot
from flopshot.synth.objects import record_objects
from flopshot.synth.objects.fixture import calibration_scene, make_fixture
from flopshot.synth.objects.marked import CANDIDATE_NAMES, BallPattern, candidate_pattern
from flopshot.synth.objects.player import PlayerOptions, SwayOffset
from flopshot.synth.objects.target import (
    Charuco,
    Chessboard,
    CircleGrid,
    make_target,
    target_pose,
)
from flopshot.synth.objects.watch import WatchBall, watch_scene
from flopshot.synth.parallel import RenderPool, camera_tasks
from flopshot.synth.scene import Scene, Strobe
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import scene_options
from flopshot.synth.shot import build_scene

LAUNCH_US = 1_000_000.0
SCALE = 0.25


def _scene(
    speed: float = 50.0,
    objects: str = "none",
    marked: bool | BallPattern = False,
    player: bool = False,
):
    """A small scene: the rig, the scene and the flashes."""
    prof = profiles.PROFILES["default"]
    rig, geometry = profiles.unit(prof, 0.6, SCALE)
    shot = ShotSpec(
        ball_speed_mps=speed, vla_deg=14.0, hla_deg=1.0, launch_us=LAUNCH_US, club_speed_mps=36.0
    )
    pattern = profiles.pattern(prof, LAUNCH_US, 0.8 * prof.period_us)
    options = scene_options(objects)
    if marked:
        options = dataclasses.replace(
            options, marked_ball=BallPattern("dots") if marked is True else marked
        )
    if player:
        options = dataclasses.replace(options, player=PlayerOptions())
    objs = record_objects(options, shot, geometry, rig, pattern, club_label="7i")
    scene = build_scene(shot, geometry, extra=objs.extra, ball=objs.ball)
    return rig, scene, pattern.flashes()


@pytest.fixture
def cache(tmp_path: Path):
    """The cache in a folder of the test; the renders of the test use it."""
    with render_cache.active(tmp_path / "cache") as c:
        assert c is not None
        yield c


# --------------------------------------------------------------------------- the module rule


def test_the_tests_of_the_renderer_and_of_the_cache_always_render() -> None:
    # This module is in ALWAYS_RENDER: the fixture of conftest.py did not start the cache.
    assert render_cache.the_cache() is None
    assert Renderer.render_electrons is not render_cache._render_electrons
    assert not render_cache.applies_to("test_synth_render")
    assert not render_cache.applies_to("tests.test_synth_objects")
    assert not render_cache.applies_to("test_render_cache")
    assert render_cache.applies_to("test_analysis_detect_synth")
    assert render_cache.applies_to("test_calibration_movement")


def test_each_test_file_of_the_renderer_has_the_prefix_of_the_rule() -> None:
    # A test file with ``synth`` at the start of its name is a test of the renderer.
    names = [p.stem for p in tiers.TESTS.glob("test_synth*.py")]
    assert names
    assert all(not render_cache.applies_to(n) for n in names)


# --------------------------------------------------------------------------- the folder


def test_the_cache_folder_is_out_of_the_repository_and_out_of_the_app_data(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(render_cache.ENV_FOLDER, raising=False)
    root = render_cache.cache_root()
    assert root is not None
    assert root.is_relative_to(Path(tempfile.gettempdir()))
    assert root.parent.name.startswith("pytest-of-")
    assert not root.is_relative_to(tiers.REPO)
    monkeypatch.setenv(render_cache.ENV_FOLDER, str(tmp_path / "x"))
    assert render_cache.cache_root() == (tmp_path / "x").resolve()
    for off in ("off", "OFF", "0"):
        monkeypatch.setenv(render_cache.ENV_FOLDER, off)
        assert render_cache.cache_root() is None


def test_with_the_value_off_the_renders_do_not_use_a_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(render_cache.ENV_FOLDER, "off")
    original = Renderer.render_electrons
    with render_cache.active() as c:
        assert c is None
        assert Renderer.render_electrons is original


# --------------------------------------------------------------------------- the key


def test_equal_scenes_have_the_same_key_and_each_parameter_changes_the_key() -> None:
    rig, scene, flashes = _scene()
    settings = RenderSettings()
    key = render_cache.electrons_key(rig, settings, scene, "a", flashes)
    # The same contents in new objects.
    rig2, scene2, flashes2 = _scene()
    assert scene2 is not scene
    assert render_cache.electrons_key(rig2, RenderSettings(), scene2, "a", flashes2) == key

    others = {
        "camera": render_cache.electrons_key(rig, settings, scene, "b", flashes),
        "settings": render_cache.electrons_key(
            rig, RenderSettings(supersample=4), scene, "a", flashes
        ),
        "flashes": render_cache.electrons_key(rig, settings, scene, "a", flashes[:-1]),
    }
    _, faster, _ = _scene(speed=50.000001)
    others["speed"] = render_cache.electrons_key(rig, settings, faster, "a", flashes)
    _, club, _ = _scene(objects="club")
    others["objects"] = render_cache.electrons_key(rig, settings, club, "a", flashes)
    width = dataclasses.replace(flashes[0], width_us=flashes[0].width_us + 1)
    others["flash width"] = render_cache.electrons_key(
        rig, settings, scene, "a", (width, *flashes[1:])
    )
    # One element of an array inside the rig.
    t = np.array(rig.t_unit_cam_b, dtype=np.float64)
    t[1] = np.nextafter(t[1], 1.0)
    moved = dataclasses.replace(rig, t_unit_cam_b=t)
    others["rig"] = render_cache.electrons_key(moved, settings, scene, "a", flashes)
    strobe = dataclasses.replace(scene.strobe, e_per_us_at_ref=scene.strobe.e_per_us_at_ref + 1)
    brighter = dataclasses.replace(scene, strobe=strobe)
    others["strobe"] = render_cache.electrons_key(rig, settings, brighter, "a", flashes)
    assert key not in others.values(), [n for n, k in others.items() if k == key]
    assert len(set(others.values())) == len(others)


def test_a_change_of_the_renderer_sources_changes_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig, scene, flashes = _scene()
    key = render_cache.electrons_key(rig, RenderSettings(), scene, "a", flashes)
    monkeypatch.setattr(render_cache, "source_hash", lambda: "another state of the sources")
    assert render_cache.electrons_key(rig, RenderSettings(), scene, "a", flashes) != key


def test_the_version_of_opencv_is_a_part_of_the_state_of_the_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The name of the distribution is the name of the dependency of pyproject.toml.
    pyproject = (tiers.SRC.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert f'"{render_cache.OPENCV_DISTRIBUTION}>=' in pyproject
    assert render_cache.opencv_version() == importlib.metadata.version("opencv-python")
    compute = render_cache.source_hash.__wrapped__
    first = compute()
    monkeypatch.setattr(render_cache, "opencv_version", lambda: "0.0.0")
    assert compute() != first


def test_the_source_hash_reads_each_file_of_the_renderer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    files = render_cache.renderer_sources()
    names = {p.relative_to(tiers.SRC).as_posix() for p in files}
    modules = {*render_cache.PIXEL_MODULES, *IMPORTED_BY_PIXEL} - {render_cache.CONSTANTS_MODULE}
    pixel = {m.replace(".", "/") + ".py" for m in modules}
    assert "flopshot/synth/render.py" in pixel and "flopshot/synth/objects/club.py" in pixel
    # The data files in the folders of the pixel modules are the only other files: a study, a
    # shot set or a command of ``flopshot.synth`` does not change the state of the sources.
    assert names - pixel == {"flopshot/synth/objects/dot-pattern-a1.json"}
    assert pixel <= names

    # A change of one byte of one file changes the hash; the line ends do not.
    a = tmp_path / "flopshot" / "synth" / "a.py"
    b = tmp_path / "flopshot" / "synth" / "b.py"
    a.parent.mkdir(parents=True)
    a.write_bytes(b"x = 1\ny = 2\n")
    b.write_bytes(b"z = 3\n")
    monkeypatch.setattr(tiers, "SRC", tmp_path)
    monkeypatch.setattr(render_cache, "renderer_sources", lambda: [a, b])
    compute = render_cache.source_hash.__wrapped__
    first = compute()
    assert compute() == first
    a.write_bytes(b"x = 1\r\ny = 2\r\n")
    assert compute() == first
    a.write_bytes(b"x = 1\ny = 3\n")
    assert compute() != first


#: The modules that the pixel modules import directly and that are not in ``PIXEL_MODULES``. They
#: are in the key, but the modules that they import are not.
IMPORTED_BY_PIXEL = {
    # The strobe latency: a parameter of the flashes of a watch frame.
    "flopshot.synth.session",
    # The truth of an object as JSON, made after the render.
    "flopshot.synth.truth",
    # The constants of the ball and of the camera. Only their values are in the key, not the file
    # (``render_cache.constants_in_key``).
    "flopshot.analysis.types",
    # The limit of the BLAS threads of a render worker (``flopshot.synth.parallel``, issue #374).
    # It changes the number of threads, not a value of a render; it imports no module of the app.
    "flopshot.blasthreads",
    # The squares of the ChArUco board: its code runs during the render of a target.
    "flopshot.calibration.board",
    # Names of fields of the shot record.
    "flopshot.storage.fields",
}


def test_each_module_that_a_pixel_module_imports_is_in_the_key() -> None:
    # A pixel module that starts to import one more module (also inside a function, and with a
    # relative import) needs a decision: does the code of that module run during a render? If
    # yes, it goes into PIXEL_MODULES, so that its own imports are in the key too. If no, it
    # goes into IMPORTED_BY_PIXEL. An import from a package (``from flopshot.synth import x``)
    # is not permitted: it does not show the module that has ``x``.
    known = tiers._modules()
    found: dict[str, set[str]] = {}
    for name in render_cache.PIXEL_MODULES:
        for module in _imports_of(known[name].read_text(encoding="utf-8"), name, set(known)):
            if module not in render_cache.PIXEL_MODULES:
                found.setdefault(module, set()).add(name)
    assert set(found) == IMPORTED_BY_PIXEL, found
    assert set(found) | set(render_cache.PIXEL_MODULES) == render_cache.pixel_modules()
    constants = {render_cache.CONSTANTS_MODULE}
    assert render_cache.source_modules() == render_cache.pixel_modules() - constants


def _imports_of(text: str, name: str, known: set[str]) -> set[str]:
    """The modules of the app that a source text imports, at each place of the text. This is a
    second method, independent of ``tiers._imports``, which gives the key."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names if a.name.split(".")[0] == "flopshot"}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = importlib.util.resolve_name("." * node.level + base, name.rpartition(".")[0])
            if base.split(".")[0] == "flopshot":
                for a in node.names:
                    full = f"{base}.{a.name}"
                    out.add(full if full in known else base)
    return out


def test_the_search_for_imports_sees_functions_and_relative_imports() -> None:
    text = (
        "from . import measured\n"
        "def f():\n"
        "    from ..sets import profiles\n"
        "    from .measured import X\n"
        "    import flopshot.synth.cli\n"
        "    from flopshot.synth import replay, Renderer\n"
    )
    known = set(tiers._modules())
    assert _imports_of(text, "flopshot.synth.objects.club", known | {"flopshot.synth.sets"}) == {
        "flopshot.synth.objects",  # ``measured`` is not a module of ``objects``
        "flopshot.synth.objects.measured",
        "flopshot.synth.sets.profiles",
        "flopshot.synth.cli",
        "flopshot.synth.replay",
        "flopshot.synth",
    }


# --------------------------------------------------------------------------- the constants

#: The constants of ``flopshot.analysis.types`` that the render modules import now. The key can
#: have more names (``CAMERAS`` now): the search is by name, and ``flopshot.synth.camera`` has its
#: own ``CAMERAS``.
RENDER_CONSTANTS = (
    "BALL_RADIUS_M",
    "DISTANCE_MAX_M",
    "DISTANCE_MIN_M",
    "FOCAL_NOMINAL_PX",
    "GRAVITY_MPS2",
    "IMAGE_HEIGHT_PX",
    "IMAGE_WIDTH_PX",
)


class _Sources:
    """A copy of the files of the key in a folder of the test, and the key of that copy."""

    def __init__(self, root: Path) -> None:
        self.types = root / "flopshot" / "analysis" / "types.py"
        self.constants = root / "flopshot" / "synth" / "constants.py"
        self.board = root / "flopshot" / "calibration" / "board.py"
        # These two modules are not in the key.
        self.geometry = root / "flopshot" / "analysis" / "geometry.py"
        self.detect = root / "flopshot" / "calibration" / "detect.py"

    def state(self) -> str:
        self.forget()
        return render_cache.source_hash.__wrapped__()

    def reason(self) -> str | None:
        self.forget()
        return render_cache.constants_in_key()[1]

    @staticmethod
    def forget() -> None:
        for function in ("pixel_modules", "source_modules", "constants_in_key"):
            getattr(render_cache, function).cache_clear()


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    known = tiers._modules()
    files = {*render_cache.renderer_sources(), known[render_cache.CONSTANTS_MODULE]}
    others = ("flopshot.analysis", "flopshot.analysis.geometry", "flopshot.calibration.detect")
    for path in (*files, *(known[name] for name in others)):
        copy = tmp_path / path.relative_to(tiers.SRC)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(path.read_bytes())
    monkeypatch.setattr(tiers, "SRC", tmp_path)
    copied = _Sources(tmp_path)
    copied.forget()
    yield copied
    monkeypatch.undo()
    copied.forget()


def _add(path: Path, text: str) -> None:
    path.write_bytes(path.read_bytes() + text.encode())


def test_the_key_has_the_values_of_the_constants_and_not_the_file() -> None:
    constants, reason = render_cache.constants_in_key()
    assert reason is None, (
        f"{reason}. The key is correct, but it now has the hash of the whole file of "
        f"{render_cache.CONSTANTS_MODULE}: each change of that file makes the cache empty. In a "
        "render module, import only plain constants from it, by name (from ... import NAME). If "
        "the render needs more of it, remove this test and correct the README."
    )
    # More names are permitted: each one only adds a value to the key. Thus a new constant of
    # types.py needs no change of this test.
    assert set(RENDER_CONSTANTS) <= set(constants)
    assert "SHOT_KEYS" not in constants  # no module of the key has this name
    path = tiers._modules()[render_cache.CONSTANTS_MODULE]
    assert path not in render_cache.renderer_sources()


def test_the_copy_of_the_sources_has_the_key_of_the_sources(sources: _Sources) -> None:
    # Also the same key in a different process.
    env = {**os.environ, "PYTHONHASHSEED": "7"}
    out = subprocess.run(
        [sys.executable, str(tiers.TESTS / "render_cache.py"), "key"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert sources.state()[:20] == out.stdout.strip()


def test_a_change_of_another_line_of_the_types_does_not_change_the_key(sources: _Sources) -> None:
    first = sources.state()
    text = sources.types.read_text(encoding="utf-8")
    assert "SHOT_KEYS: tuple[str, ...] = (" in text  # no render module uses it
    for new in (
        "# a comment\n" + text,
        text + "\nSHOT_KEYS = SHOT_KEYS[1:]\n",
        text + "\n\n@dataclass(frozen=True, slots=True)\nclass New:\n    x: float = 0.0\n",
        text + "\nNEW_LIMIT_M = 3.0\n",
        # The same value, from a calculation.
        text.replace("GRAVITY_MPS2 = 9.81", "GRAVITY_MPS2 = 981 / 100"),
        text.replace("\n", "\r\n"),
    ):
        assert new != text
        sources.types.write_bytes(new.encode())
        assert sources.state() == first


@pytest.mark.parametrize("name", RENDER_CONSTANTS)
def test_a_change_of_a_constant_of_the_render_changes_the_key(sources: _Sources, name: str) -> None:
    first = sources.state()
    kept = sources.types.read_bytes()
    states = {first}
    # A different value, the smallest change of the value, and a value that is not a constant.
    for change in (f"{name} *= 2", f"{name} = math.nextafter({name}, 9e9)", f"{name} = [{name}]"):
        sources.types.write_bytes(kept + f"\n{change}\n".encode())
        states.add(sources.state())
    assert len(states) == 4
    sources.types.write_bytes(kept)
    assert sources.state() == first


def test_the_type_of_a_constant_is_in_the_key(sources: _Sources) -> None:
    first = sources.state()
    _add(sources.types, "\nIMAGE_WIDTH_PX = float(IMAGE_WIDTH_PX)\n")
    assert sources.reason() is None
    assert sources.state() != first


def test_a_constant_from_other_constants_has_its_value_in_the_key(sources: _Sources) -> None:
    _add(sources.types, "\n_HALF = 2.0\nEDGES = (BALL_RADIUS_M / _HALF, 'mm', None)\n")
    before = sources.state()
    # A new import is in the key with no change of render_cache.py.
    _add(sources.constants, "\nfrom flopshot.analysis.types import EDGES as E\n")
    first = sources.state()
    assert first != before
    constants, reason = render_cache.constants_in_key()
    assert reason is None
    assert constants["EDGES"] == (0.021335 / 2.0, "mm", None)
    text = sources.types.read_text(encoding="utf-8")
    sources.types.write_text(text.replace("_HALF = 2.0", "_HALF = 2.5"), encoding="utf-8")
    assert sources.state() != first


def _change_of_a_value_changes_the_key(sources: _Sources, name: str) -> bool:
    """Change the constant ``name`` of the copy. The key must have it as a value, not as a file."""
    first = sources.state()
    assert sources.reason() is None
    assert name in render_cache.constants_in_key()[0]
    _add(sources.types, f"{name} = 0.5\n")
    return sources.state() != first


def test_a_constant_that_an_imported_module_imports_is_in_the_key(sources: _Sources) -> None:
    # ``calibration.board`` is in ``IMPORTED_BY_PIXEL``, not in ``PIXEL_MODULES``.
    _add(sources.types, "\nBOARD_GREY = 1.0\n")
    _add(sources.board, "\nfrom flopshot.analysis.types import BOARD_GREY\n")
    assert _change_of_a_value_changes_the_key(sources, "BOARD_GREY")


@pytest.mark.parametrize(
    ("way", "lines"),
    [
        ("geometry", "from flopshot.analysis.geometry import BOARD_GREY"),
        ("geometry", "from flopshot.analysis import geometry\nGREY = geometry.BOARD_GREY"),
        ("detect", "from flopshot.calibration.detect import BOARD_GREY"),
        ("geometry", "from flopshot.analysis.geometry import *\nGREY = BOARD_GREY"),
        ("geometry", "from ..analysis import geometry as g\nGREY = getattr(g, 'BOARD_GREY')"),
        # The name of the module is made at run time.
        (
            "geometry",
            "import importlib\n"
            "GREY = importlib.import_module('..analysis.types', __package__).BOARD_GREY",
        ),
    ],
)
def test_a_constant_that_comes_through_a_module_out_of_the_key_is_in_the_key(
    sources: _Sources, way: str, lines: str
) -> None:
    path = getattr(sources, way)
    _add(sources.types, "\nBOARD_GREY = 1.0\n")
    _add(path, "\nfrom flopshot.analysis.types import BOARD_GREY\n")
    _add(sources.board, f"\n{lines}\n")
    assert path not in render_cache.renderer_sources()
    assert _change_of_a_value_changes_the_key(sources, "BOARD_GREY")


def test_an_array_that_comes_through_a_module_out_of_the_key_puts_the_whole_file_in_the_key(
    sources: _Sources,
) -> None:
    _add(sources.types, "\nBOARD_GREYS = np.ones(2)\n")
    _add(sources.geometry, "\nfrom flopshot.analysis.types import BOARD_GREYS\n")
    assert sources.reason() is None
    _add(sources.board, "\nfrom flopshot.analysis.geometry import BOARD_GREYS\n")
    assert "BOARD_GREYS" in (sources.reason() or "")


def test_an_equal_name_of_a_class_does_not_put_the_whole_file_in_the_key(
    sources: _Sources,
) -> None:
    # ``Flash`` of ``flopshot.synth.flash`` is a different class.
    assert "class Flash:" in sources.types.read_text(encoding="utf-8")
    _add(sources.constants, "\nfrom flopshot.synth.flash import Flash\n")
    _add(sources.types, "\ndef render_shot() -> None: ...\n\n\nimport json\n")
    _add(sources.constants, "\nrender_shot = json = None\n")
    assert sources.reason() is None


def test_the_output_of_the_command_key_is_only_the_key(
    sources: _Sources, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The action ``restore`` of GitHub reads this output.
    _add(sources.types, "\nprint('hello')\n")
    key = sources.state()[:20]
    sources.forget()
    monkeypatch.setattr(render_cache, "source_hash", render_cache.source_hash.__wrapped__)
    capsys.readouterr()
    assert render_cache.main(["key"]) == 0
    out, err = capsys.readouterr()
    assert out == f"{key}\n"
    assert err == "hello\n"


@pytest.mark.parametrize(
    "line",
    [
        "from flopshot.analysis.types import Circle",
        "from flopshot.analysis.types import Camera",  # a type of ``typing``
        "from flopshot.analysis.types import ARRAY",
        "from flopshot.analysis.types import NUMPY_FLOAT",
        "from flopshot.analysis.types import TABLE",
        "from flopshot.analysis.types import KIND",
        "from flopshot.analysis.types import NOT_THERE",
        "from flopshot.analysis.types import *",
        "import flopshot.analysis.types as t",
        "import flopshot.analysis.types",
        "import flopshot.blasthreads",  # gives the name ``flopshot``
        "import flopshot.analysis as a",
        "from flopshot import analysis",
        "from flopshot.analysis import types",
        "from flopshot.analysis import AnalysisResult",
        "from ..analysis import types",
        "from ..analysis.types import Circle",
        "def f():\n    from ..analysis import types as t",
        "NAME = 'flopshot.analysis.types'",
    ],
)
def test_a_use_that_is_not_a_constant_puts_the_whole_file_in_the_key(
    sources: _Sources, line: str
) -> None:
    _add(
        sources.types,
        "\nimport enum\n"
        "ARRAY = np.ones(2)\n"
        "NUMPY_FLOAT = np.float64(1.0)\n"
        "TABLE = {'a': 1}\n"
        "KIND = enum.IntEnum('KIND', 'A').A\n",
    )
    assert sources.reason() is None
    _add(sources.constants, f"\n{line}\n")
    assert sources.reason()
    assert sources.types in render_cache.renderer_sources()
    first = sources.state()
    _add(sources.types, "# a comment\n")
    assert sources.state() != first


def test_a_constants_file_that_does_not_run_is_in_the_key_as_a_file(sources: _Sources) -> None:
    _add(sources.types, "\nraise RuntimeError('no')\n")
    assert "does not run" in (sources.reason() or "")
    assert not [m for m in sys.modules if m.startswith(f"{render_cache.CONSTANTS_MODULE}_")]


def test_a_changed_module_value_does_not_change_the_constants_of_the_key(
    monkeypatch: pytest.MonkeyPatch, sources: _Sources
) -> None:
    # A test that replaces a constant renders without the cache (``code_is_changed``). The key of
    # the process must not get the value of the test.
    first = sources.state()
    monkeypatch.setattr(importlib.import_module(render_cache.CONSTANTS_MODULE), "GRAVITY_MPS2", 1.0)
    assert sources.state() == first


def test_an_object_of_the_constants_module_has_no_fingerprint() -> None:
    # The code of its class is not in the key.
    from flopshot.analysis.types import Circle

    with pytest.raises(TypeError, match=r"flopshot\.analysis\.types"):
        render_cache.fingerprint(Circle(1.0, 2.0, 3.0))


# --------------------------------------------------------------------------- the code


def test_the_code_that_runs_during_a_render_is_in_the_pixel_modules() -> None:
    """Record each function of the app that runs in ``Renderer.render_electrons``, for each kind
    of object: a module that is not in ``PIXEL_MODULES`` could change an image with no change of
    the key."""
    scenes = []
    for objects in ("none", "club", "background", "glare", "round"):
        rig, scene, flashes = _scene(objects=objects, marked=objects == "club", player=True)
        scenes.append((rig, scene, flashes))
    prof = profiles.PROFILES["study"]
    rig, geometry = profiles.unit(prof, 0.6, SCALE)
    scenes.append((rig, calibration_scene(make_fixture(geometry)), flashes))
    for layout in (Charuco(), Chessboard(), CircleGrid()):
        target = make_target(layout, *target_pose(0.6, layout=layout))
        scenes.append((rig, Scene((target,), Strobe()), flashes))
    for name in CANDIDATE_NAMES:
        rig, scene, flashes = _scene(marked=candidate_pattern(name))
        scenes.append((rig, scene, flashes))
    watch = WatchBall()
    scenes.append((rig, watch_scene(geometry, watch), flashes))

    files: set[str] = set()
    tool = 4  # a free tool number of ``sys.monitoring``
    mon = sys.monitoring
    mon.use_tool_id(tool, "render cache test")
    try:

        def started(code, offset):  # noqa: ANN001, ANN202
            files.add(code.co_filename)
            return mon.DISABLE

        mon.register_callback(tool, mon.events.PY_START, started)
        for rig, scene, flashes in scenes:
            mon.set_events(tool, mon.events.PY_START)
            Renderer(rig, RenderSettings()).render_electrons(scene, "a", flashes)
            mon.set_events(tool, 0)
    finally:
        mon.free_tool_id(tool)

    known = {str(path): name for name, path in tiers._modules().items()}
    ran = {known[f] for f in files if f in known} - {__name__}
    # ``board`` gives the squares of the ChArUco board. It is in the key, but not in the list:
    # its own imports (inside functions that do not run here) are not a part of a render.
    assert ran <= set(render_cache.PIXEL_MODULES) | {"flopshot.calibration.board"}
    assert {"flopshot.synth.render", "flopshot.synth.objects.club"} <= ran
    assert {"flopshot.synth.objects.target", "flopshot.calibration.board"} <= ran


def test_each_module_of_the_renderer_is_a_pixel_module_or_is_known_as_not_one() -> None:
    # A new module of the renderer needs a decision: does it run during a render?
    not_pixel = {
        "flopshot.synth",
        # The placement of the cameras: only the parameters of a scene (the key has them).
        "flopshot.synth.arrangement",
        "flopshot.synth.calibration",
        # The poses of the calibration board, and a fast board renderer of its own that the
        # cache does not keep (the pictures of the ray tracer go through ``target``).
        "flopshot.synth.camcal",
        "flopshot.synth.cli",
        # The parameters of the fast shots and their records: it calls the renderer.
        "flopshot.synth.fast",
        # The blur of the lens on a frame that is already rendered: after the cache.
        "flopshot.synth.lens_blur",
        "flopshot.synth.measured",
        "flopshot.synth.replay",
        "flopshot.synth.session",
        "flopshot.synth.truth",
        "flopshot.synth.objects",
        "flopshot.synth.objects.options",
    }
    known = tiers._modules()
    assert set(render_cache.PIXEL_MODULES) <= set(known)
    modules = {
        m
        for m in known
        if m.startswith("flopshot.synth")
        and not m.startswith(("flopshot.synth.sets", "flopshot.synth.study"))
    }
    assert modules == set(render_cache.PIXEL_MODULES) | not_pixel


class _OwnBall:
    """A scene object of a test file: its code is not in the renderer sources."""

    name = "own"
    static = True

    def __init__(self, radius_m: float) -> None:
        self.radius_m = radius_m


def test_an_object_of_a_test_file_has_the_source_of_that_file_in_its_fingerprint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first = render_cache.fingerprint(_OwnBall(0.02))
    assert first == render_cache.fingerprint(_OwnBall(0.02))
    assert first != render_cache.fingerprint(_OwnBall(0.03))
    # The same class after a change of its source file: a different fingerprint.
    changed = tmp_path / "changed.py"
    changed.write_bytes(Path(__file__).read_bytes() + b"\n# a change\n")
    monkeypatch.setattr(sys.modules[__name__], "__file__", str(changed))
    assert render_cache.fingerprint(_OwnBall(0.02)) != first
    # A function of a test file: also its instructions and the values that it keeps.
    monkeypatch.undo()
    assert render_cache.fingerprint(_scene) == render_cache.fingerprint(_scene)
    assert render_cache.fingerprint(_scene) != render_cache.fingerprint(_one_file)


def test_an_object_of_the_app_out_of_the_key_is_rendered_without_the_cache(
    cache: render_cache.RenderCache, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A scene object of a module of the app that is not in the key (for example of a study): the
    module can read a value of a helper, and the key does not see the helper (review of #391)."""
    import flopshot.synth.study as study

    (tmp_path / "helper_x.py").write_text("ALBEDO = 0.2\n", encoding="utf-8")
    (tmp_path / "obj_x.py").write_text(
        "from dataclasses import replace\n"
        "from flopshot.synth.scene import Ball\n"
        "from flopshot.synth.study import helper_x\n"
        "class Painted(Ball):\n"
        "    def intersect(self, origin, dirs, t_us):\n"
        "        hit = super().intersect(origin, dirs, t_us)\n"
        "        return replace(hit, albedo=hit.albedo * 0 + helper_x.ALBEDO)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(study, "__path__", [*study.__path__, str(tmp_path)])
    try:
        helper = importlib.import_module("flopshot.synth.study.helper_x")
        painted = importlib.import_module("flopshot.synth.study.obj_x").Painted
        rig, scene, flashes = _scene()
        ball = next(o for o in scene.objects if type(o).__name__ == "Ball")
        fields = {f.name: getattr(ball, f.name) for f in dataclasses.fields(ball) if f.init}
        scene = dataclasses.replace(scene, objects=(painted(**fields),))
        with pytest.raises(TypeError, match="obj_x"):
            render_cache.electrons_key(rig, RenderSettings(), scene, "a", flashes)
        dark = Renderer(rig).render_electrons(scene, "a", flashes)
        helper.ALBEDO = 0.9
        bright = Renderer(rig).render_electrons(scene, "a", flashes)
        assert bright.mean() > 2 * dark.mean()
        assert (cache.counts.hits, cache.counts.renders, cache.counts.not_kept) == (0, 0, 2)
        # The same in a worker of a pool.
        with RenderPool(1) as pool:
            task = camera_tasks(scene, rig, flashes, seed=3, settings=RenderSettings())[0]
            monkeypatch.setitem(render_cache._ORIGINAL, "submit", lambda *a: Future())
            assert isinstance(pool.submit(task), Future)
        assert cache.counts.not_kept == 3
    finally:
        for name in ("helper_x", "obj_x"):
            sys.modules.pop(f"flopshot.synth.study.{name}", None)
            vars(study).pop(name, None)


def test_the_data_files_of_the_sub_folders_are_in_the_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "synth"
    names = ("a.json", "patterns/p.json", "patterns/deep/q.csv")
    others = (
        "render.py",
        "__pycache__/render.pyc",
        ".hidden/x.json",
        "patterns/.x.json",
        "sets/build.py",  # a different package
        "sets/manifest.json",
        "sets/data/x.json",
    )
    for name in (*names, *others):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("1", encoding="utf-8")
    monkeypatch.setattr(render_cache, "PIXEL_MODULES", ("render",))
    monkeypatch.setattr(tiers, "_modules", lambda: {"render": folder / "render.py"})
    found = {p.relative_to(folder).as_posix() for p in render_cache.data_files()}
    assert found == set(names)


def test_changed_code_of_the_renderer_is_rendered_without_the_cache(
    cache: render_cache.RenderCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, scene, flashes = _scene()
    r = Renderer(rig)
    normal = r.render_electrons(scene, "a", flashes)
    assert (cache.counts.renders, cache.counts.not_kept) == (1, 0)
    assert render_cache.code_is_changed() is None

    # A test replaces a method of the renderer (as the Minnaert test of the detector does).
    original = Renderer._shade
    monkeypatch.setattr(Renderer, "_shade", lambda self, *a: 2.0 * original(self, *a))
    assert render_cache.code_is_changed() == "_shade"
    brighter = r.render_electrons(scene, "a", flashes)
    assert not np.array_equal(brighter, normal)
    assert (cache.counts.renders, cache.counts.hits, cache.counts.not_kept) == (1, 0, 1)
    monkeypatch.undo()
    # The changed image did not go into the cache.
    assert np.array_equal(r.render_electrons(scene, "a", flashes), normal)
    assert (cache.counts.hits, cache.counts.not_kept) == (1, 1)

    # A changed constant, a changed function of a module and a changed method of an object.
    import flopshot.synth.render as render_module
    import flopshot.synth.scene as scene_module

    for owner, name, value in (
        (render_module, "PIECES_AREA_RATIO", 0.123),
        (scene_module, "sphere_hit", lambda *a, **k: None),
        (scene_module.Ball, "intersect", lambda *a, **k: None),
        (type(rig), "rays_unit", lambda *a, **k: None),
    ):
        with monkeypatch.context() as mp:
            mp.setattr(owner, name, value)
            assert render_cache.code_is_changed() == name
        assert render_cache.code_is_changed() is None


def test_a_changed_value_of_a_module_is_rendered_without_the_cache(
    cache: render_cache.RenderCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A table of a module (an array, a dict) that a test replaces or changes in place.
    import flopshot.synth.objects.marked as marked

    rig, scene, flashes = _scene(marked=True)
    r = Renderer(rig)
    normal = r.render_electrons(scene, "a", flashes)
    assert render_cache.code_is_changed() is None
    turned = np.ascontiguousarray(marked.DOT_DIRECTIONS[:, [1, 2, 0]])

    monkeypatch.setattr(marked, "DOT_DIRECTIONS", turned)
    assert render_cache.code_is_changed() == "DOT_DIRECTIONS"
    changed = r.render_electrons(scene, "a", flashes)
    assert (cache.counts.renders, cache.counts.hits, cache.counts.not_kept) == (1, 0, 1)
    with render_cache.always_render():
        fresh = r.render_electrons(scene, "a", flashes)
    assert changed.tobytes() == fresh.tobytes()
    assert not np.array_equal(changed, normal)
    monkeypatch.undo()
    assert render_cache.code_is_changed() is None

    # The same change in place: the object is the same, its content is not.
    saved = marked.DOT_DIRECTIONS.copy()
    try:
        marked.DOT_DIRECTIONS[:] = turned
        assert render_cache.code_is_changed() == "DOT_DIRECTIONS"
        in_place = r.render_electrons(scene, "a", flashes)
        assert (cache.counts.hits, cache.counts.not_kept) == (0, 2)
        assert in_place.tobytes() == fresh.tobytes()
    finally:
        marked.DOT_DIRECTIONS[:] = saved
    assert render_cache.code_is_changed() is None
    # The changed images did not go into the cache.
    assert r.render_electrons(scene, "a", flashes).tobytes() == normal.tobytes()
    assert (cache.counts.renders, cache.counts.hits) == (1, 1)

    # A dict of a module and a dataclass object of a module.
    import flopshot.calibration.board as board
    import flopshot.synth.objects.club as club

    with monkeypatch.context() as mp:
        mp.setitem(club.CLUB_SHAPES, "iron", club.CLUB_SHAPES["driver"])
        assert render_cache.code_is_changed() == "CLUB_SHAPES"
    with monkeypatch.context() as mp:
        mp.setattr(board, "DEFAULT_BOARD", dataclasses.replace(board.DEFAULT_BOARD, rows=3))
        assert render_cache.code_is_changed() == "DEFAULT_BOARD"
    assert render_cache.code_is_changed() is None


def test_a_changed_method_with_two_underscores_is_found(
    cache: render_cache.RenderCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    for owner, name in (
        (RenderSettings, "__post_init__"),
        (RenderPool, "__init__"),
        (SwayOffset, "__call__"),
    ):
        assert name in vars(owner)
        with monkeypatch.context() as mp:
            mp.setattr(owner, name, lambda *a, **k: None)
            assert render_cache.code_is_changed() == name
        assert render_cache.code_is_changed() is None


def test_the_snapshot_imports_only_the_pixel_modules(tmp_path: Path) -> None:
    # The first ``active()`` keeps the code of the pixel modules and of the modules that they
    # import directly. It does not import the other modules of the renderer (cli, sets,
    # study ...) and the parts of the app that only they use. Each case in a new process.
    def modules(code: str) -> set[str]:
        script = (
            "import importlib, json, sys\n"
            f"sys.path.insert(0, {str(tiers.TESTS)!r})\n"
            "import render_cache\n"
            "from pathlib import Path\n"
            f"{code}\n"
            "print(json.dumps(sorted(sys.modules)))\n"
        )
        env = {**os.environ, render_cache.ENV_FOLDER: str(tmp_path / "cache")}
        out = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True
        )
        return set(json.loads(out.stdout.splitlines()[-1]))

    after_active = modules(
        f"with render_cache.active(Path({str(tmp_path / 'cache')!r})):\n"
        "    assert render_cache._PRISTINE"
    )
    pixel = modules("for m in sorted(render_cache.pixel_modules()): importlib.import_module(m)")
    assert "flopshot.synth.cli" not in after_active
    assert not [
        m for m in after_active if m.startswith(("flopshot.synth.sets", "flopshot.synth.study"))
    ]
    # Nothing more than the pixel modules import themselves, apart from modules of the
    # standard library (``importlib.metadata`` for the version of OpenCV). ``serial`` is in
    # both: the package ``flopshot.analysis``, that ``flopshot.synth.constants`` imports,
    # loads it.
    more = sorted(m for m in after_active - pixel if m.split(".")[0] not in sys.stdlib_module_names)
    assert more == []


def test_a_subclass_of_the_renderer_is_rendered_without_the_cache(
    cache: render_cache.RenderCache,
) -> None:
    class Flat(Renderer):
        def _shade(self, scene, cam, dirs, dist, normal, albedo):  # noqa: ANN001, ANN202
            return np.where(np.isfinite(dist), 1.0, 0.0)

    rig, scene, flashes = _scene()
    flat = Flat(rig).render_electrons(scene, "a", flashes)
    assert (cache.counts.renders, cache.counts.not_kept) == (0, 1)
    assert not np.array_equal(Renderer(rig).render_electrons(scene, "a", flashes), flat)
    assert not cache.files() or len(cache.files()) == 1


class _NotSeen:
    """A scene object out of the view that keeps a value without a fingerprint."""

    name = "not seen"
    static = True

    def __init__(self) -> None:
        self.value = print  # a built-in function: no fingerprint

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return False

    def bounds(self, rig, cam, t0_us, t1_us):  # noqa: ANN001, ANN201
        return None


def test_a_scene_without_a_fingerprint_is_rendered_without_the_cache(
    cache: render_cache.RenderCache,
) -> None:
    rig, scene, flashes = _scene()
    odd = dataclasses.replace(scene, objects=(*scene.objects, _NotSeen()))
    with pytest.raises(TypeError):
        render_cache.electrons_key(rig, RenderSettings(), odd, "a", flashes)
    r = Renderer(rig)
    out = r.render_electrons(odd, "a", flashes)
    assert (cache.counts.renders, cache.counts.not_kept) == (0, 1)
    assert not cache.files()
    assert np.array_equal(out, r.render_electrons(scene, "a", flashes))


def test_an_object_of_a_type_that_is_not_known_has_no_fingerprint() -> None:
    with pytest.raises(TypeError):
        render_cache.fingerprint(object())
    with pytest.raises(TypeError):
        render_cache.fingerprint(np.array([object()], dtype=object))
    loop: list[object] = []
    loop.append(loop)
    with pytest.raises(TypeError):
        render_cache.fingerprint(loop)


def test_the_fingerprint_does_not_use_the_order_of_a_mapping_and_sees_the_types() -> None:
    f = render_cache.fingerprint
    assert f({"a": 1, "b": 2.0}) == f(MappingProxyType({"b": 2.0, "a": 1}))
    assert f(frozenset({1, 2, 3})) == f(frozenset({3, 2, 1}))
    assert f(1) != f(1.0) and f(1) != f(True) and f("1") != f(1) and f(0.0) != f(-0.0)
    assert f((1, 2)) != f([1, 2]) and f((1, (2,))) != f(((1,), 2))
    assert f(np.zeros(4, np.float32)) != f(np.zeros(4, np.float64))
    assert f(np.zeros((2, 2))) != f(np.zeros(4))
    assert f(np.float32(1.5)) != f(1.5)
    # A function: its code and the values that it keeps.
    assert f(lambda x: x + 1) != f(lambda x: x + 2)

    def make(k: float):
        return lambda x: x * k

    assert f(make(2.0)) == f(make(2.0)) and f(make(2.0)) != f(make(3.0))


def test_each_object_of_the_scenes_has_a_fingerprint() -> None:
    # The objects of the sets, a marked ball, the player and the calibration fixture.
    keys = set()
    for objects in ("none", "club", "background", "glare", "round"):
        rig, scene, flashes = _scene(objects=objects, marked=objects == "club", player=True)
        keys.add(render_cache.electrons_key(rig, RenderSettings(), scene, "a", flashes))
    prof = profiles.PROFILES["study"]
    rig, geometry = profiles.unit(prof, 0.6, SCALE)
    scene = calibration_scene(make_fixture(geometry))
    keys.add(render_cache.electrons_key(rig, RenderSettings(), scene, "b", flashes))
    assert len(keys) == 6


# --------------------------------------------------------------------------- the same bits


@pytest.mark.parametrize(("objects", "marked"), [("none", False), ("club", False), ("glare", True)])
def test_a_frame_with_the_cache_has_the_bits_of_a_frame_without_it(
    tmp_path: Path, objects: str, marked: bool
) -> None:
    rig, scene, flashes = _scene(objects=objects, marked=marked)
    fresh = render_frames(scene, rig, flashes, seed=7)
    with render_cache.active(tmp_path / "cache") as cache:
        assert cache is not None
        first = render_frames(scene, rig, flashes, seed=7)
        assert (cache.counts.renders, cache.counts.written, cache.counts.hits) == (2, 2, 0)
        second = render_frames(scene, rig, flashes, seed=7)
        assert (cache.counts.renders, cache.counts.hits) == (2, 2)
        other_seed = render_frames(scene, rig, flashes, seed=8)
        assert cache.counts.renders == 2
    for cam in ("a", "b"):
        for frames in (first, second):
            assert frames.electrons[cam].dtype == fresh.electrons[cam].dtype == np.float32
            assert frames.electrons[cam].tobytes() == fresh.electrons[cam].tobytes()
            assert frames.images[cam].dtype == np.uint8
            assert frames.images[cam].tobytes() == fresh.images[cam].tobytes()
        # The seed of the noise is not in the cache: another seed gives another frame.
        assert other_seed.images[cam].tobytes() != fresh.images[cam].tobytes()
    assert (
        other_seed.images["a"].tobytes()
        == render_frames(scene, rig, flashes, seed=8).images["a"].tobytes()
    )


def test_the_cache_is_used_after_the_context_only_inside_a_context(tmp_path: Path) -> None:
    rig, scene, flashes = _scene()
    original = Renderer.render_electrons
    with render_cache.active(tmp_path / "cache") as cache:
        assert cache is not None and render_cache.the_cache() is cache
        with render_cache.active(tmp_path / "other") as inner:
            assert inner is cache  # the outer context stays
        assert render_cache.the_cache() is cache
        with render_cache.always_render():
            Renderer(rig).render_electrons(scene, "a", flashes)
            assert (cache.counts.renders, cache.counts.hits) == (0, 0)
    assert Renderer.render_electrons is original
    assert render_cache.the_cache() is None
    assert not cache.files()


def test_each_call_gives_a_new_array(cache: render_cache.RenderCache) -> None:
    rig, scene, flashes = _scene()
    r = Renderer(rig)
    first = r.render_electrons(scene, "a", flashes)
    kept = first.copy()
    # A test that writes into its frame does not change the frame of the next test.
    first[:] = -1.0
    second = r.render_electrons(scene, "a", flashes)
    assert second is not first and second.flags.writeable
    assert np.array_equal(second, kept)
    second[:] = -2.0
    assert np.array_equal(r.render_electrons(scene, "a", flashes), kept)
    assert cache.counts.hits == 2


# --------------------------------------------------------------------------- the files


def _one_file(cache: render_cache.RenderCache) -> Path:
    (path,) = cache.files()
    return path


def _damage_truncate(path: Path) -> None:
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])


def _damage_one_byte(path: Path) -> None:
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))


def _damage_empty(path: Path) -> None:
    path.write_bytes(b"")


def _damage_not_a_file_of_the_cache(path: Path) -> None:
    path.write_bytes(b"this is not an array file")


def _damage_deep_head_line(path: Path) -> None:
    # A head line that JSON cannot read with the stack of Python (RecursionError).
    path.write_bytes(render_cache.MAGIC + b"[" * 200000 + b"\n" + b"x")


def _damage_huge_shape(path: Path) -> None:
    # A shape that is not an integer number (OverflowError).
    key = path.stem
    head = f'{{"key": "{key}", "shape": [1e400, 2], "sha256": "00"}}'.encode()
    path.write_bytes(render_cache.MAGIC + head + b"\n" + b"x")


@pytest.mark.parametrize(
    "damage",
    [
        _damage_truncate,
        _damage_one_byte,
        _damage_empty,
        _damage_not_a_file_of_the_cache,
        _damage_deep_head_line,
        _damage_huge_shape,
    ],
)
def test_a_damaged_file_gives_a_new_render(cache: render_cache.RenderCache, damage) -> None:
    rig, scene, flashes = _scene()
    r = Renderer(rig)
    good = r.render_electrons(scene, "a", flashes)
    path = _one_file(cache)
    damage(path)
    again = r.render_electrons(scene, "a", flashes)
    assert np.array_equal(again, good)
    assert (cache.counts.damaged, cache.counts.renders, cache.counts.hits) == (1, 2, 0)
    # The new render replaced the damaged file.
    assert np.array_equal(r.render_electrons(scene, "a", flashes), good)
    assert (cache.counts.damaged, cache.counts.renders, cache.counts.hits) == (1, 2, 1)


def test_each_error_of_the_decoding_is_a_damaged_file() -> None:
    for head in (b"[" * 200000, b'{"key": "k", "shape": [1e400, 2], "sha256": "00"}'):
        with pytest.raises(ValueError, match="damaged"):
            render_cache.unpack("k", render_cache.MAGIC + head + b"\n" + b"x")


def test_the_file_of_a_different_key_is_not_used(cache: render_cache.RenderCache) -> None:
    rig, scene, flashes = _scene()
    r = Renderer(rig)
    a = r.render_electrons(scene, "a", flashes)
    b = r.render_electrons(scene, "b", flashes)
    assert not np.array_equal(a, b)
    key_a = render_cache.electrons_key(rig, r.settings, scene, "a", flashes)
    key_b = render_cache.electrons_key(rig, r.settings, scene, "b", flashes)
    # The file of camera B at the place of the file of camera A (a wrong copy).
    cache.path(key_a).write_bytes(cache.path(key_b).read_bytes())
    assert np.array_equal(r.render_electrons(scene, "a", flashes), a)
    assert cache.counts.damaged == 1


def test_a_write_is_atomic(
    cache: render_cache.RenderCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, scene, flashes = _scene()
    r = Renderer(rig)
    key = render_cache.electrons_key(rig, r.settings, scene, "a", flashes)
    seen: list[tuple[str, str]] = []
    replace = os.replace

    def watch(src, dst):
        # At the rename, the complete data is in the temporary file of the same folder.
        seen.append((Path(src).name, Path(dst).name))
        assert Path(src).parent == Path(dst).parent
        assert not Path(dst).exists()
        assert render_cache.unpack(key, Path(src).read_bytes()).shape == (200, 320)
        replace(src, dst)

    monkeypatch.setattr(render_cache.os, "replace", watch)
    r.render_electrons(scene, "a", flashes)
    assert len(seen) == 1 and seen[0][1] == f"{key}.bin" and seen[0][0].endswith(".tmp")
    assert [p.name for p in cache.path(key).parent.iterdir()] == [f"{key}.bin"]

    # A rename that fails: no file of the key, no temporary file, and the test gets its frame.
    def fail(src, dst):
        raise OSError("the disk is full")

    monkeypatch.setattr(render_cache.os, "replace", fail)
    out = r.render_electrons(scene, "b", flashes)
    assert out.shape == (200, 320)
    assert [p.name for p in cache.path(key).parent.parent.rglob("*") if p.is_file()] == [
        f"{key}.bin"
    ]


def test_the_file_format_keeps_each_bit_of_the_array() -> None:
    rng = np.random.default_rng(1)
    bits = rng.integers(0, 2**32, size=(37, 53), dtype=np.uint32).view(np.float32)
    special = np.array(
        [[0.0, -0.0, np.inf, -np.inf, np.nan, 1e-45, 3.4e38, -1.5]], dtype=np.float32
    )
    for array in (bits, special, np.zeros((1, 1), np.float32), np.zeros((0, 4), np.float32)):
        out = render_cache.unpack("k", render_cache.pack("k", array))
        assert out.dtype == np.float32 and out.shape == array.shape
        assert out.tobytes() == array.tobytes()
        assert out.flags.writeable
    # A smooth frame becomes much smaller.
    smooth = np.add.outer(np.arange(200.0), np.arange(320.0)).astype(np.float32)
    assert len(render_cache.pack("k", smooth)) < smooth.nbytes / 4
    with pytest.raises(ValueError):
        render_cache.pack("k", smooth.astype(np.float64))
    with pytest.raises(ValueError):
        render_cache.unpack("other", render_cache.pack("k", smooth))


def test_writers_at_the_same_time_leave_a_good_file(tmp_path: Path) -> None:
    cache = render_cache.RenderCache(tmp_path, "state")
    key = "ab" + "0" * 62
    arrays = [np.full((200, 320), float(k), np.float32) for k in range(8)]
    threads = [
        threading.Thread(target=lambda a=a: [cache.save(key, a) for _ in range(5)]) for a in arrays
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    kept = cache.load(key)
    assert kept is not None and any(np.array_equal(kept, a) for a in arrays)
    assert [p.name for p in cache.path(key).parent.iterdir()] == [f"{key}.bin"]
    # On Windows a rename onto a file that a different thread replaces at that moment is
    # refused: that write is dropped (its temporary file is removed), and the file of the
    # other thread stays. On Linux each of the 40 renames is done.
    assert 1 <= cache.counts.written <= 40


def test_only_the_new_files_go_to_the_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, out = tmp_path / "cache", tmp_path / "new"
    monkeypatch.setenv(render_cache.ENV_FOLDER, str(root))
    old, damaged, new = ("ab" + str(k) * 62 for k in range(3))
    first = render_cache.RenderCache(root)
    first.save(old, np.zeros((2, 2), np.float32))
    first.save(damaged, np.zeros((2, 2), np.float32))
    other = render_cache.RenderCache(root, "0" * 20)  # an old state of the sources
    assert render_cache.main(["remember"]) == 0
    printed = capsys.readouterr().out
    assert "2 files in the cache" in printed
    assert f"matrix products: {render_cache.matrix_products()}" in printed

    # A run that writes no frame makes no folder.
    assert first.load(old) is not None
    assert render_cache.main(["export", str(out)]) == 0
    assert "0 new files" in capsys.readouterr().out and not out.exists()

    # A new frame and a frame that replaced a damaged file; not a frame of a different state.
    first.path(damaged).write_bytes(b"damaged")
    assert first.load(damaged) is None
    first.save(damaged, np.zeros((2, 2), np.float32))
    first.save(new, np.ones((2, 2), np.float32))
    other.save(new, np.ones((2, 2), np.float32))
    assert render_cache.main(["export", str(out)]) == 0
    assert "2 new files" in capsys.readouterr().out
    copies = render_cache.RenderCache(out)
    assert copies.files() == [copies.path(damaged), copies.path(new)]
    kept = copies.load(new)
    assert kept is not None and np.array_equal(kept, np.ones((2, 2), np.float32))

    # Without a list, each file of the current state is new.
    (root / render_cache.LIST_FILE).unlink()
    assert len(render_cache.export_new(root, tmp_path / "all")) == 3

    # With the value ``off``, the commands do nothing.
    monkeypatch.setenv(render_cache.ENV_FOLDER, "off")
    assert render_cache.main(["remember"]) == 0
    assert render_cache.main(["export", str(tmp_path / "off")]) == 0
    assert not (tmp_path / "off").exists()


def test_four_processes_can_use_one_folder(tmp_path: Path) -> None:
    """The workers of ``pytest-xdist``: each process removes the old states at its start, and
    all of them write and read the same frames."""
    root = tmp_path / "cache"
    for k in range(40):
        folder = root / f"{k:020x}" / "ab"
        folder.mkdir(parents=True)
        (folder / "x.bin").write_bytes(b"x")
        os.utime(folder.parent, (1000 + k, 1000 + k))
    script = (
        "import json, sys, time\n"
        f"sys.path.insert(0, {str(tiers.TESTS)!r})\n"
        "import numpy as np, render_cache\n"
        "render_cache.source_hash()\n"
        "print('ready', flush=True)\n"
        "sys.stdin.readline()\n"  # all the processes start at the same time
        "cache = render_cache._cache_of(render_cache.cache_root())\n"
        "for k in range(60):\n"
        "    key = f'{k % 4:02x}' + f'{k:062x}'\n"
        "    if cache.load(key) is None:\n"
        "        cache.rendered()\n"
        "        cache.save(key, np.full((100, 160), k, np.float32))\n"
        "print(json.dumps(render_cache.counts()))\n"
    )
    env = {**os.environ, render_cache.ENV_FOLDER: str(root)}
    workers = [
        subprocess.Popen(
            [sys.executable, "-c", script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for _ in range(4)
    ]
    try:
        for w in workers:
            assert w.stdout is not None and w.stdout.readline() == "ready\n"
        done = [w.communicate(timeout=60) for w in _started(workers)]
    finally:
        for w in workers:
            w.kill()
    assert [err for _, err in done] == [""] * 4
    counts = [json.loads(out.splitlines()[-1]) for out, _ in done]
    assert all(c["hits"] + c["renders"] == 60 and c["damaged"] == 0 for c in counts)

    cache = render_cache.RenderCache(root)
    names = sorted(p.name for p in root.iterdir())
    assert names == sorted([f"{38:020x}", f"{39:020x}", cache.folder.name])
    files = [p for p in cache.folder.rglob("*") if p.is_file()]
    assert len(files) == 60 and all(p.suffix == ".bin" for p in files)  # no temporary file
    for p in files:
        kept = cache.load(p.stem)
        assert kept is not None and np.all(kept == int(p.stem[2:], 16))


def _started(workers: list[subprocess.Popen[str]]) -> list[subprocess.Popen[str]]:
    for w in workers:
        assert w.stdin is not None
        w.stdin.write("\n")
        w.stdin.flush()
    return workers


def test_the_summary_adds_the_counts_of_other_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(render_cache.ENV_FOLDER, str(tmp_path))
    monkeypatch.setattr(render_cache, "_CACHES", {})
    # The process that starts the workers rendered nothing.
    zero = render_cache.counts()
    assert set(zero.values()) == {0} and json.loads(json.dumps(zero)) == zero
    assert render_cache.summary() is None
    assert render_cache.summary([zero, zero]) is None
    one = {**zero, "hits": 3, "renders": 1, "written": 1}
    two = {**zero, "hits": 4, "not_kept": 2, "damaged": 1}
    expected = (
        f"render cache {tmp_path.resolve()}: 7 from the cache, 1 rendered, 1 written, "
        "1 damaged files, 2 renders without the cache"
    )
    assert render_cache.summary([one, two]) == expected

    # A process with counts of its own.
    cache = render_cache._cache_of(tmp_path.resolve())
    cache.counts.hits = 10
    cache.counts.verified = 5
    assert render_cache.counts() == {**zero, "hits": 10, "verified": 5}
    text = render_cache.summary(iter([one, two]))
    assert text == expected.replace(": 7 from", ": 17 from") + ", 5 compared with a new render"
    assert render_cache.counts()["hits"] == 10  # the counts of this process do not change


#: A small test module: its test renders the two frames of a shot, 160 x 100. ``SPEED`` is
#: different in each file, thus the files have different frames.
SMALL_TESTS = """
from flopshot.synth import ShotSpec, render_shot
from flopshot.synth.sets import profiles

LAUNCH = 1_000_000.0


def test_render():
    prof = profiles.PROFILES["default"]
    rig, geometry = profiles.unit(prof, 0.6, 0.125)
    shot = ShotSpec(ball_speed_mps=SPEED, vla_deg=14.0, hla_deg=1.0, launch_us=LAUNCH)
    pattern = profiles.pattern(prof, LAUNCH, 0.8 * prof.period_us)
    render_shot(shot, geometry, rig=rig, pattern=pattern, seed=1)
"""


def _summary_of_a_run(folder: Path, cache: Path, *options: str) -> tuple[int, list[str]]:
    """The exit code and the lines of the cache of a run with the hooks of ``conftest.py``."""
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "conftest", "--rootdir", ".", *options, "."],
        cwd=folder,
        env={
            **os.environ,
            "PYTHONPATH": str(tiers.TESTS),
            render_cache.ENV_FOLDER: str(cache),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("render cache ")]
    return done.returncode, lines


def test_the_last_line_of_a_run_has_the_sum_of_the_workers(tmp_path: Path) -> None:
    """``pytest-xdist``: the controller prints one line with the counts of all the workers, as a
    run in one process does. A worker that crashed does not stop the line."""
    files = tmp_path / "files"
    files.mkdir()
    for n in (1, 2):
        text = SMALL_TESTS.replace("SPEED", f"{40.0 + n}")
        (files / f"test_small_{n}.py").write_text(text, encoding="utf-8")
    cache = tmp_path / "cache"
    workers = ("-n", "2", "--dist", "loadfile")

    def line(hits: int, rendered: int) -> str:
        return (
            f"render cache {cache.resolve()}: {hits} from the cache, {rendered} rendered, "
            f"{rendered} written, 0 damaged files, 0 renders without the cache"
        )

    assert _summary_of_a_run(files, cache, *workers) == (0, [line(0, 4)])
    assert _summary_of_a_run(files, cache, *workers) == (0, [line(4, 0)])
    assert _summary_of_a_run(files, cache) == (0, [line(4, 0)])
    (files / "test_crash.py").write_text(
        "import os\n\n\ndef test_crash():\n    os._exit(3)\n", encoding="utf-8"
    )
    code, lines = _summary_of_a_run(files, cache, *workers)
    assert code == 1 and len(lines) == 1, lines


def test_prune_removes_the_folders_of_old_renderer_states(tmp_path: Path) -> None:
    current = render_cache.RenderCache(tmp_path)
    current.save("cd" + "1" * 62, np.zeros((2, 2), np.float32))
    names = [f"{k:020x}" for k in (1, 2, 3, 4)]
    for k, name in enumerate(names):
        folder = tmp_path / name
        folder.mkdir()
        os.utime(folder, (1000 + k, 1000 + k))
    removed = render_cache.prune(tmp_path, keep=2)
    assert sorted(p.name for p in removed) == names[:2]
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == sorted(
        [current.folder.name, *names[2:]]
    )
    # The folder of a process that was stopped during the removal.
    dying = tmp_path / f"{render_cache.DYING}{names[0]}-{'0' * 32}"
    other = tmp_path / f"{render_cache.DYING}by hand"
    now = tmp_path / f"{render_cache.DYING}{names[1]}-{'0' * 32}"  # its process removes it
    for folder in (dying, other, now):
        folder.mkdir()
    for folder in (dying, other):
        os.utime(folder, (1000, 1000))
    assert render_cache.prune(tmp_path, keep=2) == []
    assert not dying.exists() and other.exists() and now.exists()


def test_prune_and_clear_remove_only_the_folders_of_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """If the environment variable names a folder with other data by mistake, that data stays."""
    others = ("documents", "0123456789abcdef", "0123456789abcdefghij", "0123456789ABCDEF0123")
    for k, name in enumerate(others):
        (tmp_path / name).mkdir()
        (tmp_path / name / "file.txt").write_text("data", encoding="utf-8")
        os.utime(tmp_path / name, (1000 + k, 1000 + k))
    (tmp_path / "notes.txt").write_text("data", encoding="utf-8")
    cache = render_cache.RenderCache(tmp_path)
    cache.save("cd" + "1" * 62, np.zeros((2, 2), np.float32))
    render_cache.remember(tmp_path)
    old = tmp_path / ("ab" * 10)
    old.mkdir()

    assert render_cache.prune(tmp_path, keep=0) == [old]
    assert not old.exists()
    assert all((tmp_path / name / "file.txt").is_file() for name in others)

    monkeypatch.setenv(render_cache.ENV_FOLDER, str(tmp_path))
    assert render_cache.main(["clear"]) == 0
    assert "removed 1 state folders" in capsys.readouterr().out
    assert not cache.folder.exists() and not (tmp_path / render_cache.LIST_FILE).exists()
    assert all((tmp_path / name / "file.txt").is_file() for name in others)
    assert (tmp_path / "notes.txt").is_file()

    empty = tmp_path / "only-the-cache"
    render_cache.RenderCache(empty).save("cd" + "1" * 62, np.zeros((2, 2), np.float32))
    render_cache.clear(empty)
    assert not empty.exists()


# --------------------------------------------------------------------------- the verify mode


def test_the_verify_mode_compares_a_kept_result_with_a_new_render(
    cache: render_cache.RenderCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, scene, flashes = _scene()
    r = Renderer(rig)
    good = r.render_electrons(scene, "a", flashes)
    monkeypatch.setenv(render_cache.ENV_VERIFY, "1")
    assert np.array_equal(r.render_electrons(scene, "a", flashes), good)
    assert cache.counts.verified == 1
    # A file with a good format and the correct key, but with one different value.
    wrong = good.copy()
    wrong[100, 100] = np.nextafter(wrong[100, 100], np.float32(np.inf))
    key = render_cache.electrons_key(rig, r.settings, scene, "a", flashes)
    cache.save(key, wrong)
    with pytest.raises(AssertionError, match="not equal to a new render"):
        r.render_electrons(scene, "a", flashes)


# --------------------------------------------------------------------------- the worker pool


def test_a_pool_uses_the_cache_and_gives_the_same_frames(tmp_path: Path) -> None:
    rig, scene, flashes = _scene()
    settings = RenderSettings()
    fresh = render_frames(scene, rig, flashes, seed=3, settings=settings)
    tasks = camera_tasks(scene, rig, flashes, seed=3, settings=settings)
    with_electrons = camera_tasks(scene, rig, flashes, seed=3, settings=settings, electrons=True)
    with render_cache.active(tmp_path / "cache") as cache:
        assert cache is not None
        with RenderPool(2) as pool:
            ((first_a, first_b),) = list(pool.frames([tasks]))
        assert (cache.counts.renders, cache.counts.written, cache.counts.hits) == (2, 2, 0)
        with RenderPool(2) as pool:
            ((second_a, second_b),) = list(pool.frames([with_electrons]))
            # All the results came from the cache: the pool started no worker.
            assert pool._executor is None
        assert (cache.counts.renders, cache.counts.hits) == (2, 2)
        # The renders of this process and of the workers have the same keys.
        again = render_frames(scene, rig, flashes, seed=3, settings=settings)
        assert (cache.counts.renders, cache.counts.hits) == (2, 4)
    # A task without ``electrons`` gives None for them, as without the cache.
    assert first_a[1] is None and first_b[1] is None
    assert second_a[1].tobytes() == fresh.electrons["a"].tobytes()
    assert second_b[1].tobytes() == fresh.electrons["b"].tobytes()
    for image_a, image_b in ((first_a[0], first_b[0]), (second_a[0], second_b[0])):
        assert image_a.tobytes() == fresh.images["a"].tobytes()
        assert image_b.tobytes() == fresh.images["b"].tobytes()
    assert again.images["a"].tobytes() == fresh.images["a"].tobytes()


def test_render_shot_gives_the_truth_and_the_frames_with_the_cache(
    cache: render_cache.RenderCache,
) -> None:
    prof = profiles.PROFILES["default"]
    rig, geometry = profiles.unit(prof, 0.6, SCALE)
    shot = ShotSpec(ball_speed_mps=40.0, vla_deg=20.0, hla_deg=0.0, launch_us=LAUNCH_US)
    pattern = profiles.pattern(prof, LAUNCH_US, 0.8 * prof.period_us)
    with render_cache.always_render():
        fresh = render_shot(shot, geometry, rig, pattern, seed=1)
    first = render_shot(shot, geometry, rig, pattern, seed=1)
    second = render_shot(shot, geometry, rig, pattern, seed=1)
    assert (cache.counts.renders, cache.counts.hits) == (2, 2)
    assert second.truth is not None and fresh.truth is not None
    assert second.truth.flash_us == fresh.truth.flash_us
    for cam in ("a", "b"):
        assert first.images[cam].tobytes() == fresh.images[cam].tobytes()
        assert second.images[cam].tobytes() == fresh.images[cam].tobytes()


def test_the_result_of_a_pool_task_is_always_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The result of a task that the worker renders: the cancel, the exception or the result
    # of the worker always arrive. An error of the cache does not fail the render.
    rig, scene, flashes = _scene()
    task = camera_tasks(scene, rig, flashes, seed=3, settings=RenderSettings(), electrons=True)[0]
    image = np.zeros((200, 320), np.uint8)
    electrons = np.ones((200, 320), np.float32)
    inners: list[Future] = []

    def submit(pool, t):  # noqa: ANN001, ANN202
        inners.append(Future())
        return inners[-1]

    with render_cache.active(tmp_path / "cache") as cache:
        assert cache is not None
        with monkeypatch.context() as mp:
            mp.setitem(render_cache._ORIGINAL, "submit", submit)
            # The worker task is cancelled.
            out = RenderPool.submit(object(), task)  # type: ignore[arg-type]
            assert inners[-1].cancel()
            assert out.cancelled()
            # The worker gives an exception.
            out = RenderPool.submit(object(), task)  # type: ignore[arg-type]
            inners[-1].set_exception(RuntimeError("worker"))
            with pytest.raises(RuntimeError, match="worker"):
                out.result(timeout=5)
            # The worker gives a result that is not (image, electrons).
            out = RenderPool.submit(object(), task)  # type: ignore[arg-type]
            inners[-1].set_result(None)
            assert isinstance(out.exception(timeout=5), TypeError)
            # The cache cannot save: the result is given all the same.
            mp.setattr(cache, "save", lambda *a: (_ for _ in ()).throw(RuntimeError("disk")))
            out = RenderPool.submit(object(), task)  # type: ignore[arg-type]
            inners[-1].set_result((image, electrons))
            got_image, got_electrons = out.result(timeout=5)
            assert got_image is image and got_electrons is electrons
        assert len(inners) == 4 and not cache.files()


def test_a_session_that_is_written_two_times_uses_the_cache(tmp_path: Path) -> None:
    """``write_job`` and ``write_session`` run in a ``one_blas_thread`` block
    (``flopshot.blasthreads``, a module that the renderer imports). The state of that module
    must not look like changed code to the cache (review of pull request #381)."""
    from flopshot.synth.sets import jobs
    from flopshot.synth.sets.build import write_job

    job = jobs(sets=["full-driver"], profiles=["study"], size="ci", distances=[0.5])[0]
    with render_cache.active(tmp_path / "cache") as cache:
        assert cache is not None
        first = write_job(job, tmp_path / "first")
        renders = cache.counts.renders
        assert renders > 0
        assert (cache.counts.hits, cache.counts.not_kept) == (0, 0)
        assert render_cache.code_is_changed() is None
        second = write_job(job, tmp_path / "second")
        assert (cache.counts.renders, cache.counts.hits) == (renders, renders)
        assert cache.counts.not_kept == 0
    names = sorted(p.name for p in first.folder.rglob("*.png"))
    assert names
    for name in names:
        a = next(first.folder.rglob(name)).read_bytes()
        assert a == next(second.folder.rglob(name)).read_bytes()


# --------------------------------------------------------------------------- the workflows

GITHUB = tiers.REPO / ".github"
#: Complete paths: the check of the paths in test_tiers.py must be able to follow them.
HOST_YML = GITHUB / "workflows" / "host.yml"
HOST_FULL_YML = GITHUB / "workflows" / "host-full.yml"
ACTION = "./.github/actions/render-cache/"


def _action(name: str) -> list[dict]:
    path = GITHUB / "actions" / "render-cache" / name / "action.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))["runs"]["steps"]


def test_the_groups_and_the_join_use_the_same_entry_of_the_cache_of_github() -> None:
    """GitHub gives an entry only for the same path and the same start of the key."""
    (restore,) = (s["with"] for s in _action("restore") if "cache/restore@" in s.get("uses", ""))
    (base,) = (s["with"] for s in _action("join") if "cache/restore@" in s.get("uses", ""))
    (save,) = (s["with"] for s in _action("join") if "cache/save@" in s.get("uses", ""))
    assert restore == base
    assert (save["path"], save["key"]) == (restore["path"], restore["key"])
    prefix = restore["restore-keys"].strip()
    assert "steps.state.outputs.state" in prefix and prefix.endswith("-joined-")
    # Each save has a new key: an entry of the cache cannot be changed.
    assert save["key"] == prefix + "${{ github.run_id }}-${{ github.run_attempt }}"
    for name in ("restore", "upload", "join"):
        assert all("shell" in s for s in _action(name) if "run" in s), name


@pytest.mark.parametrize(
    ("workflow", "groups"),
    [(HOST_YML, ("light", "changed")), (HOST_FULL_YML, ("full",))],
    ids=["host.yml", "host-full.yml"],
)
def test_each_group_of_a_workflow_uses_the_joined_cache(
    workflow: Path, groups: tuple[str, ...]
) -> None:
    jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
    names = set()
    for name in groups:
        steps = jobs[name]["steps"]
        assert "/software/host/.render-cache" in jobs[name]["env"][render_cache.ENV_FOLDER]
        uses = [s.get("uses", "") for s in steps]
        runs = [i for i, s in enumerate(steps) if "uv run pytest" in s.get("run", "")]
        assert len(runs) == 2  # the test files without and with the user interface
        assert uses.index(ACTION + "restore") < runs[0]
        upload = uses.index(ACTION + "upload")
        assert upload > runs[1] and "!cancelled()" in steps[upload]["if"]
        names.add(steps[upload]["with"]["group"])
    assert len(names) == len(groups)
    join = jobs["render-cache"]
    assert set([join["needs"]] if isinstance(join["needs"], str) else join["needs"]) == set(groups)
    assert join["steps"][-1]["uses"] == ACTION + "join"
    # The groups also give their frames when a test failed; a fault of the cache is not a fault
    # of the run; the system is a part of the key.
    assert "!cancelled()" in join["if"] and join["continue-on-error"] is True
    assert {join["runs-on"]} == {jobs[name]["runs-on"] for name in groups}


def test_the_report_of_the_full_run_does_not_download_the_new_frames() -> None:
    text = (GITHUB / "workflows" / "host-full.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["report"]["steps"]
    downloads = [s["with"] for s in steps if "download-artifact@" in s.get("uses", "")]
    assert [d["pattern"] for d in downloads] == ["junit-*"]
