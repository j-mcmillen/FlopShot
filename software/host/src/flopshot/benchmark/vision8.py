"""The benchmark of Vision 8: the measured spin of a marked ball (task V8-T4, issue #105;
vision-plan.md section 5, Vision 8; vision-design.md section 8.7.1).

This module has the plan of the run, the analysis of one session with the comparison against
the truth (the benchmark reads ``truth.json``; the analysis does not), the rows of the shots and
of the images (CSV), the tables of the report, the check of the targets (``check``) and the
Markdown report (``markdown``).

The sets are the spin sets of ``flopshot.synth.sets.plan`` (``SPIN_SETS``): ``spin-placed``
(each dot of the rendered ball moved by a placement error of 1.5 degrees; the targets apply to
this set, owner decision 4 of 17 December 2026) and ``spin-nominal`` (the nominal dots; reported
only). The analysis uses the nominal pattern in both sets.

Which shots count (the decision of this task; vision-benchmark-vision-8.md section 2):

- A shot has a **measured spin** when the spin rate of ``analysis.json`` has the method
  ``"pattern"``. A shot without a measured spin (the spin step gives no spin, or the fit of the
  trajectory is not ``"ok"``) has the spin of the spin model or none: it is not in the rule of
  the errors (rule 2), and it counts against the share of the shots with a measured spin
  (rule 3).
- Reading (a): a shot with a measured spin whose two errors are less than the limits (spin rate
  10 %, spin axis 3 degrees), whatever the status. Reading (b): reading (a), and the two values
  have the status ``measured``. The rules use reading (a); the report gives both.

The share of the status ``measured`` (issue #307): of the shots with a measured spin, the
shots whose two spin values have the status ``measured`` (``Shot.status_measured``). The report
gives it for each profile, set and distance (section 4), with the flags that limit the status
(``Shot.spin_flags``).

The profiles (issue #310): the part ``profiles`` runs the spin sets with each profile of
``ALL_PROFILES``. The rules 1 to 4 of ``check`` apply to the profile ``measured``
(``CHECK_PROFILE``) only; the other profiles are reported (section 8 of the report gives for
each profile the result that the rules 1 to 4 would give, for the decision of the owner).

The rules of ``check``:

0. The shots are the part (``complete_line``): each set of the part at each profile of the
   part (``Part.profiles``) and each distance of ``DISTANCES_M``, with the number of shots of
   the part (``part_counts``), no other shot, and the run is complete (``complete`` of
   ``run.json``). A run of a part of the sets, shots, profiles or distances (``--set``,
   ``--count``, ``--profile``, ``--distance``) does not pass.

The other rules apply to the set ``spin-placed`` of the profile ``measured``, each distance:

1. No measured spin value (each status) has an error of the limit or more. A value that is not
   a finite number counts as outside.
2. Reading (a) for 95 of 100 of the shots with a measured spin (``TARGETS``).
3. ``COVERAGE_MIN`` of the shots have a measured spin (part ``full``), or at least
   ``CI_MEASURED_MIN`` shots of the part ``ci`` are inside by reading (a).
4. The orientation error of one image against its true flash (below), for each camera: 95 %
   within ``ORIENT_P95_MAX_DEG`` and none above ``ORIENT_MAX_DEG``. A camera without an error
   (no image with an orientation, or only images without an error, below) fails. This is only
   a part of the limit of vision-design.md section 8.7.1: the median (2 degrees) and the limit
   of the nominal dots (0.5 degrees, set ``spin-nominal``) are not checked.

The true flash of an image (issue #305; decision of the owner of 25 December 2026: rule 4
compares with the flash that the image really shows; the limits of rule 4 did not change). The
associate step can give all the images of a shot a flash number that is wrong by one
(vision-design.md section 8.2 step 5, reason ``rival``; issue #494). The orientation of the
image is then right, but its error against the flash number given is the turn of the ball in
one flash time.

- ``true_flash`` finds the flash by the geometry only, never by the orientation (a selection by
  the orientation makes the error small by construction). It is the flash of ``truth.json``
  whose true circle in the same camera has its centre nearest to the centre of the circle that
  the detector gave the image. Only the flashes after the ball at rest that the camera sees
  count.
- It cannot be found (``Image.flash_true`` = ``NO_TRUE_FLASH``) in each of these cases:

  - the nearest true circle is farther than ``TRUE_FLASH_MAX_R`` times its radius;
  - the second nearest true circle is nearer than ``TRUE_FLASH_SECOND_MIN_R`` times the radius
    of the nearest one (a slow ball: two flashes are possible). With the two limits, the second
    circle is always at least 2 times as far as the nearest one, and a wrong flash is possible
    only when the circle of the detector is ``TRUE_FLASH_SECOND_MIN_R`` radii or more away from
    its true place;
  - the true circle of the ball at rest is as near or nearer (all the flashes at rest have the
    same circle);
  - the camera sees no moving ball.

- The error of rule 4 and of section 5 of the report (``Image.checked_error_deg``) is the error
  against the true flash (``error_true_deg``). An image with an orientation and without a true
  flash keeps the error against the flash given (``error_deg``). The line of rule 4 and section
  5 give the number of such images.
- An image with an orientation has no error at all when it has no true flash and the truth does
  not have the flash number given. The benchmark does not make an error for it: rule 4 does not
  use it, and it does not change the result of the rule by itself. The line of rule 4 and
  section 5 give the number of such images (``Image.without_error``).
- All the rows of the data tables have the same comparison (``comparison``). Data tables of an
  earlier version have no true flash (``Image.flash_true`` is ``None``): rule 4 and section 5
  then use the error against the flash given. Data tables with a true flash in only a part of
  their rows (**mixed**: files that a person joined) use the error against the flash given for
  all the rows: the true flash of a part of the rows then cannot hide an error. The report and
  the lines of rule 4 tell these two cases.

The shots with shifted flash numbers (reported, not a rule; issue #494): a shot is **shifted**
when the flash number given of one or more of its moving ball images is not the true flash
(``Shot.flash_shifted``). Each moving ball image of the spin measurement counts, of the two
cameras, also an image that gives no orientation. An image without a true flash does not count.
A shot without an image with a true flash (for example ``no_fit``: no spin measurement) is not
known: it is not in the number of the shifted shots, and the report gives the number of such
shots. ``Shot.flash_shift`` gives the number given less the true flash and the number of images
(``-1:8``).

The time (issue #306; reported, not a rule of ``check``): ``time_s`` is the time of
``analyse_record`` of the marked shot. ``plain_time_s`` is the time of ``analyse_record`` of the
same record with the ball label ``normal`` (a plain ball: no spin step), in the same process
directly before or after it. The order changes for each record in turn (the index of the record
in its session: even, the marked shot first; odd, the plain shot first), thus a cache that the
first analysis of a record makes warm helps the two times equally. The result of the marked
shot is always the result of the marked analysis. Thus the two times have the same computer,
the same load and the same images, and their difference is the cost of the marked ball.
``first_shot`` of ``analyse_session``: the first marked shot of the process, analysed again at
the end of the session (the cost of the first shot of the spin step). Before it, the process
analyses that record one time as a plain ball, not timed: thus the first-call costs of the
steps of a plain ball are not in the time of the first marked shot.
"""

from __future__ import annotations

import csv
import io
import json
import math
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, replace
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.benchmark.report import LIMIT_TEXT
from flopshot.benchmark.sessionrun import write_text_atomic
from flopshot.benchmark.targets import TARGETS
from flopshot.rotation import angle_deg
from flopshot.storage.fields import FLASH_KEY

