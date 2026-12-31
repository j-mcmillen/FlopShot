# Vision 7 (chips): research and findings

**Status: research. No option is selected. The milestone needs data from the board (label `needs-board`).**

**A later change (29 December 2026).** The text below is the state of 16 December 2026. Firmware 0.13.0 has a club speed from the radar and the table of option 1, with the setting `club_auto` (default 0; [controller link](controller-link.md), section 14). Firmware 0.15.1 replaced this table (issue #643): the section 14.2 there has the present one. The first 13 chip shots with it are in issue #546: the prediction of the impact is not accurate enough, and no shot gave a ball speed.

Date: 16 December 2026. Milestone "Vision 7: chips" of [the vision plan](vision-plan.md). Task V7-T1 (issue #98) and the comparison of issue #286. The issues of the milestone (#98, #99, #100, #101, #286, #289) have the label `needs-board`.

This document is the entry point. It gives the question, the result, the path of the research, the findings, the options, the next steps and the data. [The detailed study](vision-flash-pattern-study.md) gives the full tables and the proof of each number. [The comparison tables](vision-flash-pattern-study/comparison.md) give all the numbers of the options.

**ALL NUMBERS IN THIS DOCUMENT ARE CALCULATIONS ON SYNTHETIC IMAGES. THEY ARE NOT MEASUREMENTS.** No board was available. Nobody measured a real ball, a real radar signal or a real camera for this research.

**The specification documents are NOT changed by this research.** [Vision design](vision-design.md), [controller link](controller-link.md), [shot record format](shot-record-format.md) and [the safety document](../../docs/safety.md) stay as they are. Section 7 keeps the interface notes for the later firmware task.

How to read the numbers:

- A pair "a / b" is the value at 0.5 m / at 0.7 m (the distance of the unit from the ball).
- **Strict pass**: a result from two cameras, the errors of the ball speed (1 %), the VLA (0.5°) and the HLA (0.5°) inside the targets of Vision 4, and the three values with the status `measured` (owner rule of 12 December 2026).
- **Loose pass**: the three errors inside the targets, with any status and any number of cameras.
- The main set is `chips`: 100 shots from 5 m/s to 33 m/s, VLA 15° to 45°, seed 72101, the unit profile `measured`, analysis 0.7.2 with detector 1.6.1 without a change. The start is from the radar (the first flash 1850 µs to 3400 µs before the impact, thus the ball at rest is in the frame), if the text does not name another start.

## 1. The question and the answer in short

**The question** (issue #98, task V7-T1; issue #286): which flash pattern lets the system measure slow shots (chips from 5 m/s to 33 m/s)? The task names three options: (1) a longer time between the flashes that the firmware selects from the radar speed, (2) different times between the flashes, (3) two camera frames for each shot. The owner added a hybrid of option 3. After the review the owner asked for a fourth option (`multi`).

**The answer in short.** With the pattern of today (8 flashes, 1750 µs apart) 38 / 23 of 100 chips pass strict. Each option gives more, but no option is ready to select. The best numbers (88 / 87) need a club speed from the radar before the first flash, which the firmware does not have, and the radar signal of a real slow swing is not known. The options with more than one camera frame depend on the minimum time between two camera triggers, which is not measured. The option that keeps the drivers as today and needs no radar speed (`multi`) shows the slow ball in its later frame (loose 87 / 91), but with the analysis of today its strict pass stays at 39 / 34. No option gives 95 of 100 chips (the target of issue #101): approximately 10 chips fail with each pattern because of the analysis.

| Option | Variant | Strict pass of 100 chips | Loose pass | Drivers, strict | What it needs |
| --- | --- | --- | --- | --- | --- |
| Today | 8 flashes, 1750 µs apart | 38 / 23 | 76 / 55 | 50 / 50 of 50 | Nothing |
| 1. Period from the radar speed | `opt1-t3x4`, radar speed exact: below 12 m/s club speed 8 × 8500 µs, below 25 m/s 7 × 4400 µs, else today | 88 / 87 (radar error ±20 %: 87 / 86) | 95 / 96 | 10 / 10 of 10 (control set only) | A club speed in the firmware before the first flash (does not exist), a table, a fallback, `flash_offsets_us` or a table setting |
| 1, shorter exposure | `opt1-t3`: slow step 5 × 7500 µs | 84 / 75 | 94 / 97 | 10 / 10 of 10 (control set only) | The same |
| 2. Different intervals | `opt2-mix8`: flashes at 0, 1750, 4300, 6800, 9750, 15 000, 22 600, 30 250 µs | 72 / 75 (other seed: 69 / 63) | 93 / 89 | 32 / 47 of 50 | `flash_offsets_us` (issue #42) |
| 3. Two frames | `opt3-always-p16`: 2 frames of 4 flashes 4000 µs apart, 16 000 µs from frame to frame | 65 / 67 | 91 / 95 | 9 / 10 of 10 (control set only) | `frames`, `frame_period_us`, a second camera trigger, the measured minimum time between two triggers |
| 3, hybrid of the owner | `opt3-hybrid-p16`, radar speed exact: two frames below 24 m/s club speed, else today | 69 / 71 | 91 / 95 | 10 / 10 of 10 (control set only) | The parts of option 3 and of option 1 |
| `multi` | `multi-1x4`: frame 0 the pattern of today, 1 later frame of 4 flashes 4000 µs apart, frame period 16 000 µs, 12 flashes | 39 / 34 | 87 / 91 | 50 / 50 of 50 | `frames`, `frame_period_us`, different flashes in each frame, three analysis changes, the measured minimum time between two triggers |
| `multi`, two later frames | `multi-2x4`: 16 flashes | 39 / 38 | 87 / 91 | 50 / 50 of 50 | The same |
| Equal long pattern (rejected as a manual mode) | 7 flashes, 4400 µs apart | 72 / 75 (other seed: 71 / 68) | 84 / 80 | 36 / 50 of 50 | Nothing in the firmware; but it is not good for each shot, thus it needs a mode |
| Continuous capture at 120 frames each second | - | Not examined | - | - | A different capture method (section 5.6) |

Sources: `comparison.md` tables 1, 3 and 6; the drivers of 50 shots are from `join/summary.csv` and `multi/summary.csv`, the drivers of 10 shots from the control sets of the options.

## 2. Why the milestone waits for the board

The owner decided on 16 December 2026: the milestone is probably not achievable until there is data from the board. Two measurements decide the options. The synthetic images cannot give them.

| Measurement on the board | What is not known | Which option it decides |
| --- | --- | --- |
| **A. The radar signal and the speed of real slow swings** (chips, pitches, short wedges) | Does the radar detector of the firmware (version 0: the power of 5 ms blocks against a threshold, no frequency) trigger on a slow swing? Can the firmware get a club speed 2 ms to 3.5 ms before the impact? How large is the error of that speed, and is it biased? The radar sees only a part of the club speed (0.32 to 0.35 of it at the impact, with the placement of the study), and a club below approximately 6 m/s gives a frequency below 300 Hz. The study tested only a symmetric error (uniform in ±10 % and ±20 %). A low value is probable; it was not tested. | Option 1 and the hybrid: possible or not. Also each option: if the radar does not trigger on a slow swing, the shot starts from the microphone, and no flash then shows the ball at rest. All options get worse numbers with such a start (section 4, finding 18). |
| **B. The minimum time between two camera triggers** (both cameras, trigger mode, the video mode and the exposure of the app) | The documents give approximately 8 ms to 10 ms; not measured. If the camera cannot start an exposure while it reads out the frame before, the minimum is the exposure (15.6 ms for the step 2^-6 s) plus the readout (8.3 ms at 120 frames each second): approximately 24 ms. Then the frame periods of the study (16 000 µs and 20 000 µs) are not possible. | Option 3, the hybrid and `multi`. With a much longer period a ball of 10 m/s or more can leave the view before the later frame, and the numbers of the study do not apply. |

A third value from the same board session is useful: the real time from the sound of the impact to the first flash with a start from the microphone. The study assumed 3200 µs (`mic`) and 8000 µs (`mic-late`).

**The second reason: no option reaches the target of issue #101** (95 of 100 chips). The best is 88 / 87. Approximately 10 of the 100 chips fail with each pattern because of the analysis, not because of the flash pattern: steep chips (VLA 38° to 45°) that leave the top of the view, ball images that the edge of the frame cuts, and the status rule of the HLA uncertainty (detailed study, section 8). 24 of the 25 chips that fail with `opt1-t3x4` at the two distances have a VLA of 38° to 45°. Thus the target also needs changes of the analysis (section 6, step 2).

## 3. The exploration path

The steps in time order, with what each step showed and why the direction changed.

1. **The contract and the reference row.** The main session wrote the contract of the benchmark ([contract.md](vision-flash-pattern-study/contract.md)): the shots, the start models (`radar`, `mic`, `mic-late`), the radar speed model, the limits of a pattern (16 flashes, 400 µs from the end of one flash to the start of the next, 500 ms), the metrics and the tables. The pattern of today gave 38 / 23 strict. Most failures are a result from one camera only (44 / 53): the ball is in the view, but its images overlap (detailed study, section 4).
2. **The three options of the task**, each made by its own build agent on the same shots:
   - Option 1 (a period from the radar speed): 88 / 87 with an exact speed. The table is not sensitive to a symmetric error. The fallback "slowest step" breaks the full swings (drivers 0 / 0 of 10). The firmware has no speed (section 5 of the study).
   - Option 2 (different intervals): a geometric series of intervals is a fault; `opt2-mix8` (intervals with different ratios) gives 72 / 75 and the best numbers with a start from the microphone (55 / 48). It was the best of 40 candidates scored on the same chips (section 6 of the study).
   - Option 3 (two frames): 65 / 67; the hybrid 69 / 71. With the strict rule, two frames are not better than one long exposure with the same flash times (70 / 73) (section 7 of the study).
3. **The first recommendation: option 2 with `opt2-mix8`**, one pattern for each shot: no radar speed, good with the microphone starts. The main session then measured it on 50 shots of three full-swing sets (module `join`): at 0.5 m only 32 of 50 drivers pass strict (a ball of 62 m/s or faster gives two images; their values are correct, the status is `estimated`).
4. **The review** (two reviewers, one round) changed the recommendation:
   - The pattern `opt2-mix8` was selected on the same chips that measure it. On a chips set with another seed (72102) it gives 69 / 63 (module `heldout`, section 9.4 of the study).
   - The equal long pattern 7 × 4400 µs gives the same chips as `opt2-mix8` (72 / 75) and needs no change of the firmware (section 9.3 of the study).
   - The order of option 2 and option 3 depends on the status rule of the HLA (issue #232): with two cameras and the loose rule, two frames give 91 / 95 and `opt2-mix8` 92 / 89. A difference of a few shots of 100 is noise (paired sign tests of reviewer A) (section 7 of the study).
   - The radar error model is symmetric. A speed that is systematically low moves many chips to another step of the table (reviewer A: −10 % 14 chips, −20 % 31 chips, −30 % 39 chips); the pass numbers for that case are not known (section 5 of the study).
5. **The second recommendation**: first 7 flashes 4400 µs apart as a setting for chips (no change of the firmware), then `flash_offsets_us` with `opt2-mix8`.
6. **The statements of the owner (16 December 2026)**:
   - **A manual mode is not acceptable.** Nothing knows the next shot, thus the player must not select a pattern for chips. This withdrew the second recommendation. The owner asked if the firmware can set the flash offsets from the radar on the fly: this is option 1 with `flash_offsets_us` (section 5.1).
   - **The eye-safety requirements will be relaxed**: physical controls will make sure that no eye is nearer than 100 mm to the IR strobe. The [safety document](../../docs/safety.md) is not changed; its change is its own task. The firmware limit of 16 flashes for each sequence stays.
   - **The right flash sequence for drivers and irons in each shot**, and more frames after it, captured for each shot: do they help the wedges and the chips?
7. **The option `multi`** (a build agent; section 9.5 of the study). Frame 0 has the pattern of today, the later frames are after it, for each shot. The drivers do not change (50 / 50 of 50). The later frame shows the slow ball: loose 87 / 91 against 76 / 55, one-camera results 5 / 1 against 44 / 53. But the analysis of today does not accept it: strict 39 / 34, and the irons and the wedges at 0.7 m get worse in the status only (irons 49 → 39, wedges 40 → 37 of 50). Three analysis changes are necessary; they were not made. The main session wrote this as a third proposal, with option 1 (offsets from the radar) and option 2 for each shot as alternatives, and put proposal blocks into three specification documents. These blocks were removed again; section 7 keeps their useful content.
8. **The idea of continuous capture** (the owner): the cameras in the stream mode at 120 frames each second and a continuous strobe, with no trigger. Not examined; the known facts are in section 5.6.
9. **The conclusion of the owner (16 December 2026)**: until there is data from the board on the radar signal and speed of slow swings and on the minimum time between two camera triggers, the milestone is probably not achievable. The issues of the milestone got the label `needs-board`. The research stays as this document, the detailed study, the data and the tooling. No option is selected, and the specification documents do not change.

## 4. The findings

These facts stay true whatever option is selected. All are on synthetic images. "Study" is [the detailed study](vision-flash-pattern-study.md).

1. **The pattern of today separates the ball images only above approximately 24 m/s ball speed** (two images touch below 24.4 m/s with 1750 µs). With a start from the radar no chip below 17 m/s passes at 0.5 m and no chip below 25 m/s at 0.7 m (study, section 4; `comparison.md` table 2).
2. **Long intervals are necessary for the slowest chips.** Only the slow step 8 × 8500 µs of option 1 passes most chips of 5 m/s to 9 m/s at the two distances (87 % / 87 % strict). With a start from the radar each other pattern of the study gives 60 % or less at 0.5 m and 27 % or less at 0.7 m in that band (`comparison.md` table 2).
3. **Different intervals confirm the flash numbers only with 3 or more ball images** in a frame, and only if the intervals are not a geometric series (study, sections 6 and 9.2).
4. **A geometric series of intervals is a fault.** A shift of the flash numbers by one fits the images exactly with another speed; the analysis finds a rival solution and gives `estimated`. Intervals with different ratios remove it: 66 shots with this cause become 5 (study, section 6; report of option 2).
5. **10 flashes are not better than 8** with the analysis of today: the search limits of the associate step stop the search (`opt2-mix10` 67 / 60 against `opt2-mix8` 72 / 75; study, section 6).
6. **A ball of 62 m/s or faster gives only two images at 0.5 m.** Of 26 such full swings, `opt2-mix8` passes 4 (correct values, status `estimated`, reason `rival`), 7 × 4400 µs passes 11 (6 failures with a ball speed error of −43 % to −55 %), today 25 (study, sections 9.2 and 9.3; count from `join/shots.csv`).
7. **No one-frame slow-shot pattern of the study is good as the only pattern for each shot**: at 0.5 m, 32 (`opt2-mix8`) and 36 (7 × 4400 µs) of 50 drivers pass strict, against 50 of 50 today. The wedges get better (50 of 50 against 41 at 0.5 m) (study, section 9.2).
8. **The fallback "slowest step" breaks the fast shots**: with no radar speed, 8 × 8500 µs gives drivers 0 / 0 and wedges 3 / 5 of 10. `opt2-mix8` as the fallback gives 72 / 75 chips (study, section 5).
9. **A symmetric radar error does not matter much; a biased one was not tested.** ±10 % changes nothing, ±20 % removes 1 to 3 chips (`opt1-t3x4`: 87 / 86). A constant error of −10 % to −30 % moves 14 to 39 chips to another step (reviewer A, step counts only) (study, section 5).
10. **The firmware has no club speed.** The radar detector (version 0) has no frequency. A speed 2 ms to 3.5 ms before the impact needs a fit in real time, as the host does after the shot (vision design, section 8.10). Whether the detector triggers on a slow chip is not known (study, section 5; report of option 1, section 5.1).
11. **With the strict rule, a second frame does not help; with the loose rule it does.** `opt3-always-p16` 65 / 67 strict against 70 / 73 for one exposure with the same 8 flash times; with two cameras and the loose rule 91 / 95 against 76 / 75. The order of option 2 and option 3 depends on the status rule of the HLA (issue #232) (study, section 7).
12. **A difference of a few shots of 100 is noise.** Paired sign tests: `opt2-mix8` against the hybrid p = 0.28, against one long exposure p = 0.54, against `opt3-always-p16` p = 0.024 (reviewer A only; study, section 7).
13. **A pattern selected on the same chips is optimistic.** `opt2-mix8` gives 69 / 63 on a chips set with another seed, against 72 / 75. The order of the patterns stays (study, section 9.4; `comparison.md` table 6).
14. **A later frame sees the slow ball**, and a driver has left the view before it. `multi-1x4`: loose 87 / 91 (today 76 / 55), one-camera results 5 / 1 (today 44 / 53), drivers 50 / 50 of 50 (study, section 9.5).
15. **A dense frame 0 of a slow ball is ambiguous alone.** Each frame is associated alone; the 8 images of frame 0 overlap below 13 m/s and frame 0 gets `rival`, `no-line` or `no-launch`; then the whole shot is `estimated`. Proof: with the same frame 1, `opt3-always-p16` (sparse frame 0) passes 35 / 46 chips that `multi-1x4` does not pass. The later frames alone give 17 / 21 strict, with a VLA error of −0.5° to −1.3° below 13 m/s: frame 0 gives the launch, the later frames give the path (study, section 9.5; report of `multi`, section 5.2).
16. **One or two images at the edge of a later frame lower the status.** A ball of 30 m/s to 38 m/s is still in the view at 0.7 m at frame 1. This causes each loss of `multi` against today: irons at 0.7 m 49 → 39, wedges 40 → 37; the values are the values of today (study, section 9.5).
17. **The three analysis changes for more than one frame** (not made, not measured): (1) associate the frames of a shot together, or do not count the reasons of one frame when the other frames fix the path and the flash numbers; (2) do not count one or two images at the edge of a later frame as evidence against the flash numbers; (3) take the launch window from frame 0 (cause `launch_outside_window`: 9 / 2 chips of `multi-2x4` with no other cause). The loose pass 87 / 91 is an upper estimate of what they can give (study, section 9.5).
18. **With a start from the microphone no flash shows the ball at rest.** The reason `launch-at-flash` makes the values `estimated` also when the other solutions agree (a rule that accepts them changes `opt2-mix8` `mic` from 55 / 48 to 75 / 71: experiment of the build agent of option 2, not in the tables). The fit gives the velocity at the first image, not at the launch: for a slow chip, gravity makes an error outside the targets with the status `measured` (−2.4 % of the speed at 6 m/s, 23 ms after the launch). Later frames do not save these starts (`multi-2x4`: 42 / 43 and 27 / 45 against 44 / 33 and 33 / 47 today). The start delays are assumptions (study, sections 3, 8 and 9.5).
19. **Approximately 10 chips fail with each pattern because of the analysis.** With `opt1-t3x4`: an image that the frame edge cuts and that the path does not explain (`unused-on-path`, the class of issue #100) 11 shots, the ball not found in one camera (steep chips, the direction limit of 45° of the associate step) 8, only the HLA `estimated` (status rule, issue #232) 5, `launch-at-flash` 1. Record 99 (VLA 44.6°) fails at 0.7 m with each pattern (study, sections 8 and 12).
20. **Exposure and ambient light.** The app sets the exposure before the shot, thus the longest pattern that the firmware can give sets the exposure of each shot. Today 12 462 µs, step 2^-6 s (ambient factor 1). 7 × 4400 µs 26 612 µs and `opt2-mix8` 30 462 µs: 2^-5 s (2). `opt1-t3x4` 59 712 µs: 2^-4 s (4). `opt3-always-p16` and `multi-1x4`: 2^-6 s for each frame (each image has the ambient light of today; the sum is 2). `multi-2x4`: 3 frames, sum 3. The synthetic images have no ambient light; the cost is not in the numbers (`comparison.md` table 5; study, section 9.1).
21. **Spin (a calculation of the turn from the truth, not a measurement on images).** Today the largest turn between two flashes is 68°. `opt2-mix8`: no chip turns more than a half turn in the shortest interval between two separate images (largest 145°), 28 % in one of its long intervals; no full swing in its shortest interval (largest 154°). 7 × 4400 µs: each full wedge turns more than a half turn in each interval. `multi`: the short intervals of frame 0 stay; in the 4000 µs interval of a later frame 92 % of the full wedges and 10 % of the irons turn more than a half turn. A long interval is not lost if a short pair of the same shot gives the direction of the turn first (study, sections 9.1, 9.2, 9.3 and 9.5).
22. **Strobe and eye safety.** The script `eye_safety_shot_pattern.py` calculates only equal intervals. At 100 mm with flashes of 12 µs one flash gives 1.52 % of the retina limit; 16 flashes 1750 µs apart give 3.04 % with the pulse correction. In the worst case of the capacitor bank the 16th flash gets 86.9 % of the current of the first (12 µs), 55.4 % with flashes of 52 µs: the last flashes are darker, and the generator does not render this (study, sections 9.1 and 9.5).
23. **The minimum time between two camera triggers is not known** (8 ms to 10 ms in the documents; approximately 24 ms if the exposure and the readout cannot overlap). The study measured no frame period longer than 20 000 µs (study, section 7; report of option 3, section 4.5).
24. **The rule "the lowest speed for which 95 % pass" does not compare the options**: it gives 32.9 m/s (the fastest shot) or no value for almost each row. Use the bands of ball speed (study, section 3).
25. **Faults found outside the scope** (no correction; study, section 12):
    - The exposure rule of the app (`flopshot.core.exposure`) uses the count and the period. With `opt2-mix8` it would set 12 462 µs (step 2^-6 s) and the camera would lose the flashes at 22 600 µs and 30 250 µs. It must use the last offset of a list (study, section 11.4).
    - `flopshot.core.shots`, `fill_slots`: with two camera triggers 16 ms to 20 ms apart, the window of the first trigger ends at the second trigger, but a frame arrives 38 ms to 42 ms after its trigger; the first frame would go to the second slot (read in the code, not tested).
    - In the study sessions with a microphone start the record keeps `trigger: radar` (a limit of the study code, not of the product).
    - Shot record format, section 5.7: "more frames cannot show the ball again" is true for a fast ball only. Controller link, section 7.7: "different intervals show the sequence of the images" needs the conditions of finding 3. `multi-4x2` needs `frames` 5; the range of controller link 7.7 is 1 to 4.

## 5. The options

Each sub-section gives the numbers, the advantages, the disadvantages, what the option affects, what must be built, what it fixes for the future, and what is not known. The parts of issue #42 for each option are in the detailed study, section 11.5.

### 5.1 Option 1: the firmware selects the flash offsets from the radar speed

The firmware measures the club speed before the first flash and selects a pattern from a table: a fast club gets the pattern of today, a slow club a long pattern. With `flash_offsets_us` each row of the table is a list of offsets. No usable speed: `opt2-mix8` as the fallback, never the slowest step. The selection is automatic: no mode. The hybrid of option 3 (two frames below 24 m/s club speed) uses the same club speed.

- **Numbers.** `opt1-t3x4`: 88 / 87 (exact), 88 / 87 (±10 %), 87 / 86 (±20 %); 86 / 84 on the chips with another seed; 5 m/s to 9 m/s 87 % / 87 %; control sets 10 / 10 of 10 (wedges and drivers), also with ±20 %. `opt1-t3` (exposure 2^-5 s): 84 / 75. Fallback `opt2-mix8`: 72 / 75; fallback slowest step: drivers 0 / 0 of 10.
- **Advantages.** The best numbers of the study, also for the slowest chips. The drivers keep the pattern of today. Not sensitive to a symmetric speed error.
- **Disadvantages.** It depends on a speed that does not exist. A slow swing possibly gives a weak radar signal or none; a chip club below approximately 6 m/s gives a frequency below 300 Hz, the lower limit of the method of the host. With a start from the microphone the table cannot apply. The exposure is set for the longest pattern: 2^-4 s (4 times the ambient light) for each shot with the step of 8500 µs. Spin of full wedges: 4 of 10 turn more than a half turn in the shortest interval (`opt1-t4`: 1).
- **What it affects.** The radar code of the firmware (a real-time speed estimate), the strobe code (a list or a table), the radar blanking time, the exposure of each shot, the controller record (the club speed and the step that the firmware used).
- **What must be built.** A recording of real slow swings first; a speed estimate in the firmware that ends before the first flash; a rule for "weak or absent"; a table setting or `flash_offsets_us`; the strobe rules for a list (its own task); the exposure rule of the app for a list; the simulated controller.
- **What it fixes for the future.** The flash pattern depends on the radar and on its placement (the radar sees a part of the club speed that depends on the angle). A change of the radar placement or of the radar module changes the table. The exposure of each shot stays at the longest pattern.
- **Not known.** Whether the radar triggers on a slow swing; the error and the bias of a real-time speed; the pass numbers with a biased speed; an idea of the study that nobody measured: each pattern starts with the same first flashes (the pattern of today), and the firmware selects the later offsets while the speed estimate gets better.

### 5.2 Option 2: `opt2-mix8` for each shot

One fixed pattern for each shot with different intervals: flashes at 0, 1750, 4300, 6800, 9750, 15 000, 22 600 and 30 250 µs. No selection, no radar speed.

- **Numbers.** Chips 72 / 75 (69 / 63 with another seed); `mic` 55 / 48 (the best of the study), `mic-late` 51 / 57. 50 full swings: wedges 50 / 48, irons 46 / 49, drivers 32 / 47.
- **Advantages.** No radar speed. One setting. 8 flashes, 1750 µs or more apart: in the range of safety 2.4 by count and shortest interval. The best numbers with a start from the microphone. Spin: no full swing turns more than a half turn in its shortest interval.
- **Disadvantages.** At 0.5 m 18 of 50 drivers get `estimated` (correct values; two images only). Optimistic numbers (selected on the same chips). The exposure is 2^-5 s for each shot (2 times the ambient light in one image).
- **What it affects.** The strobe code (a list of offsets), the radar blanking (approximately 32 ms, today approximately 14 ms), the exposure rule of the app, the drivers at 0.5 m.
- **What must be built.** `flash_offsets_us` in the firmware, the controller link and the simulated controller (section 7); the strobe rules for a list (its own task); the exposure rule of the app for a list (finding 25); the eye-safety calculation or a decision of the owner that the bound 8 × 1750 µs is sufficient; possibly an analysis rule for two images with a start from the radar (the first image is one of the first flashes), not measured.
- **What it fixes for the future.** A longer exposure for each shot, also for fast shots. The setting `flash_offsets_us` is also useful for the other options (a possible form of the flashes of each frame of `multi`; the rows of the table of option 1).
- **Not known.** The numbers of a pattern that was not selected on the same chips; the drivers with an analysis rule for two images; the ambient light at 2^-5 s.

### 5.3 Option 3: two frames for each shot (and the hybrid)

A second camera trigger gives a second exposure. Each frame has 4 flashes 4000 µs apart, 16 000 µs (or 20 000 µs) from frame to frame. The hybrid uses two frames only below 24 m/s club speed.

- **Numbers.** `opt3-always-p16` 65 / 67 (loose 91 / 95), `opt3-always-p20` 64 / 54, hybrid 69 / 71; `mic` 18 / 23, `mic-late` 50 / 54. One exposure with the same 8 flash times: 70 / 73.
- **Advantages.** Each frame has the exposure of today (2^-6 s). With the loose rule it is equal to or better than option 2. A second frame helps a late start.
- **Disadvantages.** With the strict rule it is not better than one long exposure. Frame 0 has only 4 flashes 4000 µs apart also for a fast ball (measured on 10 drivers only: 9 / 10). Full wedges: 9 of 10 turn more than a half turn in the shortest interval. The hybrid with the fallback `opt2-mix8` needs 2^-5 s for each shot, which removes its purpose.
- **What it affects.** The camera trigger path, the app (frame matching, exposure for each frame), the analysis (association of the frames together), the strobe rules for all the flashes of a shot.
- **What must be built.** The measurement of the minimum time between two triggers first; `frames` and `frame_period_us` of issue #42; a second camera trigger; the correction of `fill_slots`; the simulated controller with more than one trigger; the association of the frames together.
- **What it fixes for the future.** The frame period depends on the camera model and on its video mode.
- **Not known.** The minimum time between two triggers; two triggers in trigger mode with both cameras on one computer.

### 5.4 `multi`: the pattern of today in frame 0 and a later frame, for each shot

Frame 0 has the pattern of today (8 flashes, 1750 µs apart); one or more later frames come after it, for each shot. No selection, no radar speed, no mode. This was the reading of the study at its end (detailed study, section 10.1).

- **Numbers** (`multi/summary.csv`). `multi-1x4` (12 flashes): 39 / 34 strict, 87 / 91 loose; 5 m/s to 9 m/s 0 % / 0 %, 9 m/s to 13 m/s 7 % / 7 %; drivers 50 / 50, irons 49 / 39, wedges 41 / 37 of 50. `multi-2x4` (16 flashes): 39 / 38; `mic` 42 / 43, `mic-late` 27 / 45. `multi-3x4` (20 flashes, above the firmware limit): 39 / 37. `multi-4x2` (`frames` 5): 40 / 29, irons 49 / 44, wedges 41 / 42. Chips that fail strict only because of a status with `multi-1x4`: 46 / 57 (today 14 / 14).
- **Advantages.** Drivers as today. The same sequence for each shot: it obeys the statement "no manual mode" and needs no radar speed. The later frame shows the slow ball. Each frame has the exposure of today; the short intervals of frame 0 stay for the spin.
- **Disadvantages.** Not usable with the analysis of today: the strict pass stays at 39 / 34, and the irons and the wedges at 0.7 m get worse in the status. 12 to 16 flashes: above the 8 flashes of safety 2.4. It depends on the minimum time between two triggers. It does not help a start from the microphone. No new reviewer examined this option.
- **What it affects.** The same parts as option 3, and also: different flashes in each frame, the three analysis changes, the safety document, twice the image data of a shot (two frames for each camera), the radar blanking (approximately 30 ms).
- **What must be built** (in this order; detailed study, section 11.7): the trigger measurement; the three analysis changes, then a new strict measurement; `frames` 2 and `frame_period_us`; a setting for different flashes in each frame; the strobe rules for all the flashes of a shot (its own task); the eye-safety calculation and the change of the safety document (its own task); `fill_slots` and the exposure rule for each frame in the app; the simulated controller.
- **What it fixes for the future.** An analysis that associates the frames of a shot together, a firmware that sends more than one trigger, and a camera path with more than one frame for each shot. The same mechanism also serves the first goal of issue #42 (the club and the ball in different frames).
- **Not known.** The strict pass after the analysis changes (87 / 91 loose is only an upper estimate); the real frame period; `multi-1x4` with the microphone starts; the chips set with another seed; the darker last flashes; the ambient light.

### 5.5 The equal long pattern 7 × 4400 µs as a manual mode (rejected by the owner)

A setting for chips that the player or the app selects before the shot, and the pattern of today for full swings. **The owner rejected it: a manual mode is not acceptable, because nothing knows the next shot.**

- **Numbers.** Chips 72 / 75 (71 / 68 with another seed); `mic` 27 / 22 (loose 95 / 95), `mic-late` 59 / 59; as the pattern for each shot: drivers 36 / 50 of 50 at 0.5 m / 0.7 m, with 6 drivers with a ball speed error of −43 % to −55 % at 0.5 m.
- **Why it stays in the research.** It needs no change of the firmware (`flash_count` 7 and `flash_period_us` 4400 exist), the safety script can calculate it, and the exposure rule of the app is correct for it (26 612 µs, step 2^-5 s). Thus it is a useful board test: the ambient light at 2^-5 s and the trigger of a slow swing, not as a product mode (detailed study, section 11.6).

### 5.6 Continuous capture at 120 frames each second (not examined)

The idea of the owner: the cameras in the stream mode at 120 frames each second and a continuous strobe, with no trigger. The study did not examine it. The known facts:

- At 120 frames each second the frames are 8.3 ms apart. With one flash in each frame a ball moves 42 mm at 5 m/s and 580 mm at 70 m/s from one frame to the next. Thus a fast ball still needs several flashes in one exposure (detailed study, section 12).
- A continuous strobe with the interval of today (1750 µs) gives approximately 570 flashes each second. This needs a new eye-safety calculation and a change of the strobe rules of the firmware (16 flashes and 500 ms for each sequence).
- The analysis needs the time of each flash in each frame (`flash_us`). How a stream frame is tied to the flash times of the controller is not known.
- Two cameras on one USB host controller gave frames from both cameras only in MJPG 640 × 400 at 120 frames each second (measured 11 December 2026; report of option 3, section 4.5).
- What it would fix for the future: a different capture method for the cameras, the controller and the app. What must be built is not known.

## 6. The next steps

In this order:

1. **The two board measurements** (section 2): A, the radar signal and the speed of real slow swings; B, the minimum time between two camera triggers. Also the delay of a start from the microphone.
   - If the radar does not trigger on slow swings, or its speed is not usable before the first flash: option 1 and the hybrid end, and the start model of the slow shots is the microphone (finding 18).
   - If the minimum time between two triggers is much more than 20 ms: option 3, the hybrid and `multi` must be measured again with the real period (the tooling can do it: the frame period is a value of the variant). If it is near 16 ms: their numbers stay.
2. **The analysis changes on synthetic images** (no board necessary): the three changes of `multi` (finding 17), and the changes for the chips that fail with each pattern (finding 19: a ball image that the frame edge cuts, issue #100; the direction limit of 45° of the associate step; the status rule of the HLA, issue #232; `launch-at-flash` when the other solutions agree; the velocity at the launch with no ball at rest; two images with different intervals). Then measure all the options again with the tooling of section 8. This can confirm or end `multi` (does its strict pass come near 87 / 91?) and tells if 95 of 100 chips (issue #101) is possible.
3. **The selection** of the option by the owner, with the data of steps 1 and 2.
4. **The firmware work** (task V7-T2, issue #99), each as its own task: the strobe code and its rules, the eye-safety calculation and the change of the safety document, the settings of section 7, the app (exposure rule, `fill_slots`), the simulated controller. Then the benchmark of the chips (issue #101) and of the full swings (issue #289).

Work that does not need the board: step 2; the corrections of the faults of finding 25 (the exposure rule, `fill_slots`); more runs of the study with other frame periods (for example 24 000 µs and 32 000 µs), with a biased radar error (−10 % to −30 %), with other distances, and of `multi-1x4` with the microphone starts and on the chips with another seed. These are possible; nobody has requested them.

## 7. Interface notes for the later firmware task (not applied)

**These notes are not a specification and they are not in the specification documents.** The specification documents are NOT changed by this research. The notes keep what the research found about the interfaces, for the firmware task (issue #99) after the selection.

### 7.1 `flash_offsets_us` (options 1 and 2; a possible form for `multi`)

Controller link section 7.7 lists `flash_offsets_us` as a planned setting of issue #42 ("settings for more than one frame, plan for a test"): an optional list of the start of each flash after the first flash, in place of `flash_period_us`, with no range and no rules. The firmware does not have it.

Rules that the research found necessary:

- The first value is 0. The values increase. An empty list means equal intervals of `flash_period_us`. The default is an owner decision.
- A list that is not empty has `flash_count` values. Else the firmware refuses the command and changes nothing.
- The strobe rules apply to the list: 16 flashes or fewer, 400 µs or more from the end of one flash to the start of the next, 500 ms or less from the first flash to the last flash. The change of the strobe code for a list is its own task (the code applies the strobe rules).
- The planned start of flash k is T + `flash_offsets_us[k]`. The blanking of the microphone (controller link, section 9.2) uses these times.
- The radar detector ignores the radar data from the start of the first flash to 1.5 ms after the end of the last flash (controller link, sections 8 and 9). With `opt2-mix8` this blanking time is approximately 32 ms (today approximately 14 ms).
- The camera exposure must be `flash_delay_us` + the last offset + `flash_width_us` or more (`opt2-mix8`: 30 462 µs, step 2^-5 s). The rule of the app and the documents that give the rule for equal intervals (controller link 9.5, [hardware interface](hardware-interface.md), [capture app design](capture-app-design.md)) must use the list.
- "Different intervals show the sequence of the images" only with 3 or more ball images in the frame and intervals that are not a geometric series.
- The `flash` object of the controller `shot` record (`count`, `width_us`, `period_us`, `delay_us`) gives a pattern with equal intervals: with a list its `period_us` does not apply. The strobe result of the firmware (`start_offset_us[i]` = i × `period_us`, from which `flash_us` comes) also needs the list.
- Eye safety: the script cannot calculate different intervals. 8 flashes 1750 µs apart (calculated in safety 2.4) is a more severe bound for `opt2-mix8` (the same count and its shortest interval). The owner decides if this bound is sufficient. A list with more than 8 flashes or with less than 1500 µs between two flashes needs the calculation again.

Points not defined yet (design decisions of the firmware task):

- **The line limits.** A command line has 127 characters or fewer (controller link 7.1): `@999999 set flash_offsets_us ` and 16 values of 6 digits make approximately 135 characters. A line of a record has less than 4000 characters; `settings` is in the `get` ack, in the `shot` record and in the `dump` record, and the worst `dump` line is 3968 characters (controller link 9.5). A list of 8 values adds approximately 60 characters, of 16 values approximately 130: a cap of a list in the `dump` record must then become smaller, as in firmware 0.6.0 and 0.6.1.
- **The syntax of `set`** for a list, and the command for an empty list.
- **The JSON type** of the value in `settings`.
- **The entry in `ranges`** (controller link 7.3). The host reads a list of two numbers, for example `[0,500000]`, as the minimum and the maximum of a number, and the settings window shows a number box.
- **The order of the commands** `set flash_count` and `set flash_offsets_us`: which command the firmware refuses when the count and the list do not agree, and how the user changes both.
- **The maximum interval.** The firmware refuses a `flash_period_us` of more than 100 000 µs (`STROBE_PERIOD_MAX_US`). The rules must say if this limit applies to each interval of the list.
- **Option 1** would add settings for the table and the fallback, and fields in the `shot` record for the club speed that the firmware used and the step that it selected. Not defined: the firmware has no speed estimate.

### 7.2 `frames`, `frame_period_us` and different flashes in each frame (option 3, `multi`)

- `frames` and `frame_period_us` are planned settings of controller link 7.7 (issue #42; ranges 1 to 4 and 5000 µs to 100 000 µs). The firmware does not have them. `multi-1x4` needs `frames` 2 and `frame_period_us` 16 000 (an assumption) or the measured minimum. `multi-4x2` would need `frames` 5.
- Controller link 7.7 gives each camera trigger the same `flash_count` and `flash_period_us`. `multi` needs different flashes in each frame (frame 0: 8 × 1750 µs; frame 1: 4 × 4000 µs). Possible forms: a count and an interval for each frame, or one `flash_offsets_us` list for the whole shot that the firmware divides into the frames by `frame_period_us`. Not defined.
- All the flashes of a shot together obey the strobe rules: `multi-1x4` has 12 flashes, 28 000 µs from the first flash to the last flash, 1738 µs or more from the end of one flash to the start of the next with flashes of 12 µs. The CAUTION of controller link 7.7 applies: before the first use of more than one frame, do the exposure calculation of the safety document again.
- The camera exposure of each frame must end before the next camera trigger. `multi-1x4`: 2^-6 s for each frame (12 462 µs and 12 212 µs). The camera settings of the record have one exposure for each camera and each shot; a pattern with a different exposure in each frame (`multi-4x2`) would need a field for each frame.
- The radar blanking with `multi-1x4` is approximately 30 ms; the blanking of the microphone uses the flash times of all the frames.

### 7.3 The shot record format

- **No new field and no new format version** for any option of the study. `flash_us` of each frame gives the time of each flash. The list `frames` of each camera, `trigger_us` of each frame, the file name `cam_<camera>_<frame>`, the status `"partial"` and the fields `camera_trigger_us` and `frame_flash_us` of the controller `shot` record already permit more than one frame with different flashes (shot record format, sections 5.4 and 5.7). The `settings` object contains each setting, thus also `flash_offsets_us`.
- **A reader must use `flash_us`** for the time of a flash. It must not calculate a flash time from `flash_period_us` or from `period_us` of the `flash` object when `flash_offsets_us` is not empty or when the frames of a shot have different flashes.
- Section 5.7 says that more frames "cannot show the ball again": this is true for a fast ball only (a chip at 10 m/s moves 0.16 m in 16 ms).

## 8. The data and the tooling

### 8.1 The data

All in `software/docs/vision-flash-pattern-study/`. Each option folder has `variants.csv` (the patterns, the exposure, the flash counts), `shots.csv` (one row for each shot of each run, with the truth, the values, the status and the errors) and `summary.csv` (one row for each run, the metrics of the contract, section 6).

| Folder or file | Content | Made by |
| --- | --- | --- |
| [contract.md](vision-flash-pattern-study/contract.md) | The contract of the benchmark: shots, start models, radar model, limits of a pattern, metrics, table format | Main session |
| [comparison.md](vision-flash-pattern-study/comparison.md) | All numbers of the options in six tables; made by the module `compare` | Main session (command) |
| `reference/` | The pattern of today: chips with three starts, 10 shots of `full-wedges` and `full-driver`; `report.md` | Build agent of part 0 |
| `opt1/` | Option 1: `opt1-t3x4`, `opt1-t3`, `opt1-t4`, the equal patterns `opt1-fix-2500x8` and `opt1-fix-4400x7`, the radar cases and the fallbacks; `report.md` | Build agent of option 1; the main session made the tables again |
| `opt2/` | Option 2: `opt2-geo8`, `opt2-geo10`, `opt2-mix8`, `opt2-mix10`; `report.md` | Build agent of option 2; the main session made the tables again |
| `opt3/` | Option 3: `opt3-always-p16`, `opt3-always-p20`, `opt3-hybrid-p16`, `opt3-oneframe-8x4000`; `report.md` | Build agent of option 3; the main session made the tables again |
| `join/` | Today, `opt2-mix8` and 7 × 4400 µs on the first 50 shots of `full-driver`, `full-irons` and `full-wedges`; 7 × 4400 µs on the chips with the microphone starts (no `report.md`) | Main session |
| `heldout/` | Four patterns on the chips set with the seed 72102 (no `report.md`) | Main session |
| `multi/` | The option `multi`: four variants, chips with three starts (`multi-2x4` only for the microphone starts), 50 shots of three full-swing sets; `report.md` | Build agent of `multi`; the main session made `multi-2x4` again |

The rendered images are not in the repository.

### 8.2 The tooling

The package `flopshot.synth.study.flashpattern` (`software/host/src/flopshot/synth/study/flashpattern/`). Run the commands in `software/host`. `--work` is a folder out of the repository for the rendered sessions.

| Module | Content | Command |
| --- | --- | --- |
| `common` | The variants, the timing and radar models, the limits of a pattern, the render and the analysis, the metrics and the CSV files (contract, section 8) | - |
| `__main__` | Makes the tables of one option again | `uv run python -m flopshot.synth.study.flashpattern <option> --work <folder> [--workers N] [--variant NAME] [--out <folder>]`, `<option>` = `reference`, `opt1`, `opt2`, `opt3`, `join` or `multi` |
| `reference` | The pattern of today | `... flashpattern reference --work <folder>` |
| `opt1`, `opt2` | Options 1 and 2 (one frame) | `... flashpattern opt1 --work <folder>` (or `opt2`) |
| `opt3` | Option 3 and the hybrid; the hook `render_and_analyse` that joins one-frame sessions into a record with more than one frame (a study prototype) | `... flashpattern opt3 --work <folder>` |
| `join` | The runs of the main session of section 9.2 and 9.3 of the study | `... flashpattern join --work <folder>` |
| `multi` | The option `multi` (uses the hook of `opt3`) | `... flashpattern multi --work <folder>` |
| `heldout` | The chips set with the seed 72102, four patterns | `uv run python -m flopshot.synth.study.flashpattern.heldout --work <folder> --out <folder>` (it writes one folder for each pattern; the committed `heldout/` tables have the rows of the four runs in one file) |
| `compare` | Makes `comparison.md` from the tables; renders nothing | `uv run python -m flopshot.synth.study.flashpattern.compare` |

The tests are `software/host/tests/test_flashpattern_*.py` (tier "Light": small images or no images). Check: `uv run pytest tests/test_flashpattern_*.py -q`.

**How to run a measurement again.** Run the command of the option with a new `--work` folder, then `compare`. The same inputs give the same files (no time, no path in the tables): the main session got the tables of the agents again byte for byte. A run of the full chips set takes long: the reference row took 995 s on a computer with 4 cores and no other load; the full run of `multi` took 4914 s under load. To measure a new variant (for example another frame period), add it to the module of its option and use `--variant`; the rows of the other variants stay.

### 8.3 Who measured which numbers

From section 12 of the detailed study:

- **Build agents.** Each option agent made its tables with 2 processes while other agents used the same computer (4 cores, load average 12 to 27). The agent of `multi` used 3 processes (load average 9 to 16). The pass numbers do not depend on the load; no number is a time.
- **Main session.** It made each row of `opt1/`, `opt2/` and `opt3/` again on the computer with no other load (66 runs of 100 chips and 56 control runs of 10 shots; new images for the main variants): the files `summary.csv` and `shots.csv` are the same byte for byte. It made the tables of `join/` and `heldout/`. It calculated the tables of `multi` again from `multi/shots.csv`, and measured `multi-2x4` again with new images (all 12 rows identical). The reference tables were not measured again.
- **Reviewers only** (not measured again by the main session): the step counts of a biased radar speed, the paired sign tests, the 11 chips that only one of `opt2-mix8` and 7 × 4400 µs passes, and the eye-safety script runs of reviewer B. Reviewer A measured some numbers of the main session again and got the same result.
- **The fix agent of the review** counted some numbers from the files `shots.csv` (no new run).

### 8.4 What was not done

- A real radar signal, a real camera frame, the ambient light: all numbers are from synthetic images.
- A spin measurement on images (the spin numbers are a calculation of the turn).
- Option 1 with a start from the microphone and a table (not possible: no speed); the hybrid with the microphone starts.
- A search for a pattern with different intervals and more than 8 flashes (`opt2-mix10` was made by hand).
- The three analysis changes of `multi`, and the other analysis changes of finding 19.
- The full benchmark of the full swings (issue #289); the full swings were measured on 10 or 50 shots.
- Cases that can change the order of the options: other distances than 0.5 m and 0.7 m, a biased radar speed, other delays of the microphone start, the ambient light, a pattern selection on a set that does not measure it.
- The firmware, the simulated controller, the app and the analysis are not changed. The code of the study is only in its own package and its tests.

### 8.5 Limits

- **Synthetic images only.** No ambient light, a perfect calibration, the same brightness for each flash (no darker last flashes).
- **The radar model** is an assumption: the firmware knows the club speed before the impact, with an error uniform in ±10 % or ±20 % about the true value. The radar signal of the synthetic sessions is a simple signal; it cannot show the accuracy of a real estimate. The build agent of option 1 estimated ±20 % as a realistic first value; this is not a measurement.
- **The start times from the microphone** (3200 µs and 8000 µs after the impact) are assumptions.
- **The frame period 16 000 µs** (and 20 000 µs for option 3) is an assumption; the minimum time between two camera triggers is not measured.
- **Two-frame records are a prototype**: each frame is rendered as a one-frame session and the frames are joined into one record.
- **The option `multi` had no review by a new agent**: the one round of review of the study was before the option was made.
- `opt2-mix8` and the limit 24 m/s of the hybrid were selected on the same chips that measure them.
