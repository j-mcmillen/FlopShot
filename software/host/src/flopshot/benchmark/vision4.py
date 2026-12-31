"""The benchmark of Vision 4: the ball speed and the two launch angles of full swings (task V4-T7,
issue #89; vision-plan.md section 5, Vision 4; vision-design.md section 12.5.2).

This module has no input or output of images and no analysis. It has:

- the plan: the sets, the profiles, the distances and the two parts of the run (``PARTS``:
  ``ci``, the small fixed part of each pull request; ``full``, the full run);
- ``Shot``: one row for each shot, with the three values against the truth (made from the
  rows of ``flopshot.benchmark.compare``), and the CSV file of these rows;
- the tables of the error report (by set, by ball speed, by tee position, by cause, the scene
  sets, the time of a shot);
- the check of the targets (``check``) and the Markdown report (``markdown``).

The comparison with the truth is here and in ``compare``, never in the analysis.

Two readings of "inside the targets" (vision-design.md section 12.5.2):

- reading (a): the result comes from the two cameras and the three errors are less than the
  limits, whatever the status;
- reading (b): reading (a), and the three values have the status ``measured``. This is the
  rule of the targets of the benchmark (shot record format, sections 12.4 and 12.8: only a
  ``measured`` value from the two cameras counts). The "Complete when" uses reading (b).
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

from flopshot.benchmark.compare import RecordOutcome, ShotRow, stats
from flopshot.benchmark.interface import (
    cameras_used,
    flag_names,
    two_cameras,
)
from flopshot.benchmark.report import LIMIT_TEXT
from flopshot.benchmark.sessionrun import write_text_atomic
from flopshot.benchmark.targets import TARGETS, Target

#: The three values of Vision 4.
KEYS: tuple[str, ...] = ("ball_speed_mps", "vla_deg", "hla_deg")
KEY_NAMES: dict[str, str] = {"ball_speed_mps": "speed", "vla_deg": "VLA", "hla_deg": "HLA"}
#: The names of the values in the text of a shot without one of them (``Shot.cause``).
ABSENT_NAMES: dict[str, str] = KEY_NAMES | {"ball_speed_mps": "ball speed"}
#: The profiles of the run: the decided camera arrangement with the two flash patterns that stay
#: open (owner decision of 12 December 2026, issue #190).
PROFILES: tuple[str, ...] = ("study", "study-7")
#: vision-plan.md section 5, Vision 4: "at 0.5 m and at 0.7 m".
DISTANCES_M: tuple[float, ...] = (0.5, 0.7)
#: The sets of full swings of the "Complete when" (vision-plan.md section 4.8.1: the sets of
#: full swings without other objects; ``tee-offset`` is full swings with the ball away from the
#: reference point).
MILESTONE_SETS: tuple[str, ...] = (
    "full-driver",
    "full-woods",
    "full-hybrids",
    "full-irons",
    "full-wedges",
    "tee-offset",
)
#: The difficult sets that name V4-T7 in vision-plan.md section 4.8.1. The report gives their
#: results; they are not in the "Complete when".
DIFFICULT_SETS: tuple[str, ...] = ("difficult-glare", "difficult-round", "difficult-out")
#: The scene sets: the sets with the objects of a real swing in the images (issue #416). The
#: report gives their results in its own section. They are not in the "Complete when" and only
#: rule 0 of the check counts them.
SCENE_SETS: tuple[str, ...] = ("full-scene", "club-cover", "two-images")
#: The profiles of each set that does not use ``PROFILES`` (``profiles_of``). Only a scene set
#: can be here: the rules of the sets of full swings are for ``PROFILES``.
SET_PROFILES: dict[str, tuple[str, ...]] = {"full-scene": ("measured",)}
#: The "measured" limit of the standard uncertainty of each value, vision-design.md section 10.2
#: (``relative``: a part of the value). The report uses it only to name a cause.
MEASURED_SIGMA: dict[str, tuple[float, bool]] = {
    "ball_speed_mps": (0.005, True),
    "vla_deg": (0.25, False),
    "hla_deg": (0.25, False),
}
#: The group of all the milestone sets of one profile and one distance.
ALL_FULL = "all full swings"


@dataclass(frozen=True, slots=True)
class Part:
    """A part of the run: the sets and the number of shots of each set (None: all the shots of
    the ``full`` size of the set)."""

    name: str
    sets: tuple[str, ...]
    count: int | None
    text: str


PARTS: dict[str, Part] = {
    "ci": Part(
        "ci",
        MILESTONE_SETS + SCENE_SETS,
        2,
        "The small fixed part of each pull request: the first 2 shots of each set of full "
        "swings and of each set with the objects of a real swing, full size.",
    ),
    "full": Part(
        "full",
        MILESTONE_SETS + DIFFICULT_SETS + SCENE_SETS,
        None,
        "The full run: all the shots of the sets of full swings, of the difficult sets and of "
        "the sets with the objects of a real swing, full size.",
    ),
}

#: The check of the ``ci`` part, rule 3: the number of shots of the sets of full swings of the
#: ``ci`` part (48 shots; the scene sets are not in this count) with the three values
#: ``measured`` and inside the limits (reading (b)) must be this number or more. It is the
#: present count (48 of 48, analysis 0.5.0, settings 0.8.0, issue #231; before: 30 of 48 with
#: analysis 0.4.0) less a margin of 4. The margin is a choice, not a measured difference: the
#: shots are fixed, and no difference between platforms was measured (vision-design.md section
#: 12.5.2). Increase it when the analysis gives more ``measured`` values.
CI_MEASURED_MIN = 44
#: The check of the ``full`` part, rule 3 (issue #231). Only for a file with the reasons of the
#: associate step (``REASONS_COLUMN``): a file of an analysis before 0.19.0, for example the
#: committed report. The flight fit (issue #627) has no rival flash numbers. In
#: each cell of the sets of full swings at one of these distances, the count of the flashes at
#: rest (``Shot.count_cause``) is the cause of a failed shot in ``COUNT_CAUSE_MAX_PER_100`` of 100 shots or fewer. Issue #231
#: names the distance 0.5 m only.
COUNT_CAUSE_DISTANCES_M: tuple[float, ...] = (0.5,)
COUNT_CAUSE_MAX_PER_100 = 2
#: The check of the ``full`` part, rule 4 (issue #241): in each cell of the sets of full swings
#: at one of these distances, the causes ``radius_contradiction`` and ``few_ball_images``
#: together (``Shot.image_cause``) are the cause of a failed shot in
#: ``IMAGE_CAUSE_MAX_PER_100`` of 100 shots or fewer. Issue #241 names the distance 0.7 m.
IMAGE_CAUSE_DISTANCES_M: tuple[float, ...] = (0.7,)
IMAGE_CAUSE_MAX_PER_100 = 2
#: Only in a file of an analysis before 0.19.0 (issue #627).
RADIUS_CONTRADICTION = "radius_contradiction"
#: The name of the cause, and the reasons of the associate step of an analysis before 0.19.0.
FEW_BALL_IMAGES = "few_ball_images"
RIVAL = "rival"
UNUSED_ON_PATH = "unused-on-path"
LAUNCH_AT_FLASH = "launch-at-flash"
#: The column of ``shots.csv`` with the reasons of the associate step (added for issue #231) and,
#: from analysis 0.11.0, the reason ``spacing`` of the fit (issue #415). A run with the analysis
#: 0.19.0 or later does not write it.
REASONS_COLUMN = "ambiguous_reasons"
#: The column of ``shots.csv`` with the time of the analysis of the shot (added for issue #416).
TIME_COLUMN = "analysis_ms"
#: The check of the uncertainty of the ``measured`` ball speeds (``Shot.speed_z``): a value
#: with |error / uncertainty| more than this is counted (an honest uncertainty gives about 3 of
#: 1000 for a normal error).
SPEED_Z_LIMIT = 3.0
#: The live budget: the shot data less than 2 s after the impact (vision-plan.md section 5,
#: Vision 5). The table of the times counts the shots whose analysis alone is above it. It is
#: not a rule of the check.
TIME_BUDGET_MS = 2000


def profiles_of(set_name: str) -> tuple[str, ...]:
    """The profiles of a set in the run: its entry of ``SET_PROFILES``, else ``PROFILES``."""
    return SET_PROFILES.get(set_name, PROFILES)


def profile_order(names: Iterable[str]) -> list[str]:
    """Each profile of ``names`` one time: first those of ``PROFILES`` in their order, then the
    other profiles by name (the order of the run and of the report)."""
    return sorted(set(names), key=_profile_key)


def _profile_key(profile: str) -> tuple[int, str]:
    return (PROFILES.index(profile) if profile in PROFILES else len(PROFILES), profile)


# ---------------------------------------------------------------- one shot


@dataclass(frozen=True, slots=True)
class Value:
    """One value of one shot against the truth. ``error``: percent for the ball speed, degrees
    for the angles (the unit of the target)."""

    truth: float | None = None
    value: float | None = None
    uncertainty: float | None = None
    status: str = "none"
    error: float | None = None


@dataclass(frozen=True, slots=True)
class Shot:
    """One shot of the run with the three values (see the module text for the readings)."""

    profile: str
    distance_m: float
    set_name: str
    session: str
    record: int
    club: str
    seed: int
    tee_x_m: float | None
    tee_y_m: float | None
    cameras: str
    two_cameras: bool
    result: str
    flags: str
    causes: str
    analysis_error: str
    values: Mapping[str, Value] = field(default_factory=dict)
    #: The reasons of an analysis before 0.19.0 why the flash numbers or the flash spacing can be
    #: wrong, with a space between them; "" if there is none. ``None``: the file has no column
    #: ``ambiguous_reasons`` (a run with the flight fit, or a file of before issue #231).
    reasons: str | None = None
    #: The time of the analysis of the shot (``BenchmarkRun.durations_ms``), in milliseconds.
    #: ``None``: not known (a file ``shots.csv`` of before issue #416 has no column
    #: ``analysis_ms``).
    analysis_ms: int | None = None

    def value(self, key: str) -> Value:
        return self.values.get(key) or Value()

    @property
    def ball_speed(self) -> float | None:
        return self.value("ball_speed_mps").truth

    def inside_a(self, key: str) -> bool:
        """Two cameras and the error less than the limit, whatever the status."""
        e = self.value(key).error
        return self.two_cameras and e is not None and abs(e) < TARGETS[key].limit

    def inside_b(self, key: str) -> bool:
        """Reading (a) and the status ``measured`` (the rule of the targets)."""
        return self.inside_a(key) and self.value(key).status == "measured"

    def measured_outside(self, key: str) -> bool:
        """A ``measured`` value from the two cameras outside its limit: its uncertainty is
        wrong, a fault that one shot can show."""
        v = self.value(key)
        return (
            self.two_cameras
            and v.status == "measured"
            and v.error is not None
            and abs(v.error) >= TARGETS[key].limit
        )

    @property
    def speed_z(self) -> float | None:
        """Error / uncertainty of a ``measured`` ball speed from the two cameras (value minus
        truth, divided by the uncertainty, both in m/s); None for another value. A check of
        the uncertainty that does not need a limit (review of pull request #236, F1)."""
        v = self.value("ball_speed_mps")
        if not (self.two_cameras and v.status == "measured"):
            return None
        if v.value is None or v.truth is None or not v.uncertainty or v.uncertainty <= 0.0:
            return None
        return (v.value - v.truth) / v.uncertainty

    @property
    def all_a(self) -> bool:
        return all(self.inside_a(k) for k in KEYS)

    @property
    def all_b(self) -> bool:
        return all(self.inside_b(k) for k in KEYS)

    def sigma_names(self) -> str:
        """``sigma_<value>`` for each ``estimated`` value whose uncertainty is more than the
        "measured" limit of vision-design.md section 10.2 (a cause that is not a flag)."""
        out = []
        for k in KEYS:
            v = self.value(k)
            if v.status != "estimated" or v.uncertainty is None or v.value is None:
                continue
            limit, relative = MEASURED_SIGMA[k]
            if v.uncertainty > (limit * abs(v.value) if relative else limit):
                out.append(f"sigma_{KEY_NAMES[k]}")
        return " ".join(out)

    @property
    def source(self) -> str:
        """``two cameras``, ``one camera`` or ``no result``. "No result": an analysis error,
        the result ``failed``, or no value of the three. ``cameras_used`` alone is not enough:
        a ``failed`` result can name a camera and have no values."""
        if self.two_cameras:
            return "two cameras"
        if (
            self.analysis_error
            or not self.cameras
            or self.result == "failed"
            or all(self.value(k).value is None for k in KEYS)
        ):
            return "no result"
        return "one camera"

    def cause(self) -> str:
        """Why the shot is not inside by reading (b) ("" if it is). For a shot of the two
        cameras with a value that is not there, the text names each such value and gives the
        causes of the result, for example ``no ball speed: spacing_ambiguous`` (issue #415)."""
        if self.all_b:
            return ""
        if self.analysis_error:
            return "analysis error"
        if not self.two_cameras:
            return self.source
        ball = " ".join(n for n in self.causes.split() if not club_cause(n))
        if self.all_a:
            # The causes limit the status; a flag can only lower the confidence (for example
            # movement_not_known). The flags only when the result gives no causes.
            names = " ".join(dict.fromkeys((ball + " " + self.sigma_names()).split()))
            names = names or " ".join(dict.fromkeys(self.flags.split()))
            return f"estimated: {names}" if names else "estimated, no cause given"
        absent = [ABSENT_NAMES[k] for k in KEYS if self.value(k).value is None]
        if absent:
            text = "no value" if len(absent) == len(KEYS) else f"no {', '.join(absent)}"
            return f"{text}: {ball}" if ball else text
        return "outside the limit"

    def reason_class(self) -> str:
        """The class of a shot of the two cameras that is not inside by reading (b) and has
        the cause ``few_ball_images`` (the flash numbers are not certain and this limits the
        status of the ball speed, the VLA or the HLA); "" for each other shot. The classes
        (owner decision of 13 December 2026, issue #231), the first that applies:

        - ``"not known"``: the file has no reasons (``reasons`` is None).
        - ``"unused-on-path"``: the reasons contain ``unused-on-path`` (a detection on the
          path that no flash explains: a cause of the detector, issue #100), also together
          with ``rival`` or ``launch-at-flash``.
        - ``"launch-at-flash"``: the reasons contain ``launch-at-flash``, also together with
          ``rival`` (the rule of the rival assignments does not apply; the shot stays
          ``estimated``).
        - ``"rival"``: ``rival`` is the only reason. Only this class is "the flash count is
          a cause" (``count_cause``).
        - ``"other"``: each other set of reasons (for example ``no-line``, ``search-limit``,
          or no reason).

        The reason ``spacing`` (issue #415, analysis 0.11.0) is not from the associate step: the
        fit gives it. It is not removed here. Thus ``rival spacing`` is in the class "other",
        not in ``rival``, and rule 3 of the check does not count such a shot. If it must count
        is a decision of the owner."""
        if self.all_b or not self.two_cameras or FEW_BALL_IMAGES not in self.causes.split():
            return ""
        if self.reasons is None:
            return "not known"
        reasons = set(self.reasons.split())
        if UNUSED_ON_PATH in reasons:
            return UNUSED_ON_PATH
        if LAUNCH_AT_FLASH in reasons:
            return LAUNCH_AT_FLASH
        if reasons == {RIVAL}:
            return RIVAL
        return "other"

    @property
    def count_cause(self) -> bool:
        """The count of the flashes at rest is the cause that the shot is not inside by
        reading (b) (the "Complete when" of issue #231): ``reason_class`` is ``"rival"``."""
        return self.reason_class() == RIVAL

    def image_causes(self) -> tuple[str, ...]:
        """The causes of issue #241 of the shot: ``radius_contradiction`` and
        ``few_ball_images``, if the shot is from the two cameras, is not inside by reading (b)
        and has the cause for the ball speed, the VLA or the HLA. Empty for each other shot. A
        shot of one camera is not in the count (it fails by ``one_camera`` in each case, as in
        rule 3), and a shot with no values (a fit that is rejected) has no cause of the three
        values: rule 2 counts it."""
        if self.all_b or not self.two_cameras:
            return ()
        mine = self.causes.split()
        return tuple(n for n in (RADIUS_CONTRADICTION, FEW_BALL_IMAGES) if n in mine)

    @property
    def image_cause(self) -> bool:
        """``radius_contradiction`` or ``few_ball_images`` is a cause that the shot is not inside
        by reading (b) (the "Complete when" of issue #241)."""
        return bool(self.image_causes())


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def club_cause(name: str) -> bool:
    """A cause that only the club speed has (``quality.club_cause_name``: ``few_club_images``
    and ``club_<reason>``). The other names of the club causes are also names of ball causes;
    ``cause_names`` removes them by their keys."""
    return name == "few_club_images" or name.startswith("club_")


def cause_names(result: Any) -> str:
    """The names of the rules that limited the status of the ball speed, the VLA or the HLA
    (``quality.causes`` with one of these keys; the causes of the club speed and of the spin
    are not here)."""
    causes = getattr(getattr(result, "quality", None), "causes", None) or ()
    return " ".join(
        dict.fromkeys(
            str(getattr(c, "name", ""))
            for c in causes
            if c and set(getattr(c, "keys", None) or KEYS) & set(KEYS)
        )
    )


def shot_of(
    outcome: RecordOutcome,
    rows: Sequence[ShotRow],
    *,
    profile: str,
    set_name: str,
    seed: int,
    analysis_ms: int | None = None,
) -> Shot:
    """One ``Shot`` from the outcome of a record and its rows of ``compare.compare_record``.
    ``set_name``: the name of the set in ``flopshot.synth.sets`` (the set name of the session
    has the profile at the end, for example ``full-driver-study``). ``analysis_ms``: the time of
    the analysis of the record (``BenchmarkRun.durations_ms``), if it is known."""
    result = outcome.result
    mine = {r.key: r for r in rows if r.session == outcome.session and r.record == outcome.record}
    values = {}
    for key in KEYS:
        r = mine.get(key)
        if r is None:
            values[key] = Value()
            continue
        values[key] = Value(r.truth, r.value, r.uncertainty, r.status, r.target_error)
    rest = (outcome.truth.get("ball_at_rest") or {}).get("position_fixture_m") or ()
    tee_x = _num(rest[0]) if len(rest) >= 2 else None
    tee_y = _num(rest[1]) if len(rest) >= 2 else None
    return Shot(
        profile=profile,
        distance_m=float(outcome.distance_m or 0.0),
        set_name=set_name,
        session=outcome.session,
        record=outcome.record,
        club=outcome.club_group,
        seed=seed,
        tee_x_m=tee_x,
        tee_y_m=tee_y,
        cameras="" if result is None else "+".join(cameras_used(result)),
        two_cameras=result is not None and two_cameras(result),
        result=str(getattr(getattr(result, "quality", None), "result", "") or ""),
        flags="" if result is None else " ".join(flag_names(result)),
        causes="" if result is None else cause_names(result),
        analysis_error=outcome.error or "",
        values=values,
        analysis_ms=analysis_ms,
    )


# ---------------------------------------------------------------- the CSV file of the shots

_BASE = (
    "profile",
    "distance_m",
    "set",
    "session",
    "record",
    "club",
    "session_seed",
    "tee_x_m",
    "tee_y_m",
    "cameras_used",
    "two_cameras",
    "result",
    "flags",
    "causes",
    "analysis_error",
)
_VALUE = ("truth", "value", "uncertainty", "status", "error")
#: The columns of ``shots.csv``. New columns come at the end (``ambiguous_reasons`` for issue
#: #231, then ``analysis_ms`` for issue #416): the columns of a file of before have the same
#: places.
SHOT_COLUMNS: tuple[str, ...] = (
    *_BASE,
    *(f"{k}_{f}" for k in KEYS for f in _VALUE),
    "inside_a",
    "inside_b",
    REASONS_COLUMN,
    TIME_COLUMN,
)


def _f(v: float | None, digits: int = 7) -> str:
    if v is None:
        return ""
    text = f"{v:.{digits}g}"
    return "0" if text == "-0" else text


def _yes(v: bool) -> str:
    return "yes" if v else "no"


def shot_csv_row(s: Shot) -> list[str]:
    row = [
        s.profile,
        f"{s.distance_m:.2f}",
        s.set_name,
        s.session,
        str(s.record),
        s.club,
        str(s.seed),
        _f(s.tee_x_m, 5),
        _f(s.tee_y_m, 5),
        s.cameras,
        _yes(s.two_cameras),
        s.result,
        s.flags,
        s.causes,
        s.analysis_error,
    ]
    for k in KEYS:
        v = s.value(k)
        row += [_f(v.truth), _f(v.value), _f(v.uncertainty, 4), v.status, _f(v.error)]
    ms = "" if s.analysis_ms is None else str(s.analysis_ms)
    return [*row, _yes(s.all_a), _yes(s.all_b), s.reasons or "", ms]


def shots_csv(shots: Iterable[Shot]) -> str:
    """The text of ``shots.csv``. If no shot has its reasons (``Shot.reasons`` is None for
    each shot: the shots come from a file of before issue #231), the text has no column
    ``ambiguous_reasons``, as that file: an empty column would tell "no reason". In the same
    way, the text has no column ``analysis_ms`` if no shot has its time (a file of before issue
    #416). An empty field ``analysis_ms`` is a time that is not known."""
    shots = list(shots)
    absent = set()
    if shots and all(s.reasons is None for s in shots):
        absent.add(REASONS_COLUMN)
    if shots and all(s.analysis_ms is None for s in shots):
        absent.add(TIME_COLUMN)
    keep = [i for i, name in enumerate(SHOT_COLUMNS) if name not in absent]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([SHOT_COLUMNS[i] for i in keep])
    for s in shots:
        row = shot_csv_row(s)
        w.writerow([row[i] for i in keep])
    return buf.getvalue()


def read_shots_csv(text: str) -> list[Shot]:
    """The shots of a file of ``shots_csv`` (the report can be made again from the file). A
    file of before issue #231 has no column ``ambiguous_reasons``: its shots have ``reasons``
    None (not known). A file of before issue #416 has no column ``analysis_ms``: its shots have
    ``analysis_ms`` None (not known).

    If the header has one of these columns, each row must have the field: a row that is shorter
    than the header raises ``ValueError``. Without this rule, the reasons of such a row would be
    "not known" in a file that has the column, and ``shots_csv`` would write them again as
    "no reason"."""
    out = []
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        for name in (REASONS_COLUMN, TIME_COLUMN):
            if name in row and row[name] is None:
                raise ValueError(
                    f"shots.csv line {reader.line_num}: the row is shorter than the header (no "
                    f"field {name})"
                )
        values = {
            k: Value(
                _num(row[f"{k}_truth"] or None),
                _num(row[f"{k}_value"] or None),
                _num(row[f"{k}_uncertainty"] or None),
                row[f"{k}_status"] or "none",
                _num(row[f"{k}_error"] or None),
            )
            for k in KEYS
        }
        out.append(
            Shot(
                profile=row["profile"],
                distance_m=float(row["distance_m"]),
                set_name=row["set"],
                session=row["session"],
                record=int(row["record"]),
                club=row["club"],
                seed=int(row["session_seed"]),
                tee_x_m=_num(row["tee_x_m"] or None),
                tee_y_m=_num(row["tee_y_m"] or None),
                cameras=row["cameras_used"],
                two_cameras=row["two_cameras"] == "yes",
                result=row["result"],
                flags=row["flags"],
                causes=row["causes"],
                analysis_error=row["analysis_error"],
                values=values,
                reasons=row.get(REASONS_COLUMN),
                analysis_ms=int(row[TIME_COLUMN]) if row.get(TIME_COLUMN) else None,
            )
        )
    return out


def sort_key(s: Shot) -> tuple[Any, ...]:
    order = {n: i for i, n in enumerate(MILESTONE_SETS + DIFFICULT_SETS + SCENE_SETS)}
    return (*_profile_key(s.profile), s.distance_m, order.get(s.set_name, 99), s.set_name, s.record)


# ---------------------------------------------------------------- tables


def cells(shots: Sequence[Shot]) -> list[tuple[str, float]]:
    """The (profile, distance) of the shots, in the order of the report."""
    seen = sorted({(s.profile, s.distance_m) for s in shots}, key=lambda c: sort_key_cell(c))
    return seen


def sort_key_cell(c: tuple[str, float]) -> tuple[Any, ...]:
    return (*_profile_key(c[0]), c[1])


def set_names(shots: Sequence[Shot]) -> list[str]:
    order = list(MILESTONE_SETS + DIFFICULT_SETS + SCENE_SETS)
    names = {s.set_name for s in shots}
    return [n for n in order if n in names] + sorted(names - set(order))


@dataclass(frozen=True, slots=True)
class CellRow:
    """The result of one set (or of ``ALL_FULL``) at one profile and one distance."""

    profile: str
    distance_m: float
    group: str
    shots: int
    two_cameras: int
    one_camera: int
    no_result: int
    inside_a: int
    inside_b: int
    inside_b_key: dict[str, int]
    measured_outside: int
    required: int
    #: The ``measured`` ball speeds from the two cameras: their number, the RMS of error /
    #: uncertainty (None without one) and the number with |error / uncertainty| more than 3.
    speed_z_n: int = 0
    speed_z_rms: float | None = None
    speed_z_above_3: int = 0

    @property
    def verdict_a(self) -> str:
        return verdict(self.inside_a, self.required, self.shots)

    @property
    def verdict_b(self) -> str:
        return verdict(self.inside_b, self.required, self.shots)

    @property
    def milestone(self) -> bool:
        return self.group in MILESTONE_SETS or self.group == ALL_FULL


def verdict(n: int, required: int, shots: int) -> str:
    if shots == 0:
        return "no shots"
    return "pass" if n >= required else "fail"


def required_of(shots: int) -> int:
    """The shots that must be inside, of ``shots``: the rule "95 of 100" of the targets."""
    return Target("ball_speed_mps", 1.0, "percent", "").required(shots)


def cell_row(profile: str, distance: float, group: str, shots: Sequence[Shot]) -> CellRow:
    z = [s.speed_z for s in shots if s.speed_z is not None]
    return CellRow(
        profile=profile,
        distance_m=distance,
        group=group,
        shots=len(shots),
        two_cameras=sum(1 for s in shots if s.two_cameras),
        one_camera=sum(1 for s in shots if s.source == "one camera"),
        no_result=sum(1 for s in shots if s.source == "no result"),
        inside_a=sum(1 for s in shots if s.all_a),
        inside_b=sum(1 for s in shots if s.all_b),
        inside_b_key={k: sum(1 for s in shots if s.inside_b(k)) for k in KEYS},
        measured_outside=sum(1 for s in shots if any(s.measured_outside(k) for k in KEYS)),
        required=required_of(len(shots)),
        speed_z_n=len(z),
        speed_z_rms=math.sqrt(sum(v * v for v in z) / len(z)) if z else None,
        speed_z_above_3=sum(1 for v in z if abs(v) > SPEED_Z_LIMIT),
    )


def cell_rows(shots: Sequence[Shot]) -> list[CellRow]:
    """For each profile and distance: each set (also the scene sets), then all the milestone
    sets together."""
    out = []
    for profile, d in cells(shots):
        mine = [s for s in shots if s.profile == profile and s.distance_m == d]
        for name in set_names(mine):
            out.append(cell_row(profile, d, name, [s for s in mine if s.set_name == name]))
        full = [s for s in mine if s.set_name in MILESTONE_SETS]
        if full:
            out.append(cell_row(profile, d, ALL_FULL, full))
    return out


CELL_COLUMNS = (
    "profile",
    "distance_m",
    "set",
    "shots",
    "two_cameras",
    "one_camera",
    "no_result",
    "inside_a",
    "inside_b",
    "inside_b_speed",
    "inside_b_vla",
    "inside_b_hla",
    "measured_outside",
    "speed_z_n",
    "speed_z_rms",
    "speed_z_above_3",
    "required",
    "result_a",
    "result_b",
    "complete_when",
)


def cells_csv(rows: Sequence[CellRow]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CELL_COLUMNS)
    for r in rows:
        w.writerow(
            [
                r.profile,
                f"{r.distance_m:.2f}",
                r.group,
                r.shots,
                r.two_cameras,
                r.one_camera,
                r.no_result,
                r.inside_a,
                r.inside_b,
                *(r.inside_b_key[k] for k in KEYS),
                r.measured_outside,
                r.speed_z_n,
                _f(r.speed_z_rms, 3),
                r.speed_z_above_3,
                r.required,
                r.verdict_a,
                r.verdict_b,
                _yes(r.milestone),
            ]
        )
    return buf.getvalue()


#: The bins of the true ball speed, m/s (the full swings are 17 m/s to 80 m/s).
SPEED_BINS_MPS: tuple[float, ...] = (0.0, 30.0, 40.0, 50.0, 60.0, 70.0, math.inf)
#: The bins of the tee position of the set ``tee-offset`` (fixture frame, m; the ranges of
#: ``flopshot.synth.sets.plan``: X -0.08 m to +0.10 m, Y -0.05 m to +0.05 m).
TEE_X_BINS_M: tuple[float, ...] = (-math.inf, -0.04, 0.0, 0.04, 0.07, math.inf)
TEE_Y_BINS_M: tuple[float, ...] = (-math.inf, -0.025, 0.0, 0.025, math.inf)


def bin_text(lo: float, hi: float, unit: str, scale: float = 1.0, digits: int = 0) -> str:
    def t(v: float) -> str:
        return f"{v * scale:.{digits}f}"

    if math.isinf(lo):
        return f"below {t(hi)} {unit}"
    if math.isinf(hi):
        return f"{t(lo)} {unit} or more"
    return f"{t(lo)} to {t(hi)} {unit}"


@dataclass(frozen=True, slots=True)
class BinRow:
    """The errors of the two-camera values of the shots of one bin, at one profile and one
    distance. ``p95``: the 95th percentile of the absolute error of each key."""

    profile: str
    distance_m: float
    group: str
    shots: int
    two_cameras: int
    inside_a: int
    inside_b: int
    p95: dict[str, float | None]
    max_abs: dict[str, float | None]


def bin_rows(
    shots: Sequence[Shot],
    edges: Sequence[float],
    of: Callable[[Shot], float | None],
    label: Callable[[float, float], str],
) -> list[BinRow]:
    out = []
    for profile, d in cells(shots):
        mine = [s for s in shots if s.profile == profile and s.distance_m == d]
        for lo, hi in zip(edges[:-1], edges[1:], strict=True):
            b = [s for s in mine if (x := of(s)) is not None and lo <= x < hi]
            if not b:
                continue
            p95: dict[str, float | None] = {}
            mx: dict[str, float | None] = {}
            for k in KEYS:
                st = stats([e for s in b if s.two_cameras and (e := s.value(k).error) is not None])
                p95[k], mx[k] = st.p95_abs, st.max_abs
            out.append(
                BinRow(
                    profile,
                    d,
                    label(lo, hi),
                    len(b),
                    sum(1 for s in b if s.two_cameras),
                    sum(1 for s in b if s.all_a),
                    sum(1 for s in b if s.all_b),
                    p95,
                    mx,
                )
            )
    return out


def speed_rows(shots: Sequence[Shot]) -> list[BinRow]:
    return bin_rows(
        [s for s in shots if s.set_name in MILESTONE_SETS],
        SPEED_BINS_MPS,
        lambda s: s.ball_speed,
        lambda lo, hi: bin_text(lo, hi, "m/s"),
    )


def tee_rows(shots: Sequence[Shot], axis: str) -> list[BinRow]:
    tee = [s for s in shots if s.set_name == "tee-offset"]
    if axis == "x":
        return bin_rows(
            tee, TEE_X_BINS_M, lambda s: s.tee_x_m, lambda lo, hi: bin_text(lo, hi, "mm", 1000)
        )
    return bin_rows(
        tee, TEE_Y_BINS_M, lambda s: s.tee_y_m, lambda lo, hi: bin_text(lo, hi, "mm", 1000)
    )


@dataclass(frozen=True, slots=True)
class StatusRow:
    profile: str
    distance_m: float
    key: str
    measured: int
    estimated: int
    none: int
    measured_one_camera: int
    rms: float | None
    p95: float | None
    max_abs: float | None
    measured_max_abs: float | None
    group: str = ALL_FULL


def scene_shots(shots: Sequence[Shot]) -> list[Shot]:
    """The shots of the scene sets (``SCENE_SETS``)."""
    return [s for s in shots if s.set_name in SCENE_SETS]


def set_cells(shots: Sequence[Shot]) -> list[tuple[str, float, str, list[Shot]]]:
    """(profile, distance, set, the shots) of each set at each profile and distance, in the
    order of the report."""
    out = []
    for profile, d in cells(shots):
        mine = [s for s in shots if s.profile == profile and s.distance_m == d]
        for name in set_names(mine):
            out.append((profile, d, name, [s for s in mine if s.set_name == name]))
    return out


def status_rows(shots: Sequence[Shot]) -> list[StatusRow]:
    """The status counts and the errors of each value, for the milestone sets."""
    full = [s for s in shots if s.set_name in MILESTONE_SETS]
    return _status_rows(
        (profile, d, ALL_FULL, [s for s in full if s.profile == profile and s.distance_m == d])
        for profile, d in cells(full)
    )


def scene_status_rows(shots: Sequence[Shot]) -> list[StatusRow]:
    """The status counts and the errors of each value, for each scene set."""
    return _status_rows(set_cells(scene_shots(shots)))


def _status_rows(groups: Iterable[tuple[str, float, str, list[Shot]]]) -> list[StatusRow]:
    out = []
    for profile, d, group, mine in groups:
        for k in KEYS:
            vs = [s.value(k) for s in mine]
            two = [s.value(k).error for s in mine if s.two_cameras and s.value(k).error is not None]
            meas = [
                s.value(k).error
                for s in mine
                if s.two_cameras
                and s.value(k).status == "measured"
                and s.value(k).error is not None
            ]
            st = stats([e for e in two if e is not None])
            sm = stats([e for e in meas if e is not None])
            out.append(
                StatusRow(
                    profile,
                    d,
                    k,
                    sum(1 for v in vs if v.status == "measured"),
                    sum(1 for v in vs if v.status == "estimated"),
                    sum(1 for v in vs if v.status == "none"),
                    sum(1 for s in mine if s.value(k).status == "measured" and not s.two_cameras),
                    st.rms,
                    st.p95_abs,
                    st.max_abs,
                    sm.max_abs,
                    group,
                )
            )
    return out


def cause_rows(shots: Sequence[Shot]) -> list[tuple[str, float, str, int]]:
    """For each profile and distance, the shots of the milestone sets that are not inside by
    reading (b), counted by cause (``Shot.cause``)."""
    out = []
    full = [s for s in shots if s.set_name in MILESTONE_SETS]
    for profile, d in cells(full):
        mine = [s for s in full if s.profile == profile and s.distance_m == d]
        out += [(profile, d, c, n) for c, n in _cause_counts(mine)]
    return out


def scene_cause_rows(shots: Sequence[Shot]) -> list[tuple[str, float, str, str, int]]:
    """As ``cause_rows``, for each scene set: (profile, distance, set, cause, shots)."""
    return [
        (profile, d, name, c, n)
        for profile, d, name, mine in set_cells(scene_shots(shots))
        for c, n in _cause_counts(mine)
    ]


def _cause_counts(shots: Sequence[Shot]) -> list[tuple[str, int]]:
    """The shots that are not inside by reading (b), counted by cause; the largest first."""
    counts: dict[str, int] = {}
    for s in shots:
        if not s.all_b:
            c = s.cause()
            counts[c] = counts.get(c, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def scene_outside(shots: Sequence[Shot]) -> list[tuple[Shot, str]]:
    """Each ``measured`` value from the two cameras outside its limit of the scene sets: the
    shot and the key of the value, in the order of the shots. No rule of the check counts them,
    thus the report names each one."""
    return [(s, k) for s in scene_shots(shots) for k in KEYS if s.measured_outside(k)]


def scene_lines(shots: Sequence[Shot]) -> list[str]:
    """One line of text for each scene set at each profile and distance, for the command: no
    rule counts these numbers."""
    return [
        f"{r.profile} {r.distance_m:.2f} m {r.group}: reading (a) {r.inside_a}, reading (b) "
        f"{r.inside_b} of {r.shots}; one camera {r.one_camera}, no result {r.no_result}; shots "
        f"with a measured value outside its limit {r.measured_outside}"
        for r in cell_rows(scene_shots(shots))
    ]


@dataclass(frozen=True, slots=True)
class TimeRow:
    """The time of the analysis of a shot (``Shot.analysis_ms``) of one set, or of
    ``ALL_FULL``, at one profile and one distance. ``known``: the shots whose time is known. The
    times are None without one."""

    profile: str
    distance_m: float
    group: str
    shots: int
    known: int
    median_ms: float | None
    p95_ms: float | None
    max_ms: float | None
    above_budget: int


def time_rows(shots: Sequence[Shot]) -> list[TimeRow]:
    """For each profile and distance: each set, then all the milestone sets together."""
    out = []
    for profile, d in cells(shots):
        mine = [s for s in shots if s.profile == profile and s.distance_m == d]
        groups = [(name, group) for _, _, name, group in set_cells(mine)]
        full = [s for s in mine if s.set_name in MILESTONE_SETS]
        if full:
            groups.append((ALL_FULL, full))
        for name, group in groups:
            ms = [s.analysis_ms for s in group if s.analysis_ms is not None]
            st = stats(ms)
            out.append(
                TimeRow(
                    profile=profile,
                    distance_m=d,
                    group=name,
                    shots=len(group),
                    known=len(ms),
                    median_ms=float(median(ms)) if ms else None,
                    p95_ms=st.p95_abs,
                    max_ms=st.max_abs,
                    above_budget=sum(1 for v in ms if v > TIME_BUDGET_MS),
                )
            )
    return out


def few_ball_rows(shots: Sequence[Shot]) -> list[tuple[str, float, int, int, int]]:
    """For each profile and distance, the shots of the sets of full swings with the cause
    ``few_ball_images``: as the only cause (``Shot.cause``), with an ``estimated`` value, and
    with the flag."""
    out = []
    full = [s for s in shots if s.set_name in MILESTONE_SETS]
    for profile, d in cells(full):
        mine = [s for s in full if s.profile == profile and s.distance_m == d]
        out.append(
            (
                profile,
                d,
                sum(1 for s in mine if s.cause() == "estimated: few_ball_images"),
                sum(
                    1
                    for s in mine
                    if "few_ball_images" in s.causes.split()
                    and any(s.value(k).status == "estimated" for k in KEYS)
                ),
                sum(1 for s in mine if "few_ball_images" in s.flags.split()),
            )
        )
    return out


def has_reasons(shots: Iterable[Shot]) -> bool:
    """The shots are from a file with the reasons of the associate step (an analysis before
    0.19.0)."""
    return any(s.reasons is not None for s in shots)


@dataclass(frozen=True, slots=True)
class CountCauseRow:
    """One cell (set, profile, distance) of the table "the flash count is a cause" (issue
    #231): the shots of the two cameras that are not inside by reading (b) with the cause
    ``few_ball_images``, by the class of their reasons (``Shot.reason_class``)."""

    profile: str
    distance_m: float
    set_name: str
    shots: int
    #: The failed shots of the two cameras with the cause ``few_ball_images``.
    few_ball_images: int
    #: ``rival`` is the only reason: the flash count is a cause.
    rival: int
    unused_on_path: int
    launch_at_flash: int
    other: int
    #: The file does not give the reasons (a file of before issue #231).
    not_known: int

    @property
    def allowed(self) -> int:
        """The largest ``rival`` of the rule "2 of 100 or fewer" for the shots of the cell
        (the shots that the cell has, not the count of the part). The table of the report and
        rule 3 of ``check`` use this one number."""
        return self.shots * COUNT_CAUSE_MAX_PER_100 // 100


def count_cause_rows(shots: Sequence[Shot]) -> list[CountCauseRow]:
    """The table "the flash count is a cause": one row for each milestone set at each profile
    and distance, in the order of the report."""
    out = []
    full = [s for s in shots if s.set_name in MILESTONE_SETS]
    for profile, d in cells(full):
        for name in set_names(full):
            mine = [
                s for s in full if s.profile == profile and s.distance_m == d and s.set_name == name
            ]
            if not mine:
                continue
            classes = [s.reason_class() for s in mine]
            out.append(
                CountCauseRow(
                    profile=profile,
                    distance_m=d,
                    set_name=name,
                    shots=len(mine),
                    few_ball_images=sum(1 for c in classes if c),
                    rival=classes.count(RIVAL),
                    unused_on_path=classes.count(UNUSED_ON_PATH),
                    launch_at_flash=classes.count(LAUNCH_AT_FLASH),
                    other=classes.count("other"),
                    not_known=classes.count("not known"),
                )
            )
    return out


@dataclass(frozen=True, slots=True)
class ImageCauseRow:
    """One cell (set, profile, distance) of the table of issue #241: the shots of the two
    cameras that are not inside by reading (b) with the cause ``radius_contradiction`` or
    ``few_ball_images`` (``Shot.image_causes``)."""

    profile: str
    distance_m: float
    set_name: str
    shots: int
    #: The shots with the one cause, with the other, and with the two.
    radius_contradiction: int
    few_ball_images: int
    both: int

    @property
    def total(self) -> int:
        return self.radius_contradiction + self.few_ball_images + self.both

    @property
    def allowed(self) -> int:
        return self.shots * IMAGE_CAUSE_MAX_PER_100 // 100


def image_cause_rows(shots: Sequence[Shot]) -> list[ImageCauseRow]:
    """The table of issue #241: one row for each milestone set at each profile and distance."""
    out = []
    full = [s for s in shots if s.set_name in MILESTONE_SETS]
    for profile, d in cells(full):
        for name in set_names(full):
            mine = [
                s for s in full if s.profile == profile and s.distance_m == d and s.set_name == name
            ]
            if not mine:
                continue
            causes = [s.image_causes() for s in mine]
            out.append(
                ImageCauseRow(
                    profile=profile,
                    distance_m=d,
                    set_name=name,
                    shots=len(mine),
                    radius_contradiction=causes.count((RADIUS_CONTRADICTION,)),
                    few_ball_images=causes.count((FEW_BALL_IMAGES,)),
                    both=causes.count((RADIUS_CONTRADICTION, FEW_BALL_IMAGES)),
                )
            )
    return out


# ---------------------------------------------------------------- the check of the targets


@dataclass(frozen=True, slots=True)
class CheckLine:
    rule: str
    ok: bool
    text: str


def part_counts(part: str) -> dict[str, int]:
    """The number of shots of each set of a part, at each of its profiles (``profiles_of``) and
    each distance (``PARTS``; for a part without a count, the ``full`` size of
    ``flopshot.synth.sets.plan``)."""
    from flopshot.synth.sets.plan import SETS

    p = PARTS[part]
    return {name: p.count if p.count is not None else SETS[name].counts["full"] for name in p.sets}


def _mm(d: float) -> float:
    """A distance in metres rounded to 1 mm: the distance of a shot comes from its truth and can
    differ from 0.7 by a rounding error of the floating point numbers."""
    return round(float(d), 3)


def complete_line(shots: Sequence[Shot], part: str) -> CheckLine:
    """Rule 0: the shots are the part: each set of the part (also the scene sets) at each of
    its profiles (``profiles_of``) and each distance of ``DISTANCES_M``, with the number of
    shots of the part, and no other shot."""
    want = part_counts(part)
    have: dict[tuple[str, float, str], set[int]] = {}
    for s in shots:
        have.setdefault((s.profile, _mm(s.distance_m), s.set_name), set()).add(s.record)
    wrong = []
    for profile in profile_order(p for name in want for p in profiles_of(name)):
        for d in DISTANCES_M:
            for name, n in want.items():
                if profile not in profiles_of(name):
                    continue
                got = len(have.pop((profile, _mm(d), name), ()))
                if got != n:
                    wrong.append(f"{profile} {d:.2f} m {name}: {got} of {n} shots")
    wrong += [f"{p} {d:.2f} m {n}: not in the part" for (p, d, n) in sorted(have)]
    total = len(DISTANCES_M) * sum(n * len(profiles_of(name)) for name, n in want.items())
    return CheckLine(
        "0",
        not wrong and len(shots) == total,
        f"the shots of the part: {len(shots)} of {total}"
        + (f" ({'; '.join(wrong[:10])})" if wrong else ""),
    )


def check(shots: Sequence[Shot], part: str) -> list[CheckLine]:
    """The check of the targets of a part (vision-design.md section 12.5.2).

    Both parts: rule 0, the shots are all the shots of the part and no other (each set, profile
    and distance of the part, with its number of shots; ``complete_line``); rule 1, no
    ``measured`` value from the two cameras outside its limit.

    Only rule 0 counts the scene sets (``SCENE_SETS``, issue #416). They are not in the
    "Complete when": the report gives their results and names each of their ``measured`` values
    outside its limit. "All the shots" in the other rules are the shots of the other sets.

    ``ci`` (the small fixed part, 48 shots of the sets of full swings): rule 2, reading (a) of
    all the shots together obeys the rule "95 of 100" (46 of 48); rule 3, reading (b) of all
    the shots together is ``CI_MEASURED_MIN`` or more.

    ``full``: rule 2, reading (b) of each milestone set at each profile and distance obeys the
    rule "95 of 100" (the "Complete when" of Vision 4); rule 3 (the "Complete when" of issue
    #231), in each milestone set at each profile and at 0.5 m (``COUNT_CAUSE_DISTANCES_M``)
    the count of the flashes at rest is the cause of a failed shot (``Shot.count_cause``) in
    2 of 100 shots or fewer (``CountCauseRow.allowed``, from the shots that the cell has: the
    same number as in the table of the report; rule 0 checks that a cell has all its shots).
    Only for a file with the column ``ambiguous_reasons`` (``has_reasons``).

    Rule 4 (the "Complete when" of issue #241), in each milestone set at each profile and at
    0.7 m (``IMAGE_CAUSE_DISTANCES_M``): ``radius_contradiction`` and ``few_ball_images``
    together are a cause of a failed shot of the two cameras (``Shot.image_cause``) in 2 of
    100 shots or fewer (``ImageCauseRow.allowed``, from the shots that the cell has, as rule
    3).

    The ``ci`` part has no rule for the flash count and no rule for these causes: a cell has 2
    shots, and "2 of 100" of 2 shots is 0 shots, so one shot would decide. Rule 3 of the ``ci``
    part is another rule (reading (b) of all the shots, above). It counts such a shot, because
    the shot has an ``estimated`` value.
    """
    if part not in PARTS:
        raise ValueError(f"unknown part {part!r}")
    lines: list[CheckLine] = [complete_line(shots, part)]
    scene = set(SCENE_SETS)
    shots = [s for s in shots if s.set_name not in scene]
    bad = [
        f"{s.profile} {s.distance_m:.2f} m {s.set_name} record {s.record} {KEY_NAMES[k]}"
        for s in shots
        for k in KEYS
        if s.measured_outside(k)
    ]
    lines.append(
        CheckLine(
            "1",
            not bad and bool(shots),
            "no shots"
            if not shots
            else f"measured values outside the limit: {len(bad)}"
            + (f" ({'; '.join(bad[:10])})" if bad else ""),
        )
    )
    full = [s for s in shots if s.set_name in MILESTONE_SETS]
    want = part_counts(part)
    if part == "ci":
        # The count of the part, not the count of the shots that exist (rule 0).
        n = len(PROFILES) * len(DISTANCES_M) * sum(want.get(m, 0) for m in MILESTONE_SETS)
        a = sum(1 for s in full if s.all_a)
        b = sum(1 for s in full if s.all_b)
        req = required_of(n)
        lines.append(
            CheckLine(
                "2",
                n > 0 and a >= req,
                f"reading (a): {a} of {n} shots inside the three limits, {req} required",
            )
        )
        lines.append(
            CheckLine(
                "3",
                n > 0 and b >= CI_MEASURED_MIN,
                f"reading (b): {b} of {n} shots measured and inside the three limits, "
                f"{CI_MEASURED_MIN} required",
            )
        )
        return lines
    rows = {(r.profile, _mm(r.distance_m), r.group): r for r in cell_rows(full)}
    for profile in PROFILES:
        for d in DISTANCES_M:
            for name in MILESTONE_SETS:
                n = want.get(name, 0)
                req = required_of(n)
                r = rows.get((profile, _mm(d), name))
                b = r.inside_b if r is not None else 0
                lines.append(
                    CheckLine(
                        "2",
                        r is not None and b >= req,
                        f"{profile} {d:.2f} m {name}: reading (b) {b} of {n}, {req} required "
                        f"(reading (a) {r.inside_a if r is not None else 0})",
                    )
                )
    counted = COUNT_CAUSE_DISTANCES_M if has_reasons(shots) else ()
    count_rows = {(r.profile, _mm(r.distance_m), r.set_name): r for r in count_cause_rows(full)}
    for profile in PROFILES:
        for d in counted:
            for name in MILESTONE_SETS:
                c = count_rows.get((profile, _mm(d), name))
                if c is None:
                    lines.append(CheckLine("3", False, f"{profile} {d:.2f} m {name}: no shots"))
                    continue
                if c.not_known:
                    text = (
                        f"{profile} {d:.2f} m {name}: the flash count as a cause is not known: "
                        f"{c.not_known} failed shots with few_ball_images have no reasons (the "
                        f"file has no column {REASONS_COLUMN})"
                    )
                else:
                    text = (
                        f"{profile} {d:.2f} m {name}: the flash count is a cause in {c.rival} "
                        f"of {c.shots} shots, {c.allowed} permitted"
                    )
                lines.append(CheckLine("3", c.rival <= c.allowed and not c.not_known, text))
    image_rows = {(r.profile, _mm(r.distance_m), r.set_name): r for r in image_cause_rows(full)}
    for profile in PROFILES:
        for d in IMAGE_CAUSE_DISTANCES_M:
            for name in MILESTONE_SETS:
                i = image_rows.get((profile, _mm(d), name))
                if i is None:
                    lines.append(CheckLine("4", False, f"{profile} {d:.2f} m {name}: no shots"))
                    continue
                lines.append(
                    CheckLine(
                        "4",
                        i.total <= i.allowed,
                        f"{profile} {d:.2f} m {name}: radius_contradiction or few_ball_images "
                        f"is a cause in {i.total} of {i.shots} shots, {i.allowed} permitted",
                    )
                )
    return lines


# ---------------------------------------------------------------- the Markdown report


def _md_table(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def _e(v: float | None, digits: int = 3) -> str:
    return "" if v is None else f"{v:.{digits}f}"


def _limit(key: str) -> str:
    t = TARGETS[key]
    return f"{t.limit:g} %" if key == "ball_speed_mps" else f"{t.limit:g}°"


def _d(d: float) -> str:
    return f"{d:.1f} m"


#: The heading of the document.
TITLE = "Vision 4 benchmark: ball speed and launch angles"


def _count_cause_distance(r: CountCauseRow) -> bool:
    """The row is in the rule of the flash count (``COUNT_CAUSE_DISTANCES_M``)."""
    return _mm(r.distance_m) in [_mm(d) for d in COUNT_CAUSE_DISTANCES_M]


def _count_cause_result(shots: Sequence[Shot]) -> str:
    """The sentence of the "Result" line for the flash count as a cause (issue #231): the rows
    of the table of section 6 that are in the rule, with the same verdicts as the table."""
    rows = [r for r in count_cause_rows(shots) if _count_cause_distance(r)]
    where = " and ".join(_d(d) for d in COUNT_CAUSE_DISTANCES_M)
    ok = sum(1 for r in rows if not r.not_known and r.rival <= r.allowed)
    text = (
        f"The flash count as a cause (issue #231, section 6): {ok} of {len(rows)} rows at "
        f'{where} obey "{COUNT_CAUSE_MAX_PER_100} of 100 or fewer"'
    )
    if rows and not any(r.not_known for r in rows):
        text += f" (the largest count of a row: {max(r.rival for r in rows)})"
    not_known = sum(1 for r in rows if r.not_known)
    if not_known:
        text += f"; rows with reasons that are not known: {not_known}"
    return text + "."


def _image_cause_result(shots: Sequence[Shot]) -> str:
    """The sentence of the "Result" line for the causes of issue #241: the rows of the table of
    section 6 that are in the rule."""
    rows = [
        r
        for r in image_cause_rows(shots)
        if _mm(r.distance_m) in [_mm(d) for d in IMAGE_CAUSE_DISTANCES_M]
    ]
    where = " and ".join(_d(d) for d in IMAGE_CAUSE_DISTANCES_M)
    ok = sum(1 for r in rows if r.total <= r.allowed)
    text = (
        "The causes `radius_contradiction` and `few_ball_images` (issue #241, section 6): "
        f'{ok} of {len(rows)} rows at {where} obey "{IMAGE_CAUSE_MAX_PER_100} of 100 or fewer"'
    )
    if rows:
        text += f" (the largest count of a row: {max(r.total for r in rows)})"
    return text + "."


def _count_cause_table(shots: Sequence[Shot]) -> str:
    rows = count_cause_rows(shots)
    if any(r.not_known for r in rows):
        note = (
            f"The data table has no column `{REASONS_COLUMN}` (a table of before issue #231): "
            "the reasons are not known.\n\n"
        )
    else:
        note = ""

    def verdict_of(r: CountCauseRow) -> str:
        if not _count_cause_distance(r):
            return "-"
        if r.not_known:
            return "not known"
        return "pass" if r.rival <= r.allowed else "fail"

    return note + _md_table(
        (
            "Profile",
            "D",
            "Set",
            "Shots",
            "Failed, `few_ball_images`",
            "`rival` only",
            "`unused-on-path`",
            "`launch-at-flash`",
            "Other",
            "Reasons not known",
            "Rule",
        ),
        [
            (
                f"`{r.profile}`",
                _d(r.distance_m),
                f"`{r.set_name}`",
                r.shots,
                r.few_ball_images,
                r.rival,
                r.unused_on_path,
                r.launch_at_flash,
                r.other,
                r.not_known,
                verdict_of(r),
            )
            for r in rows
        ],
    )


def _count_cause_lines(shots: Sequence[Shot]) -> list[str]:
    """The part of section 6 for the flash count as a cause (issue #231)."""
    return [
        "The flash count as a cause (issue #231). The shots of the two cameras that are not "
        "inside by reading (b) and have the cause `few_ball_images`, by their reasons "
        f"(the column `{REASONS_COLUMN}` of `shots.csv`: the reasons of the associate step, "
        "vision-design.md section 8.2 step 5, and the reason `spacing` of the fit, section 8.8, "
        "issue #415). Each shot is in one column, the first that applies: "
        "`unused-on-path` (a detection on the path that no flash explains: a cause of the "
        "detector, issue #100; also together with other reasons); `launch-at-flash` (also "
        "together with `rival`; the rule of the rival assignments does not apply, the shot "
        'stays `estimated`); "`rival` only" (the flash count is a cause: rival flash '
        'numberings are the only reason); "other" (also `rival` together with `spacing`). '
        "The rule of issue #231 (rule 3 of the "
        f'check): the column "`rival` only" is {COUNT_CAUSE_MAX_PER_100} of 100 shots or '
        "fewer in each row at "
        + " and ".join(_d(d) for d in COUNT_CAUSE_DISTANCES_M)
        + ". The rows of the other distances are not in the rule.",
        "",
        _count_cause_table(shots),
        "",
    ]


def _group(name: str) -> str:
    return f"**{name}**" if name == ALL_FULL else f"`{name}`"


def _cell_table(rows: Sequence[CellRow]) -> str:
    """The table "result against the targets"."""
    return _md_table(
        (
            "Profile",
            "D",
            "Set",
            "Shots",
            "Two cameras",
            "One camera",
            "No result",
            "(a) all three",
            "(b) all three",
            "(b) speed / VLA / HLA",
            "Measured outside",
            "Speed z: n / RMS / > 3",
            "Required",
            "(a)",
            "(b)",
            "Complete when",
        ),
        [
            (
                f"`{r.profile}`",
                _d(r.distance_m),
                _group(r.group),
                r.shots,
                r.two_cameras,
                r.one_camera,
                r.no_result,
                r.inside_a,
                r.inside_b,
                " / ".join(str(r.inside_b_key[k]) for k in KEYS),
                r.measured_outside,
                f"{r.speed_z_n} / {_e(r.speed_z_rms, 2) or '-'} / {r.speed_z_above_3}",
                r.required,
                r.verdict_a,
                r.verdict_b,
                "yes" if r.milestone else "no",
            )
            for r in rows
        ],
    )


def _status_table(rows: Sequence[StatusRow], *, with_set: bool) -> str:
    """The table "status and errors of each value"."""
    return _md_table(
        (
            "Profile",
            "D",
            *(("Set",) if with_set else ()),
            "Value",
            "Measured",
            "Estimated",
            "None",
            "Measured, one camera",
            "RMS",
            "95th percentile",
            "Max",
            "Measured, max",
            "Limit",
        ),
        [
            (
                f"`{r.profile}`",
                _d(r.distance_m),
                *((_group(r.group),) if with_set else ()),
                KEY_NAMES[r.key],
                r.measured,
                r.estimated,
                r.none,
                r.measured_one_camera,
                _e(r.rms),
                _e(r.p95),
                _e(r.max_abs),
                _e(r.measured_max_abs),
                _limit(r.key),
            )
            for r in rows
        ],
    )


def _flags_and_causes(s: Shot) -> str:
    names = s.flags.split() + [n for n in s.causes.split() if not club_cause(n)]
    return " ".join(dict.fromkeys(names)) or (s.analysis_error or "-")


def _set_texts(names: Iterable[str]) -> list[str]:
    """One list line for each set with its purpose from ``flopshot.synth.sets.plan``."""
    from flopshot.synth.sets.plan import SETS

    return [f"- `{n}`: {SETS[n].purpose}" for n in names if n in SETS]


def _scene_section(shots: Sequence[Shot]) -> list[str]:
    """Section 7: the scene sets (issue #416)."""
    lines = ["## 7. The sets with the objects of a real swing", ""]
    scene = scene_shots(shots)
    if not scene:
        return [*lines, "The run has no shot of these sets.", ""]
    lines += [
        "These sets show how the analysis operates when the images have the objects of a real "
        'swing (issue #416). They are not in the "Complete when", and no rule of the check '
        "counts their results (rule 0 checks that the shots are there). The numbers of the "
        "sections 2 to 6 do not include them. Bad numbers here are a result, not a fault of the "
        "run.",
        "",
        *_set_texts(set_names(scene)),
        "",
        "Result against the targets, with the columns of section 2:",
        "",
        _cell_table(cell_rows(scene)),
        "",
        "Status and errors of each value, with the columns of section 3:",
        "",
        _status_table(scene_status_rows(shots), with_set=True),
        "",
        "Why shots are not inside by reading (b), with the causes of section 6:",
        "",
        _md_table(
            ("Profile", "D", "Set", "Cause", "Shots"),
            [(f"`{p}`", _d(d), f"`{s}`", c, n) for p, d, s, c, n in scene_cause_rows(shots)],
        ),
        "",
    ]
    outside = scene_outside(shots)
    lines += [
        "Each `measured` value from the two cameras outside its limit (its uncertainty is "
        f"wrong): {len(outside)} values of {len({id(s) for s, _ in outside})} shots.",
        "",
    ]
    if outside:

        def number(key: str, v: float | None) -> str:
            unit = " m/s" if key == "ball_speed_mps" else "°"
            return "-" if v is None else f"{v:.3f}{unit}"

        lines += [
            _md_table(
                (
                    "Profile",
                    "D",
                    "Set",
                    "Record",
                    "Club",
                    "Value",
                    "Truth",
                    "Result",
                    "Uncertainty",
                    "Error",
                    "Limit",
                    "Flags and causes",
                ),
                [
                    (
                        f"`{s.profile}`",
                        _d(s.distance_m),
                        f"`{s.set_name}`",
                        s.record,
                        s.club,
                        KEY_NAMES[k],
                        number(k, s.value(k).truth),
                        number(k, s.value(k).value),
                        number(k, s.value(k).uncertainty),
                        _e(s.value(k).error) + (" %" if k == "ball_speed_mps" else "°"),
                        _limit(k),
                        _flags_and_causes(s),
                    )
                    for s, k in outside
                ],
            ),
            "",
        ]
    return lines


def _time_section(shots: Sequence[Shot], meta: Mapping[str, Any]) -> list[str]:
    """Section 8: the time of the analysis of a shot (issues #416 and #418)."""
    lines = ["## 8. The time of the analysis of a shot", ""]
    rows = time_rows(shots)
    if not any(r.known for r in rows):
        return [*lines, f"Not known: the data table has no column `{TIME_COLUMN}`.", ""]

    def seconds(ms: float | None) -> str:
        return "-" if ms is None else f"{ms / 1000:.2f}"

    return [
        *lines,
        "The time of the analysis of each shot, without the time to read the record "
        f"(the column `{TIME_COLUMN}` of `shots.csv`), for each set. The times are of the "
        f"computer of section 1 with {meta.get('jobs', 'an unknown number of')} processes at the "
        "same time: compare the sets of one report with each other, not the seconds of two "
        "computers. The first shot of a process also pays for the first use of the code. Above "
        f"{TIME_BUDGET_MS / 1000:g} s: the shots whose analysis alone is longer than the live "
        "budget (vision-plan.md section 5, Vision 5; issue #418). It is not a rule of the check.",
        "",
        _md_table(
            (
                "Profile",
                "D",
                "Set",
                "Shots",
                "Time known",
                "Median, s",
                "95th percentile, s",
                "Max, s",
                f"Above {TIME_BUDGET_MS / 1000:g} s",
            ),
            [
                (
                    f"`{r.profile}`",
                    _d(r.distance_m),
                    _group(r.group),
                    r.shots,
                    r.known,
                    seconds(r.median_ms),
                    seconds(r.p95_ms),
                    seconds(r.max_ms),
                    r.above_budget if r.known else "-",
                )
                for r in rows
            ],
        ),
        "",
    ]


def _part_text(meta: Mapping[str, Any]) -> str:
    """The part of the run, and the sets of the part that the run does not have."""
    name = meta.get("part")
    if name not in PARTS:
        return str(name)
    text = f"`{name}`: {PARTS[name].text}"
    missing = [s for s in PARTS[name].sets if s not in (meta.get("sets") or {})]
    if meta.get("sets") and missing:
        text += f" This run does not have the sets {', '.join(f'`{s}`' for s in missing)}."
    return text


def _computer_text(meta: Mapping[str, Any]) -> str:
    c = meta.get("computer") or {}
    return (
        f"{c.get('processor') or 'processor not known'}, "
        f"{c.get('cpu_count') or 'an unknown number of'} logical processors"
        if c
        else "not known"
    )


def markdown(shots: Sequence[Shot], meta: Mapping[str, Any], *, data_folder: str) -> str:
    """The report of a run: ``meta`` is ``run.json`` of the data folder (the versions, the
    commit, the seeds and the times of the run). ``data_folder``: the folder of the data tables,
    relative to the document."""
    rows = [r for r in cell_rows(shots) if r.group not in SCENE_SETS]
    versions = meta.get("versions") or []
    vtext = "; ".join(
        f"analysis {v.get('analysis_version')}, settings {v.get('settings_version')}, detector "
        f"{v.get('detector')} {v.get('detector_version')} ({v.get('shots')} shots)"
        for v in versions
    )
    lines: list[str] = [f"# {TITLE}", ""]
    lines += [
        f"**Versions of this report:** {vtext or 'not given'}.",
        "",
        "This document is the error report of task V4-T7 (issue #89). A command makes it: do not "
        "edit it by hand. To make it again, run the command of section 1 (vision-design.md "
        "section 12.5.2, `software/host/README.md`). The data tables are in "
        f"[`{data_folder}/`]({data_folder}/): `shots.csv` (one row for each shot), `cells.csv` "
        "(the table of section 2) and `run.json` (the run).",
        "",
        LIMIT_TEXT,
        "",
        "## 1. The run",
        "",
    ]
    sets = meta.get("sets") or {}
    seeds = "; ".join(
        f"`{n}` {d.get('seed')} ("
        # A set with other profiles than the run (``SET_PROFILES``).
        + (
            f"profiles {', '.join(f'`{p}`' for p in d['profiles'])}; "
            if d.get("profiles") and d["profiles"] != meta.get("profiles")
            else ""
        )
        + f"sessions {', '.join(str(x) for x in d.get('session_seeds', []))})"
        for n, d in sets.items()
    )
    times = meta.get("time_s") or {}
    render = times.get("render")
    in_run = times.get("render_in_run")
    render_text = "render not known" if render is None else f"render {render:.0f} s"
    if render is not None and in_run is not None and in_run < render:
        render_text += (
            f", of which {in_run:.0f} s in this run (the other sessions were made by an earlier "
            "run: the time is from the index of the work folder)"
        )
    if meta.get("sessions_total") is not None:
        done_text = f"{meta.get('sessions_done')} of {meta.get('sessions_total')}" + (
            "" if meta.get("complete") else " (the run is not complete)"
        )
    else:
        done_text = "not given"
    lines.append(
        _md_table(
            ("Item", "Value"),
            [
                ("Part", _part_text(meta)),
                ("Versions", vtext),
                ("Commit", f"`{meta.get('commit')}`"),
                ("Date (UTC)", meta.get("created_utc", "")),
                ("Profiles", ", ".join(f"`{p}`" for p in meta.get("profiles", []))),
                ("Distances", ", ".join(_d(d) for d in meta.get("distances_m", []))),
                ("Image size", meta.get("image_size", "")),
                ("Shots", str(len(shots))),
                ("Sessions", done_text),
                ("Sets and seeds (set seed, session seeds)", seeds),
                (
                    "Time",
                    f"{times.get('wall', 0):.0f} s on {meta.get('jobs')} processes (analysis "
                    f"{times.get('analysis', 0):.0f} s; {render_text}; the analysis and the "
                    "render are sums of the processes)",
                ),
                ("Platform", meta.get("platform", "")),
                ("Computer", _computer_text(meta)),
                ("Command", f"`{meta.get('command', '')}`"),
                # The row is there only for a run with a note (``run --note``).
                *([("Note", str(meta["note"]).replace("|", "/"))] if meta.get("note") else []),
            ],
        )
    )
    lines += [
        "",
        "## 2. Result against the targets",
        "",
        "The targets (vision-plan.md section 5, Vision 4): ball speed error less than "
        f"{_limit('ball_speed_mps')}, VLA and HLA errors less than {_limit('vla_deg')}, for 95 "
        "of 100 shots, at 0.5 m and at 0.7 m. A result from one camera only does not count.",
        "",
        "- Reading (a): the result comes from the two cameras and the three errors are less than "
        "the limits, whatever the status of the values.",
        "- Reading (b): reading (a), and the three values have the status `measured`. This is "
        "the rule of the targets of the benchmark (shot record format, sections 12.4 and 12.8) "
        'and of the "Complete when".',
        '- Required: the rule "95 of 100" applied to the number of shots of the row.',
        "- Measured outside: shots with a `measured` value from the two cameras outside its limit "
        "(must be 0).",
        "- Speed z: the `measured` ball speeds from the two cameras, error / uncertainty (value "
        "minus truth, divided by the uncertainty): their number, the RMS, and the number above "
        f"{SPEED_Z_LIMIT:g} in absolute value. An honest uncertainty gives an RMS of 1 or less "
        "and few above 3.",
        '- Complete when: "yes" for the sets of full swings; the difficult sets are reported only.',
        "- The sets with the objects of a real swing are in section 7, not in this section.",
        "",
    ]
    goal = [r for r in rows if r.milestone and r.group != ALL_FULL]
    outside = sum(r.measured_outside for r in rows if r.group != ALL_FULL)
    scene = scene_shots(shots)
    z_n = sum(r.speed_z_n for r in rows if r.group != ALL_FULL)
    z_above = sum(r.speed_z_above_3 for r in rows if r.group != ALL_FULL)
    lines += [
        f'**Result:** reading (b) obeys "95 of 100" in {sum(r.verdict_b == "pass" for r in goal)} '
        f'of {len(goal)} rows of the "Complete when" (reading (a): '
        f"{sum(r.verdict_a == 'pass' for r in goal)} of {len(goal)}). Shots with a `measured` "
        f"value outside its limit: {outside}. `measured` ball speeds with |error / uncertainty| "
        f"above {SPEED_Z_LIMIT:g}: {z_above} of {z_n}. "
        + (_count_cause_result(shots) + " " if has_reasons(shots) else "")
        + _image_cause_result(shots),
        "",
    ]
    if scene:
        lines += [
            "**The sets with the objects of a real swing** (section 7; not in the result above): "
            f"{len(scene)} shots, reading (a) {sum(s.all_a for s in scene)}, reading (b) "
            f"{sum(s.all_b for s in scene)}. Shots with a `measured` value outside its limit: "
            f"{len({id(s) for s, _ in scene_outside(shots)})}.",
            "",
        ]
    lines.append(_cell_table(rows))
    lines += ["", "## 3. Status and errors of each value", ""]
    lines += [
        "The sets of full swings together. The status counts are of all the shots. The errors are "
        "of the values with a number from the two cameras (any status): speed in percent, VLA "
        'and HLA in degrees. "Measured, max": the largest error of a `measured` value. '
        '"Measured, one camera": `measured` values of a result from one camera (they do not '
        "count).",
        "",
    ]
    lines.append(_status_table(status_rows(shots), with_set=False))

    def bins_table(brs: Sequence[BinRow], what: str) -> str:
        return _md_table(
            (
                "Profile",
                "D",
                what,
                "Shots",
                "Two cameras",
                "(a)",
                "(b)",
                "Speed p95 / max, %",
                "VLA p95 / max, °",
                "HLA p95 / max, °",
            ),
            [
                (
                    f"`{b.profile}`",
                    _d(b.distance_m),
                    b.group,
                    b.shots,
                    b.two_cameras,
                    b.inside_a,
                    b.inside_b,
                    *(f"{_e(b.p95[k])} / {_e(b.max_abs[k])}" for k in KEYS),
                )
                for b in brs
            ],
        )

    lines += [
        "",
        "## 4. Error against the ball speed",
        "",
        "The sets of full swings together, in bins of the true ball speed. p95: the 95th "
        "percentile of the absolute error of the two-camera values; max: the largest.",
        "",
        bins_table(speed_rows(shots), "Ball speed"),
        "",
        "## 5. Error against the tee position",
        "",
        "The set `tee-offset`, in bins of the position of the ball at rest in the fixture frame "
        "(X along the target line, Y across it; from `truth.json`).",
        "",
        bins_table(tee_rows(shots, "x"), "Tee X"),
        "",
        bins_table(tee_rows(shots, "y"), "Tee Y"),
        "",
        "## 6. Why shots are not inside",
        "",
        "The shots of the sets of full swings that are not inside by reading (b), by cause. "
        '"estimated: <names>": the three errors are inside the limits, but a value has the '
        "status `estimated`; the names are the causes of the quality step (`quality.causes`) "
        "of the ball speed, the VLA and the HLA (not the causes of the club speed, for example "
        "`few_club_images`) and `sigma_<value>` (the uncertainty is more than the "
        '"measured" limit of vision-design.md section 10.2); the flags only if there is no '
        "cause of these two kinds. "
        '"estimated, no cause given": the result gives no cause. "one camera": a result from '
        'one camera with values. "no result": no result, a result `failed` or no value. '
        '"no ball speed: <names>" (also "no VLA", "no HLA"): a result from the two cameras '
        "without this value; the names are the causes of the result (`quality.causes`). Since "
        "analysis 0.11.0 (issue #415, pull request #454) a fit of 2 ball positions whose flash "
        "spacing is ambiguous gives no ball speed, because the speed can be wrong by a whole "
        "factor; it keeps the VLA and the HLA, and its cause is `spacing_ambiguous`. "
        '"no value": a result from the two cameras without the three values.',
        "",
        _md_table(
            ("Profile", "D", "Cause", "Shots"),
            [(f"`{p}`", _d(d), c, n) for p, d, c, n in cause_rows(shots)],
        ),
        "",
        "The cause `few_ball_images` in the sets of full swings, counted in three ways: "
        '"only cause": the row "estimated: few_ball_images" above; "with an estimated value": '
        'the cause is in the result and a value of the three is `estimated`; "flag": the '
        "flag `few_ball_images` is in the result.",
        "",
        _md_table(
            ("Profile", "D", "Only cause", "With an estimated value", "Flag"),
            [(f"`{p}`", _d(d), a, b, c) for p, d, a, b, c in few_ball_rows(shots)],
        ),
        "",
        *(_count_cause_lines(shots) if has_reasons(shots) else ()),
        "The causes `radius_contradiction` and `few_ball_images` (issue #241). The shots of "
        "the two cameras that are not inside by reading (b) and have one of these causes for "
        "the ball speed, the VLA or the HLA. The rule of issue #241 (rule 4 of the check): the "
        f"total is {IMAGE_CAUSE_MAX_PER_100} of 100 shots or fewer in each row at "
        + " and ".join(_d(d) for d in IMAGE_CAUSE_DISTANCES_M)
        + ". The rows of the other distances are not in the rule.",
        "",
        _md_table(
            (
                "Profile",
                "D",
                "Set",
                "Shots",
                "`radius_contradiction` only",
                "`few_ball_images` only",
                "Both",
                "Total",
                "Rule",
            ),
            [
                (
                    f"`{r.profile}`",
                    _d(r.distance_m),
                    f"`{r.set_name}`",
                    r.shots,
                    r.radius_contradiction,
                    r.few_ball_images,
                    r.both,
                    r.total,
                    "-"
                    if _mm(r.distance_m) not in [_mm(d) for d in IMAGE_CAUSE_DISTANCES_M]
                    else ("pass" if r.total <= r.allowed else "fail"),
                )
                for r in image_cause_rows(shots)
            ],
        ),
        "",
        "Shots of the sets of full swings that are not inside by reading (a):",
        "",
    ]
    fails = [s for s in shots if s.set_name in MILESTONE_SETS and not s.all_a]
    if fails:
        lines.append(
            _md_table(
                (
                    "Profile",
                    "D",
                    "Set",
                    "Record",
                    "Club",
                    "Ball speed, m/s",
                    "Source",
                    "Status speed / VLA / HLA",
                    "Error speed % / VLA ° / HLA °",
                    "Flags and causes",
                ),
                [
                    (
                        f"`{s.profile}`",
                        _d(s.distance_m),
                        f"`{s.set_name}`",
                        s.record,
                        s.club,
                        _e(s.ball_speed, 1),
                        s.source,
                        " / ".join(s.value(k).status for k in KEYS),
                        " / ".join(_e(s.value(k).error) or "-" for k in KEYS),
                        _flags_and_causes(s),
                    )
                    for s in fails
                ],
            )
        )
    else:
        lines.append("None.")
    lines += ["", *_scene_section(shots), *_time_section(shots, meta)]
    return "\n".join(lines)


def write_data(folder: Path, shots: Sequence[Shot]) -> list[Path]:
    """Write ``shots.csv`` and ``cells.csv`` into ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for name, text in (("shots.csv", shots_csv(shots)), ("cells.csv", cells_csv(cell_rows(shots)))):
        p = folder / name
        write_text_atomic(p, text)
        out.append(p)
    return out


__all__ = [
    "ALL_FULL",
    "CI_MEASURED_MIN",
    "DIFFICULT_SETS",
    "DISTANCES_M",
    "KEYS",
    "MILESTONE_SETS",
    "PARTS",
    "PROFILES",
    "SCENE_SETS",
    "SET_PROFILES",
    "CellRow",
    "CheckLine",
    "CountCauseRow",
    "ImageCauseRow",
    "Part",
    "Shot",
    "TimeRow",
    "Value",
    "cell_rows",
    "cells_csv",
    "check",
    "club_cause",
    "complete_line",
    "count_cause_rows",
    "few_ball_rows",
    "image_cause_rows",
    "markdown",
    "part_counts",
    "profile_order",
    "profiles_of",
    "read_shots_csv",
    "scene_cause_rows",
    "scene_lines",
    "scene_outside",
    "scene_status_rows",
    "shot_of",
    "shots_csv",
    "speed_rows",
    "status_rows",
    "tee_rows",
    "time_rows",
    "write_data",
]