#: The set of the targets and the set that is only reported.
TARGET_SET = "spin-placed"
NOMINAL_SET = "spin-nominal"
SETS: tuple[str, ...] = (TARGET_SET, NOMINAL_SET)
#: The measured unit of the owner and the flash pattern of the study (8 flashes, 1750 us): the
#: profile of the rules 1 to 4 of ``check``, and the profile of the parts ``ci`` and ``full``.
CHECK_PROFILE = "measured"
PROFILES: tuple[str, ...] = (CHECK_PROFILE,)
#: The profiles of the part ``profiles`` (``flopshot.synth.sets.profiles``, issue #310): the
#: profile of the check, then the other profiles (reported only).
ALL_PROFILES: tuple[str, ...] = (CHECK_PROFILE, "measured-7", "study", "study-7", "default")
#: vision-plan.md section 5: "at 0.5 m and at 0.7 m" (the distances of Vision 4).
DISTANCES_M: tuple[float, ...] = (0.5, 0.7)
RATE_LIMIT_PCT = TARGETS["spin_rate_rpm"].limit
AXIS_LIMIT_DEG = TARGETS["spin_axis_deg"].limit
#: Rule 3, part ``full``: the share of the shots with a measured spin (first value: the slow
#: wedge shots give ball images that touch, issue #100).
COVERAGE_MIN = 0.85
#: Rule 4: the limits of the orientation error of one image (dots with 1.5 degrees error;
#: vision-design.md section 8.7.1).
ORIENT_P95_MAX_DEG = 4.0
ORIENT_MAX_DEG = 5.0
#: The true flash of an image (module text): the largest distance between the centre of the
#: circle of the detector and the centre of the nearest true circle, in radii of that circle.
TRUE_FLASH_MAX_R = 0.25
#: The smallest distance to the centre of the second nearest true circle, in radii of the
#: nearest one. The real condition is the step of the ball between two flashes that the camera
#: sees: with a step of 0.75 radii or more (the sum of the two limits) an image within
#: ``TRUE_FLASH_MAX_R`` has a true flash (if it is not near the ball at rest); with a smaller
#: step it can have none. The smallest step that the detector separates (0.8 radii,
#: vision-design.md section 7.3, step 12) is not this condition: it is a step between two
#: detected images, and an image between them can be missing. In the part ``full`` the nearest
#: circle is 0.06 radii away at most and the second one 1.6 radii at least.
TRUE_FLASH_SECOND_MIN_R = 0.5
#: ``Image.flash_true`` of an image whose true flash cannot be found.
NO_TRUE_FLASH = -1
#: The live budget of the analysis of one shot (seconds). Reported, not a rule: the time
#: depends on the computer and on its load.
TIME_BUDGET_S = 2.0
#: The club groups of the report (``flopshot.synth.sets.clubs.CLUB_GROUPS``); the driver
#: shots of the low spin range are a group of their own.
GROUPS: tuple[str, ...] = ("driver-low", "driver", "woods", "hybrids", "irons", "wedges")
LOW_DRIVER_MAX_RPM = 2600.0


@dataclass(frozen=True, slots=True)
class Part:
    name: str
    sets: tuple[str, ...]
    count: int | None
    text: str
    profiles: tuple[str, ...] = PROFILES


PARTS: dict[str, Part] = {
    "ci": Part(
        "ci",
        (TARGET_SET,),
        6,
        "The small fixed part of each pull request: the first 6 shots of spin-placed (a low "
        "spin driver, a wood, a hybrid, two irons, a pitching wedge), full size.",
    ),
    "full": Part(
        "full",
        SETS,
        None,
        "The full run: all the shots of spin-placed and spin-nominal, full size, the profile "
        "measured.",
    ),
    "profiles": Part(
        "profiles",
        SETS,
        None,
        "The full run with each profile: all the shots of spin-placed and spin-nominal, full "
        "size, the profiles " + ", ".join(ALL_PROFILES) + ". The rules 1 to 4 apply to the "
        "profile measured; the other profiles are reported (issue #310).",
        ALL_PROFILES,
    ),
}
#: Rule 3, part ``ci``: the shots of the part (12: 6 at each distance) inside by reading (a).
#: The present count (12 of 12, development PC, analysis 0.9.0) less a margin of 1: a choice,
#: not a measured difference between platforms.
CI_MEASURED_MIN = 11


# ---------------------------------------------------------------- rows


@dataclass(frozen=True, slots=True)
class Shot:
    """One shot of the benchmark (one row of ``shots.csv``)."""

    profile: str
    set: str
    distance_m: float
    session_seed: int
    record: int
    club: str
    group: str
    truth_rate_rpm: float
    truth_axis_deg: float
    result: str
    method: str
    reason: str
    rate_rpm: float | None
    rate_sigma_rpm: float | None
    rate_status: str
    axis_deg: float | None
    axis_sigma_deg: float | None
    axis_status: str
    images_used: int
    image_reasons: str
    turns_candidates: int
    turns_disagree: bool
    model_rate_rpm: float | None
    time_s: float
    #: The time of the same record with the ball label ``normal`` (module text). ``None``: not
    #: measured (data of an earlier version).
    plain_time_s: float | None = None
    #: The number of flashes of the images that the fit of the spin step used
    #: (``SpinResult.flashes_used``, issue #307), or ``None`` (no measured spin, or data of an
    #: earlier version).
    flashes_used: int | None = None
    #: The names of the quality flags with the key ``spin_rate_rpm`` that apply (``;`` between
    #: them; the flags that can limit the status of the spin rate).
    spin_flags: str = ""
    #: The spin rate of the candidate of the number of turns with the smallest chi2 (RPM), or
    #: ``None`` (``SpinMeasurement.turns_by_data_rpm``).
    turns_by_data_rpm: float | None = None
    #: The moving ball images of the spin measurement with a true flash (module text), or
    #: ``None`` (data of an earlier version).
    images_true_flash: int | None = None
    #: Of these images, the images whose flash number given is not the true flash (issue #494).
    images_shifted: int | None = None
    #: The flash number given less the true flash, and the number of images, for the images of
    #: ``images_shifted``: ``-1:8`` (``;`` between two values). Empty: no shifted image.
    flash_shift: str = ""

    @property
    def flash_shifted(self) -> bool | None:
        """The shot has a shifted flash number (module text). ``None``: not known (no image with
        a true flash, or data of an earlier version)."""
        if not self.images_true_flash or self.images_shifted is None:
            return None
        return self.images_shifted > 0

    @property
    def measured_spin(self) -> bool:
        return self.method == "pattern"

    @property
    def status_measured(self) -> bool:
        """A measured spin whose two values have the status ``measured`` (issue #307)."""
        return (
            self.measured_spin and self.rate_status == "measured" and self.axis_status == "measured"
        )

    @property
    def rate_err_pct(self) -> float | None:
        if not self.measured_spin or self.rate_rpm is None:
            return None
        return 100.0 * (self.rate_rpm - self.truth_rate_rpm) / self.truth_rate_rpm

    @property
    def axis_err_deg(self) -> float | None:
        if not self.measured_spin or self.axis_deg is None:
            return None
        return (self.axis_deg - self.truth_axis_deg + 180.0) % 360.0 - 180.0

    @property
    def outside(self) -> bool:
        """A measured spin value with an error of its limit or more (rule 1). A spin axis
        ``None`` (a spin rate of less than 100 RPM) is outside: the truth has an axis. An error
        that is not a finite number (for example a ``nan`` in a CSV file) is outside."""
        if not self.measured_spin:
            return False
        r, a = self.rate_err_pct, self.axis_err_deg
        if r is None or a is None or not (math.isfinite(r) and math.isfinite(a)):
            return True
        return abs(r) >= RATE_LIMIT_PCT or abs(a) >= AXIS_LIMIT_DEG

    @property
    def inside_a(self) -> bool:
        return self.measured_spin and not self.outside

    @property
    def inside_b(self) -> bool:
        return self.inside_a and self.rate_status == "measured" and self.axis_status == "measured"

    @property
    def rate_z(self) -> float | None:
        r = self.rate_err_pct
        if r is None or not self.rate_sigma_rpm:
            return None
        return r / 100.0 * self.truth_rate_rpm / self.rate_sigma_rpm

    @property
    def axis_z(self) -> float | None:
        a = self.axis_err_deg
        if a is None or not self.axis_sigma_deg:
            return None
        return a / self.axis_sigma_deg


@dataclass(frozen=True, slots=True)
class Image:
    """One moving ball image of a marked ball (one row of ``images.csv``): the reason why it
    gives no orientation (empty: used), and the angle between its orientation and the truth.
    ``flash`` is the flash number that the associate step gave; ``error_deg`` is the error
    against the truth of that flash."""

    set: str
    distance_m: float
    record: int
    camera: str
    flash: int
    search: str
    reason: str
    error_deg: float | None
    #: The profile of the shot (data of an earlier version: ``measured``).
    profile: str = CHECK_PROFILE
    #: The flash that the image really shows (module text), ``NO_TRUE_FLASH`` when it cannot be
    #: found, or ``None`` (data of an earlier version).
    flash_true: int | None = None
    #: The distance between the centre of the circle of the detector and of the nearest true
    #: circle (px), or ``None`` (no circle to compare with, or data of an earlier version).
    centre_px: float | None = None
    #: The angle between the orientation and the truth of ``flash_true`` (degrees), or ``None``
    #: (no orientation, no true flash, or data of an earlier version).
    error_true_deg: float | None = None
    #: The image gives an orientation, or ``None`` (data of an earlier version).
    oriented: bool | None = None

    def checked_error_deg(self, against: str) -> float | None:
        """The error of rule 4 and of section 5 for a comparison of the data tables
        (``comparison``): ``AGAINST_TRUE``: against the true flash; without a true flash
        against the flash given. The other comparisons: against the flash given (module
        text)."""
        if against == AGAINST_TRUE and self.error_true_deg is not None:
            return self.error_true_deg
        return self.error_deg

    def without_error(self, against: str) -> bool:
        """The image has an orientation, but no error to compare (module text). Data of an
        earlier version: an image without a reason has an orientation."""
        oriented = not self.reason if self.oriented is None else self.oriented
        return oriented and self.checked_error_deg(against) is None


