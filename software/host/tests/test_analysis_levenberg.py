"""The loop of Levenberg-Marquardt (``flopshot.analysis.levenberg``) and the public interface of
the shading model (issue #375, item 27 of issue #346)."""

from __future__ import annotations

import ast
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pytest

import flopshot
from flopshot.analysis import levenberg, radar
from flopshot.analysis.detect import overlap, shading
from flopshot.analysis.levenberg import Minimum, Normal, Rules, Step, minimise
from flopshot.calibration import fixture_solver

RULES = Rules(iterations=50, trials=10, lam_start=1e-3, lam_min=1e-9, accept="<=", singular="fail")
T = np.linspace(0.0, 2.0, 21)
TRUTH = np.array([3.0, 1.7])


def _fit_exponential(rules: Rules, start: tuple[float, float] = (1.0, 0.2)) -> Minimum:
    """A known problem: the amplitude and the rate of ``a exp(-b t)`` without noise. The state
    is the residuals."""
    obs = TRUTH[0] * np.exp(-TRUTH[1] * T)

    def residuals(p: np.ndarray) -> np.ndarray:
        return obs - p[0] * np.exp(-p[1] * T)

    def linearise(p: np.ndarray, res: np.ndarray) -> Normal:
        e = np.exp(-p[1] * T)
        jac = np.stack([e, -p[0] * T * e], axis=1)
        jtj = jac.T @ jac
        return Normal(jtj, jac.T @ res, np.diag(jtj) + 1e-12, float(res @ res))

    def trial(q: np.ndarray) -> tuple[float, np.ndarray]:
        res = residuals(q)
        return float(res @ res), res

    def finished(s: Step) -> str | None:
        return "converged" if float(np.max(np.abs(s.step))) < 1e-10 else None

    p = np.array(start)
    fit = minimise(p, residuals(p), linearise, trial, finished, rules)
    assert tuple(p) == start  # the array of the caller does not change
    return fit


def test_the_loop_finds_the_minimum_of_a_known_problem() -> None:
    fit = _fit_exponential(RULES)
    assert fit.reason == "converged" and fit.iterations < 20
    assert np.allclose(fit.p, TRUTH, rtol=0, atol=1e-9)
    assert float(np.abs(fit.state).max()) < 1e-9
    assert fit.lam < RULES.lam_start


def test_the_limit_of_the_iterations() -> None:
    fit = _fit_exponential(replace(RULES, iterations=2))
    assert fit.reason == "limit" and fit.iterations == 2
    none = _fit_exponential(replace(RULES, iterations=0))
    assert none.reason == "limit" and none.iterations == 0 and tuple(none.p) == (1.0, 0.2)


def test_two_fits_with_the_damping_of_the_first_are_one_fit() -> None:
    """The overlap fit continues with the damping of the phase before."""
    full = _fit_exponential(replace(RULES, iterations=5))
    first = _fit_exponential(replace(RULES, iterations=2))
    second = _fit_exponential(
        replace(RULES, iterations=3, lam_start=first.lam), tuple(first.p.tolist())
    )
    assert np.array_equal(full.p, second.p) and full.lam == second.lam


class _Script:
    """A problem with one parameter whose costs are given: the matrix is 1, the gradient 1. The
    start cost is 1. It records the damping of each trial (from the step) and the calls."""

    def __init__(self, costs: list[float | None], matrix: float = 1.0, scale: float = 1.0) -> None:
        self.costs = list(costs)
        self.matrix, self.scale = matrix, scale
        self.steps: list[float] = []
        self.linearised = 0
        self.before = 0.0

    def run(self, rules: Rules) -> Minimum:
        def linearise(p: np.ndarray, cost: float) -> Normal:
            self.linearised += 1
            self.before = float(p[0])
            return Normal(
                np.array([[self.matrix]]), np.array([1.0]), np.array([self.scale]), float(cost)
            )

        def trial(q: np.ndarray) -> tuple[float, float] | None:
            self.steps.append(float(q[0]) - self.before)
            cost = self.costs.pop(0)
            return None if cost is None else (cost, cost)

        return minimise(np.zeros(1), 1.0, linearise, trial, lambda _s: None, rules)

    def lams(self) -> list[float]:
        return [1.0 / s - 1.0 for s in self.steps]


