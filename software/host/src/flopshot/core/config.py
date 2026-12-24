"""Time limits and other values of the core, as named constants (design sections 7, 7.2, 12).

All values are first values. Milestone 5 (system tests with the board) and the camera probe
(issue #26) tune them. ``CoreConfig`` collects them so that tests can use shorter values.
"""

from __future__ import annotations

from dataclasses import dataclass

from flopshot.cameras.interface import CameraMode
from flopshot.core.analysis import LIVE_CLOSE_WAIT_S

# --- Frame matching (design section 7, step 4) -------------------------------------------------

#: Trigger mode: the window for the frame of a camera trigger, in ms from the trigger.
#: Design section 7: from 20 ms before to 1000 ms after the trigger. First values: milestone 5
#: and the camera probe (time from the trigger to the frame on the computer) tune them.
TRIGGER_WINDOW_MS: tuple[float, float] = (-20.0, 1000.0)
#: Stream mode: the frame that contains the flashes arrives after the trigger, so the window
#: starts at the trigger. First value: milestone 5 and the camera probe tune it.
#: The core takes stream frames from the ring of the camera service when the shot record
#: arrives (the ring keeps them 4 s, or 2.18 s for 1 MB frames at 120 fps).
STREAM_WINDOW_MS: tuple[float, float] = (0.0, 1000.0)
# Each window also ends at the earliest time of the next shot: the trigger of the shot plus
# ``radar_post_ms`` plus ``lockout_ms`` (shot.settings). The controller cannot trigger again
# before that time, so a frame before it belongs to this shot (shots.window_cap_us).

#: Wait for a missing frame, after the ``shot_end`` record (design section 7, step 4).
FRAME_WAIT_S = 2.0
#: A frame reaches the core queue a short time after its camera time. A window is closed
#: (the frame is missing) only when this time after its end has passed too.
FRAME_DELIVERY_MARGIN_S = 0.05

# --- Lost records (design section 7.2) ---------------------------------------------------------

#: A shot with no ``shot_end``: complete it this time after its last line.
SHOT_END_TIMEOUT_S = 3.0
#: ``radar``/``shot_det``/``shot_end`` lines with no ``shot`` record: write the record this
#: time after the first line.
LOST_SHOT_WAIT_S = 3.0
#: A dump with no ``dump_end``: complete the missed record this time after the key press.
DUMP_TIMEOUT_S = 30.0
#: The time of data that the missed-shot key asks for (controller link section 7.6).
DUMP_SECONDS = 10
#: Shot record with a lost ``shot`` line: the radar window starts ``radar_pre_ms`` before the
#: trigger. If the core does not know the settings, it uses the firmware default.
DEFAULT_RADAR_PRE_MS = 50

# --- Errors (design section 12) ----------------------------------------------------------------

#: A clock relation older than this gives a warning. The matching continues with it.
CLOCK_STALE_S = 60.0

# --- Core loop ---------------------------------------------------------------------------------

#: The timer tick of the core thread.
TICK_S = 0.05
#: Minimum time between two dump progress events.
DUMP_PROGRESS_S = 0.25
#: At the session end, after ``stop``: the time to take the records that the controller still
#: sends (a shot that the stop ended sends its records at once).
END_GRACE_S = 0.4

# --- Arm (design section 9) -------------------------------------------------------------------

#: The arm time of ``ready`` and of each extension: default 300 s, 10 s to 600 s (a setting).
ARM_TIME_S = 300

#: Distance from the ball to the microphone, for the sound delay of the check
#: ``detection_before_impact`` (design section 13). A session setting; first value, milestone 5
#: measures it (design section 17). The synthetic sets put their microphone at this distance.
#: The analysis does not use it: its sound delay comes from the distance of the session
#: calibration (``flopshot.analysis.pipeline.sound_delay_us``, vision-design.md section 6.4).
MIC_DISTANCE_M = 1.0


@dataclass(frozen=True)
class CoreConfig:
    trigger_window_ms: tuple[float, float] = TRIGGER_WINDOW_MS
    stream_window_ms: tuple[float, float] = STREAM_WINDOW_MS
    frame_wait_s: float = FRAME_WAIT_S
    frame_delivery_margin_s: float = FRAME_DELIVERY_MARGIN_S
    shot_end_timeout_s: float = SHOT_END_TIMEOUT_S
    lost_shot_wait_s: float = LOST_SHOT_WAIT_S
    dump_timeout_s: float = DUMP_TIMEOUT_S
    dump_seconds: int = DUMP_SECONDS
    clock_stale_s: float = CLOCK_STALE_S
    tick_s: float = TICK_S
    dump_progress_s: float = DUMP_PROGRESS_S
    mic_distance_m: float = MIC_DISTANCE_M
    default_radar_pre_ms: int = DEFAULT_RADAR_PRE_MS
    end_grace_s: float = END_GRACE_S
    arm_time_s: int = ARM_TIME_S
    #: The longest wait of the session end for the live analysis (issue #90).
    live_analysis_close_s: float = LIVE_CLOSE_WAIT_S

    def window_ms(self, mode: CameraMode) -> tuple[float, float]:
        return self.trigger_window_ms if mode == "trigger" else self.stream_window_ms