#: The comparisons of the orientation errors (``comparison``): against the true flash; against
#: the flash given, because no row has a true flash (data of an earlier version); against the
#: flash given, because only a part of the rows has a true flash.
AGAINST_TRUE = "true"
AGAINST_GIVEN = "given"
AGAINST_GIVEN_MIXED = "mixed"


def comparison(shots: Iterable[Shot], images: Iterable[Image]) -> str:
    """The comparison of the orientation errors for all the rows of the two data tables (module
    text): ``AGAINST_TRUE`` when each row has the values of the true flash (also
    ``NO_TRUE_FLASH``), ``AGAINST_GIVEN`` when no row has them, else ``AGAINST_GIVEN_MIXED``."""
    has = {s.images_true_flash is not None for s in shots}
    has |= {im.flash_true is not None for im in images}
    if has == {True, False}:
        return AGAINST_GIVEN_MIXED
    return AGAINST_GIVEN if has == {False} else AGAINST_TRUE


def true_flash(
    truth: Mapping[str, Any], camera: str, x: float, y: float
) -> tuple[int, float | None]:
    """The flash of ``truth.json`` that a ball image of ``camera`` with the centre (``x``, ``y``)
    of its circle really shows, or ``NO_TRUE_FLASH``, and the distance to the nearest true
    circle (px; ``None``: the camera sees no moving ball). By the geometry only (module
    text)."""
    moving: list[tuple[float, int, float]] = []
    rest: list[float] = []
    for f in truth.get("flashes") or ():
        c = (f.get("cameras") or {}).get(camera) or {}
        if c.get("x") is None or c.get("y") is None or not c.get("visible", True):
            continue
        dist = math.hypot(float(c["x"]) - x, float(c["y"]) - y)
        if f["at_rest"]:
            rest.append(dist)
        else:
            moving.append((dist, int(f[FLASH_KEY]), float(c["r"])))
    if not moving:
        return NO_TRUE_FLASH, None
    moving.sort()
    dist, flash, r = moving[0]
    if not dist <= TRUE_FLASH_MAX_R * r or (rest and min(rest) <= dist):
        return NO_TRUE_FLASH, dist
    if len(moving) > 1 and moving[1][0] < TRUE_FLASH_SECOND_MIN_R * r:
        return NO_TRUE_FLASH, dist
    return flash, dist


def group_of(club: str, truth_rate_rpm: float) -> str:
    from flopshot.synth.sets.clubs import CLUB_GROUPS

    for group, clubs in CLUB_GROUPS.items():
        if club in clubs:
            if group == "driver" and truth_rate_rpm <= LOW_DRIVER_MAX_RPM:
                return "driver-low"
            return group
    return "other"


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


# ---------------------------------------------------------------- the analysis of a session


def warm_up() -> None:
    """The warm-up of the spin step before the time of the first shot, as the capture app does
    for a marked ball (``flopshot.analysis.spin.warm_up``: the mark fields of the pattern and
    the grid of the search; once in each process, not a part of the time of a shot)."""
    from flopshot.analysis.spin import warm_up as spin_warm_up

    spin_warm_up()


#: The first marked shot of this process (``analyse_session``), else ``None``: a dictionary
#: with ``set``, ``distance_m``, ``record``, ``first_s`` (its time as the first shot of the
#: process, after ``warm_up``) and ``again_s`` (its time when it is analysed again at the end
#: of its session).
first_shot: dict[str, Any] | None = None
_shots_in_process = 0


def _error_deg(r: np.ndarray | None, truth: Mapping[int, np.ndarray], flash: int) -> float | None:
    """The angle between an orientation and the truth of a flash, or ``None``."""
    return None if r is None or flash not in truth else angle_deg(r, truth[flash])


def analyse_session(
    folder: Path,
    *,
    set_name: str,
    profile: str,
    distance_m: float,
    session_seed: int,
    detector: Any = None,
) -> tuple[list[Shot], list[Image]]:
    """Analyse each record of one session (``flopshot.analysis.analyse_record``, the time of
    each call) and compare the spin and the orientation of each image with ``truth.json``. The
    time of each record also with the ball label ``normal`` (``Shot.plain_time_s``; the order
    changes for each record in turn) and, for the first shot of the process, ``first_shot``
    (see the module text). The orientation of each image is compared with the truth of the flash
    given and with the truth of the flash that the image really shows (``true_flash``).
    ``detector``: for ``analyse_record`` (None: the usual detector)."""
    global first_shot, _shots_in_process
    from flopshot.analysis import analyse_record, record_input
    from flopshot.storage.reader import read_session, read_shot
    from flopshot.synth.calibration import SyntheticCalibrationProvider

    analyse = analyse_record if detector is None else partial(analyse_record, detector=detector)
    warm_up()
    data = read_session(Path(folder))
    provider = SyntheticCalibrationProvider()
    shots: list[Shot] = []
    images: list[Image] = []
    again = None

    def timed(one: Any) -> tuple[Any, float]:
        t0 = time.perf_counter()
        out = analyse(one)
        return out, time.perf_counter() - t0

    for index, ref in enumerate(data.records):
        rec = read_shot(ref.path, load_images=True)
        inp = record_input(data, ref.path, rec, provider)
        plain = replace(inp, labels=replace(inp.labels, ball="normal"))
        if _shots_in_process == 0:
            # Not timed: the first-call costs of the steps of a plain ball (module text).
            analyse(plain)
        if index % 2 == 0:  # the marked shot first
            res, dt = timed(inp)
            _plain_res, plain_dt = timed(plain)
        else:  # the plain shot first
            _plain_res, plain_dt = timed(plain)
            res, dt = timed(inp)
        _shots_in_process += 1
        if _shots_in_process == 1:
            first_shot = {"set": set_name, "distance_m": distance_m, "record": int(ref.number)}
            first_shot["first_s"] = round(dt, 3)
            again = inp
        truth = json.loads((Path(ref.path) / "truth.json").read_text(encoding="utf-8"))
        t_rate = float(truth["shot"]["spin_rate_rpm"])
        t_axis = float(truth["shot"]["spin_axis_deg"])
        flashes = (truth.get("objects") or {}).get("marked_ball", {}).get("flashes", [])
        t_ori = {int(f[FLASH_KEY]): np.asarray(f["R_unit_ball"], dtype=float) for f in flashes}
        q = res.quality.values
        sr, sa = q["spin_rate_rpm"], q["spin_axis_deg"]
        m = res.spin_measurement
        reasons: Counter[str] = Counter()
        shifts: Counter[int] = Counter()
        # The circle of each moving ball image, by the camera and the flash number given.
        circles = (
            {}
            if m is None
            else {(cam, b.flash): b.obs for cam, bs in res.association.moving.items() for b in bs}
        )
        for im in m.images if m is not None else ():
            obs = circles.get((im.camera, im.flash))
            shown, dist = (
                (NO_TRUE_FLASH, None)
                if obs is None
                else true_flash(truth, str(im.camera), float(obs.x), float(obs.y))
            )
            if shown != NO_TRUE_FLASH:
                shifts[int(im.flash) - shown] += 1
            reasons[im.reason or "used"] += 1
            images.append(
                Image(
                    set_name,
                    distance_m,
                    int(ref.number),
                    str(im.camera),
                    int(im.flash),
                    str(im.search),
                    im.reason or "",
                    _error_deg(im.R_unit_ball, t_ori, int(im.flash)),
                    profile,
                    shown,
                    None if dist is None else round(dist, 3),
                    _error_deg(im.R_unit_ball, t_ori, shown),
                    im.R_unit_ball is not None,
                )
            )
        club = str(rec.labels.club or "")
        spin_flags = ";".join(
            str(f.name)
            for f in getattr(res.quality, "flags", ())
            if "spin_rate_rpm" in tuple(f.keys)
        )
        used_flashes = (
            getattr(getattr(res, "spin", None), "flashes_used", None)
            if sr.method == "pattern"
            else None
        )
        # No spin measurement: the pipeline did not run the spin step (the fit of the
        # trajectory is not "ok"; each ball of these sets is marked).
        reason = "no_fit" if m is None else (m.reason or "")
        shots.append(
            Shot(
                profile=profile,
                set=set_name,
                distance_m=distance_m,
                session_seed=session_seed,
                record=int(ref.number),
                club=club,
                group=group_of(club, t_rate),
                truth_rate_rpm=t_rate,
                truth_axis_deg=t_axis,
                result=str(res.quality.result),
                method=str(sr.method or ""),
                reason=reason,
                rate_rpm=_num(sr.value),
                rate_sigma_rpm=_num(sr.uncertainty),
                rate_status=str(sr.status),
                axis_deg=_num(sa.value),
                axis_sigma_deg=_num(sa.uncertainty),
                axis_status=str(sa.status),
                images_used=reasons.get("used", 0),
                image_reasons=";".join(
                    f"{k}:{v}" for k, v in sorted(reasons.items()) if k != "used"
                ),
                turns_candidates=0 if m is None else int(m.turns_candidates),
                turns_disagree=False if m is None else bool(m.turns_disagree),
                model_rate_rpm=None if m is None else _num(m.model_rate_rpm),
                time_s=round(dt, 3),
                plain_time_s=round(plain_dt, 3),
                flashes_used=None if used_flashes is None else int(used_flashes),
                spin_flags=spin_flags,
                turns_by_data_rpm=None if m is None else _num(m.turns_by_data_rpm),
                images_true_flash=sum(shifts.values()),
                images_shifted=sum(v for k, v in shifts.items() if k),
                flash_shift=";".join(f"{k:+d}:{v}" for k, v in sorted(shifts.items()) if k),
            )
        )
    if again is not None and first_shot is not None:
        t0 = time.perf_counter()
        analyse(again)
        first_shot["again_s"] = round(time.perf_counter() - t0, 3)
    return shots, images


