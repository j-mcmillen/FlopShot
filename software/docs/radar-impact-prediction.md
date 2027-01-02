# FlopShot prediction of the impact from the radar curve

Issue #546, issue #625 (firmware 0.15.0: slow chips, the margin, a distance that changes between two shots) and issue #690 (firmware 0.16.0: full swings, an impact before the pass). This document is the design and the interface between the parts. Status: draft, 30 December 2026. ALL VALUES ARE FIRST VALUES from one person, one club (6-iron) and one room.

## 1. Principle

The radar looks at the ball from the side. The radar speed of the club increases, decreases to zero when the club passes the radar, and changes its sign. The time of the zero is the **pass time**. The impact usually comes later. It comes before the pass if the ball is sufficiently far against the flight from the radar (from firmware 0.16.0, the distance can be negative):

`impact time = pass time + offset distance / radar speed of the club`

The offset distance is a property of the setup (the position and the angle of the unit relative to the ball). It was approximately 50 mm on 30 December and 120 mm after the unit moved approximately 100 mm away from the target (radar speed scale, not a true length). The software learns it. The controller predicts the pass time before it occurs: it compares the radar signal with a mean curve.

Bench result (calculation on records, not a run on the controller): 9 shots that had no part in the selection of the values, reference microphone: RMS 2.8 ms with 16 ms of notice and 2.7 ms with 8 ms. Firmware 0.13.0 on the same shots: 9.2 ms. One more shot had a microphone edge approximately 10 ms before the prediction; it is not in these numbers.

## 1.1 Scope: the hardware as it is now

Decision of the owner, 30 December 2026. This work is for the present unit and changes only software:

- The board of revision N on its present mount, upside down, with the radar, the emitters and the two cameras at their present positions. No new board, no wires, no printed parts.
- The unit is at its normal position, where the ball flight is in the images. The offset distance is then approximately 50 mm: approximately 4 ms at a radar speed of 12 m/s. Thus the prediction must come BEFORE the club passes the radar. A method that waits for the pass is not sufficient.
- The bench check before the merge is at this position. The session with the moved unit (120 mm) is only a test of the curve fit with swings that it did not see, not a target.
- The software does not contain the position of the radar as a fixed value. The offset distance is a setting, and the app learns it.

