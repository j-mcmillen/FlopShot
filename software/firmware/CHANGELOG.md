# Changelog of the controller firmware

This file gives the versions of the controller firmware (`FW_VERSION` in `main/main.c`). The newest version is the first one. The date is the day on which the version came into `main`. **No version has a release on GitHub, and no record tells of a run of version 0.2.0 to 0.5.0, 0.6.1, 0.7.0 or 0.8.0 on hardware. Version 0.9.0 ran on a rev N board on 26 and 27 December 2026 (issue #37). Rule R15 of version 0.10.0 ran on a rev N board on 27 December 2026. The club detector of version 0.11.0 ran on the same board on that day with no flash and no swing: the step time, the free stack, the settings and the `dump` command. The other functions of these two versions have no recorded test on hardware. The club flashes of version 0.12.0 ran on the same board on that day with no sound and no predicted ball flashes, and then with six real hits (issue #516). Version 0.13.0 ran on the same board on 28 and 29 December 2026: watch flashes, calibration frames and 13 real chip shots with `club_auto` 1 (issues #527, #533 and #546).** [The README](README.md), section "Status", tells what ran on hardware.

Each pull request that changes the behaviour of the firmware adds a line here. A change of `FW_VERSION` or of the protocol version also changes [the compatibility table](../docs/compatibility.md).

## [0.16.0] - not in `main` yet

- Protocol version 11, no change. No default changes. The strobe rules, the arm logic and the lock-out do not change. **No full swing was recorded: the part for fast swings is a model** (recorded chips, played faster) (#690).
- **`impact_offset_mm` can be negative: -300 to 400 (before: 0 to 400).** Negative: the club hits the ball before it passes the radar (#690).
- The radar curve has 22 reference speeds from 4 m/s to 34 m/s (before: 16, to 19 m/s) and a pass from 9 ms after the detection (before: 25 ms). A hypothesis whose pass is too early for its speed is not possible any more: in one recorded slow chip, it gave a first estimate that was 100 ms too early (#690).
- **A microphone edge before the window of `mic_early_us` is refused only while the fit confirms the prediction** (the last estimate is 8 ms old or newer) and not with an estimate at the end of the table. Before, a fast swing with a first estimate of a slow swing lost the edge of its impact (#690).
- New optional field `club_fast` in the `shot` record, only with the value `true`: the swing was possibly faster than `club_speed_mps` (#690).
- **The table of the flash periods has a row for a full swing: from 30 m/s club speed 8 ball flashes, 1500 us apart.** From 25 m/s to 30 m/s it is 2000 us as before (#690, #643).
- The club speed for the table is 1.53 x the radar speed (before: 1.7). The rows start at 5.2, 6.5, 16.3 and 19.6 m/s on the radar (#690).
- A ball start less than 25.5 ms after the detection gets the last row of the flash table (#690).

## [0.15.1] - not in `main` yet

- Protocol version 11, no change. No setting, no default and no record changes. The strobe rules and the shot logic do not change.
- **The table of the flash periods changes (`club_auto` 1 and 2), a decision of the owner (#643).** By 1.7 x the radar speed: below 8 m/s 8 ball flashes 8500 us apart; 8 m/s to 10 m/s 7, 4400 us apart; 10 m/s to 25 m/s 8, 3500 us apart; 25 m/s or more 8, 2000 us apart. Before: below 12 m/s 8500 us, 12 m/s to 25 m/s 4400 us, 25 m/s or more 1750 us. The reason for 3500 us is a calculation with synthetic shots, a simple model of the bounce and the new flight fit. No real record has 3500 us: a bench session must check it.
- The club flashes are 3500 us apart from 10 m/s (before: from 12 m/s). The other periods of the club flashes do not change.

## [0.15.0] - 2026-12-31

- Protocol version 11. The records and the commands are those of version 10.
- `set impact_offset_mm` is also permitted while the strobe is armed, when no shot is in progress. The value applies from the next shot. A shot uses one copy of the settings. From the trigger of a shot to its last record, the firmware refuses the command. The arm logic and the strobe rules do not change (#625).
- **Four defaults change: `club_auto` 2 (before: 0), `impact_margin_us` 5000 (0), `radar_min_hz` 1050 (1500) and `mic_wait_ms` 200 (50).** After a restart, the controller predicts the impact of a shot that the radar starts. To have the function of before, set the old values (#625).
- With `club_auto` 2, the curve fit has slower swings: an estimate of 3.68 m/s to 17.48 m/s (before: from 6.44 m/s) and a pass up to 159 ms after the detection (before: 139 ms). The mean curve comes from 71 recorded swings of six sessions (before: 35 of three) (#625).
- With `club_auto` 2, the wait for the first estimate ends 140 ms after the detection (before: 100 ms) (#625).
- **The default `club_flash_count` is 4 (before: 0).** A shot that the radar starts has up to 4 club flashes before the predicted impact and up to 8 ball flashes after it. The strobe rules do not change. To switch the club flashes off, set 0 (#625).
- With `club_auto` 2, the limit of the warning for a short `mic_wait_ms` is 160 ms plus `impact_offset_mm` / 3.68 plus `impact_margin_us` (#625).
- With `club_auto` 2, no club flash comes after a predicted impact that passed. Before, a new estimate in the margin could cause one, and it could delay the start of the ball flashes by the microphone (#625).
- The curve fit gives no estimate for a signal with no power (for example a constant input) (#625).

## [0.14.0] - not in `main` yet

- Protocol version 10.
- `club_auto` has a new value 2: the curve of the radar data gives the time of the pass of the club at the radar, and the speed. The firmware calculates the predicted time of the impact from them, again with each new estimate. The club flashes that remain move with it. With 0 and 1 a shot is the same as with 0.13.0 (#546).
- New setting `impact_offset_mm` (0 to 400, default 50): with `club_auto` 2, the distance from the pass to the impact, in the speed scale of the radar. It changes only while the strobe is disarmed (#546).
- New setting `mic_early_us` (0 to 50000, default 7000): with `club_auto` 2, a microphone edge that comes more than this time before the predicted impact does not start the ball flashes. The next edge can. It changes only while the strobe is disarmed (#546).
- The `shot` record has the new optional fields `club_pass_us` and `mic_early_ignored`. `club_pass_us`, `club_speed_mps` and `impact_pred_us` are of the estimate that the ball flashes used. With only early edges, `mic_us` is the first of them (#546).
- With `club_auto` 2, the warning for a short `mic_wait_ms` has a different limit and text: 140 ms plus `impact_offset_mm` / 6.44 plus `impact_margin_us` (#546).
- The command `shot` shows the time of the pass and the number of early microphone edges (#546).
- The CPU clock is 240 MHz (before: 160 MHz), and the compiler optimizes for speed (`-O2`, before: `-Og`) (#546).

## [0.13.0] - 2026-12-27

- Protocol version 9.
- New setting `club_auto` (default 0: off, no change). With 1 and detector v1, the radar measures the club speed for 30 ms after the detection. The speed gives the times of the club flashes, the count and the period of the ball flashes, and the predicted time of the impact, which replaces `ball_predict_us`. With no value, the settings give the times. It changes only while the strobe is disarmed (#286).
- New setting `impact_margin_us` (0 to 50000, default 0). With `club_auto` 1 and a predicted time of the impact, the ball flashes of a shot with no microphone edge start this time after the predicted impact. The club flashes do not use it. It changes only while the strobe is disarmed (#286).
- With `club_auto` 1, no club flash comes before the speed is known (approximately 31 ms after the detection). A microphone edge before it starts the ball flashes with the settings (#286).
- The `shot` record has the new fields `club_speed_mps` and `impact_pred_us`. The field `flash` has the count and the period that the firmware used (#286).
- `set club_auto`, `set impact_margin_us`, `set radar_detector`, `set club_flash_count` and `set mic_wait_ms` give a warning if `club_auto` is 1 with detector v1 and `mic_wait_ms` is less than 140 ms plus `impact_margin_us` (#286).
- The step time in the command `radar` includes the measurement of the club speed (#286).
- The command `shot` shows the club speed and the predicted time of the impact (#286).

## [0.12.0] - 2026-12-27

- Protocol version 8.
- New: club flashes. The radar detection starts them, and the first microphone edge stops them and starts the ball flashes. New settings `club_flash_count` (default 0: off), `club_flash_period_us` (the width plus 420 us or more) and `club_delay_us`. They change only while the strobe is disarmed (#504).
- New: predicted ball flashes. With club flashes and no microphone edge until `ball_predict_us` after the detection (default 62000, 0: off), the ball flashes start at that time. If this time is 0 or later than `mic_wait_ms`, a shot with no edge in `mic_wait_ms` has no ball flash, and `flash_error` tells it (#504).
- `set club_flash_count` and `set mic_wait_ms` give a warning if `mic_wait_ms` is shorter than the club flashes and no predicted ball flashes come (#504).
- The `shot` record has the new fields `club_flash_us`, `club_flash_error` and `ball_start` (#504).
- With `camera_sync delay`, the flag `flashes_in_exposure` of the `shot` and `calframe` records is `null` (not known) (#504).
- A line of the link has less than 5000 characters (before: 4000) (#504).

## [0.11.0] - 2026-12-27

- Protocol version 7 (no change).
- New club detector v1 of the radar: it uses the speed and the direction of the club. It is the default. `set radar_detector 0` selects the detector v0 of the versions before (#413).
- New settings `radar_detector`, `radar_min_hz`, `radar_max_hz`, `radar_dir_ratio`, `radar_direction` and `radar_track_hz`. They change only while the strobe is disarmed (#413).
- The command `radar` shows the detector and the time of its steps. It does not show the noise floor any more (#413).
- The detector value of a block that the firmware ignores is 0 (#413).
- The list `ignored` of the `dump` record has a maximum of 24 entries (before: 28) (#413).

## [0.10.0] - 2026-12-27

- Protocol version 7 (no change).
- New strobe rule R15: the shot flashes are 32 or less in each interval of 500 ms. The strobe module enforces it itself. A sequence that would break the rule is refused as a whole, with no flash. The limit of 16 flashes in one sequence (rule R4) does not change (#506).
- With a short lock-out and triggers without a stop, a shot can now have no flash. The shot record then tells the reason in `flash_error`. The default settings never cause this (#506).
- The command `status` shows the shot flashes of the last 500 ms (#506).

## [0.9.0] - 2026-12-25

- Protocol version 7.
- The `hello` record has two new fields: `reset` (the reason of the last reset) and `failed` (the parts that did not start). Before, this was only console text (#429).

## [0.8.0] - 2026-12-25

- Protocol version 6.
- New command `calframes [frames]`: it makes 1 to 8 calibration frames, each with the calibration flashes of the settings `cal_flash_...`, for the session calibration (rule R14) (#132).

## [0.7.0] - 2026-12-24

- Protocol version 5.
- New command `ready extend [seconds]`: it extends a normal arm that runs. It never starts an arm: the firmware refuses it in IDLE and in a bench arm (#50).

## [0.6.1] - 2026-12-12

- Protocol version 4 (no change).
- New setting `mic_blank`. Its default is 0: the firmware does not ignore the microphone near a flash (#215).
- New defaults: `flash_count` 8, `flash_period_us` 1750, `mic_blank_after_us` 0.

## [0.6.0] - 2026-12-10

- Protocol version 4.
- The firmware ignores the microphone only near each flash, and the shot record shows the first ignored edge. New setting `mic_blank_after_us` (#162).

## [0.5.0] - 2026-12-09

- Protocol version 3.
- Watch frames and watch flashes while the controller waits for a ball, and the ball gate (`ball present`, `ball absent`) (#55).

## [0.4.0] - 2026-12-08

- Protocol version 2.
- Requests with a number and their `ack` records, the extension of the arm time (`ready auto`), and the `dump` of the last seconds (#27).

## [0.3.0] - 2026-12-07

- Protocol version 1: the first machine records.
- The capture sequence for one shot: trigger, cameras, flashes, record (#18).

## [0.2.0] - 2026-12-07

- The strobe control: arm, flashes, monitor of the bank voltage, hold test and flash test (#17).

## [0.1.0] - 2026-12-07

- The bring-up build: the start with safe pins, the report of the chip and the console (#16).