# ---------------------------------------------------------------- CSV


def _to_csv(rows: Sequence[Any], cls: type) -> str:
    names = [f.name for f in fields(cls)]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=names, lineterminator="\n")
    w.writeheader()
    for r in rows:
        d = asdict(r)
        w.writerow({k: "" if d[k] is None else d[k] for k in names})
    return buf.getvalue()


def _from_csv(text: str, cls: type) -> list[Any]:
    """The rows of a CSV file. A column that the file does not have (data of an earlier
    version) gets the default of the field."""
    out = []
    types = {f.name: f.type for f in fields(cls)}
    for row in csv.DictReader(io.StringIO(text)):
        kw: dict[str, Any] = {}
        for k, t in types.items():
            if k not in row:
                continue
            v = row.get(k, "")
            ts = str(t)
            if "None" in ts and v == "":
                kw[k] = None
            elif ts.startswith("float"):
                kw[k] = float(v)
            elif ts.startswith("int"):
                kw[k] = int(v)
            elif ts.startswith("bool"):
                kw[k] = v == "True"
            else:
                kw[k] = v
        out.append(cls(**kw))
    return out


def shots_csv(shots: Sequence[Shot]) -> str:
    return _to_csv(shots, Shot)


def images_csv(images: Sequence[Image]) -> str:
    return _to_csv(images, Image)


def read_shots_csv(text: str) -> list[Shot]:
    return _from_csv(text, Shot)


def read_images_csv(text: str) -> list[Image]:
    return _from_csv(text, Image)


def _profile_index(profile: str) -> int:
    return ALL_PROFILES.index(profile) if profile in ALL_PROFILES else len(ALL_PROFILES)


def _set_index(name: str) -> int:
    return SETS.index(name) if name in SETS else 9


def sort_key(s: Shot) -> tuple[Any, ...]:
    return (_profile_index(s.profile), s.profile, _set_index(s.set), s.distance_m, s.record)


def _keys(shots: Sequence[Shot]) -> list[tuple[str, str, float]]:
    """The (profile, set, distance) of the shots, in the sequence of the report."""
    return sorted(
        {(s.profile, s.set, s.distance_m) for s in shots},
        key=lambda k: (_profile_index(k[0]), k[0], _set_index(k[1]), k[2]),
    )


# ---------------------------------------------------------------- tables


def _med(v: Sequence[float]) -> float | None:
    return float(np.median(v)) if len(v) else None


def _pct(v: Sequence[float], p: float) -> float | None:
    return float(np.percentile(v, p)) if len(v) else None


def _rms(v: Sequence[float]) -> float | None:
    return float(math.sqrt(sum(x * x for x in v) / len(v))) if len(v) else None


def _f(v: float | None, fmt: str = ".2f") -> str:
    return "-" if v is None else format(v, fmt)


@dataclass(frozen=True, slots=True)
class Cell:
    """One row of the table of the errors (``cells.csv``)."""

    profile: str
    set: str
    distance_m: float
    group: str
    shots: int
    measured_spin: int
    #: Measured spins whose two values have the status ``measured`` (issue #307).
    status_measured: int
    inside_a: int
    inside_b: int
    outside: int
    required: int
    rate_err_median_pct: float | None
    rate_err_max_pct: float | None
    axis_err_median_deg: float | None
    axis_err_max_deg: float | None
    rate_z_rms: float | None
    axis_z_rms: float | None
    rate_z_above_3: int
    axis_z_above_3: int


def _cell(profile: str, set_name: str, d: float, group: str, rows: Sequence[Shot]) -> Cell:
    ms = [s for s in rows if s.measured_spin]
    er = [abs(s.rate_err_pct) for s in ms if s.rate_err_pct is not None]
    ea = [abs(s.axis_err_deg) for s in ms if s.axis_err_deg is not None]
    zr = [s.rate_z for s in ms if s.rate_z is not None]
    za = [s.axis_z for s in ms if s.axis_z is not None]
    return Cell(
        profile,
        set_name,
        d,
        group,
        len(rows),
        len(ms),
        sum(1 for s in ms if s.status_measured),
        sum(1 for s in rows if s.inside_a),
        sum(1 for s in rows if s.inside_b),
        sum(1 for s in rows if s.outside),
        TARGETS["spin_rate_rpm"].required(len(ms)),
        _med(er),
        max(er) if er else None,
        _med(ea),
        max(ea) if ea else None,
        _rms(zr),  # type: ignore[arg-type]
        _rms(za),  # type: ignore[arg-type]
        sum(1 for z in zr if abs(z) > 3.0),  # type: ignore[arg-type]
        sum(1 for z in za if abs(z) > 3.0),  # type: ignore[arg-type]
    )


def cell_rows(shots: Sequence[Shot]) -> list[Cell]:
    """For each profile, set and distance: each club group, then all the shots."""
    out = []
    for profile, set_name, d in _keys(shots):
        rows = [s for s in shots if (s.profile, s.set, s.distance_m) == (profile, set_name, d)]
        for g in GROUPS:
            sub = [s for s in rows if s.group == g]
            if sub:
                out.append(_cell(profile, set_name, d, g, sub))
        out.append(_cell(profile, set_name, d, "all", rows))
    return out


def cells_csv(cells: Sequence[Cell]) -> str:
    return _to_csv(cells, Cell)


@dataclass(slots=True)
class ImageErrors:
    """The orientation errors of the images of one camera (rule 4 and section 5)."""

    #: The errors (``Image.checked_error_deg``).
    errors: list[float] = field(default_factory=list)
    #: The images of ``errors`` without a true flash: their error is against the flash given.
    no_true_flash: int = 0
    #: The images with an orientation and without an error (``Image.without_error``).
    without_error: int = 0

    def add(self, im: Image, against: str) -> None:
        err = im.checked_error_deg(against)
        if err is not None:
            self.errors.append(err)
            self.no_true_flash += im.error_true_deg is None
        elif im.without_error(against):
            self.without_error += 1


def _image_groups(
    images: Iterable[Image], profile: str, against: str
) -> dict[tuple[str, float, str], ImageErrors]:
    """The orientation errors of rule 4 by (set, distance, camera): only the images of
    ``profile``; ``against``: the comparison of the data tables (``comparison``)."""
    by: dict[tuple[str, float, str], ImageErrors] = {}
    for im in images:
        if im.profile == profile:
            by.setdefault((im.set, _mm(im.distance_m), im.camera), ImageErrors()).add(im, against)
    return by


# ---------------------------------------------------------------- check


@dataclass(frozen=True, slots=True)
class CheckLine:
    rule: int
    ok: bool
    text: str


#: The cameras of rule 4.
CAMERAS: tuple[str, ...] = ("a", "b")


def part_counts(part: str) -> dict[str, int]:
    """The number of shots of each set of a part at each profile and distance (``PARTS``; for
    the part without a count, the ``full`` size of ``flopshot.synth.sets.plan.SPIN_SETS``)."""
    from flopshot.synth.sets.plan import SPIN_SETS

    p = PARTS[part]
    return {n: p.count if p.count is not None else SPIN_SETS[n].counts["full"] for n in p.sets}


def _mm(d: float) -> float:
    return round(float(d), 3)


