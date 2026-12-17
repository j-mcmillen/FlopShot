"""One options object for the objects of a session, and the objects of one record.

``SceneOptions`` switches each object of task V2-T3 on or off for a session. None is off.

- In each shot record: ``club`` (club head and shaft), ``player`` (legs and shoes),
  ``marked_ball`` (the ball of the shot with a pattern), ``background``.
- Frames that are not shot records (the Python interface only, no storage yet: see the
  module texts): ``fixture`` (the frames of the session calibration), ``target`` (the frames
  of the flat target), ``watch`` (the watch frames of the tee watcher). ``SceneOptions`` keeps
  them so that one object tells what a synthetic session has (task V2-T4).

``record_objects`` gives the ``extra`` objects, the ball object and the ``objects`` truth of one
record; ``record_spec`` gives the ``RecordSpec`` of the session writer. All options off gives
the scene of task V2-T1: the same bytes as without this module. ``session_frames`` gives the
frames that are not shot records (calibration, target and watch frames) of the options that
are on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from flopshot.synth.camera import StereoRig
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.background import BackgroundOptions, background_truth, make_background
from flopshot.synth.objects.club import ClubOptions, club_shot, club_truth, make_club
from flopshot.synth.objects.fixture import CalibrationFrame, make_fixture, render_calibration_frames
from flopshot.synth.objects.marked import BallPattern, make_marked_ball, marked_ball_truth
from flopshot.synth.objects.player import PlayerOptions, make_player, player_truth
from flopshot.synth.objects.target import (
    TargetFrame,
    TargetLayout,
    make_target,
    render_target_frame,
)
from flopshot.synth.objects.watch import WatchBall, WatchFrame, WatchSettings, watch_frames
from flopshot.synth.render import Renderer
from flopshot.synth.scene import SceneObject
from flopshot.synth.session import RecordSpec
from flopshot.synth.shot import shot_truth


@dataclass(frozen=True, slots=True)
class FixtureOptions:
    """The calibration frames of a session: a fixture definition (None: the example of
    calibration-fixture-spec.md section 13.3), errors of the real ball positions, the number
    of frames and the calibration flashes of each frame."""

    definition: Mapping[str, Any] | None = None
    position_errors_m: Mapping[str, tuple[float, float, float]] = field(default_factory=dict)
    frames: int = 1
    flash_count: int = 1
    flash_width_us: int = 16


@dataclass(frozen=True, slots=True)
class TargetOptions:
    """The frames of the flat target: the layout and the poses
    ``(R_unit_target, t_unit_target)``."""

    layout: TargetLayout
    poses: Sequence[tuple[Any, Any]] = ()


@dataclass(frozen=True, slots=True)
class SceneOptions:
    """Each object on (an options object) or off (None)."""

    club: ClubOptions | None = None
    player: PlayerOptions | None = None
    marked_ball: BallPattern | None = None
    background: BackgroundOptions | None = None
    fixture: FixtureOptions | None = None
    target: TargetOptions | None = None
    watch: WatchSettings | None = None

    def json(self) -> dict[str, bool]:
        """Which objects are on."""
        return {
            "club": self.club is not None,
            "player": self.player is not None,
            "marked_ball": self.marked_ball is not None,
            "background": self.background is not None,
            "fixture": self.fixture is not None,
            "target": self.target is not None,
            "watch": self.watch is not None,
        }


@dataclass(frozen=True, slots=True, eq=False)
class RecordObjects:
    """The objects of one record: ``extra`` and ``ball`` for ``render_shot``, and the
    ``objects`` truth of ``truth.json``."""

    extra: tuple[SceneObject, ...]
    ball: SceneObject | None
    objects_truth: dict[str, Any]


def record_objects(
    options: SceneOptions,
    shot: ShotSpec,
    geometry: SessionGeometry,
    rig: StereoRig,
    pattern: FlashPattern,
    *,
    club_label: str | None = None,
) -> RecordObjects:
    """The objects of the options that are on, for one shot. ``club_label``: the club of the
    record (it selects the shape of the club head when ``ClubOptions.kind`` is None). With the
    club head, the objects use the shot with the contact time of the club model
    (``club.club_shot``); ``record_spec`` gives the same shot to the record."""
    extra: list[SceneObject] = []
    truth: dict[str, Any] = {}
    ball: SceneObject | None = None
    if options.club is not None:
        shot = club_shot(shot, options.club, club_label)
    st = shot_truth(shot, geometry, rig, pattern)
    if options.club is not None:
        club = make_club(shot, geometry, options.club, club_label)
        extra.append(club)
        truth["club"] = club_truth(club, st, rig)
    if options.player is not None:
        player = make_player(shot, geometry, options.player)
        extra.append(player)
        truth["player"] = player_truth(
            player, options.player, [float(f.flash.t_us) for f in st.flashes]
        )
    if options.marked_ball is not None:
        marked = make_marked_ball(shot, geometry, options.marked_ball)
        ball = marked
        truth["marked_ball"] = marked_ball_truth(marked, st)
    if options.background is not None:
        extra.append(make_background(geometry, options.background))
        truth["background"] = background_truth(geometry, options.background, rig)
    return RecordObjects(tuple(extra), ball, truth)


def record_spec(
    shot: ShotSpec,
    pattern: FlashPattern,
    options: SceneOptions,
    *,
    rig: StereoRig,
    geometry: SessionGeometry,
    **kwargs: Any,
) -> RecordSpec:
    """A ``RecordSpec`` with the objects of ``options``. ``geometry``: the geometry of this
    record (also given to ``RecordSpec.geometry``). ``kwargs``: the other fields of
    ``RecordSpec`` (``club``, ``noise``, ``seed``, ...). With the club head, the record gets the
    shot with the contact time of the club model (``club.club_shot``): the ball, the truth and
    the controller records use the same contact phase. With a marked ball the ball label is
    ``"marked"`` (shot record format section 5.2), unless ``kwargs`` give another one."""
    if options.marked_ball is not None:
        kwargs.setdefault("ball", "marked")
    if options.club is not None:
        shot = club_shot(shot, options.club, kwargs.get("club"))
    objs = record_objects(options, shot, geometry, rig, pattern, club_label=kwargs.get("club"))
    return RecordSpec(
        shot,
        pattern,
        geometry=geometry,
        extra=objs.extra,
        ball_object=objs.ball,
        objects_truth=objs.objects_truth,
        **kwargs,
    )


@dataclass(frozen=True, slots=True, eq=False)
class SessionFrames:
    """The frames of a session that are not shot records (empty for an option that is off)."""

    calibration: tuple[CalibrationFrame, ...]
    target: tuple[TargetFrame, ...]
    watch: tuple[WatchFrame, ...]


def session_frames(
    options: SceneOptions,
    geometry: SessionGeometry,
    rig: StereoRig,
    *,
    start_us: int,
    seed: int | None,
    watch_count: int = 20,
    watch_ball: WatchBall | None = None,
    renderer: Renderer | None = None,
) -> SessionFrames:
    """The calibration frames (from ``start_us``), then one frame of the flat target for each
    pose (1 s apart, one flash of 12 us), then ``watch_count`` watch frames. With
    ``options.background`` on, the background is in these frames too. Not written into a
    session: the shot record format does not keep these frames (section 13.1)."""
    r = renderer or Renderer(rig)
    extra: tuple[SceneObject, ...] = ()
    if options.background is not None:
        extra = (make_background(geometry, options.background),)
    t = int(start_us)
    calibration: tuple[CalibrationFrame, ...] = ()
    if options.fixture is not None:
        fo = options.fixture
        fixture = make_fixture(geometry, fo.definition, position_errors_m=fo.position_errors_m)
        calibration = render_calibration_frames(
            fixture,
            rig,
            first_us=t,
            frames=fo.frames,
            count=fo.flash_count,
            width_us=fo.flash_width_us,
            seed=seed,
            extra=extra,
            renderer=r,
        )
        t += fo.frames * 250_000 + 1_000_000
    target: list[TargetFrame] = []
    if options.target is not None:
        for k, (rot, tr) in enumerate(options.target.poses):
            board = make_target(options.target.layout, rot, tr)
            flashes = FlashPattern(first_us=t, count=1, width_us=12, frame=k).flashes()
            target.append(
                render_target_frame(
                    board, rig, flashes, seed=None if seed is None else seed + 1000 + k, renderer=r
                )
            )
            t += 1_000_000
    watch: tuple[WatchFrame, ...] = ()
    if options.watch is not None:
        watch = watch_frames(
            geometry,
            rig,
            start_us=t,
            count=watch_count,
            ball=watch_ball,
            watch=options.watch,
            seed=seed,
            extra=extra,
            renderer=r,
        )
    return SessionFrames(calibration, tuple(target), watch)