SCRIPT_RULES = replace(RULES, iterations=1, trials=3, lam_start=0.1)


def test_the_accept_rule_of_a_trial_with_the_same_cost() -> None:
    equal = _Script([1.0]).run(SCRIPT_RULES)
    assert equal.reason == "limit" and equal.p[0] != 0.0
    script = _Script([1.0, 1.0, 1.0])
    smaller = script.run(replace(SCRIPT_RULES, accept="<"))
    assert smaller.reason == "no_decrease" and smaller.p[0] == 0.0 and len(script.steps) == 3
    assert _Script([1.0, 0.5]).run(replace(SCRIPT_RULES, accept="<")).state == 0.5


@pytest.mark.parametrize("accept", ["<=", "<"])
def test_a_bad_trial_is_not_accepted(accept: str) -> None:
    """A trial that is not permitted, a larger cost, and a cost that is not a number."""
    for bad in (None, 1.5, float("nan"), float("inf")):
        script = _Script([bad, 0.5])
        fit = script.run(replace(SCRIPT_RULES, accept=accept))
        assert fit.state == 0.5 and len(script.steps) == 2


def test_the_damping_schedule() -> None:
    script = _Script([2.0, None, 0.5, 0.4, 0.3])
    fit = script.run(replace(SCRIPT_RULES, iterations=3, lam_min=0.5))
    # x 10 after each trial that is not accepted, / 10 after an accepted trial, not below lam_min.
    assert script.lams() == pytest.approx([0.1, 1.0, 10.0, 1.0, 0.5])
    assert fit.lam == 0.5 and fit.state == 0.3 and script.linearised == 3


def test_an_iteration_without_an_accepted_trial() -> None:
    script = _Script([2.0, 2.0, 2.0])
    stop = script.run(replace(SCRIPT_RULES, iterations=4))
    assert (stop.reason, stop.iterations, script.linearised) == ("no_decrease", 1, 1)
    assert stop.state == 1.0 and stop.lam == pytest.approx(100.0)
    # The fixture solver: one trial for each iteration, and the fit goes on.
    script = _Script([2.0, 2.0, 0.5])
    go_on = script.run(replace(SCRIPT_RULES, iterations=3, trials=1, no_decrease="continue"))
    assert (go_on.reason, go_on.iterations, script.linearised) == ("limit", 3, 3)
    assert go_on.state == 0.5 and script.lams() == pytest.approx([0.1, 1.0, 10.0])


def test_a_singular_matrix() -> None:
    """The matrix 0 with the scale 0 is singular for each damping."""
    results = {}
    for singular in ("fail", "stop", "damp"):
        script = _Script([], matrix=0.0, scale=0.0)
        results[singular] = script.run(replace(SCRIPT_RULES, iterations=4, singular=singular))
        assert script.steps == [] and script.linearised == 1
        assert results[singular].p[0] == 0.0 and results[singular].iterations == 1
    assert results["fail"].reason == "singular"
    assert results["stop"].reason == results["damp"].reason == "no_decrease"
    # Only "damp" tries again, with more damping.
    assert results["stop"].lam == 0.1 and results["damp"].lam == pytest.approx(100.0)
    # "stop" ends also a fit that goes on after an iteration without an accepted trial.
    script = _Script([], matrix=0.0, scale=0.0)
    end = script.run(replace(SCRIPT_RULES, iterations=4, singular="stop", no_decrease="continue"))
    assert script.linearised == 1 and end.reason == "no_decrease"