def complete_line(shots: Sequence[Shot], part: str, complete: bool) -> CheckLine:
    """Rule 0: each set of the part at each profile of the part (``Part.profiles``) and each
    distance of ``DISTANCES_M`` has the records 1 to the number of shots of the part, there is
    no other shot, and the run is complete (``complete``: the value of ``run.json``)."""
    want = part_counts(part)
    profiles = PARTS[part].profiles
    have: dict[tuple[str, float, str], list[int]] = {}
    for s in shots:
        have.setdefault((s.profile, _mm(s.distance_m), s.set), []).append(s.record)
    wrong = []
    for profile in profiles:
        for d in DISTANCES_M:
            for name, n in want.items():
                got = have.pop((profile, _mm(d), name), [])
                if sorted(got) != list(range(1, n + 1)):
                    wrong.append(f"{profile} {d:g} m {name}: {len(got)} of {n} shots")
    wrong += [f"{p} {d:g} m {n}: not in the part" for (p, d, n) in sorted(have)]
    if not complete:
        wrong.append("the run is not complete")
    total = len(profiles) * len(DISTANCES_M) * sum(want.values())
    return CheckLine(
        0,
        not wrong and len(shots) == total,
        f"the shots of the part: {len(shots)} of {total}"
        + (f" ({'; '.join(wrong[:10])})" if wrong else ""),
    )


def check(
    shots: Sequence[Shot],
    images: Sequence[Image],
    part: str,
    *,
    complete: bool,
    profile: str = CHECK_PROFILE,
) -> list[CheckLine]:
    """The rules of the module text: rule 0 on all the shots, the other rules on the set
    ``spin-placed`` of the profile ``profile`` (the check: ``CHECK_PROFILE``; another profile
    only for the report of the profiles). ``complete``: the value ``complete`` of
    ``run.json``."""
    if part not in PARTS:
        raise ValueError(f"unknown part {part!r}")
    rows = [s for s in shots if s.set == TARGET_SET and s.profile == profile]
    lines = [complete_line(shots, part, complete)]
    out = [s for s in rows if s.outside]
    lines.append(
        CheckLine(
            1,
            not out and bool(rows),
            "no shots"
            if not rows
            else f"measured spin values outside the limits: {len(out)}"
            + (
                " ("
                + ", ".join(f"{s.distance_m:g} m record {s.record} {s.club}" for s in out[:10])
                + ")"
                if out
                else ""
            ),
        )
    )
    dists = sorted({s.distance_m for s in rows})
    for d in dists:
        sub = [s for s in rows if s.distance_m == d]
        ms = [s for s in sub if s.measured_spin]
        a = sum(1 for s in ms if s.inside_a)
        req = TARGETS["spin_rate_rpm"].required(len(ms))
        lines.append(
            CheckLine(
                2,
                bool(ms) and a >= req,
                f"{d:g} m: reading (a) {a} of {len(ms)} shots with a measured spin, {req} required",
            )
        )
    if part == "ci":
        a = sum(1 for s in rows if s.inside_a)
        lines.append(
            CheckLine(
                3,
                a >= CI_MEASURED_MIN,
                f"reading (a): {a} of {len(rows)} shots, {CI_MEASURED_MIN} required",
            )
        )
    else:
        for d in dists:
            sub = [s for s in rows if s.distance_m == d]
            n = sum(1 for s in sub if s.measured_spin)
            req = math.ceil(COVERAGE_MIN * len(sub) - 1e-9)
            lines.append(
                CheckLine(
                    3,
                    n >= req,
                    f"{d:g} m: shots with a measured spin {n} of {len(sub)}, {req} required",
                )
            )
    # The comparison of all the rows, not only of the rows of this profile (module text).
    against = comparison(shots, images)
    groups = {
        (d, cam): group
        for (set_name, d, cam), group in _image_groups(images, profile, against).items()
        if set_name == TARGET_SET
    }
    keys = sorted({(_mm(d), cam) for d in DISTANCES_M for cam in CAMERAS} | set(groups))
    for d, cam in keys:
        lines.append(_orientation_line(d, cam, groups.get((d, cam), ImageErrors()), against))
    return lines


def _orientation_line(d: float, cam: str, group: ImageErrors, against: str) -> CheckLine:
    """The line of rule 4 of one distance and camera. It tells the flash of the comparison, the
    images without a true flash and the images without an error (module text)."""
    where = f"{d:g} m camera {cam.upper()}"
    errs = group.errors
    lost = (
        f", {group.without_error} with an orientation and without an error (not in the rule)"
        if group.without_error or against != AGAINST_GIVEN
        else ""
    )
    if not errs:
        what = "no orientation error" if group.without_error else "no image with an orientation"
        return CheckLine(4, False, f"{where}: {what}" + (lost if group.without_error else ""))
    flash, no_true = "the flash number given", ""
    if against == AGAINST_GIVEN_MIXED:
        no_true = " (mixed data tables: only a part of the rows has a true flash)"
    elif against == AGAINST_TRUE:
        no_true = f", {group.no_true_flash} without a true flash"
        if group.no_true_flash < len(errs):
            flash = "the true flash"
            if group.no_true_flash:
                no_true += " (their error is against the flash number given)"
    bad = sum(1 for e in errs if not math.isfinite(e))
    p95, mx = _pct(errs, 95), max(errs)
    return CheckLine(
        4,
        bad == 0 and p95 is not None and p95 <= ORIENT_P95_MAX_DEG and mx <= ORIENT_MAX_DEG,
        f"{where}: orientation error against {flash} "
        f"95 % {p95:.2f} deg (at most {ORIENT_P95_MAX_DEG:g}), largest {mx:.2f} deg "
        f"(at most {ORIENT_MAX_DEG:g}), {len(errs)} images{no_true}{lost}"
        + (f", {bad} not a finite number" if bad else ""),
    )


# ---------------------------------------------------------------- report


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def _processes(jobs: Any) -> str:
    return "1 process" if jobs == 1 else f"{jobs} processes"


def _share(n: int, total: int) -> str:
    return f"{100.0 * n / total:.0f} %" if total else "-"


def _flash_text(profile: str) -> str:
    """The flashes of a profile: the count, the period and the flashes before the impact."""
    from flopshot.synth.sets.profiles import PROFILES as SYNTH_PROFILES

    p = SYNTH_PROFILES.get(profile)
    if p is None:
        return "-"
    return f"{p.count} x {p.period_us} us, {p.before} before the impact"


def _profiles_section(
    shots: Sequence[Shot], images: Sequence[Image], part: str, meta: Mapping[str, Any]
) -> list[str]:
    """Section 8: for each profile, the result that the rules 1 to 4 of ``check`` would give
    (issue #310). Only the profile ``CHECK_PROFILE`` is in the result of section 2."""
    profiles = sorted({s.profile for s in shots}, key=lambda p: (_profile_index(p), p))
    lines = [
        "## 8. The profiles",
        "",
        f"The rules 1 to 4 of section 2 on the set `{TARGET_SET}` of each profile (issue #310). "
        f"Only the profile `{CHECK_PROFILE}` is in the result of section 2; the other lines are "
        "reported, not a rule (a decision of the owner). The profile `default` has 1 flash "
        "before the impact, thus 2 moving ball flashes: a measured spin of it has the status "
        "`estimated` (flag `spin_few_flashes`, vision-design.md section 10.1).",
        "",
    ]
    rows = []
    for profile in profiles:
        sub = [s for s in shots if s.profile == profile and s.set == TARGET_SET]
        ms = [s for s in sub if s.measured_spin]
        res = check(shots, images, part, complete=True, profile=profile)
        fails = [f"rule {c.rule} ({c.text.split(':')[0]})" for c in res if c.rule and not c.ok]
        rows.append(
            (
                f"`{profile}`",
                _flash_text(profile),
                len(sub),
                len(ms),
                sum(1 for s in sub if s.inside_a),
                sum(1 for s in sub if s.inside_b),
                sum(1 for s in ms if s.status_measured),
                sum(1 for s in sub if s.outside),
                "pass" if not fails else "fail: " + ", ".join(fails),
            )
        )
    lines += _table(
        (
            "Profile",
            "Flashes",
            f"Shots `{TARGET_SET}`",
            "Measured",
            "(a)",
            "(b)",
            "Status `measured`",
            "Outside",
            "Rules 1 to 4",
        ),
        rows,
    )
    return lines