Not in this work: a different position of the radar, the cameras or the illuminator (issue #621) and revision O. Issue #625 added slow chips.

## 2. The curve fit (`radar_curve.h`, `radar_curve.c`, pure code)

- Input: I and Q at 48 kHz, in blocks of 240 frames. A low-pass filter and one of 4 samples: 12 kHz. A step each 2.5 ms, two in each block. Window: 120 samples of 12 kHz (10 ms), Hann, mean removed, causal. The window ends 0.375 ms before the end of its step (the delay of the filter); the calculation of the time includes this.
- Bands: +/-(1.75 + k x 0.75) m/s, from -25.75 to +30.25 m/s (72 bands). The two sides have the same speeds and share their products. 161 Hz is 1 m/s. Positive is approaching (`radar_direction` gives the sign).
- One slice: log10(power / largest power of the slice), limited to -2.5 to 0, mean removed.
- Model: a table of the mean slice against (time before the pass, speed / reference speed). The time scale is (12 / speed)^1.25 with the speed in m/s: with 1 / speed, the estimates were too early for slow swings. The table comes from 71 swings of six sessions; 7 of them are slow chips. **The rows above 16 m/s are a model (0.16.0):** no recorded swing is that fast, so these rows are the mean of the same swings, played faster, and the time scale goes on in proportion to the speed. Each row of the table is 10 numbers (the main directions of all rows). A script makes the table from records.
- Hypotheses: pass time (9 to 159 ms after the detection, 2 ms steps, with a parabola between them) x reference speed (each 1 m/s from 4 to 19, then 21, 23, 25.5, 28, 31 and 34 m/s). The speed of the estimate is 0.92 x the reference speed, thus 3.68 m/s to 31.28 m/s. Up to 16 m/s the pass is 25 ms or more, above it 99 ms or less, and reference speed x pass time is 300 mm or more. Firmware 0.15.0 and 0.15.1 had 25 ms and 19 m/s. Firmware 0.14.0 had 25 to 139 ms and 7 to 19 m/s: a slow chip got an estimate that was too early, by up to 24 ms. Each step multiplies the cost of each hypothesis by 0.9 and adds the squared difference between the slice and the model. The smallest cost gives the estimate.
- The comparison starts with slices of the last 30 ms: the code keeps them all the time. It uses each second one with the weight 2, in the two blocks after the detection, to share the work.
- The first estimate comes 10 ms after the detection, then one at the end of each block. There is no estimate if the score is less than 0.45 or if the best pass time is the first or the last one.
- **Slow chips need a lower `radar_min_hz`.** 161 Hz is 1 m/s. With 1500 Hz, the detector finds a slow chip late or not at all (3 of the 49 swings of 30 December evening). The detector works in steps of 187.5 Hz: each value from 938 to 1125 Hz has the same lowest step (1125 Hz, 7.0 m/s). The pass time in the table is counted from the detection of a swing, thus the table and the results are for this lowest step.
- **Limit: the first estimates of a slow chip can be wrong.** Two of the 7 slow chips had estimates that were tens of milliseconds too early, up to 45 ms after the detection. They became correct before the wrong start, one of them with only some milliseconds left. The data is not sufficient to correct this without an adaptation to single shots.
- **The limit of 12 kHz (0.16.0).** The samples of the fit show up to 6 kHz (37.3 m/s), and the filter starts at 33 m/s to 34 m/s. The bands end at 30.25 m/s (approaching) and 25.75 m/s (receding). The fit is thus good up to approximately 25 m/s on the radar. Between 25 and 33 m/s it frequently gives the estimate of a slow swing first, and then none. The microphone starts such a shot (section 3).
- **Limit: a real full swing can get its ball flashes before the impact.** The fast rows of the table contain only a short time before the pass (53 ms at 23 m/s, 36 ms at 34 m/s), because they are chips, played faster. A real full downswing is longer: the radar detects it earlier, a slow row of the table can win, and the prediction is then too early. The replay of recorded chips cannot show this, because it also makes the downswing shorter. In the model of a reviewer, this occurred in 43 of 120 swings with the margin of 8 ms. For full swings, switch the predicted start off: [the test bench](radar-detector-bench.md), sections 11.7 and 11.8.
- **Limit: an old prediction also starts the ball flashes.** If the fit gives a wrong, too early pass and then no estimate, the last prediction stays and starts the flashes. From 0.16.0 such a prediction refuses no microphone edge, but it still starts the flashes. This occurs with slow swings (5 m/s to 6.6 m/s on the radar) that the radar detects 154 ms to 164 ms before the impact, and also in 0.15.1 (the test bench, section 11.7).
- **The limit of the speed.** A driver of 48 m/s is beyond the end of the fit, not at it: 34 m/s to 37 m/s in the scale of the fit in the model of a reviewer. The end is 31.28 m/s.
- **Limit of 0.14.0 to 0.15.1: a swing that is faster than the table.** The fit then gives the highest speed (17.48 m/s), its pass time is late, and the estimate is still valid. The records go only up to 15.3 m/s, and full swings are not tested. In a model (32 recorded swings played faster), a factor of 1.3 (up to 19.9 m/s) gave a pass error of 2.4 ms RMS and 7.5 ms at most, and a factor of 2.0 gave no estimate for 21 of the 32. Decision of the review of pull request #620: the firmware keeps these estimates, because with a factor of 1.3 the error is smaller than the error with no estimate. Above approximately 17 m/s on the radar, do not use the result without a test.
- A flash of the strobe disturbs approximately 0.15 ms. Samples from 0.05 ms before the start of a flash to 0.35 ms after it are replaced by a straight line. The detector keeps its own blanking. The start of a flash goes into a log before the transmission starts (`blank_flash_starts()`), so the reader task knows each flash of a block when it calculates the block.
- The details, the results and the time on the controller: [the test bench](radar-detector-bench.md), section 11.

Interface (the build can add functions, but it keeps these):

```c
typedef struct {
    bool valid;
    float pass_ms;      /* pass time after the END of the block that completes the detection */
    float speed_mps;    /* radar speed of the club, in the scale of radar_speed_get() */
    float score;        /* quality, larger is better; the meaning is in radar_curve.h */
    uint32_t steps;     /* steps since the detection */
} radar_curve_est_t;

/* radar.h, callable from the shot task. The last estimate since the detection that started the shot; radar_detect_arm()
 * removes it. Times are esp_timer microseconds. Return: false if there is no estimate. *seq increases with each new estimate. The radar task notifies the
 * shot task with BIT_SPEED after each new estimate. */
bool radar_club_curve(int64_t *pass_us, float *speed_mps, uint32_t *seq);
```

## 3. The shot sequence (`club_logic.c`, `shot.c`)

- `club_auto` 0: the settings. 1: the method of 0.13.0, no change. **2: the curve.** The default is 2 from firmware 0.15.0 (before: 0), a decision of the owner (issue #625). `club_auto` 2 needs detector v1, as 1.
- New setting `impact_offset_mm`: -300 to 400 (before 0.16.0: 0 to 400), default 50. Predicted impact = pass time + `impact_offset_mm` / speed.
- Interface: `void club_curve(club_plan_t *p, const settings_t *s, int64_t pass_us, float mps, int64_t now_us);` It can be called for each new estimate, until the ball flashes start (`club_ball_start()`); after that it changes nothing. Each call moves the predicted impact and the plan of the club flashes that are not given. Periods come from `radar_flash_select()`, as now.
- Club flashes: the last one is one period before the predicted impact. With too little time, FEWER club flashes come, as many as fit; the ball flashes always have priority.
- With no estimate until the end of the wait, the settings of 0.12.0 apply.
- An early estimate can be wrong. If its predicted start is after `mic_wait_ms`, the shot does not end before the end of `mic_wait_ms`, also with no microphone: a later estimate can still give a start in time.
- With no estimate, the wait ends 140 ms after the detection (firmware 0.14.0: 100 ms), because the impacts of the recorded swings come up to 140 ms after it with the lower `radar_min_hz`.
- The warning for a short `mic_wait_ms` uses the lowest speed of the fit, 3.68 m/s, and the latest pass time, 159 ms. The compiler compares this number with the constants of the fit.
- New setting `mic_early_us`: 0 to 50000, default 7000. With `club_auto` 2 and a prediction, a microphone edge earlier than predicted impact - `mic_early_us` does not start the ball flashes. It is ignored for the start, kept in the record, and THE NEXT edge can still start them. From 0.16.0 the edge is refused only while the fit confirms the prediction: the last estimate is 8 ms old or newer, and not at the end of the table. `impact_margin_us` keeps its meaning: the latest start if no accepted edge came.
- **The microphone corrects the prediction (issue #625).** An edge from `mic_early_us` before the predicted impact to `impact_margin_us` after it starts the ball flashes. The default margin is 5000 us from firmware 0.15.0 (before: 0). No club flash comes after a predicted impact that passed: it would delay the start by the edge by up to 400 us (rule R3).
- **A start before the window of a prediction that is not confirmed (0.16.0).** The club was faster than the estimate. The row of the flash table is then for 1000 mm / (time from the detection to the start), if this is more than the speed of the estimate (a start less than 25.5 ms after the detection: the last row). **This does not give 1500 us to each full swing.** It applies only if the start is more than `mic_early_us` before the predicted impact. If the fit saw a slow swing and the edge is in the window of its prediction, the shot keeps the row of the slow swing (3500 us), and `club_fast` does not mark it. In a model of a reviewer, 7 to 9 of 20 full swings got 3500 us ([the test bench](radar-detector-bench.md), section 11.7).
- No change of the rules R1 to R15 of the strobe module, of the arm logic, or of the SAFE logic.

## 4. Records and link

Firmware 0.14.0, protocol 10 (0.15.0, protocol 11, has the same records). New optional fields of a shot (absent if there is no value): `club_pass_us` (the pass time of the estimate that the ball flashes used, the same time base as `impact_pred_us`), `mic_early_ignored` (number of edges that the window refused). `club_speed_mps` and `impact_pred_us` keep their meaning, with `club_auto` 2 from the curve: the three values are of one estimate. Firmware 0.16.0 (also protocol 11) adds `club_fast`, only with the value `true`: the swing was possibly faster than the estimate (controller link, section 17.4).

**The estimate is frozen when the ball flashes start** (at the predicted time or by an edge). Later estimates do not go into the record. If the shot has no ball flash, the last estimate stays. If the ball flashes start before the first estimate, there is no `club_pass_us`, and the two other values are `null`.

Reason: the app learns the offset distance from these values, and the distance must agree with the estimate that starts the flashes. The estimates after the pass are later. In a replay of the four sessions, the last pass time was 0.2 ms to 1.9 ms later than the pass time in use at the start (mean of each session). The median distance of the evening session was 9 mm with the last estimate and 39 mm with the estimate in use. A distance from the last estimate thus moves the predicted start too early (review of pull request #620).

## 5. The app learns the offset distance

- For each good shot with `club_pass_us` and `club_speed_mps`: distance = (reference time - pass time) x speed. The pass time and the speed are of the estimate that started the ball flashes (section 4). Reference: the launch time of the image analysis; without it, the microphone edge if it is not more than 7 ms from the prediction.
- Value: from 3 shots or more, it goes step by step from the start value to the median of the last 15 distances of the setup. The start value counts as 5 shots: (5 x start value + shots x median) / (5 + shots). Reason: in one session of 8 shots, the median of a few shots was less accurate than the default of 50 mm.
- The value is from -300 to 400 mm from firmware 0.16.0. An older controller gets 0 in place of a negative value. A shot with `club_fast` is not used.
- **Switch the learning off for full swings.** The distance from a fast swing is not correct (the test bench, section 11.8), and `club_fast` does not mark each of these shots. With `club_auto` 0 the app learns nothing.
- An edge that the controller refused as too early is not a reference. After 5 consecutive shots with an edge more than 7 ms from the prediction, the page tells that the distance is possibly far from the value and that the user must set it by hand.
- Known limit: the two references are not the same time. The launch time is approximately 0.2 ms after the impact. The microphone edge also has the travel time of the sound, approximately 1.5 ms for 0.5 m (17 mm at 12 m/s). The app does not correct this.
- Known limit: an estimate that comes after the pass but before the start of the ball flashes is still used, and it can be late. The learned distance is then smaller than the true distance, but it agrees with the estimate that starts the flashes.
- The app sends the value with `set impact_offset_mm` only if it changes by 5 mm or more, and only with `club_auto` 2. The app never sends `stop` or `disarm` for it: the value waits, and the user interface shows this. With protocol 11 (firmware 0.15.0), it goes between two shots, also while the strobe is armed, and the next shot uses it. If the controller takes the value but warns that `mic_wait_ms` is too short for it (more than 128 mm with `mic_wait_ms` 200 and `impact_margin_us` 5000), the app shows the warning one time, and again only after it was solved or after a new start value. The app does not change `mic_wait_ms`. The controller refuses it during a shot, and each shot uses one copy of the settings. With protocol 10, the controller takes it only in IDLE with the strobe not armed: it goes at the next time that the controller is in IDLE, and before the next arm.
- The learned value belongs to the setup: the unit profile keeps it as a start value. A new session calibration starts the learning again from this start value.
- The user can switch the learning off, and sees the value and the number of shots.

## 6. Clock

`CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_240=y` and `CONFIG_COMPILER_OPTIMIZATION_PERF=y`. Measured on the controller, detector only: 0.62 ms for each 5 ms block before, 0.30 ms after. Target: detector and curve together below 2.5 ms for each block. Measured with no swing, with the 13 reference speeds of 0.14.0: 2.24 ms at most ([the test bench](radar-detector-bench.md), section 11.4). With the 16 of 0.15.0, the estimate is 2.8 ms, and 3.1 ms with a `dump`: above this target, below the limit of 5 ms. It is not measured. Firmware 0.16.0 has 1191 hypotheses in place of 1088: approximately 3.0 ms, and 3.3 ms with a `dump`. It is not measured. A bench check with the strobe and the cameras is necessary before the merge.