def test_the_callbacks_can_change_their_parameters_in_place() -> None:
    """``linearise`` moves the parameter into a base value (as the turn of the fixture solver);
    ``trial`` moves it into the permitted range (as the radar fit)."""
    base = [0.0]
    target = 5.0

    def linearise(p: np.ndarray, _state: None) -> Normal:
        base[0] += float(p[0])
        p[0] = 0.0
        res = target - base[0]
        return Normal(np.eye(1), np.array([res]), np.ones(1), res * res)

    def trial(q: np.ndarray) -> tuple[float, None]:
        q[0] = min(float(q[0]), 2.0)
        return (target - base[0] - float(q[0])) ** 2, None

    fit = minimise(np.zeros(1), None, linearise, trial, lambda _s: None, replace(RULES, trials=1))
    assert base[0] + float(fit.p[0]) == pytest.approx(target, abs=1e-12)


# ---------------------------------------------------------------- the rules of each fit

# A CHANGE OF A VALUE BELOW IS A CHANGE OF THE RESULTS. A different rule changes the last bits of
# the results of its fit, also when all the other tests pass. For the three fits of the detector
# (step 6a, and the two stages of step 12) it needs a new version of the detector and the results
# of the benchmark before and after the change (vision-design.md). Thus the values are written
# here as numbers, and not read from the modules: a person must change this test on purpose.
RULES_OF_THE_FITS = {
    "step 6a (shading.refine_circle)": (
        shading._RULES,
        {
            "iterations": 25,
            "trials": 10,
            "lam_start": 1e-3,
            "lam_min": 1e-9,
            "accept": "<=",
            "singular": "fail",
            "no_decrease": "stop",
        },
    ),
    "step 12, stage 1 (overlap._outline_start)": (
        overlap._OUTLINE_RULES,
        {
            "iterations": 25,
            "trials": 8,
            "lam_start": 1e-2,
            "lam_min": 1e-9,
            "accept": "<=",
            "singular": "stop",
            "no_decrease": "stop",
        },
    ),
    # The two phases of stage 2: 30 iterations x 10 trials, then 4 iterations x 10 trials.
    "step 12, stage 2, first phase (overlap._shading_fit)": (
        overlap._shading_rules(overlap.ITERATIONS, overlap._SHADING_LAM_START),
        {
            "iterations": 30,
            "trials": 10,
            "lam_start": 1e-3,
            "lam_min": 1e-9,
            "accept": "<=",
            "singular": "fail",
            "no_decrease": "stop",
        },
    ),
    "step 12, stage 2, second phase (overlap._shading_fit)": (
        overlap._shading_rules(overlap.FINE_ITERATIONS, overlap._SHADING_LAM_START),
        {
            "iterations": 4,
            "trials": 10,
            "lam_start": 1e-3,
            "lam_min": 1e-9,
            "accept": "<=",
            "singular": "fail",
            "no_decrease": "stop",
        },
    ),
    "radar (radar._levenberg)": (
        radar._RULES,
        {
            "iterations": 100,
            "trials": 12,
            "lam_start": 1e-3,
            "lam_min": 1e-12,
            "accept": "<",
            "singular": "damp",
            "no_decrease": "stop",
        },
    ),
    "pose (fixture_solver._fit_pose)": (
        fixture_solver._POSE_RULES,
        {
            "iterations": 30,
            "trials": 1,
            "lam_start": 1e-4,
            "lam_min": 1e-9,
            "accept": "<=",
            "singular": "stop",
            "no_decrease": "continue",
        },
    ),
}


@pytest.mark.parametrize("fit", RULES_OF_THE_FITS)
def test_the_rules_of_each_fit_do_not_change(fit: str) -> None:
    """Each field, also a field with a default value. Read the comment of
    ``RULES_OF_THE_FITS`` before you change a value."""
    rules, expected = RULES_OF_THE_FITS[fit]
    assert asdict(rules) == expected