def _shifted_section(shots: Sequence[Shot], against: str) -> list[str]:
    """The shots with shifted flash numbers (module text; a part of section 5): reported, not a
    rule."""
    lines = [
        "**The shots with shifted flash numbers** (reported, not a rule; issue #494). A shot is "
        "shifted when the flash number that the associate step gave to one or more of its moving "
        "ball images is not the true flash of the image (each image of the spin measurement in "
        "the two cameras, also an image without an orientation; an image without a true flash "
        "does not count). Not known: the shots without an image with a true flash (for example "
        "without a trajectory fit). The benchmark does not correct the flash numbers.",
        "",
    ]
    if against == AGAINST_GIVEN:
        return [*lines, "Not measured: the data tables have no true flash (section 2)."]
    if against == AGAINST_GIVEN_MIXED:
        return [
            *lines,
            "Not measured: only a part of the rows of the data tables has a true flash (section "
            "2).",
        ]
    rows = []
    for key in _keys(shots):
        sub = [s for s in shots if (s.profile, s.set, s.distance_m) == key]
        shifted = [s for s in sub if s.flash_shifted]
        rows.append(
            (
                f"`{key[0]}`",
                f"`{key[1]}`",
                f"{key[2]:g} m",
                len(sub),
                f"**{len(shifted)}**",
                sum(1 for s in sub if s.flash_shifted is None),
                "; ".join(
                    f"record {s.record} {s.club}: {s.images_shifted} of {s.images_true_flash} "
                    f"images ({s.flash_shift})"
                    for s in sorted(shifted, key=sort_key)
                )
                or "-",
            )
        )
    lines += _table(
        (
            "Profile",
            "Set",
            "D",
            "Shots",
            "Shifted",
            "Not known",
            "The shifted shots (the flash number given less the true flash : images)",
        ),
        rows,
    )
    return lines


def _run_rows(meta: Mapping[str, Any]) -> list[tuple[str, str]]:
    t = meta.get("time_s", {})
    vers = ", ".join(f"analysis {v}" for v in meta.get("analysis_versions", []))
    sets = "; ".join(
        f"`{k}` {v['seed']} (sessions {', '.join(str(x) for x in v['session_seeds'])})"
        for k, v in meta.get("sets", {}).items()
    )
    return [
        (
            "Part",
            f"`{meta.get('part')}`: {PARTS[meta['part']].text}"
            if meta.get("part") in PARTS
            else str(meta.get("part")),
        ),
        ("Versions", vers or "-"),
        ("Commit", f"`{meta.get('commit')}`"),
        ("Date (UTC)", str(meta.get("created_utc"))),
        ("Profiles", ", ".join(f"`{p}`" for p in meta.get("profiles", []))),
        ("Distances", ", ".join(f"{d:g} m" for d in meta.get("distances_m", []))),
        ("Image size", str(meta.get("image_size"))),
        ("Shots", str(meta.get("shots", "-"))),
        ("Sets and seeds", sets or "-"),
        (
            "Time",
            f"{t.get('wall', '-')} s on {_processes(meta.get('jobs'))} (render "
            f"{t.get('render', '-')} s, of which {t.get('render_in_run', '-')} s in this run; "
            f"analysis {t.get('analysis', '-')} s; sums of the processes)"
            + (
                ". The render time of the sessions that this run did not make is the time of "
                'the run that made them (row "Load")'
                if t.get("render") != t.get("render_in_run")
                else ""
            ),
        ),
        ("Platform", str(meta.get("platform"))),
        ("Load", str(meta.get("load") or "not told")),
        ("Command", f"`{meta.get('command')}`"),
        ("Note", str(meta.get("note") or "-")),
    ]


OLD_DATA_TEXT = (
    "**The data tables of this report have no true flash** (they are of a version of the "
    "benchmark before the decision of 25 December 2026). Rule 4 and section 5 of this report "
    "thus use the error against the flash number given. A shot whose flash numbers are shifted "
    "by one then has the turn of the ball in one flash time as its orientation error, also when "
    "its orientations are right, and it can make rule 4 fail. This report cannot give the number "
    "of the shots with shifted flash numbers."
)
"""The text of the report for data of an earlier version (no true flash)."""

MIXED_DATA_TEXT = (
    "**The data tables of this report are mixed: only a part of the rows has a true flash** "
    "(rows of an earlier version of the benchmark and rows of a later one in the same tables). "
    "Rule 4 and section 5 of this report thus use the error against the flash number given for "
    "all the images: the true flash of a part of the rows cannot hide an error. A shot whose "
    "flash numbers are shifted by one then has the turn of the ball in one flash time as its "
    "orientation error, also when its orientations are right. This report does not give the "
    "number of the shots with shifted flash numbers."
)
"""The text of the report for data tables with a true flash in only a part of their rows."""

NOTES_FILE = "notes.md"
"""A text of a person in the data folder. The report gives it as its last section, "9. Notes"
(for example the analysis of a value of the tables, or numbers of other issues)."""


