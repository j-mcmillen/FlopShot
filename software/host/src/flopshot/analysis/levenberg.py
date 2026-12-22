"""One loop of the method of Levenberg-Marquardt, for the least-squares fits of the detector, of
the radar and of the fixture solver (issue #375, item 27 of issue #346).

``minimise`` has only the loop: the damping, the accept rule and the stop rules. The caller gives
the problem as three functions:

- ``linearise(p, state)``: the normal equations at the parameters ``p`` (``Normal``) and the cost
  there. The caller builds them (weights, sparse blocks, a numeric Jacobian).
- ``trial(q)``: the cost of the trial parameters ``q`` and the state at ``q`` (what the
  caller needs again: residuals, samples), or None if ``q`` is not permitted.
- ``finished(step)``: the stop test after an accepted step: a reason (a text) or None.

One iteration: ``linearise``, then at most ``Rules.trials`` trials. Each trial solves
``(J^T W J + lam diag(scale)) step = gradient``. A trial that is accepted ends the iteration
and divides ``lam`` by 10; a trial that is not accepted multiplies ``lam`` by 10.

The fits do not have the same rules (``Rules``): the accept rule, the first and the smallest
damping, and what a singular matrix does. This is as it was before there was one loop: a different
rule changes the last digits of a result, and thus the output of the detector. The loop does
the operations of each fit in the same order as its own loop did before (the results are the same
bit for bit). Do not make the rules equal without a new version of the detector and its benchmark.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np

#: The factor of the damping after each trial.
LAM_FACTOR = 10.0


@dataclass(frozen=True, slots=True)
class Rules:
    """The rules of one fit."""

    #: The most iterations, and the most trials of one iteration.
    iterations: int
    trials: int
    #: The first and the smallest damping.
    lam_start: float
    lam_min: float
    #: ``"<="``: a trial with the same cost is accepted. ``"<"``: the cost must decrease.
    accept: Literal["<=", "<"]
    #: A singular matrix: ``"fail"`` and ``"stop"`` end the fit (the reasons ``"singular"`` and
    #: ``"no_decrease"``); ``"damp"`` counts as a trial that is not accepted.
    singular: Literal["fail", "stop", "damp"]
    #: An iteration without an accepted trial: ``"stop"`` ends the fit (reason
    #: ``"no_decrease"``); ``"continue"`` goes to the next iteration.
    no_decrease: Literal["stop", "continue"] = "stop"


@dataclass(frozen=True, slots=True, eq=False)
class Normal:
    """The normal equations at the parameters."""

    #: ``J^T W J`` (n, n) and the right side ``J^T W r`` (n,). The loop does not change them.
    matrix: np.ndarray
    gradient: np.ndarray
    #: The scale of the damping of each parameter: the diagonal of ``matrix`` with a floor.
    scale: np.ndarray
    cost: float


@dataclass(frozen=True, slots=True, eq=False)
class Step[S]:
    """An accepted step."""

    #: The parameters after the step, the step, and the state of the trial.
    p: np.ndarray
    step: np.ndarray
    state: S
    #: The cost before and after the step.
    cost_before: float
    cost: float
    #: The number of the iteration (from 1).
    iteration: int


@dataclass(frozen=True, slots=True, eq=False)
class Minimum[S]:
    """The result of ``minimise``."""

    p: np.ndarray
    #: The state of the last accepted trial (the start state if no trial was accepted).
    state: S
    #: The damping at the end (the first damping of a fit that continues).
    lam: float
    #: The iterations that started.
    iterations: int
    #: ``"limit"`` (the most iterations), ``"no_decrease"``, ``"singular"`` (``Rules.singular``),
    #: or the reason of ``finished``.
    reason: str


def minimise[S](
    p: np.ndarray,
    state: S,
    linearise: Callable[[np.ndarray, S], Normal],
    trial: Callable[[np.ndarray], tuple[float, S] | None],
    finished: Callable[[Step[S]], str | None],
    rules: Rules,
) -> Minimum[S]:
    """Find a minimum of a cost from the start ``p`` with the ``state`` there (module text).

    Two functions can change their parameter array in place: ``trial`` (to move ``q`` into the
    permitted range), and ``linearise`` (to describe the same point in another way, for example
    with the turn in the base rotation and not in ``p``). ``linearise`` gets the state of the
    last accepted trial. The loop does not change the array of the caller."""
    p = np.array(p, dtype=np.float64)
    lam = rules.lam_start
    damped: np.ndarray | None = None
    for iteration in range(1, rules.iterations + 1):
        eq = linearise(p, state)
        if damped is None:
            damped = np.empty_like(eq.matrix)
        accepted: Step[S] | None = None
        for _ in range(rules.trials):
            np.copyto(damped, eq.matrix)
            damped.flat[:: p.size + 1] += lam * eq.scale
            try:
                step = np.linalg.solve(damped, eq.gradient)
            except np.linalg.LinAlgError:
                if rules.singular == "damp":
                    lam *= LAM_FACTOR
                    continue
                reason = "singular" if rules.singular == "fail" else "no_decrease"
                return Minimum(p, state, lam, iteration, reason)
            q = p + step
            got = trial(q)
            # A cost that is not a number is not accepted.
            if got is not None and (
                got[0] <= eq.cost if rules.accept == "<=" else got[0] < eq.cost
            ):
                lam = max(lam / LAM_FACTOR, rules.lam_min)
                accepted = Step(q, step, got[1], eq.cost, got[0], iteration)
                break
            lam *= LAM_FACTOR
        if accepted is None:
            if rules.no_decrease == "stop":
                return Minimum(p, state, lam, iteration, "no_decrease")
            continue
        p, state = accepted.p, accepted.state
        done = finished(accepted)
        if done is not None:
            return Minimum(p, state, lam, iteration, done)
    return Minimum(p, state, lam, rules.iterations, "limit")


__all__ = ["LAM_FACTOR", "Minimum", "Normal", "Rules", "Step", "minimise"]
