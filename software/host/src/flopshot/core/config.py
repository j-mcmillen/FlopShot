"""Time limits and other values of the core, as named constants (design sections 7, 7.2, 12).

All values are first values. Milestone 5 (system tests with the board) and the camera probe
(issue #26) tune them. ``CoreConfig`` collects them so that tests can use shorter values.
"""

from __future__ import annotations

from dataclasses import dataclass

from flopshot.core.analysis import LIVE_CLOSE_WAIT_S

# --- Frame matching (design section 7, step 4) -------------------------------------------------

#: Trigger mode: the window for the frame of a camera trigger, in ms from the trigger.
#: Design section 7: from 20 ms before to 1000 ms after the trigger. First values: milestone 5
#: and the camera probe (time from the trigger to the frame on the computer) tune them.
TRIGGER_WINDOW_MS: tuple[float, float] = (-20.0, 1000.0)
#: Stream mode (issue #512, decisions of the owner): the app saves each frame whose exposure is
#: in this window, lit or dark. In ms from the radar detection (``radar_us``); for a shot that
#: the radar did not start: from the trigger. ``flopshot.core.stream`` uses the two values.
#: The core takes stream frames from the ring of the camera service when the shot record
#: arrives (the ring keeps them 4 s, or 2.18 s for 1 MB frames at 120 fps).
#: The end was 150 ms until issue #625. Then the 8 ball flashes of a slow chip took 59.5 ms, and
#: the last one came up to 199.7 ms after the detection (a calculation with 49 recorded swings).
#: From firmware 0.15.1 (issue #643) only a club speed below 8 m/s at the impact has this pattern.
#: The window does not always contain it: with the latest possible prediction, the last flash comes
#: 234 to 238 ms after the detection, and 5 or 6 of the 8 flashes are in the window. No recorded
#: swing does this (the latest last flash of 53 shots: 165 ms, a calculation). The other rows of
#: the table take 26.4 ms or less and are always in the window with the default settings.
STREAM_BEFORE_MS = 50.0
STREAM_AFTER_MS = 220.0
#: Stream mode: the longest time from the opening of the shutter to the frame on the computer.
#: The core waits this time after the window, and then for a frame from after it: a camera thread
#: can be late (issue #688). First value: a bench test must measure it.
STREAM_DELAY_MAX_MS = 100.0
#: Stream mode: the delay that the core uses when no flash and no earlier shot tells it (the
#: exposure, the read-out and the USB transfer). First value: a bench test must measure it.
STREAM_DELAY_FIRST_MS = 20.0
# The trigger window also ends at the earliest time of the next shot: the trigger of the shot plus
# ``radar_post_ms`` plus ``lockout_ms`` (shot.settings). The controller cannot trigger again
# before that time, so a frame before it belongs to this shot (shots.window_cap_us).

#: Wait for a missing frame, after the ``shot_end`` record (design section 7, step 4). Stream mode:
#: also the longest wait for a late camera thread. The queue of the camera reader has 2 s.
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

#: The default distance from the ball to the microphone, not a measured distance. The check
#: ``detection_before_impact`` (design section 13), ``flopshot-compare`` and ``flopshot-triage``
#: use it only for a record with no session calibration that applies (issue #498); their texts
#: then tell it. With one, they use its distance, as the analysis
#: (``flopshot.analysis.calibration.session_mic_distance_m``). The analysis never uses the default.
MIC_DISTANCE_M = 1.0


@dataclass(frozen=True)
class CoreConfig:
    trigger_window_ms: tuple[float, float] = TRIGGER_WINDOW_MS
    stream_before_ms: float = STREAM_BEFORE_MS
    stream_after_ms: float = STREAM_AFTER_MS
    stream_delay_max_ms: float = STREAM_DELAY_MAX_MS
    stream_delay_first_ms: float = STREAM_DELAY_FIRST_MS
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
    #: The live analysis calculates in worker processes (issue #571, core/analysis.py). None: yes,
    #: if the environment variable FLOPSHOT_LIVE_WORKERS is not 0. False: in the app process.
    live_analysis_workers: bool | None = None