def markdown(
    shots: Sequence[Shot],
    images: Sequence[Image],
    meta: Mapping[str, Any],
    *,
    data_folder: str,
    notes: str = "",
) -> str:
    part = str(meta.get("part", "full"))
    against = comparison(shots, images)
    known = against == AGAINST_TRUE
    lines = [
        "# Vision 8 benchmark: measured spin of a marked ball",
        "",
        "This document is the error report of task V8-T4 (issue #105). A command makes it: do "
        "not edit it by hand. To make it again, run the command of section 1 "
        "(`software/host/README.md`). The data tables are in "
        f"[`{data_folder}/`]({data_folder}/): `shots.csv` (one row for each shot), "
        "`images.csv` (one row for each moving ball image), `cells.csv` (the table of section "
        "3) and `run.json` (the run).",
        "",
        LIMIT_TEXT
        + " The marked ball of the renderer has no dimples and no gloss, and the light model of "
        "the renderer is approximately the light model of the method (the method fits the light "
        "from the image). The pattern `a1` is provisional (#134). Nobody printed the jig: the "
        "placement error of 1.5 degrees is an assumption. The check with real shots is #136.",
        "",
        "## 1. The run",
        "",
    ]
    lines += _table(("Item", "Value"), _run_rows(meta))
    lines += [
        "",
        "## 2. The rule and the result",
        "",
        "The targets (vision-plan.md section 5, Vision 8): the error of the spin rate less than "
        f"{RATE_LIMIT_PCT:g} %, the error of the spin axis less than {AXIS_LIMIT_DEG:g} degrees, "
        "for 95 of 100 shots (vision-design.md section 10.2), at 0.5 m and at 0.7 m. The "
        f"targets apply to the set `{TARGET_SET}` (the dots of the ball moved by 1.5 degrees; "
        "owner decision 4 of 17 December 2026). The analysis uses the nominal pattern. The set "
        f"`{NOMINAL_SET}` (the same shots and balls with the nominal dots) is reported only.",
        "",
        "Which shots count:",
        "",
        "- A shot has a **measured spin** when the spin rate has the method `pattern`. A shot "
        "without a measured spin has the spin of the spin model (or none). It is not in the rule "
        "of the errors (rule 2), and it counts against the share of the shots with a measured "
        "spin (rule 3). The table of section 4 gives the reason of each such shot.",
        "- Reading (a): a measured spin with the two errors less than the limits, whatever the "
        "status. Reading (b): reading (a), and the two values have the status `measured`. The "
        "rules use reading (a); the tables give both.",
        "- A spin axis error is the difference of the angles (degrees). A measured spin without "
        "a spin axis (a spin rate of less than 100 RPM) is outside.",
        "- The share of the status `measured` (issue #307): of the shots with a measured spin, "
        "the shots whose two spin values have the status `measured`. Section 4 gives it for "
        "each profile, set and distance, with the flags that limit the status. It is reported, "
        "not a rule.",
        f"- The rules 1 to 4 apply to the profile `{CHECK_PROFILE}` only (the measured unit of "
        "the owner). The other profiles of the part `profiles` are reported: section 8 gives "
        "for each of them the result that the rules 1 to 4 would give (issue #310; a decision "
        "of the owner).",
        "",
        "The rules:",
        "",
        "0. The shots are the part: each set of the part at each profile of the part and at "
        "each distance (0.5 m and 0.7 m) with all its shots, no other shot, and the run is "
        "complete. A run of only a part of the sets, shots, profiles or distances does not pass.",
        "",
        f"The other rules apply to the set `spin-placed` of the profile `{CHECK_PROFILE}`, each "
        "distance:",
        "",
        "1. No measured spin value (each status) has an error of the limit or more. A value that "
        "is not a finite number counts as outside.",
        "2. Reading (a) for 95 of 100 of the shots with a measured spin.",
        f"3. Part `full`: {round(COVERAGE_MIN * 100)} of 100 of the shots or more have a measured "
        f"spin. Part `ci`: {CI_MEASURED_MIN} shots or more of the part inside by reading (a).",
        "4. The orientation error of one image against "
        + (
            "its true flash (the flash that the image really shows)"
            if known
            else "the flash number given (the data tables of this report cannot give the "
            "comparison with the true flash of each image, below)"
        )
        + f", for each camera: 95 % of the images within {ORIENT_P95_MAX_DEG:g} "
        f"degrees and none above {ORIENT_MAX_DEG:g} degrees. A camera without an image with an "
        "orientation fails.",
        "",
        "The true flash of rule 4 (issue #305): the owner decided on 25 December 2026 that the "
        "benchmark compares the orientation of an image with the truth of the flash that the "
        "image really shows, not of the flash number that the associate step gave. The limits "
        "of rule 4 did not change. The true flash is the flash whose true circle in the same "
        "camera is nearest to the circle of the image; the orientation has no part in this "
        "selection. It cannot be found when the distance of the two centres is more than "
        f"{TRUE_FLASH_MAX_R:g} radii, when the second nearest true circle is less than "
        f"{TRUE_FLASH_SECOND_MIN_R:g} radii away, or when the ball at rest is as near or nearer: "
        "such an image keeps the error against the flash number given. "
        + (
            "When the truth does not have that flash number either, the image has no error: rule "
            "4 does not use it, and its line gives the number of such images. Section 5 gives "
            "the two errors and the shots with shifted flash numbers (issue #494)."
            if known
            else "Section 5 of this report gives only the error against the flash number given."
        ),
        "",
        *([] if known else [OLD_DATA_TEXT if against == AGAINST_GIVEN else MIXED_DATA_TEXT, ""]),
        "Rule 4 checks only a part of the limit of the orientation error of one image of "
        "vision-design.md section 8.7.1: the 95 % value and the largest value of the set "
        "`spin-placed`. The median of 2 degrees and the limit of 0.5 degrees of the nominal dots "
        f"(set `{NOMINAL_SET}`) are not checked; section 5 gives the values of that set."
        + (
            ""
            if known
            else f" With the flash number given, the set `{NOMINAL_SET}` is above the limit of the "
            "nominal dots in the shots with shifted flash numbers: the error is then the turn of "
            "the ball in one flash time, not an error of the orientation or of the spin."
        ),
        "",
        "Result:",
        "",
    ]
    res = check(shots, images, part, complete=meta.get("complete") is True)
    lines += [f"- {'PASS' if c.ok else 'FAIL'} rule {c.rule}: {c.text}" for c in res]
    ok = all(c.ok for c in res)
    lines += ["", f"**The check of the targets ({part}): {'pass' if ok else 'fail'}.**", ""]

    cells = cell_rows(shots)
    lines += [
        "## 3. Errors by profile, set, distance and club group",
        "",
        "Measured: shots with a measured spin. Status `measured`: measured spins whose two values "
        "have the status `measured` (issue #307). Outside: measured spin values with an error of "
        "the limit or more (rule 1). Required: 95 of 100 of the shots with a measured spin. "
        "Errors: absolute values. z: the error divided by the uncertainty (an honest "
        "uncertainty gives an RMS of approximately 1 and few values above 3); the uncertainty of "
        "the spin axis contains the uncertainty of the level. `driver-low`: driver shots of "
        f"{LOW_DRIVER_MAX_RPM:g} RPM or less. The club groups are given for the profile "
        f"`{CHECK_PROFILE}`; for the other profiles only all the shots (`cells.csv` has each "
        "group).",
        "",
    ]
    lines += _table(
        (
            "Profile",
            "Set",
            "D",
            "Group",
            "Shots",
            "Measured",
            "Status `measured`",
            "(a)",
            "(b)",
            "Outside",
            "Required",
            "Rate error median / max (%)",
            "Axis error median / max (deg)",
            "Rate z RMS / > 3",
            "Axis z RMS / > 3",
        ),
        (
            (
                f"`{c.profile}`",
                f"`{c.set}`",
                f"{c.distance_m:g} m",
                f"**{c.group}**" if c.group == "all" else c.group,
                c.shots,
                c.measured_spin,
                c.status_measured,
                c.inside_a,
                c.inside_b,
                c.outside,
                c.required,
                f"{_f(c.rate_err_median_pct)} / {_f(c.rate_err_max_pct)}",
                f"{_f(c.axis_err_median_deg)} / {_f(c.axis_err_max_deg)}",
                f"{_f(c.rate_z_rms)} / {c.rate_z_above_3}",
                f"{_f(c.axis_z_rms)} / {c.axis_z_above_3}",
            )
            for c in cells
            if c.group == "all" or c.profile == CHECK_PROFILE
        ),
    )

    keys = _keys(shots)

    def sub_of(key: tuple[str, str, float]) -> list[Shot]:
        return [s for s in shots if (s.profile, s.set, s.distance_m) == key]

    lines += [
        "",
        "## 4. Shots without a measured spin, and the status",
        "",
        "Reason: the reason of the spin step (`no_images`: too few moving ball images give an "
        "orientation; `no_anchor`, `few_orientations`, `fit_failed`, `rate_too_high`, "
        "`turns_unknown`, `error`: vision-design.md section 8.7.1 step 6), or `no_fit` (the fit "
        "of the trajectory is not `ok`: the spin step does not run). Image reasons: the "
        "reasons of the images of the shot (vision-design.md section 8.7.1 step 4).",
        "",
        "The share of the status `measured` (issue #307): of the shots with a measured spin, "
        "the shots whose spin rate and spin axis both have the status `measured`. Flags of the "
        "`estimated` spins: the quality flags with the key `spin_rate_rpm` of the measured spins "
        "that are not `measured` (vision-design.md section 10.1; for example "
        "`spin_few_flashes`: the images of the spin come from fewer than 3 flashes), and `top "
        "spin` (a spin axis of more than 90 degrees from back spin, section 8.7.1 step 10). "
        "Flashes used: the smallest and the median number of flashes of the images of the fit "
        "of the spin step.",
        "",
    ]
    rows = []
    for key in keys:
        sub = sub_of(key)
        no = [s for s in sub if not s.measured_spin]
        ms = [s for s in sub if s.measured_spin]
        n_meas = sum(1 for s in ms if s.status_measured)
        reasons = Counter(s.reason or "-" for s in no)
        causes: Counter[str] = Counter()
        for s in ms:
            if s.status_measured:
                continue
            names = [n for n in s.spin_flags.split(";") if n]
            if s.axis_deg is not None and abs(s.axis_deg) > 90.0:
                names.append("top spin")
            for n in names or ["-"]:
                causes[n] += 1
        used = [s.flashes_used for s in ms if s.flashes_used is not None]
        detail = "; ".join(
            f"record {s.record} {s.club} {s.reason or '-'} ({s.image_reasons or '-'})" for s in no
        )
        rows.append(
            (
                f"`{key[0]}`",
                f"`{key[1]}`",
                f"{key[2]:g} m",
                len(sub),
                len(no),
                ", ".join(f"{k} {v}" for k, v in sorted(reasons.items())) or "-",
                f"**{n_meas} of {len(ms)} ({_share(n_meas, len(ms))})**",
                ", ".join(f"{k} {v}" for k, v in sorted(causes.items())) or "-",
                f"{min(used)} / {_f(_med(used), '.0f')}" if used else "-",
                detail or "-",
            )
        )
    lines += _table(
        (
            "Profile",
            "Set",
            "D",
            "Shots",
            "No measured spin",
            "Reasons",
            "Status `measured` (share)",
            "Flags of the `estimated` spins",
            "Flashes used min / median",
            "The shots without a measured spin",
        ),
        rows,
    )
    ms_all = [s for s in shots if s.measured_spin]
    n_all = sum(1 for s in ms_all if s.status_measured)
    lines += [
        "",
        f"All profiles and sets: {n_all} of {len(ms_all)} measured spins "
        f"({_share(n_all, len(ms_all))}) have the status `measured`.",
        "",
        "## 5. Orientation error of one image",
        "",
        "The angle between the orientation of the ball in one moving ball image and the truth, "
        "for the images that give an orientation (`images.csv`). Reasons: the images that give "
        "no orientation.",
        "",
    ]
    if known:
        lines += [
            "Median, 95 % and largest: against the true flash of the image (section 2, rule 4; "
            "`error_true_deg`). Largest against the flash given: against the flash number of the "
            "associate step (`error_deg`); it is larger when the flash numbers of a shot are "
            "shifted. No true flash: the images whose true flash cannot be found and whose error "
            "against the flash given is in the first three values.",
            "",
        ]
    else:
        lines += [
            (
                "The data tables have no true flash (section 2)"
                if against == AGAINST_GIVEN
                else "Only a part of the rows of the data tables has a true flash (section 2)"
            )
            + ": all the errors of this table are against the flash number given.",
            "",
        ]
    # Data of an earlier version: only when there is such an image.
    show_lost = against != AGAINST_GIVEN or any(im.without_error(against) for im in images)
    if show_lost:
        lines += [
            "Without an error: the images with an orientation that have no error, because there "
            "is no truth to compare with (no true flash, and the truth does not have the flash "
            "number given). They are not in the other numbers of the table and not in rule 4.",
            "",
        ]
    by4: dict[tuple[str, str, float, str], list[Image]] = {}
    for im in images:
        by4.setdefault((im.profile, im.set, im.distance_m, im.camera), []).append(im)
    rows = []
    for k4 in sorted(by4, key=lambda k: (_profile_index(k[0]), k[0], _set_index(k[1]), k[2], k[3])):
        group = ImageErrors()
        for im in by4[k4]:
            group.add(im, against)
        errs = group.errors
        given = [im.error_deg for im in by4[k4] if im.error_deg is not None]
        rc = Counter(im.reason or "used" for im in by4[k4])
        rows.append(
            (
                f"`{k4[0]}`",
                f"`{k4[1]}`",
                f"{k4[2]:g} m",
                k4[3].upper(),
                len(errs),
                _f(_med(errs)),
                _f(_pct(errs, 95)),
                _f(max(errs) if errs else None),
                *((_f(max(given) if given else None), group.no_true_flash) if known else ()),
                *((group.without_error,) if show_lost else ()),
                ", ".join(f"{k} {v}" for k, v in sorted(rc.items()) if k != "used") or "-",
            )
        )
    lines += _table(
        (
            "Profile",
            "Set",
            "D",
            "Camera",
            "Images",
            "Median (deg)",
            "95 % (deg)",
            "Largest (deg)",
            *(("Largest against the flash given (deg)", "No true flash") if known else ()),
            *(("Without an error",) if show_lost else ()),
            "Reasons",
        ),
        rows,
    )
    lines += ["", *_shifted_section(shots, against)]

    lines += [
        "",
        "## 6. Time of the analysis of one shot",
        "",
        f"The time of `analyse_record` for each shot, against the live budget of "
        f"{TIME_BUDGET_S:g} s (reported, not a rule). The mark fields of the pattern and the "
        "grid of the search of all orientations are made before the first shot of each process "
        "(the warm-up of the spin step). The run had "
        f'{_processes(meta.get("jobs"))} at the same time (row "Load" of section 1): a time '
        "with more than one process, or with other work on the computer, is longer than the "
        "time of a computer that does only this analysis.",
        "",
    ]
    lines += [
        "Marked: the time of the marked shot (`time_s`). Plain: the time of the same record "
        "with the ball label `normal` (a plain ball, no spin step; `plain_time_s`), in the same "
        "process directly before or after the marked shot: the same computer, load and images. "
        "The order changes for each record in turn (the index of the record in its session: "
        "even, the marked shot first; odd, the plain shot first), thus a cache that the first "
        "analysis of a record makes warm helps the two times equally. Ratio: "
        "the median of the marked times divided by the median of the plain times. Marked - "
        "plain: the median and the largest difference of the two times of one shot (the cost "
        "of the marked ball).",
        "",
    ]
    rows = []
    for key in keys:
        sub = sub_of(key)
        t = [s.time_s for s in sub]
        p = [s.plain_time_s for s in sub if s.plain_time_s is not None]
        diff = [s.time_s - s.plain_time_s for s in sub if s.plain_time_s is not None]
        tm, pm = _med(t), _med(p)
        rows.append(
            (
                f"`{key[0]}`",
                f"`{key[1]}`",
                f"{key[2]:g} m",
                len(t),
                _f(tm),
                _f(_pct(t, 90)),
                _f(max(t)),
                sum(1 for x in t if x > TIME_BUDGET_S),
                _f(pm),
                _f(max(p) if p else None),
                sum(1 for x in p if x > TIME_BUDGET_S) if p else "-",
                _f(tm / pm if tm is not None and pm else None),
                f"{_f(_med(diff))} / {_f(max(diff) if diff else None)}",
            )
        )
    lines += _table(
        (
            "Profile",
            "Set",
            "D",
            "Shots",
            "Marked median (s)",
            "Marked 90 % (s)",
            "Marked largest (s)",
            "Marked above 2 s",
            "Plain median (s)",
            "Plain largest (s)",
            "Plain above 2 s",
            "Ratio",
            "Marked - plain median / largest (s)",
        ),
        rows,
    )
    firsts = meta.get("first_shots") or []
    lines += [
        "",
        "The first marked shot of a process (after the warm-up of the spin step and after one "
        "analysis of the same record as a plain ball, not timed: thus the time does not contain "
        "the first-call costs of the steps of a plain ball), and the same shot analysed again "
        "at the end of its session: "
        + (
            "; ".join(
                f"`{f.get('set')}` {_num(f.get('distance_m')) or 0:g} m record {f.get('record')}: "
                f"{_f(_num(f.get('first_s')))} s, again {_f(_num(f.get('again_s')))} s"
                for f in firsts
            )
            if firsts
            else "not measured"
        )
        + ".",
        "",
        "## 7. Number of turns",
        "",
        "The candidates of the number of turns that fit the images (vision-design.md section "
        "8.7.1 step 7), for the shots with a measured spin of each profile. Not the best fit: "
        "the shots where the spin model selected a candidate that is not the candidate with "
        "the smallest chi2 (`turns_disagree`). Wrong turns: shots with a measured spin rate "
        f"error of {RATE_LIMIT_PCT:g} % or more and more than one candidate.",
        "",
    ]
    rows = []
    for profile in sorted({s.profile for s in shots}, key=lambda p: (_profile_index(p), p)):
        ms = [s for s in shots if s.profile == profile and s.measured_spin]
        turns = Counter(s.turns_candidates for s in ms)
        dis = [s for s in ms if s.turns_disagree]
        wrong = [
            s
            for s in ms
            if s.turns_candidates > 1
            and (s.rate_err_pct is None or abs(s.rate_err_pct) >= RATE_LIMIT_PCT)
        ]
        rows.append(
            (
                f"`{profile}`",
                _flash_text(profile),
                len(ms),
                ", ".join(f"{k}: {v}" for k, v in sorted(turns.items())) or "-",
                len(dis),
                "; ".join(
                    f"`{s.set}` {s.distance_m:g} m record {s.record} {s.club}: truth "
                    f"{s.truth_rate_rpm:.0f} RPM, result {_f(s.rate_rpm, '.0f')} RPM, best fit "
                    f"{_f(s.turns_by_data_rpm, '.0f')} RPM, model {_f(s.model_rate_rpm, '.0f')} RPM"
                    for s in dis
                )
                or "-",
                len(wrong),
            )
        )
    lines += _table(
        (
            "Profile",
            "Flashes",
            "Measured spins",
            "Candidates: shots",
            "Not the best fit",
            "The shots that are not the best fit",
            "Wrong turns",
        ),
        rows,
    )
    lines += ["", *_profiles_section(shots, images, part, meta), ""]
    if notes.strip():
        lines += [
            "## 9. Notes",
            "",
            f"Written by a person, not by the command (the file `{data_folder}/{NOTES_FILE}`).",
            "",
            notes.strip(),
            "",
        ]
    return "\n".join(lines)