def test_the_factor_of_the_damping_does_not_change() -> None:
    """All the fits use it (see the comment of ``RULES_OF_THE_FITS``)."""
    assert levenberg.LAM_FACTOR == 10.0


def test_step_12_gives_the_rules_of_its_phases_to_the_loop(monkeypatch) -> None:
    """The iterations and the first damping of ``overlap`` are not in a constant ``Rules``: the
    rules that the loop gets in a fit of two spheres. (The comment of ``RULES_OF_THE_FITS``.)"""
    seen = []

    def spy(p, state, linearise, trial, finished, rules):
        seen.append(rules)
        return minimise(p, state, linearise, trial, finished, rules)

    monkeypatch.setattr(overlap, "minimise", spy)
    y, x = np.mgrid[0:120, 0:160].astype(np.float64)
    image = np.full(x.shape, 5.0)
    circles = [(60.0, 60.0, 25.0), (95.0, 60.0, 25.0)]
    for cx, cy, r in circles:
        depth = np.sqrt(np.maximum(1.0 - ((x - cx) ** 2 + (y - cy) ** 2) / r**2, 0.0))
        image = np.maximum(image, 5.0 + 150.0 * depth)
    image = np.rint(image).astype(np.uint8)
    fit = overlap.fit_overlap(image, image > 20, r_min=20.0, r_max=30.0, n_max=2)
    assert fit is not None and len(fit.balls) == 2
    # Stage 1 (its rules are in the table above), then the two phases of stage 2.
    stage_1 = [r for r in seen if r.trials == 8]
    assert stage_1 and seen[: len(stage_1)] == stage_1
    phases = [
        (r.iterations, r.trials, r.lam_start, r.lam_min, r.accept, r.singular, r.no_decrease)
        for r in seen[len(stage_1) :]
    ]
    assert phases == [
        (30, 10, 1e-3, 1e-9, "<=", "fail", "stop"),
        (4, 10, 1e-3, 1e-9, "<=", "fail", "stop"),
    ]


# ---------------------------------------------------------------- the public interface


def _private_names(path: Path, module: str) -> list[str]:
    """The private names (they start with ``_``) of ``module`` that the source file uses: in an
    import, or as an attribute of a name that the file binds to the module."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package, _, leaf = module.rpartition(".")
    aliases = set()
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = node.module or ""
            if source == package or (node.level and not source):
                aliases |= {a.asname or a.name for a in node.names if a.name == leaf}
            if source == module or (node.level and source == leaf):
                found += [a.name for a in node.names if a.name.startswith("_")]
        elif isinstance(node, ast.Import):
            aliases |= {a.asname or a.name for a in node.names if a.name == module}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr.startswith("_")
            and not node.attr.startswith("__")
            and ast.unparse(node.value) in aliases
        ):
            found.append(node.attr)
    return found


def test_no_module_uses_a_private_name_of_the_shading_model() -> None:
    src = Path(flopshot.__file__).parent
    module = "flopshot.analysis.detect.shading"
    detect = src / "analysis" / "detect"
    assert "shading" in (detect / "overlap.py").read_text(encoding="utf-8")
    for path in sorted(src.rglob("*.py")):
        if path != detect / "shading.py":
            assert _private_names(path, module) == [], path.relative_to(src)


@pytest.mark.parametrize(
    "text",
    [
        "from flopshot.analysis.detect import shading\nx = shading._Lens",
        "from flopshot.analysis.detect import shading as sh\ndef f(a: sh._Lens): ...",
        "from flopshot.analysis.detect.shading import HUBER_DN, _robust as weights",
        "import flopshot.analysis.detect.shading\nflopshot.analysis.detect.shading._x()",
        "from . import shading\nshading._x()",
        "from .shading import _x",
    ],
)
def test_the_scan_finds_a_private_name(tmp_path: Path, text: str) -> None:
    file = tmp_path / "module.py"
    file.write_text(text, encoding="utf-8")
    assert len(_private_names(file, "flopshot.analysis.detect.shading")) == 1
