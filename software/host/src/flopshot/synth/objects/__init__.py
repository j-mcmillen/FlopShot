"""More objects of the synthetic scene: task V2-T3 (issue #71) of vision-plan.md, milestone
"Vision 2". Each object is a ``SceneObject`` (``flopshot.synth.scene``): the renderer core does
not change. No Qt import.

Modules
-------

``shapes``
    Simple solids (ellipsoid, box, cylinder, rectangle, disc) with an albedo or an albedo
    function, and ``Composite`` (a ``SceneObject`` from shapes, with an optional movement).
``club``
    The club head (a union of simple solids for a driver, an iron and a wedge), the hosel and
    the shaft on a swing arc, before, during and after the impact: loft, contact time, head
    speed after the impact from momentum (vision-design.md section 5 fact 2, issue #166).
    Truth: the club reference point at each flash, and the part of each ball image that the
    club covers.
``player``
    The legs and the shoes of the player (vision-frames.md section 12), with a slow movement.
``marked``
    A ball with a pattern (dots, a line, a logo) that turns with the spin of the shot
    (vision-frames.md section 8.3, vision-design.md section 8.7.1). Truth: ``R_unit_ball`` at
    each flash.
``fixture``
    The calibration fixture from a fixture definition (calibration-fixture-spec.md sections 4,
    5, 7, 8, 13), and the calibration frames with calibration flashes (vision-plan.md section
    4.4, issue #132).
``target``
    The flat target of the camera calibration (a ChArUco board, a chessboard or a circle grid,
    issue #75), with the truth image points.
``background``
    A wall or a net, edges, round bright objects and glare patches; or no background.
``watch``
    The watch frames of the tee watcher (capture-app-design.md section 7.3).
``frames``
    A frame with its own flash list and exposure.
``options``
    ``SceneOptions`` (each object on or off for a session), ``record_objects`` and
    ``record_spec`` (the objects of one shot record).

Interface for the shot sets (task V2-T4)::

    from flopshot.synth.objects import SceneOptions, ClubOptions, PlayerOptions, BallPattern
    from flopshot.synth.objects import BackgroundOptions, record_spec

    options = SceneOptions(club=ClubOptions(), player=PlayerOptions(sway_m=0.01),
                           marked_ball=BallPattern("dots"), background=BackgroundOptions())
    rec = record_spec(shot, pattern, options, rig=rig, geometry=geometry, club="7i")
    write_session(SessionSpec(rig, geometry, [rec, ...]), data_root)

The frames that are not shot records come from ``session_frames`` (the options ``fixture``,
``target`` and ``watch``), or from ``render_calibration_frames``, ``render_target_frame`` and
``watch_frames``.
"""

from __future__ import annotations

from flopshot.synth.objects.background import (
    BackgroundOptions,
    background_truth,
    make_background,
)
from flopshot.synth.objects.club import (
    CLUB_SHAPES,
    ClubHead,
    ClubOptions,
    ClubPath,
    ClubShape,
    club_kind,
    club_path,
    club_shot,
    club_truth,
    head_parts,
    impact,
    make_club,
)
from flopshot.synth.objects.common import covered_fraction, hand_of
from flopshot.synth.objects.fixture import (
    CALIBRATION_FLASH_WIDTH_MAX_US,
    DEFAULT_FIXTURE_DEFINITION,
    CalibrationFixture,
    CalibrationFrame,
    FixtureDefinition,
    calibration_pattern,
    calibration_scene,
    default_fixture_definition,
    fixture_truth,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.frames import Exposure, flashes_in_exposure, render_frame
from flopshot.synth.objects.marked import (
    PATTERN_KINDS,
    BallPattern,
    MarkedBall,
    make_marked_ball,
    marked_ball_truth,
)
from flopshot.synth.objects.options import (
    FixtureOptions,
    RecordObjects,
    SceneOptions,
    SessionFrames,
    TargetOptions,
    record_objects,
    record_spec,
    session_frames,
)
from flopshot.synth.objects.player import PlayerOptions, make_player, player_truth
from flopshot.synth.objects.shapes import Composite
from flopshot.synth.objects.target import (
    Charuco,
    Chessboard,
    CircleGrid,
    FlatTarget,
    TargetFrame,
    make_target,
    render_target_frame,
    target_pose,
    target_truth,
)
from flopshot.synth.objects.watch import (
    BALL_STATES,
    WatchBall,
    WatchFrame,
    WatchSettings,
    watch_frames,
    watch_scene,
)

__all__ = [
    "BALL_STATES",
    "CALIBRATION_FLASH_WIDTH_MAX_US",
    "CLUB_SHAPES",
    "DEFAULT_FIXTURE_DEFINITION",
    "PATTERN_KINDS",
    "BackgroundOptions",
    "BallPattern",
    "CalibrationFixture",
    "CalibrationFrame",
    "Charuco",
    "Chessboard",
    "CircleGrid",
    "ClubHead",
    "ClubOptions",
    "ClubPath",
    "ClubShape",
    "Composite",
    "Exposure",
    "FixtureDefinition",
    "FixtureOptions",
    "FlatTarget",
    "MarkedBall",
    "PlayerOptions",
    "RecordObjects",
    "SceneOptions",
    "SessionFrames",
    "TargetFrame",
    "TargetOptions",
    "WatchBall",
    "WatchFrame",
    "WatchSettings",
    "background_truth",
    "calibration_pattern",
    "calibration_scene",
    "club_kind",
    "club_path",
    "club_shot",
    "club_truth",
    "covered_fraction",
    "default_fixture_definition",
    "fixture_truth",
    "flashes_in_exposure",
    "hand_of",
    "head_parts",
    "impact",
    "make_background",
    "make_club",
    "make_fixture",
    "make_marked_ball",
    "make_player",
    "make_target",
    "marked_ball_truth",
    "player_truth",
    "record_objects",
    "record_spec",
    "render_calibration_frames",
    "render_frame",
    "render_target_frame",
    "session_frames",
    "target_pose",
    "target_truth",
    "watch_frames",
    "watch_scene",
]