def write_cells(folder: Path, shots: Sequence[Shot]) -> None:
    """Write ``cells.csv`` only: the command ``report`` does not change the other data tables
    (data of an earlier version keep their columns)."""
    cells = cell_rows(sorted(shots, key=sort_key))
    write_text_atomic(Path(folder) / "cells.csv", cells_csv(cells))


def write_data(
    folder: Path, shots: Sequence[Shot], images: Sequence[Image], meta: Mapping[str, Any]
) -> None:
    """Write ``shots.csv``, ``images.csv``, ``cells.csv`` and ``run.json``."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    shots = sorted(shots, key=sort_key)
    images = sorted(
        images,
        key=lambda i: (
            _profile_index(i.profile),
            i.profile,
            _set_index(i.set),
            i.distance_m,
            i.record,
            i.camera,
            i.flash,
        ),
    )
    for name, text in (
        ("shots.csv", shots_csv(shots)),
        ("images.csv", images_csv(images)),
        ("run.json", json.dumps(dict(meta), indent=1, sort_keys=True) + "\n"),
    ):
        write_text_atomic(folder / name, text)
    write_cells(folder, shots)


def read_data(folder: Path) -> tuple[list[Shot], list[Image], dict[str, Any]]:
    folder = Path(folder)
    shots = read_shots_csv((folder / "shots.csv").read_text(encoding="utf-8"))
    images = read_images_csv((folder / "images.csv").read_text(encoding="utf-8"))
    meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    return shots, images, meta
