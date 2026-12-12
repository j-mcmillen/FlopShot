"""The comparison of the analysis result with ``truth.json`` (vision-design.md sections 7.3 and
12.5; shot record format, sections 12.4, 12.8 and 13).

- One ``ShotRow`` for each shot and each value: the error (absolute; percent where the target
  is a percent; the difference of two angles wrapped to -180 to +180 degrees), the status,
  and if the shot counts and is inside the target.
- A value counts for a target only if its status is ``measured`` (shot record format,
  section 12.4) and the result comes from the two cameras (section 12.8: a result from one
  camera only does not count). A shot that does not count stays in the number of shots M: it
  is not inside the target.
- A shot without a true value for the key (``null`` in ``truth.json``) is not in M. The club
  speed has a true value only if ``truth.json`` has the object ``club`` (``objects.club``,
  shot record format section 13.4): ``shot.club_speed_mps`` of a shot without a club in the
  images is the speed of the planned shot, not a value that the images can give (task V6-T2,
  decision D9 of Vision 6). This changes the CS row "all": the shots of the sets without a
  club are no longer in M.
- ``summarise``: "N of M shots inside the target" and the rule "95 of 100" for each value,
  the counts by status, and the error statistics, for all shots and by set, distance and
  club.
- ``CentreRow`` and ``centre_check``: the ball centres of the analysis against the truth
  image coordinates, and the check of the reported uncertainty of section 7.3.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from flopshot.benchmark.interface import (
    CentreReport,
    cameras_used,
    centre_reports,
    flag_names,
    two_cameras,
    value_of,
)
from flopshot.benchmark.targets import (
    ANGLE_KEYS,
    PERCENT,
    SHOT_KEYS,
    TARGETS,
    Z_MEAN_RANGE,
    Z_SD_RANGE,
)
from flopshot.storage.fields import FLASH_KEY

ALL = "all"
GROUP_KINDS = ("all", "set", "distance", "club")
NO_CLUB = "(no club)"


@dataclass(frozen=True, slots=True)
class RecordOutcome:
    """The analysis of one record and its truth.

    ``result`` is None when the analysis stopped with an exception; ``error`` gives it.
    """

    set_name: str
    session: str
    session_id: str
    record: int
    club: str | None
    distance_m: float | None
    truth: Mapping[str, Any]
    result: Any
    error: str | None = None
    floor_px: float = 0.25

    @property
    def club_group(self) -> str:
        return self.club or NO_CLUB

    @property
    def distance_group(self) -> str:
        return "unknown" if self.distance_m is None else f"{self.distance_m:.2f} m"

    def group(self, kind: str) -> str:
        if kind == "set":
            return self.set_name
        if kind == "distance":
            return self.distance_group
        if kind == "club":
            return self.club_group
        return ALL


def wrap_deg(d: float) -> float:
    """A difference of two angles in -180 to +180 degrees (+180 for -180)."""
    w = math.fmod(d + 180.0, 360.0)
    if w < 0:
        w += 360.0
    out = w - 180.0
    return 180.0 if out == -180.0 else out


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


@dataclass(frozen=True, slots=True)
class ShotRow:
    set_name: str
    session: str
    record: int
    club: str
    distance: str
    key: str
    truth: float | None
    value: float | None
    uncertainty: float | None
    status: str
    method: str | None
    confidence: float | None
    cameras: str
    flags: str
    counts: bool
    error: float | None
    error_pct: float | None
    target_error: float | None
    inside: bool | None
    z: float | None
    analysis_error: str

    @property
    def in_m(self) -> bool:
        """True if the shot is in the number of shots M of this key (it has a true value)."""
        return self.truth is not None


def _truth_value(outcome: RecordOutcome, key: str) -> float | None:
    """The true value of a shot data key, or ``None`` (not in M). The club speed only with the
    object ``club`` in ``truth.json`` (see the module text)."""
    truth = outcome.truth if isinstance(outcome.truth, Mapping) else {}
    if key == "club_speed_mps":
        objects = truth.get("objects")
        if not isinstance(objects, Mapping) or not objects.get("club"):
            return None
    shot = truth.get("shot")
    return _num(shot.get(key)) if isinstance(shot, Mapping) else None


def compare_record(outcome: RecordOutcome) -> list[ShotRow]:
    """One row for each shot data key."""
    result = outcome.result
    cams = "" if result is None else "+".join(cameras_used(result))
    flags = "" if result is None else " ".join(flag_names(result))
    two = result is not None and two_cameras(result)
    rows: list[ShotRow] = []
    for key in SHOT_KEYS:
        target = TARGETS[key]
        truth = _truth_value(outcome, key)
        v = value_of(result, key)
        error = error_pct = target_error = z = None
        if truth is not None and v.value is not None:
            error = v.value - truth
            if key in ANGLE_KEYS:
                error = wrap_deg(error)
            if truth != 0.0:
                error_pct = 100.0 * error / abs(truth)
            target_error = error_pct if target.kind == PERCENT else error
            if v.uncertainty is not None and v.uncertainty > 0.0:
                z = error / v.uncertainty
        counts = v.status == "measured" and two
        inside: bool | None = None
        if truth is not None:
            inside = bool(counts and target_error is not None and abs(target_error) < target.limit)
        rows.append(
            ShotRow(
                set_name=outcome.set_name,
                session=outcome.session,
                record=outcome.record,
                club=outcome.club_group,
                distance=outcome.distance_group,
                key=key,
                truth=truth,
                value=v.value,
                uncertainty=v.uncertainty,
                status=v.status,
                method=v.method,
                confidence=v.confidence,
                cameras=cams,
                flags=flags,
                counts=counts,
                error=error,
                error_pct=error_pct,
                target_error=target_error,
                inside=inside,
                z=z,
                analysis_error=outcome.error or "",
            )
        )
    return rows


# ---------------------------------------------------------------- summary


@dataclass(frozen=True, slots=True)
class Stats:
    n: int
    mean: float | None
    sd: float | None
    rms: float | None
    p95_abs: float | None
    max_abs: float | None


def stats(values: Sequence[float]) -> Stats:
    """Mean, sample standard deviation, RMS, 95th percentile and maximum of the absolute
    values."""
    a = np.asarray(values, dtype=np.float64)
    n = int(a.size)
    if n == 0:
        return Stats(0, None, None, None, None, None)
    absolute = np.abs(a)
    return Stats(
        n=n,
        mean=float(a.mean()),
        sd=float(a.std(ddof=1)) if n > 1 else None,
        rms=float(math.sqrt(float(np.mean(a * a)))),
        p95_abs=float(np.percentile(absolute, 95)),
        max_abs=float(absolute.max()),
    )


@dataclass(frozen=True, slots=True)
class SummaryRow:
    group_kind: str
    group: str
    key: str
    shots: int
    measured: int
    estimated: int
    none: int
    one_camera: int
    failed: int
    counted: int
    inside: int
    required: int
    verdict: str
    error: Stats
    z: Stats
    estimated_error: Stats

    def text(self) -> str:
        return f"{self.inside} of {self.shots} shots"


PASS = "pass"
FAIL = "fail"
NO_SHOTS = "no shots"


def summary_row(group_kind: str, group: str, key: str, rows: Iterable[ShotRow]) -> SummaryRow:
    target = TARGETS[key]
    mine = [r for r in rows if r.key == key and r.in_m]
    m = len(mine)
    inside = sum(1 for r in mine if r.inside)
    required = target.required(m)
    verdict = NO_SHOTS if m == 0 else PASS if inside >= required else FAIL
    counted = [r for r in mine if r.counts]
    return SummaryRow(
        group_kind=group_kind,
        group=group,
        key=key,
        shots=m,
        measured=sum(1 for r in mine if r.status == "measured"),
        estimated=sum(1 for r in mine if r.status == "estimated"),
        none=sum(1 for r in mine if r.status == "none"),
        one_camera=sum(1 for r in mine if r.status != "none" and r.cameras != "a+b"),
        failed=sum(1 for r in mine if r.analysis_error),
        counted=len(counted),
        inside=inside,
        required=required,
        verdict=verdict,
        error=stats([r.target_error for r in counted if r.target_error is not None]),
        z=stats([r.z for r in counted if r.z is not None]),
        estimated_error=stats(
            [r.target_error for r in mine if r.status == "estimated" and r.target_error is not None]
        ),
    )


def groups(outcomes: Sequence[RecordOutcome], kind: str) -> list[str]:
    if kind == ALL:
        return [ALL]
    return sorted({o.group(kind) for o in outcomes})


def summarise(outcomes: Sequence[RecordOutcome], rows: Sequence[ShotRow]) -> list[SummaryRow]:
    """The summary rows: for each kind of group (all, set, distance, club), each group and
    each key."""
    by_record = {(o.session, o.record): o for o in outcomes}
    out: list[SummaryRow] = []
    for kind in GROUP_KINDS:
        for group in groups(outcomes, kind):
            mine = [r for r in rows if by_record[(r.session, r.record)].group(kind) == group]
            for key in SHOT_KEYS:
                out.append(summary_row(kind, group, key, mine))
    return out


# ---------------------------------------------------------------- ball centres


@dataclass(frozen=True, slots=True)
class CentreRow:
    set_name: str
    session: str
    record: int
    camera: str
    frame: int
    flash: int | None
    at_rest: bool
    truth_x: float
    truth_y: float
    truth_r: float
    truth_centre_x: float | None
    truth_centre_y: float | None
    x: float
    y: float
    r: float
    sigma_xy: float
    sigma_r: float
    dx: float
    dy: float
    dr: float
    dcx: float | None
    dcy: float | None
    floor_px: float
    #: The truth image is in the contact phase (``in_contact`` of the flash in ``truth.json``,
    #: shot record format section 13.2): the ball on the club face, not on the line of the
    #: free flight.
    in_contact: bool = False

    @property
    def zx(self) -> float:
        return self.dx / self.sigma_xy

    @property
    def zy(self) -> float:
        return self.dy / self.sigma_xy

    @property
    def zr(self) -> float:
        return self.dr / self.sigma_r


def _truth_flash(truth: Mapping[str, Any], c: CentreReport) -> Mapping[str, Any] | None:
    """The flash of ``truth.json`` of a moving ball centre (None for the ball at rest)."""
    if c.at_rest:
        return None
    for f in truth.get("flashes") or ():
        if f.get("frame") == c.frame and f.get(FLASH_KEY) == c.flash and not f.get("at_rest"):
            return f
    return None


def _truth_image(truth: Mapping[str, Any], c: CentreReport) -> Mapping[str, Any] | None:
    if c.at_rest:
        cams = (truth.get("ball_at_rest") or {}).get("cameras") or {}
        return cams.get(c.camera)
    f = _truth_flash(truth, c)
    return None if f is None else (f.get("cameras") or {}).get(c.camera)


def contact_images(truth: Mapping[str, Any]) -> int:
    """The ball images of the truth in the contact phase (``in_contact``, one for each flash
    and each camera with a visible ball)."""
    n = 0
    for f in truth.get("flashes") or ():
        if f.get("in_contact") and not f.get("at_rest"):
            n += sum(1 for img in (f.get("cameras") or {}).values() if img and img.get("visible"))
    return n


def compare_centres(outcome: RecordOutcome) -> tuple[list[CentreRow], int]:
    """The centre rows of one record, and the number of centres without a truth image (a
    flash number that the truth does not have, or a ball that is not visible).

    The truth circle ``x``, ``y``, ``r`` (the circle of the exact outline, shot record format
    section 13.2) is the reference of the error and of the check of section 7.3: the detector
    gives this circle (vision-design.md section 7.2). The error against the image of the
    centre of the ball (``centre_x_px``, ``centre_y_px``) is in ``dcx`` and ``dcy``.
    """
    rows: list[CentreRow] = []
    unmatched = 0
    if outcome.result is None:
        return rows, 0
    for c in centre_reports(outcome.result, outcome.floor_px):
        img = _truth_image(outcome.truth, c)
        tx = _num(img.get("x")) if img else None
        ty = _num(img.get("y")) if img else None
        tr = _num(img.get("r")) if img else None
        if img is None or not img.get("visible", True) or tx is None or ty is None or tr is None:
            unmatched += 1
            continue
        cx, cy = _num(img.get("centre_x_px")), _num(img.get("centre_y_px"))
        rows.append(
            CentreRow(
                set_name=outcome.set_name,
                session=outcome.session,
                record=outcome.record,
                camera=c.camera,
                frame=c.frame,
                flash=c.flash,
                at_rest=c.at_rest,
                truth_x=tx,
                truth_y=ty,
                truth_r=tr,
                truth_centre_x=cx,
                truth_centre_y=cy,
                x=c.x,
                y=c.y,
                r=c.r,
                sigma_xy=c.sigma_xy,
                sigma_r=c.sigma_r,
                dx=c.x - tx,
                dy=c.y - ty,
                dr=c.r - tr,
                dcx=None if cx is None else c.x - cx,
                dcy=None if cy is None else c.y - cy,
                floor_px=outcome.floor_px,
                in_contact=bool((_truth_flash(outcome.truth, c) or {}).get("in_contact")),
            )
        )
    return rows, unmatched


@dataclass(frozen=True, slots=True)
class CentreCheck:
    """The check of the reported uncertainty of vision-design.md section 7.3 for one set."""

    group: str
    centres: int
    zx: Stats
    zy: Stats
    zr: Stats
    error_xy: Stats
    error_r: Stats
    floor_px: float | None
    verdict: str
    suggested_floor_px: float | None

    def text(self) -> str:
        if self.verdict == NO_SHOTS:
            return "Not enough ball centres for the check (2 or more are necessary)."
        if self.verdict == PASS:
            return "The reported uncertainty agrees with the errors."
        return (
            "The reported uncertainty does not agree with the errors. Set "
            f"centre_sigma_floor_px to {self.suggested_floor_px:.3f} px."
        )


def _z_ok(s: Stats) -> bool:
    return (
        s.mean is not None
        and s.sd is not None
        and Z_MEAN_RANGE[0] <= s.mean <= Z_MEAN_RANGE[1]
        and Z_SD_RANGE[0] <= s.sd <= Z_SD_RANGE[1]
    )


def centre_check(group: str, rows: Sequence[CentreRow]) -> CentreCheck:
    """For x, y and r, (error / reported uncertainty) must have a standard deviation of 0.8 to
    1.25 and a mean of -0.2 to +0.2. If not, the new value of ``centre_sigma_floor_px`` is the
    RMS of the errors of x, y and r together (decision of task V2-T5: the floor is the minimum
    of the reported uncertainty of x, y and r, vision-design.md section 8.3)."""
    zx = stats([r.zx for r in rows])
    zy = stats([r.zy for r in rows])
    zr = stats([r.zr for r in rows])
    floors = sorted({r.floor_px for r in rows})
    floor = floors[0] if len(floors) == 1 else None
    errors = [e for r in rows for e in (r.dx, r.dy, r.dr)]
    if len(rows) < 2:
        verdict, suggested = NO_SHOTS, None
    elif _z_ok(zx) and _z_ok(zy) and _z_ok(zr):
        verdict, suggested = PASS, None
    else:
        verdict = FAIL
        suggested = float(math.sqrt(float(np.mean(np.square(errors)))))
    return CentreCheck(
        group=group,
        centres=len(rows),
        zx=zx,
        zy=zy,
        zr=zr,
        error_xy=stats([e for r in rows for e in (r.dx, r.dy)]),
        error_r=stats([r.dr for r in rows]),
        floor_px=floor,
        verdict=verdict,
        suggested_floor_px=suggested,
    )


def centre_checks(rows: Sequence[CentreRow], set_names: Sequence[str]) -> list[CentreCheck]:
    """The check for all centres and for each set (section 7.3: "on each synthetic set")."""
    out = [centre_check(ALL, rows)]
    for name in set_names:
        out.append(centre_check(name, [r for r in rows if r.set_name == name]))
    return out


__all__ = [
    "ALL",
    "FAIL",
    "GROUP_KINDS",
    "NO_SHOTS",
    "PASS",
    "CentreCheck",
    "CentreRow",
    "RecordOutcome",
    "ShotRow",
    "Stats",
    "SummaryRow",
    "centre_check",
    "centre_checks",
    "compare_centres",
    "compare_record",
    "contact_images",
    "stats",
    "summarise",
    "summary_row",
    "wrap_deg",
]
