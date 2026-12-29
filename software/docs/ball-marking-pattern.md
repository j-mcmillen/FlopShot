# FlopShot marking pattern of the ball

## 1. About this document

This document compares candidate marking patterns of the ball on synthetic images. It recommends one pattern, gives its expected accuracy, and gives the second-best pattern. It is the task V8-T1 of [the vision plan](vision-plan.md) (issue #102). The later tasks use it: #103 (the orientation of the ball from the pattern, V8-T2), #104 (the spin rate and the spin axis, V8-T3), #105 (the benchmark, V8-T4) and #135 (marked balls in the capture app, V8-T5).

**Status: research. The recommended pattern is PROVISIONAL. The owner selects the pattern.** The selection changes the design, thus it is a decision of the owner. This document recommends, with the numbers. It does not select. Decided (owner, 17 December 2026): the analysis uses `a1` with the nominal dot positions, provisional until the infrared examination (#134) (`flopshot.analysis.pattern`; [vision design](vision-design.md), section 8.7.1).

**ALL NUMBERS IN THIS DOCUMENT ARE CALCULATIONS ON SYNTHETIC IMAGES. THEY ARE NOT MEASUREMENTS.** No person marked a real ball, and no camera saw a marked ball for this study. The infrared examination (#134, task V3-T11) is not done: nobody knows at this time which pens or printed marks show through the 850 nm filters of the cameras. Thus no statement of this document tells that a pattern works on real images. Section 10 gives what the examination must show.

The candidates (decisions of the owner, 16 December 2026, in the comments of issue #102):

- The owner limited the candidates to the dot pattern A1 of the ball marking jig (pull request #261, [`hardware/ball-marking-jig/`](../../hardware/ball-marking-jig/README.md)) and to its variants (dot size, dot count, one size or two sizes).
- During the build, the owner asked for a comparison of dots with lines: "If lines are better then we can shift". The line candidates are great circles.
- Patches and bought printed balls were not compared. The three patterns of the renderer of before (`ref-dots6`, `ref-line`, `ref-logo`) are in the tables as references only. They show what a pattern without a design for the orientation gives.
- The jig does not limit the recommendation. If the best pattern is not A1, section 8 tells what changes for the jig.

The text obeys the writing rules of ASD-STE100, Simplified Technical English. An STE checker tool did not examine the text. [The glossary](../../docs/glossary.md) gives the technical names.

Files of the study:

| File | Content |
| --- | --- |
| [vision-marking-pattern-study/README.md](vision-marking-pattern-study/README.md) | The list of the result folders and the command that made each folder |
| [vision-marking-pattern-study/tables.md](vision-marking-pattern-study/tables.md) | All the tables of this document and more. A command makes this file from the CSV files (section 4.5). |
| `vision-marking-pattern-study/<run>/orientation.csv`, `spin.csv`, `summary.csv` | For each run: one row for each ball image, one row for each shot and camera, one row for each group |
| `vision-marking-pattern-study/fragment/` | How much a dark mark cuts the image of the ball into pieces, with the real finders (section 9) |
| `vision-marking-pattern-study/symmetry/` | The near-symmetries and the large orientation errors of issue #305 (section 6.1), with its own tables `symmetry.md` |
| `software/host/src/flopshot/synth/objects/marked.py` | The candidates (`candidate_names()`, `candidate_pattern()`) |
| `software/host/src/flopshot/synth/study/marking/` | The code of the study: `render.py`, `orient.py`, `measure.py`, `fragment.py`, `tables.py`; `symmetry.py`, `symmetry_shots.py` and `symmetry_cli.py` (issue #305, section 6.1) |

Who made the numbers: three build agents made the code of the candidates, of the orientation measurement and of the fragment study. The build agent of the fragment study made the run in `fragment/`. The join build agent made the runs `full`, `realistic` and `sweep/*` and wrote the first version of this document. Each run had the 4 cores of the computer alone. Two reviewers examined the code and the numbers, and the main session measured some numbers again (the comments of pull request #291). The fix agent of the review made the runs `seed7` and `low-spin` (section 5.5) and the corrections of this version. A number of this document has its source file next to it, or in the title of its table. Each table with a source in `tables.md` is a copy of that table, rounded.

Related documents:

| Document | What this study uses from it |
| --- | --- |
| [Vision plan](vision-plan.md) | Section "Vision 8" (the targets: spin rate error less than 10 percent, spin axis error less than 3 degrees), the risks table ("Marked balls in the capture app", "Light for the camera calibration and the ball marks") |
| [Vision design](vision-design.md) | Section 5 (the facts of one frame), 7.3 (the first detector and its centre error), 8.7 and 8.7.1 (the spin from a marked ball, the formula of the rate error) |
| [Camera geometry study](camera-geometry-study.md) | Section 10 (the ball image: 113.8 px at 0.5 m, 81.3 px at 0.7 m), section 9 (the centre error of 0.25 px), the profile `measured` |
| [Ball marking jig](../../hardware/ball-marking-jig/README.md) | Pattern A1, the dot sizes, the marker |
| [Flash pattern study](vision-flash-pattern-study.md) | The longer times between the flashes (3500, 4400 and 8500 µs) of issues #98 and #286 |

## 2. The recommendation in short

**Recommended pattern (provisional, for the decision of the owner): `a1`, the 24 dots of the ball marking jig as they are.** 18 dots of 3.5 mm and 6 dots of 5.5 mm, at the positions of `hardware/ball-marking-jig/dot-pattern-a1.json` (the dot table of the jig README; a copy is in `flopshot/synth/objects/dot-pattern-a1.json`). The user puts it on the ball with the jig of #261 (the owner printed the two halves; no marked ball is recorded) and a marker. No change of the jig design is necessary. The ink strength (black or a dark grey) is not a part of the recommended pattern: it is an open item for #134 (section 10).

**Why `a1`.** The accuracy of `a1` and of the best line pattern `lines-3-wide` is equal inside the noise of the study (the table "Dots against lines" below). The reasons for `a1` are the differences that are not noise:

- the ball finder of the checks and the check `ball_seen` find 100 % of the black dot patterns; three black great circles cut the ball image into 4 pieces (median) and the ball finder of the checks then finds 7 % / 11 % of the ball images in flight (section 9);
- the margin against a false orientation: the score gap to the best other orientation is 0.35 for `a1` and 0.14 for `lines-3-wide` (median, run `realistic`), and the second orientation of the lines is the turn of 180 degrees, which gave one gross error of `lines-3-wide` with seed 7 (sections 5.5 and 6);
- how the user makes it: the jig design of #261 makes A1; no tool exists for three great circles at given angles (section 8.2);
- the marks in view: 2 dots or more in each view (mean 5.1), against 1 great circle or more (mean 2.5) (section 3).

**Expected accuracy of `a1`** (synthetic images). The conditions of these numbers:

- The run `realistic` (seed 102, 24 balls of all clubs, 96 rows: 2 cameras × 2 distances for each ball; the 4 rows of a ball are not independent, section 4.2).
- A circle of the ball image with a Gaussian error of 0.25 px for each flash (the value of the design of the detector). **The analysis detector of the study (1.6.1) found only 25 % / 29 % of the flight images of a black `a1` ball (section 9). Detector 1.7.0 (pull request #297, issue #295) finds 100 % / 100 %, with a centre error of 0.066 px / 0.049 px (median, section 9.5).** When the detector of the study found the ball, the circle was good (section 5.4).
- A placement error of the dots with σ = 1.5 degrees in each direction (95 % of the dots within 1.37 mm). **This is an assumption**: the accuracy of the printed jig is not measured (section 8.1).
- A black ink (albedo 0.08). The spin numbers are the same with an albedo of 0.5 (section 5.4).
- The limits of the method (section 4.4): the light model of the measurement is the light model of the renderer, the ball has no dimples and no gloss, and each flash is rendered alone (three high-spin shots are slower than 24.4 m/s: their ball images would touch in a real frame).

| Value | At 0.7 m (ball image approximately 81 px nominal; 72 to 89 px in the run `realistic`) | At 0.5 m (approximately 114 px nominal; 98 to 125 px in the run `realistic`) |
| --- | --- | --- |
| Orientation error of one flash: median / 95 % / gross (camera A; camera B) | 1.54° / 2.70° / 0 %; 1.59° / 2.73° / 0 % | 1.58° / 2.67° / 0 %; 1.66° / 2.80° / 0 % |
| Low spin (DR, 3W, 5W; 2603 rpm to 4209 rpm; 12 rows from 6 balls), **two flashes**: in the targets; rate error 95 %; axis error 95 % / largest | 11 of 12; 3.65 %; **2.94° / 3.05°** | 12 of 12; 3.27 %; 1.39° / 1.57° |
| Low spin, all flashes: in the targets; rate 95 %; axis 95 % | 12 of 12; 2.22 %; 0.54° | 12 of 12; 2.32 %; 0.79° |
| High spin (wedges; 7145 rpm to 10 490 rpm; 16 rows from 8 balls), two flashes: in the targets; rate 95 %; axis 95 % | 16 of 16; 2.20 %; 0.99° | 16 of 16; 2.13 %; 0.96° |
| High spin, all flashes: in the targets; rate 95 %; axis 95 % | 16 of 16; 0.30 %; 0.63° | 16 of 16; 0.33 %; 0.40° |
| Low end of the driver spin (run `low-spin`: DR, 1872 rpm to 2507 rpm; 24 rows from 12 balls at each distance), **two flashes**: in the targets; rate 95 %; axis 95 % / largest | 22 of 24 (2 of 12 balls); 2.86 %; **3.25° / 3.90°** | 23 of 24 (1 of 12 balls); 5.56 %; 2.82° / 4.82° |
| Low end of the driver spin, all flashes: in the targets; rate 95 %; axis 95 % / largest | 24 of 24; 2.66 %; 1.62° / 2.09° | 24 of 24; 3.82 %; 2.27° / 2.78° |

All rows together: two flashes, 95 of 96 rows in the targets (1 of 24 balls with a row outside), rate error 2.98 % and axis error 1.87 degrees (95 %); all flashes, 96 of 96 rows, 1.93 % and 0.60 degree. The targets of Vision 8 are 10 percent and 3 degrees. **In the run `realistic` the hardest case is the low spin at 0.7 m with two flashes: the axis error is at the limit of 3 degrees** (the one row outside: DR, shot 0, 2603 rpm, 0.7 m, camera A, 3.05 degrees). **At the low end of the driver spin (1800 rpm to 2600 rpm) the two-flash axis error is above the target: 3.25 degrees (95 %) at 0.7 m, and 3 of 48 rows are outside the targets. With all flashes each row is in the targets (axis error 2.27 degrees or less at 95 %).** Thus the low-spin driver needs more than two flashes (a result for #104). With the true circle and the nominal pattern (the lower bound of the method) the orientation error is 0.057 degree (median). Source: `realistic/`, `low-spin/` and `full/`; `tables.md`, tables "Comparison for each distance"; sections 5.1, 5.2 and 5.5.

**Second-best pattern: two answers, the owner selects.**

- **By the data of this study: `a1-small`** (the same 24 positions, dots of 2.5 mm and 4.0 mm). The same spin numbers as `a1` in the realistic run (96 of 96 rows with all flashes; RMS rate error of two flashes 89 rpm against 84 rpm) and with seed 7. It was better for the analysis detector of the study (1.6.1 found 70 % / 61 % of the flight images, against 25 % / 29 % for `a1`; detector 1.7.0 finds 100 % / 100 % of both, section 9.5) and has less dark area (2.9 % of the surface against 5.5 %). Its weak points: at a circle error of 1.0 px, 6 of 10 balls have a row outside the targets (all flashes; `a1`: 0 of 10); at a mark albedo of 0.7 (a contrast of 22 %) 33 of 40 rows stay in the targets (82 %; `a1`: 40 of 40); and the small hole of the jig is 2.5 mm for a nib of 2 mm (section 8.1).
- **The best pattern of the other kind (lines): `lines-3-wide`** (3 great circles of 3.5 mm, 40, 61 and 80 degrees between the normals). Its accuracy is equal to `a1` inside the noise (the table below). Its weak points are the finders of the capture app (section 9), the false orientation at 180 degrees, and the tool (section 8.2).

**Dots against lines (the question of the owner: "If lines are better then we can shift").** The plain answer: **the lines are not better, and not worse, for the accuracy.** In the first seed (102) the lines gave the smaller spin rate error and the dots the smaller spin axis error; the second seed (7) does not repeat the rate advantage. The differences that are larger than the noise are the finders, the margin against a false orientation and the tool, and they are better for the dots. The table (rows in the targets, and in brackets the balls with a row outside):

| Subject | `a1` | `lines-3-wide` | Noise? | Section |
| --- | --- | --- | --- | --- |
| Seed 102, two flashes: in the targets (96 rows, 24 balls) | 95 of 96 (1 of 24) | 95 of 96 (1 of 24) | Equal | 5.2 |
| Seed 102, two flashes: RMS rate error; rate 95 %; axis 95 % | 84 rpm; 2.98 %; 1.87° | 42 rpm; 1.70 %; 1.89° | The rate is smaller for the lines; not repeated with seed 7 | 5.2 |
| Seed 102, all flashes: in the targets | 96 of 96 (0 of 24) | 96 of 96 (0 of 24) | Equal | 5.2 |
| Seed 102, all flashes: RMS rate error; rate 95 %; axis 95 % | 23 rpm; 1.93 %; 0.60° | 13 rpm; 0.60 %; 1.38° | Rate smaller for the lines, axis smaller for the dots | 5.2 |
| Seed 7, all flashes: in the targets (48 rows, 12 balls) | 48 of 48 (0 of 12) | 47 of 48 (1 of 12) | 1 ball: noise | 5.5 |
| Seed 7, all flashes: RMS rate error; rate 95 %; axis 95 % | 11 rpm; 0.59 %; 0.50° | 21 rpm; 0.81 %; 0.97° | Rate and axis smaller for the dots | 5.5 |
| Seed 7, two flashes: in the targets | 48 of 48 (0 of 12) | 46 of 48 (1 of 12) | 1 ball: noise | 5.5 |
| Low end of the driver spin (run `low-spin`, 48 rows, 12 balls): two flashes / all flashes | 45 of 48 (3) / 48 of 48 (0) | 41 of 48 (5) / 46 of 48 (2) | 2 balls: noise | 5.5 |
| Orientation error of one flash, median / 95 % (seed 102) | 1.59° / 2.74° | 2.37° / 4.43° | Larger for the lines, but it does not rank the patterns for the spin (section 5.3) | 5.2 |
| Gross errors (images) | 0 (seed 102 and seed 7) | 0 (seed 102); 1 of 263, a turn of 179.2° (seed 7) | - | 5.5, 6 |
| Placement error σ = 3° (40 rows, 10 balls): two flashes / all flashes | 34 of 40 (4) / 37 of 40 (2) | 37 of 40 (2) / 31 of 40 (3) | Up to 2 balls: noise | 5.4 |
| Placement error σ = 5°: two flashes / all flashes | 21 of 40 (6) / 15 of 40 (7) | 31 of 40 (5) / 27 of 40 (5) | More rows for the lines; neither pattern works | 5.4 |
| Circle error 1.0 px: two flashes / all flashes | 31 of 40 (5) / 40 of 40 (0) | 27 of 40 (6) / 37 of 40 (3) | 3 balls: at the limit of the noise | 5.4 |
| A defect of the marking (different defects; not compared) | One missing dot: 40 of 40 | A band offset of 1.0 mm (σ): 38 of 40 | - | 8.3 |
| Margin against a false orientation (score gap, median, realistic) | 0.35 (the second at 155°) | 0.14 (the second at 180°) | No: a property of the pattern | 6 |
| Ball finder of the checks in flight / `ball_seen` (black ink, 0.5 m) | 100 % / 100 % | 7 % / 38 % | No | 9 |
| Bright pieces of the ball image (median / largest, 0.5 m) | 1 / 1 | 4 / 7 | No | 9 |
| Dark share of the surface | 5.5 % | 23.0 % | - | 3 |
| How to make it | The jig of #261 (printed, accuracy not measured) | No tool; three circles at given angles are difficult | - | 8 |

The narrow lines (`lines-3`, 2.0 mm) are worse: 4 % gross errors (turns of 180 degrees) and 81 of 96 rows in the targets with all flashes (6 of 24 balls with a row outside).

**The variants of A1.** `a1-big`, `a1-equal` and `a1-small` give the same orientation and spin as `a1` inside the accuracy of the study (median 1.55 to 1.62 degrees, 96 of 96 rows in the targets with all flashes). `a1` comes first because the jig design makes it without a change, and because it is the most tolerant in the sweeps of the circle error and of the contrast (above, `a1-small`). `a1-small` is better for the analysis detector of today (above). Fewer dots are worse: `a1-12` has 2 % gross errors (88 of 96 rows in the targets, 3 of 24 balls with a row outside) and fails with one missing dot (65 %); `a1-6large` fails (32 of 96 rows).

**The ink strength and the finders (for #134, #135 and #103).** The ink strength is an open item, not a part of the pattern. A black A1 was bad for two finders of the study (section 9): the tee watcher found 0 % of the black dot patterns (a dark dot near the centre halves the largest bright disc), and the analysis detector found only 25 % / 29 % of the flight images of `a1` (the edges of the dots stop the circle fit). Pull request #297 (issues #295 and #135) corrected both finders: on the same images they find 100 % / 100 % of a black `a1` (section 9.5). The ball finder of the checks and `ball_seen` stay at 100 %. In the synthetic data the orientation does not need a black mark: `a1` keeps 40 of 40 rows in the targets with a mark albedo of 0.3, 0.5 and 0.7, with the same rate error (section 5.4), and with an albedo of 0.5 the tee watcher of the study found 75 % / 69 % and the detector of the study 96 % / 92 % of `a1`. A statement that a real ball needs a black mark has no data: the synthetic ball has no dimples and no gloss, and the contrast that a real ball needs is not known. #134 measures the albedo of the marker at 850 nm. The corrected finders (section 9.5) were measured with a mark albedo of 0.08, 0.3 and 0.5.

**The limits of the recommendation.** All numbers are synthetic. The method has the light model of the renderer (section 4.4). The circle error and the placement error are assumptions (0.25 px from the design of the detector; 1.5 degrees for a jig whose accuracy is not measured). The infrared examination (#134) is not done (section 10).

## 3. The candidates

| Pattern | Definition |
| --- | --- |
| `a1` | The 24 dots of the jig (`hardware/ball-marking-jig/dot-pattern-a1.json`): 18 dots of 3.5 mm and 6 dots of 5.5 mm, spacing not equal on purpose |
| `a1-big` | The dots of A1 with 4.5 mm and 7.0 mm |
| `a1-small` | The dots of A1 with 2.5 mm and 4.0 mm |
| `a1-equal` | The dots of A1, all 4.5 mm |
| `a1-12` | 12 dots of A1: the 6 large dots (5.5 mm) and the small dots 1, 14, 17, 18, 20 and 22 of the jig table (3.5 mm). The rule of the selection is in `marked.py` (`A1_12_SMALL_DOTS`). |
| `a1-6large` | The 6 large dots of A1 only (5.5 mm) |
| `lines-3` | 3 great circles, 2.0 mm wide. The angles between the normals of the circles are 40, 61 and 80 degrees (`LINES_3_ANGLES_DEG`): a search found the angles with the largest distance to a false match |
| `lines-3-wide` | The circles of `lines-3`, 3.5 mm wide |
| `lines-3-mixed` | The circles of `lines-3`, 1.5, 2.5 and 4.0 mm wide |
| `lines-2` | 2 great circles, 2.0 mm wide, 60 degrees between the normals: symmetric on purpose (three half turns map the pattern onto itself) |
| `ref-dots6` | Reference: 6 dots of 8 mm (the kind `dots` of the renderer) |
| `ref-line` | Reference: 1 great circle, 8 mm wide (the kind `line`) |
| `ref-logo` | Reference: one logo patch (the kind `logo`) |

The sizes on the image, the dark share of the surface and the marks in view (source: `tables.md`, table "The candidates", made by `tables.py` from `marked.py`). The size in pixels is for the nominal ball image diameters of the camera geometry study (81 px at 0.7 m, 114 px at 0.5 m). Marks in view: the count of the dot centres, or of the great circles, inside a cap of 55 degrees about the view direction, on 4000 view directions. Symmetry: from `tests/test_synth_marked_dotset.py` (`test_lines_3_has_no_symmetry_and_lines_2_has_three_half_turns`, `test_a1_12_keeps_dots_in_each_view`) and from the kind.

| Pattern | Marks | Size (mm) | Size at 81 px (px) | Size at 114 px (px) | Dark share of the surface | Marks in view, smallest | Marks in view, mean | Symmetry |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `a1` | 24 dots | 3.5 / 5.5 | 6.6 / 10.4 | 9.4 / 14.7 | 5.5 % | 2 | 5.1 | None |
| `a1-big` | 24 dots | 4.5 / 7.0 | 8.5 / 13.3 | 12.0 / 18.7 | 9.0 % | 2 | 5.1 | None |
| `a1-small` | 24 dots | 2.5 / 4.0 | 4.7 / 7.6 | 6.7 / 10.7 | 2.9 % | 2 | 5.1 | None |
| `a1-equal` | 24 dots | 4.5 | 8.5 | 12.0 | 6.7 % | 2 | 5.1 | None (the spacing only) |
| `a1-12` | 12 dots | 3.5 / 5.5 | 6.6 / 10.4 | 9.4 / 14.7 | 3.5 % | 1 | 2.6 | None |
| `a1-6large` | 6 dots | 5.5 | 10.4 | 14.7 | 2.5 % | 0 | 1.3 | None, but a view with 0 or 1 dot has no unique orientation |
| `lines-3` | 3 great circles | 2.0 | 3.8 | 5.3 | 13.5 % | 1 | 2.5 | None: each rotation of more than 20 degrees is 11.5 degrees or more from a match |
| `lines-3-wide` | 3 great circles | 3.5 | 6.6 | 9.4 | 23.0 % | 1 | 2.5 | As `lines-3` |
| `lines-3-mixed` | 3 great circles | 1.5 / 2.5 / 4.0 | 2.8 / 4.7 / 7.6 | 4.0 / 6.7 / 10.7 | 17.9 % | 1 | 2.5 | As `lines-3`; the widths also tell the circles apart |
| `lines-2` | 2 great circles | 2.0 | 3.8 | 5.3 | 9.2 % | 0 | 1.6 | Three half turns |
| `ref-dots6` | 6 dots | 8.0 | 15.2 | 21.4 | 5.3 % | - | - | None by design; few dots in view |
| `ref-line` | 1 great circle | 8.0 | 15.2 | 21.4 | 18.6 % | - | - | Each rotation about the normal of the circle, and half turns |
| `ref-logo` | 1 logo | 8.0 (height) | 15.2 | 21.4 | 3.9 % | - | - | None, but the logo is on one side of the ball only |

The ball images of the runs are larger than the nominal values: the median diameter is 116 px at 0.5 m and 84 px at 0.7 m (`full/orientation.csv`, column `ball_diameter_px`; the profile `measured` with its lens distortion, and the ball moves along the flight).

## 4. The method

### 4.1 The arrangement

- The unit: the profile `measured` (the measured unit of the owner, with the lens distortion), the ball at 0.5 m and at 0.7 m, cameras A and B.
- The flash pattern of today: 8 flashes of 12 µs, 1750 µs apart, 2 before the impact. The study uses the 6 flashes after the launch. A ball image is used if it is fully in the image.
- The strobe of the enclosure (0.10 m below the centre of the baseline). The energy: the brightest pixel of a moving white ball image at 0.5 m is 220 grey levels without noise. The same energy at 0.7 m. The lens blur (approximately 0.31 px), the shot noise and the read noise (8 bits) are added.
- The ball albedo is 0.90. The mark albedo is 0.08 (a black ink), if the text does not name another value.

### 4.2 The shots

- `--size full`: 24 shots. Shot `i` uses the club `CLUB_CYCLE[i mod 12]`: DR, SW, 3W, 4H, 5i, 7i, 9i, PW, LW, 5W, 6i, GW. Thus each club comes 2 times. Ball speed, VLA and spin rate are uniform in the ranges of `CLUB_DATA` (`flopshot.synth.sets.clubs`); the spin axis and the HLA are uniform in the ranges of the synthetic sets; the orientation of the ball at rest is uniform on all orientations.
- `--shots 10` (the sweeps): the first 10 shots of the same list (DR, SW, 3W, 4H, 5i, 7i, 9i, PW, LW, 5W): 3 low-spin and 3 high-spin shots.
- The shots, the orientations and the noise depend only on the seed (102, if the text does not name another seed) and the shot number. Thus each pattern, distance, camera and option sees the same shots.
- The spin groups of the tables: **low spin** = DR, 3W, 5W (1800 rpm to 5500 rpm in `CLUB_DATA`; 6 of the 24 shots, with spins of 2603 rpm to 4209 rpm in the sample of seed 102); **high spin** = PW, GW, SW, LW (6800 rpm to 10 500 rpm; 8 of the 24 shots, 7145 rpm to 10 490 rpm in the sample). The other clubs are in "all". The low end of the driver spin (1800 rpm to 2600 rpm) is not in the sample of seed 102: the run `low-spin` adds it (section 5.5).
- **Rows and balls.** A spin row is one shot, one camera and one distance. The 4 rows of a shot (2 cameras, 2 distances) share one marked ball (one draw of the placement error) and one flight. Thus they are not independent: the 96 rows of the run `realistic` are 24 independent balls, and the 40 rows of a sweep are 10 balls. The tables give both counts ("rows / balls"), and "balls with a row outside" counts the balls that have one row or more outside the targets. With 10 balls, a difference of up to approximately 3 balls between two patterns is noise.
- Options for other shots (`--clubs`, `--spin-rpm`): the clubs of the shots, and a spin range in the place of the range of the club; the speed and the angles stay from the ranges of the club (module text of `measure`).

### 4.3 The measurement script

`flopshot.synth.study.marking.orient` finds the orientation of the ball in one image crop. It is a measurement script for the comparison of the patterns. It is not the orientation code of the analysis (that is #103).

1. The circle of the ball image gives the line of sight to the centre of the ball and its distance. Each pixel inside 0.96 × the radius hits the sphere at a known normal.
2. A light model (Lambert, the inverse square from a point strobe at the known position) gives the shade of each pixel. The observed albedo is the grey level divided by the shade.
3. For an orientation, the pattern gives the predicted marks (`BallPattern.marked()`, with a small blur on the sphere). The score is the weighted correlation of the observed albedo with the predicted marks.
4. A search of 16 384 orientations that cover all orientations, then a refinement of the best ones, a scan along a ridge (one visible line or one visible dot), and a quadratic fit at the end. The script does not get the true orientation.
5. The same method for dots and for lines: the numbers compare the patterns, not two methods.

The spin (vision-design.md 8.7.1, steps 3 to 5): the relative rotation of each pair of consecutive flashes (the smallest rotation, 0 to 180 degrees), the sum along the flashes, and the least-squares slope against the image time. "Two flashes": the first two images of the camera. "All flashes": all consecutive images of the camera (2 to 6). The spin rate and the spin axis use the definition of vision-design.md 8.7 and the true direction of the ball. The spin has no outlier rejection: one gross error of the orientation makes the spin of the shot wrong.

The errors that the runs can add (the rendered ball changes; the measurement always uses the nominal pattern):

| Option | What it does |
| --- | --- |
| `--circle-sigma-px S` | A Gaussian error of the circle centre (each axis) and of the radius, standard deviation S. The value of the design of the detector is 0.25 px (vision-design.md 7.3; camera geometry study section 9). |
| `--placement-sigma-deg D` | Each dot centre (or each band normal) of the rendered ball is turned by a 2D Gaussian angle, D in each direction, a new draw for each shot. On the ball surface 1 degree is 0.37 mm. |
| `--mark-albedo A` | The albedo of the marks (the ball is 0.90). The contrast of the mark is (0.90 − A) / 0.90. |
| `--defect missing` / `false` | One random dot of the rendered ball is missing, or one false dot is added (dot patterns only). |
| `--band-offset-mm H` | Each band of the rendered ball is a small circle: its plane is at a Gaussian distance (standard deviation H) from the centre (line patterns only). |
| `--dt-us` | The time between the flashes. |

A gross error is an orientation error of more than 20 degrees. "Second close": the best orientation that is more than 20 degrees from the result has a score less than 0.01 below the result (a symmetry or a false match). "Search miss": the score at the true orientation is more than 0.002 above the score of the result; this is a fault of the search of the script, not of the pattern. Without a placement error this test is exact. With a placement error the best orientation of the true basin is not at the true orientation and has a higher score than the true orientation: thus a search miss can stay hidden, and the column `search_miss` is a lower bound in the runs with a placement error. Reviewer 1 of pull request #291 refined 10 gross errors of the run `realistic` from the true orientation: in all 10 the peak of the true basin had a lower score than the result, thus these 10 are failures of the pattern, not of the search.

### 4.4 The limits of the measurement

- **The ideal run is a lower bound.** The light model of the measurement is the light model of the renderer. Thus with the true circle the orientation error is approximately 0.06 degree for each good pattern (section 5.1): this number does not separate the patterns, and a real ball gives larger errors.
- **The errors of the circle and of the mark positions decide.** For this reason the main table (section 5.2) is the run `realistic`, with a circle error of 0.25 px and a placement error of 1.5 degrees.
- The ball is alone in the crop: no mat, no club, no other ball image of the same frame (two images touch below 24.4 m/s at 1750 µs). Each flash is rendered alone. Three shots of the sample of seed 102 are slower than 24.4 m/s (SW 21.9 m/s, LW 22.4 m/s and 23.5 m/s): their ball images would touch in a real frame. They are in the high-spin results.
- The ball has no dimples and no gloss. The marks have sharp edges and one albedo.
- Two seeds: seed 102 for all runs, and seed 7 for one check run of 12 shots (section 5.5). The 95 % values of small groups (for example 6 low-spin balls × 2 distances × 2 cameras = 24 rows) are not accurate; the tables give the count of rows and of balls.
- The fragment study (sections 9.1 to 9.4) uses the real finders of the capture app and the analysis detector of the time of the study (detector 1.6.1), without a change. Section 9.5 has the same run with the corrected finders.

### 4.5 The commands

Run in `software/host`, with `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`. The command is `uv run python -m flopshot.synth.study.marking` (below: `M`). The README of the result folder gives the same list.

| Folder | Command (after `M`) | Images | Wall time (4 cores) |
| --- | --- | --- | --- |
| `full/` | `--size full --out ../docs/vision-marking-pattern-study/full --workers 4` | 6812 | 38 min |
| `realistic/` | `--size full --patterns a1,a1-big,a1-small,a1-equal,a1-12,a1-6large,lines-3,lines-3-wide,lines-3-mixed,lines-2 --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --mark-albedo 0.08 --out ../docs/vision-marking-pattern-study/realistic --workers 4` | 5240 | 29 min |
| `sweep/albedo/` | `--patterns S --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --mark-albedo 0.3,0.5,0.7 --shots 10 --out <folder> --workers 4` | 3798 | 23 min |
| `sweep/placement-0.5/`, `-3/`, `-5/` | `--patterns S --circle-sigma-px 0.25 --placement-sigma-deg 0.5` (3, 5) `--shots 10 --out <folder> --workers 4` | 1266 each | 8 min each |
| `sweep/circle-0.5/`, `-1.0/` | `--patterns S --circle-sigma-px 0.5` (1.0) `--placement-sigma-deg 1.5 --shots 10 --out <folder> --workers 4` | 1266 each | 8 min each |
| `sweep/dt/` | `--patterns S --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --dt-us 3500,4400,8500 --shots 10 --out <folder> --workers 4` | 1884 | 11 min |
| `sweep/defect-missing/`, `defect-false/` | `--patterns a1,a1-small,a1-12 --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --defect missing` (false) `--shots 10 --out <folder> --workers 4` | 633 each | 4 min each |
| `sweep/band-offset-0.5/`, `-1.0/` | `--patterns lines-3,lines-3-wide,lines-3-mixed --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --band-offset-mm 0.5` (1.0) `--shots 10 --out <folder> --workers 4` | 633 each | 4 min each |
| `seed7/` | `--seed 7 --shots 12 --patterns a1,a1-small,lines-3-wide,lines-3,a1-12 --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --out ../docs/vision-marking-pattern-study/seed7 --workers 4` | 1315 | 9 min |
| `low-spin/` | `--clubs DR --spin-rpm 1800,2600 --shots 12 --patterns a1,a1-small,lines-3-wide --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --out ../docs/vision-marking-pattern-study/low-spin --workers 4` | 630 | 4 min |
| `fragment/` | `uv run python -m flopshot.synth.study.marking.fragment --mark-albedo 0.08,0.3,0.5` | - | 1 hour |
| `fragment-corrected/` | The command of `fragment/` with `--out ../docs/vision-marking-pattern-study/fragment-corrected`, on the corrected finders of pull request #297 (section 9.5) | - | 2606 s (the time that the script reported) |
| `symmetry/` | `uv run python -m flopshot.synth.study.marking.symmetry_cli all --out ../docs/vision-marking-pattern-study/symmetry --sessions <folder> --workers 4`; `<folder>`: the work folder of `flopshot-benchmark-v8 run --part full` (section 6.1) | - | 65 min (the sum of the parts), with other work on the computer: a load of 14 to 31 on 4 cores |
| `tables.md` | `uv run python -m flopshot.synth.study.marking.tables` (reads all folders) | - | seconds |

`S` = `a1,a1-small,a1-12,lines-3,lines-3-wide,lines-3-mixed`. The wall times of the first rows are of the join build agent; no other run was on the computer (only short test runs of less than one minute during the run `full`); the sweeps ran one after the other. Approximately 0.33 s to 0.41 s of wall time for each image with 4 processes. The runs `seed7` and `low-spin` are of the fix agent; they ran one after the other, and during `seed7` the fix agent also ran one unit test file (35 s) and the tables command (seconds).

## 5. The results

How to read the tables: "0.5 m" and "0.7 m" are the distances of the unit; the ball image is approximately 116 px and 84 px in diameter (the column "Ball" gives the median of each group). The targets of Vision 8 are a spin rate error of 10 percent or less and a spin axis error of 3 degrees or less (vision-plan.md, "Vision 8"). "In the targets" is the share of the rows (each shot, camera and distance is one row; the 4 rows of a shot share one ball, section 4.2) with both errors inside the targets; a row with fewer than 2 images counts as outside. Each number of this section comes from `tables.md` (the run and the table are named), which `tables.py` makes from the CSV files of the run.

### 5.1 The ideal run (`full`): the true circle, the nominal pattern

524 images for each pattern; 96 rows (24 balls × 2 cameras × 2 distances). Source: `full/orientation.csv` and `full/spin.csv`.

| Pattern | Orientation error, median | 95 % value | Gross errors | Spin in the targets, all flashes |
| --- | --- | --- | --- | --- |
| `a1` | 0.057° | 0.08° | 0 % | 100 % |
| `a1-big` | 0.056° | 0.07° | 0 % | 100 % |
| `a1-small` | 0.059° | 0.08° | 0 % | 100 % |
| `a1-equal` | 0.056° | 0.08° | 0 % | 100 % |
| `a1-12` | 0.059° | 0.09° | 0 % | 100 % |
| `a1-6large` | 0.097° | 150.78° | 32 % | 42 % |
| `lines-3` | 0.057° | 0.11° | 0 % (1 image of 524) | 99 % |
| `lines-3-wide` | 0.054° | 0.11° | 0 % | 100 % |
| `lines-3-mixed` | 0.056° | 0.10° | 0 % (2 images, search misses: failures of the script, section 6) | 98 % (94 of 96) |
| `lines-2` | 179.96° | 180.00° | 73 % | 1 % |
| `ref-dots6` | 0.094° | 179.98° | 40 % | 12 % |
| `ref-line` | 179.95° | 180.00° | 93 % | 2 % |
| `ref-logo` | 0.282° | 174.42° | 41 % | 43 % |

The orientation error of each good pattern is approximately 0.06 degree, at each distance and each camera (`tables.md`, run `full`, the first table: `a1` 0.056° to 0.058° median in each of the four groups). This is the lower bound of section 4.4: the light model of the measurement is the light model of the renderer. It does not separate the good patterns. It shows the gross errors (section 6).

### 5.2 The realistic run (`realistic`): circle error 0.25 px and placement error 1.5 degrees

This is the main table of the study. 524 images for each pattern; 96 rows from 24 balls (section 4.2). Source: `realistic/orientation.csv`, `realistic/spin.csv`.

**The orientation error for one flash**, for each distance and camera (degrees; median / 95 % value; gross share in brackets when it is not 0):

| Pattern | 0.5 m, camera A (118 px) | 0.5 m, camera B (115 px) | 0.7 m, camera A (85 px) | 0.7 m, camera B (82 px) | All, median / 95 % / gross |
| --- | --- | --- | --- | --- | --- |
| `a1` | 1.58 / 2.67 | 1.66 / 2.80 | 1.54 / 2.70 | 1.59 / 2.73 | 1.59 / 2.74 / 0 % |
| `a1-big` | 1.54 / 2.69 | 1.56 / 2.69 | 1.49 / 2.65 | 1.60 / 2.75 | 1.55 / 2.70 / 0 % |
| `a1-small` | 1.63 / 2.74 | 1.67 / 2.82 | 1.55 / 2.77 | 1.65 / 2.78 | 1.62 / 2.77 / 0 % |
| `a1-equal` | 1.58 / 2.61 | 1.62 / 2.57 | 1.45 / 2.50 | 1.60 / 2.60 | 1.55 / 2.59 / 0 % |
| `a1-12` | 2.54 / 4.39 (2 %) | 2.38 / 4.06 (2 %) | 2.39 / 3.96 (2 %) | 2.31 / 4.09 (3 %) | 2.41 / 4.20 / 2 % |
| `a1-6large` | - | - | - | - | 4.57 / 151.19 / 39 % |
| `lines-3` | 2.37 / 5.03 (3 %) | 2.42 / 5.74 (5 %) | 2.52 / 5.57 (4 %) | 2.50 / 5.35 (4 %) | 2.45 / 5.60 / 4 % |
| `lines-3-wide` | 2.34 / 4.43 | 2.30 / 4.56 | 2.50 / 4.38 | 2.40 / 4.36 | 2.37 / 4.43 / 0 % |
| `lines-3-mixed` | 2.34 / 4.37 | 2.34 / 4.60 (1 %) | 2.50 / 4.38 | 2.49 / 4.57 (1 %) | 2.42 / 4.45 / 0 % |
| `lines-2` | - | - | - | - | 177.52 / 179.79 / 65 % |

Images: 120 (0.5 m, A), 121 (0.5 m, B), 144 (0.7 m, A), 139 (0.7 m, B) for each pattern. The distance changes almost nothing: the error comes from the circle and from the positions of the marks, not from the pixels of the marks.

**The spin**, all distances and cameras together (rate error in percent, axis error in degrees; median / 95 % value; "low": 24 rows from 6 balls, "high": 32 rows from 8 balls, "all": 96 rows from 24 balls):

| Pattern | Spin | Two flashes: rate | Two flashes: axis | Two flashes: in the targets | All flashes: rate | All flashes: axis | All flashes: in the targets |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `a1` | low | 0.93 / 3.51 | 0.81 / 2.84 | 96 % | 0.45 / 2.40 | 0.31 / 0.68 | 100 % |
| `a1` | high | 0.93 / 2.28 | 0.30 / 1.04 | 100 % | 0.10 / 0.33 | 0.15 / 0.51 | 100 % |
| `a1` | all | 0.80 / 2.98 | 0.37 / 1.87 | 99 % | 0.19 / 1.93 | 0.22 / 0.60 | 100 % |
| `a1-big` | all | 0.90 / 2.53 | 0.38 / 2.14 | 100 % | 0.17 / 1.62 | 0.23 / 0.66 | 100 % |
| `a1-small` | all | 0.86 / 2.66 | 0.43 / 2.10 | 100 % | 0.18 / 1.67 | 0.23 / 0.67 | 100 % |
| `a1-equal` | all | 0.76 / 2.56 | 0.42 / 2.06 | 100 % | 0.19 / 1.52 | 0.21 / 0.62 | 100 % |
| `a1-12` | low | 1.43 / 8.22 | 0.63 / 2.33 | 92 % | 0.56 / 47.08 | 0.29 / 20.39 | 83 % |
| `a1-12` | all | 0.88 / 6.54 | 0.40 / 2.08 | 96 % | 0.16 / 4.30 | 0.17 / 11.65 | 92 % |
| `a1-6large` | all | 8.38 / 203.96 | 4.07 / 156.59 | 46 % | 19.21 / 73.10 | 13.48 / 147.62 | 33 % |
| `lines-3` | low | 1.38 / 360.98 | 1.25 / 100.10 | 75 % | 0.26 / 42.90 | 0.48 / 71.46 | 75 % |
| `lines-3` | all | 0.50 / 91.08 | 0.41 / 100.02 | 92 % | 0.09 / 42.28 | 0.30 / 71.21 | 84 % |
| `lines-3-wide` | low | 1.00 / 1.81 | 1.00 / 2.63 | 96 % | 0.16 / 1.06 | 0.43 / 1.29 | 100 % |
| `lines-3-wide` | high | 0.26 / 0.66 | 0.29 / 0.98 | 100 % | 0.03 / 0.12 | 0.13 / 0.46 | 100 % |
| `lines-3-wide` | all | 0.44 / 1.70 | 0.40 / 1.89 | 99 % | 0.09 / 0.60 | 0.28 / 1.38 | 100 % |
| `lines-3-mixed` | all | 0.41 / 1.93 | 0.42 / 1.88 | 99 % | 0.08 / 0.77 | 0.29 / 1.60 | 98 % |
| `lines-2` | all | 1.51 / 199.70 | 1.19 / 170.51 | 57 % | 45.56 / 94.98 | 71.12 / 172.18 | 21 % |

The spin for each distance, all flashes (source: `tables.md`, run `realistic`, table "Spin for each distance, low and high spin"; at each distance 12 low-spin rows from 6 balls and 16 high-spin rows from 8 balls; rate 95 % value in percent / axis 95 % value in degrees / in the targets). The two-flash values for each distance are in section 2 and in `tables.md` (tables "Comparison for each distance").

| Pattern | 0.5 m, low spin | 0.5 m, high spin | 0.7 m, low spin | 0.7 m, high spin |
| --- | --- | --- | --- | --- |
| `a1` | 2.32 / 0.79 / 100 % | 0.33 / 0.40 / 100 % | 2.22 / 0.54 / 100 % | 0.30 / 0.63 / 100 % |
| `a1-small` | 2.66 / 0.75 / 100 % | 0.35 / 0.38 / 100 % | 2.39 / 0.58 / 100 % | 0.30 / 0.68 / 100 % |
| `lines-3` | 42.49 / 74.01 / 75 % | 16.41 / 6.75 / 94 % | 56.57 / 65.09 / 75 % | 16.26 / 6.64 / 94 % |
| `lines-3-wide` | 1.09 / 1.40 / 100 % | 0.15 / 0.36 / 100 % | 0.36 / 1.00 / 100 % | 0.10 / 0.51 / 100 % |

The readings:

- **Each A1 pattern with 24 dots (`a1`, `a1-big`, `a1-small`, `a1-equal`) keeps the targets for each row of the run with all flashes** (96 of 96 rows, 24 balls), and for 95 to 96 of 96 rows with two flashes. The four are equal inside the accuracy of the study: the medians are 1.55 to 1.62 degrees.
- **The orientation error of one flash is 1.6 degrees (median) and 2.7 degrees (95 %) for A1**, at 0.5 m and at 0.7 m. The three-line patterns give 2.4 degrees (median) and 4.4 to 5.6 degrees (95 %). This does not rank the patterns for the spin (section 5.3).
- **The spin of `lines-3-wide` and of `a1` is equal inside the noise of the study.** With seed 102, `lines-3-wide` gives the smaller rate error (RMS of two flashes 42 rpm against 84 rpm; 95 % value of all flashes 0.60 % against 1.93 %) and `a1` the smaller axis error with all flashes (0.60 against 1.38 degrees, 95 %). The 7 largest rate errors of `a1` with all flashes come from 2 balls (shots 0 and 2). The second seed does not repeat the rate advantage of the lines (section 5.5). Both keep 96 of 96 rows in the targets with all flashes.
- **`lines-3` (2.0 mm) has 4 % gross errors** (orientations turned by 180 degrees, section 6): 81 of 96 rows in the targets (84 %), 6 of 24 balls with a row outside. The wider bands (`lines-3-wide`, `lines-3-mixed`) have no gross error in this run; with seed 7 `lines-3-wide` has one gross error, a turn of 179.2 degrees (section 5.5).
- **`a1-12` has 2 % gross errors** (fewer dots in view): 88 of 96 rows in the targets with all flashes (92 %), 3 of 24 balls with a row outside. **`a1-6large` and `lines-2` fail.**
- The low-spin shots (driver, woods) are the difficult case: the same error in rpm is a larger percent, and the axis error is larger at a small spin.

### 5.3 The formula of vision-design.md 8.7.1

The formula `σ_rate ≈ √2 · σ_o / (360 · Δt) × 60` assumes an orientation error that is independent from flash to flash. Source: `tables.md`, run `realistic`, table "The formula". `σ_o` here is the error of one axis: the RMS of the orientation error of the images without a gross error, divided by √3. "Measured" is the RMS of the rate error (rpm) of two flashes, the rows without a gross error.

| Pattern | σ_o, one axis | Formula, Δt = 1750 µs | Measured | Measured / formula |
| --- | --- | --- | --- | --- |
| `a1` | 1.01° | 135 rpm | 84 rpm | 0.62 |
| `a1-small` | 1.03° | 139 rpm | 89 rpm | 0.64 |
| `a1-12` | 1.48° | 199 rpm | 80 rpm | 0.40 |
| `lines-3-wide` | 1.58° | 213 rpm | 42 rpm | 0.20 |
| `lines-3-mixed` | 1.59° | 213 rpm | 43 rpm | 0.20 |

**The formula is an upper value in each run of the study.** The ratio measured / formula (source: `tables.md`, the tables "The formula" of the runs and of the sweeps):

| Run | `a1` | `a1-small` | `lines-3-wide` |
| --- | --- | --- | --- |
| `full` (the true circle, no placement error) | 0.48 | 0.64 | 0.52 |
| `sweep/placement-0.5` (circle 0.25 px) | 0.54 | 0.54 | 0.33 |
| `realistic` (circle 0.25 px, placement 1.5°) | 0.62 | 0.64 | 0.20 |
| `sweep/placement-3` (circle 0.25 px) | 0.73 | 0.82 | 0.16 |
| `sweep/circle-1.0` (placement 1.5°) | 0.54 | 0.59 | 0.34 |

The ratio is less than 1 also in the run `full`, which has no placement error and no circle error. Thus the ratio below 1 is not only the effect of the placement error. In the runs with a placement error, the ratio of `lines-3-wide` decreases when the placement error increases (0.33, 0.20, 0.16), and the ratio of `a1` does not. A hypothesis: a band in the wrong position moves the orientation of consecutive flashes by almost the same rotation (the same bands are in view), and this part cancels in the rotation between two flashes. Another possible cause is an orientation error that is not the same about each axis. The study did not test the cause. **The formula with the orientation error of one flash is a safe upper value (in the run `realistic` high by a factor of approximately 1.6 for `a1` and 5 for `lines-3-wide`; 1.2 to 6 in the other rows of the table), and the orientation error of one flash alone does not rank the patterns for the spin.**

### 5.4 The sensitivity

The sweeps change one value of the realistic run at a time: a circle error of 0.25 px, a placement error of 1.5 degrees, a mark albedo of 0.08 and 1750 µs, if the row does not name another value. The shortlist: `a1` (the jig), `a1-small` (the dot variant that is best for the finders, section 9, with the same orientation numbers as the other 24-dot variants), `a1-12` (fewer dots), `lines-3`, `lines-3-wide` (the best line variant in section 5.2) and `lines-3-mixed`. The first 10 shots of the list (DR, SW, 3W, 4H, 5i, 7i, 9i, PW, LW, 5W), both distances and both cameras: 211 images and 40 rows (shot × camera × distance) from 10 balls for each pattern and value. With 10 balls, a difference of up to approximately 3 balls is noise. The rows of the baseline are the same shots of the run `realistic`. Source: `tables.md`, sections "Sweep `albedo`", "Sweep `placement`", "Sweep `circle`"; the folders `sweep/albedo/`, `sweep/placement-*/`, `sweep/circle-*/`.

**The mark albedo** (the ball is 0.90; contrast = (0.90 − albedo) / 0.90). In the targets, all flashes / gross share:

| Pattern | 0.08 (contrast 91 %) | 0.3 (67 %) | 0.5 (44 %) | 0.7 (22 %) |
| --- | --- | --- | --- | --- |
| `a1` | 100 % / 0 % | 100 % / 0 % | 100 % / 0 % | 100 % / 0 % |
| `a1-small` | 100 % / 0 % | 100 % / 0 % | 100 % / 0 % | 82 % / 4 % |
| `a1-12` | 90 % / 3 % | 90 % / 4 % | 88 % / 4 % | 80 % / 6 % |
| `lines-3` | 88 % / 4 % | 88 % / 4 % | 88 % / 4 % | 88 % / 4 % |
| `lines-3-wide` | 100 % / 0 % | 100 % / 0 % | 100 % / 0 % | 100 % / 0 % |
| `lines-3-mixed` | 95 % / 1 % | 95 % / 1 % | 92 % / 1 % | 82 % / 4 % |

The orientation error of `a1` stays at 1.57 to 1.61 degrees (median) and 2.84 to 2.88 degrees (95 %) from albedo 0.08 to 0.7, and its spin does not change (all flashes: 40 of 40 rows at each albedo; RMS rate error of two flashes 92 to 93 rpm). On these synthetic images the contrast is not a limit down to 22 % for `a1` and `lines-3-wide`: the noise of the sensor is small against the marks, and the ball has no other texture. Small marks lose first at 22 %: `a1-small` (33 of 40 rows, 6 of 10 balls with a row outside), `a1-12` (80 %) and `lines-3-mixed` (82 %, its band of 1.5 mm). `lines-3` has 88 % at each albedo (its 180 degree errors, not the contrast). Section 10 tells why this is not a lower limit for real images.

**The placement error** (section 8.1 has the table with the millimetres). In the targets, all flashes / gross share:

| Pattern | 0.5° | 1.5° | 3.0° | 5.0° |
| --- | --- | --- | --- | --- |
| `a1` | 100 % / 0 % | 100 % / 0 % | 92 % / 1 % | 38 % / 39 % |
| `a1-small` | 100 % / 0 % | 100 % / 0 % | 78 % / 8 % | 32 % / 46 % |
| `a1-12` | 100 % / 0 % | 90 % / 3 % | 72 % / 13 % | 22 % / 47 % |
| `lines-3` | 100 % / 0 % | 88 % / 4 % | 68 % / 15 % | 50 % / 28 % |
| `lines-3-wide` | 100 % / 0 % | 100 % / 0 % | 78 % / 8 % | 68 % / 23 % |
| `lines-3-mixed` | 100 % / 0 % | 95 % / 1 % | 70 % / 13 % | 50 % / 38 % |

The orientation error of one flash increases with the placement error (`a1`: 0.69, 1.59, 3.50 and 14.30 degrees median). The placement error is the largest part of the error of the realistic run: with 0.5 degree, the median of `a1` falls from 1.59 to 0.69 degree.

The rows and the balls of `a1` and `lines-3-wide` (source: `tables.md`, sweep `placement`, table "Comparison of the patterns"; 40 rows from 10 balls; rows in the targets, and in brackets the balls with a row outside):

| Placement error | `a1`, two flashes | `a1`, all flashes | `lines-3-wide`, two flashes | `lines-3-wide`, all flashes |
| --- | --- | --- | --- | --- |
| 3.0° | 34 of 40 (4 of 10) | 37 of 40 (2 of 10) | 37 of 40 (2 of 10) | 31 of 40 (3 of 10) |
| 5.0° | 21 of 40 (6 of 10) | 15 of 40 (7 of 10) | 31 of 40 (5 of 10) | 27 of 40 (5 of 10) |

At 3 degrees the difference between `a1` and `lines-3-wide` is 1 or 2 balls: noise. At 5 degrees `lines-3-wide` keeps more rows (27 against 15 of 40 with all flashes), but the balls with a row outside are 5 against 7 of 10. Neither pattern works at 5 degrees.

**The circle error** (the centre and the radius of the ball image). In the targets, two flashes / all flashes:

| Pattern | 0.25 px | 0.5 px | 1.0 px |
| --- | --- | --- | --- |
| `a1` | 98 % / 100 % | 90 % / 100 % | 78 % / 100 % |
| `a1-small` | 100 % / 100 % | 88 % / 100 % | 68 % / 85 % |
| `a1-12` | 100 % / 90 % | 92 % / 88 % | 75 % / 65 % |
| `lines-3` | 98 % / 88 % | 88 % / 88 % | 65 % / 78 % |
| `lines-3-wide` | 98 % / 100 % | 88 % / 98 % | 68 % / 92 % |
| `lines-3-mixed` | 98 % / 95 % | 88 % / 95 % | 65 % / 75 % |

The circle error changes from flash to flash. It decides the spin of two flashes: with 1.0 px, 31 of 40 rows of `a1` stay in the targets with two flashes (5 of 10 balls with a row outside), and the slope of all flashes brings `a1` back to 40 of 40 (axis error 1.78 degrees, 95 %). At 1.0 px with all flashes, `lines-3-wide` keeps 37 of 40 rows (3 of 10 balls with a row outside) and `a1-small` 34 of 40 (6 of 10 balls). The orientation error of `a1` is 1.91 degrees (median) at 0.5 px and 2.61 degrees at 1.0 px. With two flashes, 0.5 px already gives 4 of 10 balls with a row outside for `a1` (36 of 40 rows), against 1 of 10 at 0.25 px. **#103 needs a circle with an error of 0.25 px or less** (the value of the realistic run, and of the design of the detector). Evidence that this is possible: when the analysis detector of today finds the flight image of a black `a1` ball, the centre error is 0.16 px / 0.06 px (median) and 0.27 px / 0.14 px (largest) at 0.5 m / 0.7 m (`fragment/fragment_summary.csv`, columns `centre_err_*`); but it finds only 25 % / 29 % of these images (section 9).

**The time between the flashes:** section 7.3. **A missing dot, a false dot, a band that is not a great circle:** section 8.3.

### 5.5 Two check runs: a second seed and the low end of the driver spin

**The second seed** (`seed7/`: seed 7, 12 shots, one cycle of the clubs, the settings of the run `realistic`; 263 images for each pattern; 48 rows from 12 balls). Source: `tables.md`, section "Second seed", which also gives the 12 first shots of seed 102 (the same club of each shot, other speeds, spins and orientations). Rows in the targets, and in brackets the balls with a row outside; the RMS rate error includes the gross errors:

| Pattern | Run | Two flashes: in the targets | Two flashes: RMS rate error / rate 95 % / axis 95 % | All flashes: in the targets | All flashes: RMS rate error / rate 95 % / axis 95 % | Orientation median / 95 %; gross images |
| --- | --- | --- | --- | --- | --- | --- |
| `a1` | seed 102, shots 0 to 11 | 47 of 48 (1 of 12) | 98 rpm / 3.29 % / 1.88° | 48 of 48 (0 of 12) | 28 rpm / 2.00 % / 0.55° | 1.63° / 2.86°; 0 |
| `a1` | seed 102, all 24 shots | 95 of 96 (1 of 24) | 84 rpm / 2.98 % / 1.87° | 96 of 96 (0 of 24) | 23 rpm / 1.93 % / 0.60° | 1.59° / 2.74°; 0 |
| `a1` | seed 7 | 48 of 48 (0 of 12) | 47 rpm / 1.85 % / 1.07° | 48 of 48 (0 of 12) | 11 rpm / 0.59 % / 0.50° | 1.36° / 2.84°; 0 |
| `a1-small` | seed 102, shots 0 to 11 | 48 of 48 (0 of 12) | 105 rpm / 3.28 % / 2.13° | 48 of 48 (0 of 12) | 29 rpm / 2.13 % / 0.60° | 1.69° / 2.88°; 0 |
| `a1-small` | seed 7 | 48 of 48 (0 of 12) | 49 rpm / 2.15 % / 1.12° | 48 of 48 (0 of 12) | 12 rpm / 0.53 % / 0.50° | 1.37° / 2.84°; 0 |
| `lines-3-wide` | seed 102, shots 0 to 11 | 47 of 48 (1 of 12) | 47 rpm / 1.83 % / 1.87° | 48 of 48 (0 of 12) | 11 rpm / 0.53 % / 1.67° | 2.18° / 4.56°; 0 |
| `lines-3-wide` | seed 102, all 24 shots | 95 of 96 (1 of 24) | 42 rpm / 1.70 % / 1.89° | 96 of 96 (0 of 24) | 13 rpm / 0.60 % / 1.38° | 2.37° / 4.43°; 0 |
| `lines-3-wide` | seed 7 | 46 of 48 (1 of 12) | 707 rpm / 3.41 % / 2.50° | 47 of 48 (1 of 12) | 21 rpm / 0.81 % / 0.97° | 2.07° / 5.79°; 1 of 263 |
| `lines-3` | seed 7 | 45 of 48 (1 of 12) | 1258 rpm / 63.82 % / 69.67° | 44 of 48 (2 of 12) | 684 rpm / 8.56 % / 59.58° | 2.12° / 5.75°; 6 of 263 |
| `a1-12` | seed 7 | 44 of 48 (1 of 12) | 629 rpm / 4.19 % / 4.81° | 44 of 48 (3 of 12) | 673 rpm / 43.10 % / 33.52° | 2.33° / 4.60°; 6 of 263 |

The readings:

- **The order of the patterns stays:** `a1` and `a1-small` keep 48 of 48 rows with all flashes, `lines-3-wide` 47 of 48, and `lines-3` and `a1-12` have gross errors (44 of 48).
- **The rate advantage of the lines does not repeat.** With seed 7 the rate error of all flashes is 0.59 % (`a1`) against 0.81 % (`lines-3-wide`) at 95 %, and the RMS 11 against 21 rpm. With seed 102 it was 1.93 % against 0.60 %. Thus the difference of the rate error between `a1` and `lines-3-wide` is inside the noise of the study, and it is not a stable result.
- **`lines-3-wide` also has the false orientation at 180 degrees.** Seed 7, shot 3 (4H), 0.5 m, camera B, flash 0: an orientation error of 179.2 degrees, with a score of 0.9828 against 0.9812 for the second orientation at 180 degrees (`seed7/orientation.csv`). This one image puts one row outside the targets with all flashes and makes the RMS rate error of two flashes 707 rpm. The main session of pull request #291 rendered this image again and got the same result.
- The values of seed 7 for `a1` are smaller than those of seed 102. With seed 102 the 7 largest rate errors of the 96 rows of `a1` (all flashes) come from 2 balls, shots 0 and 2 (a count of `realistic/spin.csv`). The 95 % values of 12 balls change from seed to seed.

**The low end of the driver spin** (`low-spin/`: 12 driver shots with a spin of 1800 rpm to 2600 rpm, `--clubs DR --spin-rpm 1800,2600`; the speed and the angles from the range of DR; seed 102; the settings of the run `realistic`; 210 images for each pattern; 24 rows from 12 balls at each distance). The sample of seed 102 had no driver below 2603 rpm (section 4.2). Source: `tables.md`, run `low-spin`, tables "Comparison of the patterns" and "Comparison for each distance, low spin". Rows in the targets, and in brackets the balls with a row outside:

| Pattern | Distance | Two flashes: in the targets | Two flashes: rate 95 %; axis 95 % / largest | All flashes: in the targets | All flashes: rate 95 %; axis 95 % / largest |
| --- | --- | --- | --- | --- | --- |
| `a1` | 0.5 m | 23 of 24 (1 of 12) | 5.56 %; 2.82° / 4.82° | 24 of 24 (0 of 12) | 3.82 %; 2.27° / 2.78° |
| `a1` | 0.7 m | 22 of 24 (2 of 12) | 2.86 %; 3.25° / 3.90° | 24 of 24 (0 of 12) | 2.66 %; 1.62° / 2.09° |
| `a1` | both | 45 of 48 (3 of 12) | 4.38 %; 3.18° / 4.82° | 48 of 48 (0 of 12) | 3.41 %; 2.17° / 2.78° |
| `a1-small` | both | 45 of 48 (3 of 12) | 5.15 %; 3.03° / 4.28° | 48 of 48 (0 of 12) | 3.71 %; 2.19° / 2.99° |
| `lines-3-wide` | 0.5 m | 20 of 24 (3 of 12) | 3.13 %; 5.05° / 5.18° | 22 of 24 (2 of 12) | 2.89 %; 3.56° / 4.46° |
| `lines-3-wide` | 0.7 m | 21 of 24 (3 of 12) | 2.48 %; 4.40° / 5.27° | 24 of 24 (0 of 12) | 1.96 %; 2.31° / 2.75° |
| `lines-3-wide` | both | 41 of 48 (5 of 12) | 2.94 %; 5.01° / 5.27° | 46 of 48 (2 of 12) | 2.53 %; 2.87° / 4.46° |

The readings:

- **With two flashes the axis error of the low-spin driver is above the target of 3 degrees** at 95 % (`a1`: 3.18 degrees for both distances, 3.25 degrees at 0.7 m; largest 4.82 degrees). The axis error in degrees increases at a small spin, because the same orientation error is a larger part of a small rotation. **The low-spin driver needs more than two flashes** (a result for #104). The rate error stays inside 10 percent (largest 7.75 % for `a1`, 8.71 % for `a1-small`).
- **With all flashes `a1` keeps each row in the targets** (48 of 48; axis error 2.17 degrees at 95 %, largest 2.78 degrees: near the target).
- `lines-3-wide` has a larger axis error here (2.87 degrees at 95 % with all flashes, 2 of 12 balls with a row outside); `a1-small` is equal to `a1`. With 12 balls a difference of 2 balls is noise.
- The smallest ball image of this run is 68.9 px (camera A at 0.7 m; `tables.md`, run `low-spin`, table "The ball image diameter").

## 6. Ambiguity

A pattern is ambiguous when two different orientations give the same image. Then the measurement can give the wrong one: a gross error, frequently near 180 degrees. The run `full` (true circle, 524 images for each pattern) shows it best, because no other error hides it. Source: `full/orientation.csv`; `tables.md`, run `full`, table "Orientation error for one flash, all distances and cameras". The score gap is the score of the result less the score of the best other orientation more than 20 degrees from it (a score of 1 is a perfect match). The median of the gap and of the angle uses the images that have a second orientation (some images of `a1-6large` have none).

| Pattern | Gross errors | Gross errors near 180° (more than 170°) | Of them, a search miss | Second close (gap < 0.01) | Score gap to the second, median | Second orientation at, median |
| --- | --- | --- | --- | --- | --- | --- |
| `a1` | 0 of 524 | 0 | 0 | 0 % | 0.46 | 145° |
| `a1-big` | 0 | 0 | 0 | 0 % | 0.45 | 157° |
| `a1-small` | 0 | 0 | 0 | 0 % | 0.47 | 141° |
| `a1-equal` | 0 | 0 | 0 | 0 % | 0.45 | 122° |
| `a1-12` | 0 | 0 | 0 | 0 % | 0.20 | 121° |
| `a1-6large` | 169 | 8 | 23 | 40 % | 0.04 | 121° |
| `lines-3` | 1 | 1 | 0 | 1 % | 0.16 | 180° |
| `lines-3-wide` | 0 | 0 | 0 | 1 % | 0.17 | 180° |
| `lines-3-mixed` | 2 | 2 | 2 | 0 % | 0.16 | 180° |
| `lines-2` | 384 | 374 | 2 | 100 % | 0.00 | 180° |
| `ref-dots6` | 211 | 79 | 43 | 79 % | 0.00 | 176° |
| `ref-line` | 488 | 304 | 0 | 100 % | 0.00 | 180° |
| `ref-logo` | 213 | 42 | 4 | 44 % | 0.03 | 153° |

The count of the gross errors, of the errors near 180 degrees and of the search misses comes from a count of `full/orientation.csv` (column `orient_err_deg` more than 20, more than 170, and `search_miss`), made with the same definitions as `tables.py`.

The readings:

- **`lines-2` and `ref-line` are ambiguous by design.** Each half turn of the symmetry gives the same image (score gap 0.00). The measurement gives the wrong orientation in 73 % (`lines-2`) and 93 % (`ref-line`) of the images; the spin is then wrong (section 5.1). These rows confirm that the study finds a symmetry.
- **`a1-6large`, `ref-dots6` and `ref-logo` have too few marks in view.** A view with 0 or 1 mark has no unique orientation. 32 % (`a1-6large`), 40 % (`ref-dots6`) and 41 % (`ref-logo`) of the images have a gross error. A part of them is a search miss of the script (23 of 169 for `a1-6large`), but most are a property of the image.
- **The 24 dots of A1 and its size variants have the largest margin.** No gross error, and the best other orientation is 0.45 to 0.47 below the result (median; 0.32 to 0.36 in the run `realistic`, against 0.12 to 0.14 for the three-line patterns). The second orientation is at 122 to 157 degrees (median), not at one fixed angle. `a1-12` has no gross error, but its margin is less than half (0.20).
- **The three-line patterns have a second orientation at 180 degrees.** Its score gap is 0.16 to 0.17 (median), approximately one third of the gap of A1. In this run it gave one gross error of `lines-3` (camera B at 0.5 m, a lob wedge, the score gap 0.00001: the visible parts of the circles were nearly symmetric in that view), and two gross errors of `lines-3-mixed` that are search misses: failures of the script, not of the pattern (the score at the true orientation is 0.995 and 0.996, against 0.756 for the result). They put 2 of 96 rows of `lines-3-mixed` outside the targets (94 of 96, 97.9 %, in the place of 100 %). A smaller margin means that a real image (dimples, gloss, a circle error) can change the order of the two orientations more easily. The realistic errors show this: `lines-3` has 4 % gross errors in the run `realistic`, and with seed 7 `lines-3-wide` also gives the false orientation at 180 degrees for one image (section 5.5: an error of 179.2 degrees, score 0.9828 against 0.9812 for the orientation at 180 degrees). **The wide bands also have the false orientation at 180 degrees.**

### 6.1 The large orientation errors of issue #305 are not a near-symmetry

Issue #305 told that `a1` has near-symmetries: in some synthetic shots all images had the same orientation error of 23 to 69 degrees with a high score, and rule 4 of the benchmark of Vision 8 fails at 0.5 m for this cause. This section is the study of it (build agent of issue #305, 24 and 25 December 2026, analysis 0.10.1, commit `5a0d6a4`, before the pixel step of issue #324; corrected on 25 December 2026 after the review of pull request #446). Source: the folder `vision-marking-pattern-study/symmetry/` (`symmetry.md` has all the tables). All images are synthetic (no dimples, no gloss).

**A later change (issue #335, analysis version 0.13.0).** The numbers of this section are from before it. Since this version, the analysis gets a sound delay from the distance of the session calibration (vision-design.md section 6.4). By default it only reports the difference of the microphone and the images: the setting `mic_hint`, which gives the microphone time to the associate step, is off in the app and in the benchmark (vision-design.md section 8.4). The study turns it on for its analyses with a sound delay. Also, the microphone of the synthetic sets is at its place on the unit: the true delay in the spin sets is approximately 1.5 ms to 2.1 ms, not 2915 µs. The tables were not made again.

**The result: the orientations were right. The flash number was wrong by one.** The associate step gave each image of these shots the number of the flash before the true one (vision-design.md section 8.2 step 5, the reason `rival`: the ball at rest is saturated, the last images are out of the image, and the numbers shifted by one are equally good). The benchmark then compared each image with the true orientation of the wrong flash. The error is the turn of the ball in one flash time: 2195 RPM x 1750 µs = 23.0 degrees. It is the same turn in the ball frame for each image, thus it looked like a symmetry of the pattern. The study compares each image also with its true flash (the true circle nearest to the circle of the detector):

| Case (0.5 m) | Turn of the ball in one flash time | Error reported in #305 | Largest error against the flash given | Largest error against the true flash | Score of all images: the result / the best other turn |
| --- | --- | --- | --- | --- | --- |
| `measured` `spin-nominal` record 40 (driver, 2195 RPM) | 23.1° | 23° | 23.12° | 0.18° | 0.995 / 0.538 |
| `measured` `spin-placed` record 47 (driver, 3233 RPM) | 33.9° | 33.1° to 34.1° | 34.10° | 1.83° | 0.919 / 0.501 |
| `measured-7` `spin-placed` record 40 (2195 RPM, 2000 µs) | 26.3° | 26.8° to 29.0° (the two) | 28.97° | 2.64° | 0.785 / 0.525 |
| `study-7` `spin-placed` record 40 (2195 RPM, 2000 µs) | 26.3° | (the row above) | 28.91° | 2.59° | 0.788 / 0.518 |
| `study` `spin-nominal` record 4 (5i, 4502 RPM) | 47.3° | 45.2° to 49.3° (the two) | 47.34° | 0.22° | 0.995 / 0.496 |
| `study` `spin-placed` record 4 (5i, 4502 RPM) | 47.3° | (the row above) | 49.31° | 3.11° | 0.866 / 0.483 |
| `full-irons` shot index 6 (6500 RPM, with the club head) | 68.3° | 67.3° to 69.1° | 67.61° | 1.25° | 0.812 / 0.485 |

In all 7 cases each image is shifted by one flash. No case is an ambiguity of the visible marks, and no case is a fault of the search. The limit of this statement: only the first two cases are the records of the benchmark. The other 5 are rendered again with the sets, the numbers of the shots and the spin of the text of the issue. The original record of `full-irons` was not examined: the plan of the set has 7803 RPM for this shot, the text of the issue 6500 RPM (the case uses 6500 RPM), and the errors of the case (67.1° to 67.6°) are not exactly the errors of the issue (67.3° to 69.1°).

**The benchmark records (208 shots of the part `full`).** 192 shots have a measured spin, with 1786 images with an orientation. Against the true flash, 0 of 1786 images have a wrong orientation (more than 12 degrees). 206 shots have the right flash numbers, 2 are shifted (records 47 and 40 above). 46 of the 208 shots have only the reason `rival`; the 2 are of them. Rule 4 (set `spin-placed`; the limits do not change):

| Comparison | 0.5 m A: 95 % / largest | 0.5 m B | 0.7 m A | 0.7 m B | Rule 4 |
| --- | --- | --- | --- | --- | --- |
| As it is: against the flash number given | 2.89° / 33.61° | 3.27° / 34.09° | 2.92° / 4.07° | 2.90° / 3.78° | fails at 0.5 m |
| Against the true flash | 2.67° / 4.68° | 3.12° / 3.60° | 2.92° / 4.07° | 2.90° / 3.78° | passes |
| The analysis gets the sound delay of the microphone | 2.67° / 4.68° | 3.12° / 3.60° | 2.92° / 4.07° | 2.90° / 3.78° | passes |

The last row: each record has a microphone time, but at the commit of this study the benchmark gave no sound delay to the analysis (`AnalysisInput.sound_delay_us`), thus the associate step did not know the impact time. With the exact sound delay of the synthetic record all 208 shots have the right flash numbers (also the 5 other cases of the first table), and the largest spin errors do not change (2.24 % and 0.73 degrees).

**The accuracy that the sound delay needs.** In the synthetic sets of this study the true delay is exactly 2915 µs in each shot (1.0 m). The part `delay` of the study analyses the 208 records again with an error of the delay (the delay that the analysis gets less the true one; an error of 300 µs is an error of 0.1 m of the distance from the ball to the microphone). `partial` is the result of the quality step; "silent" is a shifted shot with the result `ok` and no reason of the associate step. Source: `delay_shots.csv`.

| Error of the delay | Error of the distance | Shots with shifted flash numbers | Shots `ok` / `partial` | Silent | Rule 4, 0.5 m: largest A / B | Rule 4 |
| --- | --- | --- | --- | --- | --- | --- |
| No delay (as now) | - | 2 | 198 / 10 | 0 | 33.61° / 34.09° | fails |
| 0 | 0 | 0 | 200 / 8 | 0 | 4.68° / 3.60° | passes |
| -150 µs / +150 µs | 0.05 m | 0 / 0 | 200 / 8 and 199 / 9 | 0 / 0 | 4.68° / 3.60° | passes |
| -300 µs / +300 µs | 0.10 m | 0 / 0 | 200 / 8 and 197 / 11 | 0 / 0 | 4.68° / 3.60° | passes |
| -600 µs | -0.21 m | 1 | 3 / 205 | 0 | 33.61° / 34.09° | fails |
| +600 µs | +0.21 m | 1 | 190 / 18 | 0 | 4.68° / 3.60° | passes (the shifted shot is in `spin-nominal`) |
| -1000 µs | -0.34 m | 46 | 41 / 167 | 37 | 61.55° / 61.00° | fails |
| +1000 µs | +0.34 m | 10 | 2 / 206 | 0 | 49.00° / 48.39° | fails |
| -1200 µs | -0.41 m | 46 | 39 / 169 | 37 | 61.55° / 61.00° | fails |
| +1200 µs | +0.41 m | 10 | 3 / 205 | 1 | 67.54° / 68.02° | fails |
| -1500 µs | -0.51 m | 46 | 44 / 164 | 40 | 61.55° / 61.00° | fails |
| +1500 µs | +0.51 m | 26 | 20 / 188 | 2 | 107.20° / 106.70° | fails |

At 0.7 m rule 4 passes in each row. The spin errors are the same in each row for 206 of the 208 shots; for the other 2 (record 28 of each set at 0.5 m) they change by at most 0.31 % and 0.02 degrees. The readings:

- An error of 300 µs or less is safe in these records. An error of 600 µs already shifts one shot, and with -600 µs almost each shot becomes `partial` (the reason `hint-conflict`). An error of 1000 µs or more is much worse than no delay. **The distance from the ball to the microphone must thus be known to approximately 0.1 m.** The limit is between 300 µs and 600 µs; it was not found more exactly.
- A delay that is too short is the more dangerous one: the numbers are then one flash too late, and most of the shifted shots have the result `ok` with no reason. The warning `rival` is gone, and the numbers are wrong.
- **The benchmark gets the delay:** safe, because the delay of the synthetic records is known exactly.
- **The app gets the delay:** another decision. At the commit of this study the app gives no sound delay to the analysis. Its default distance is `MIC_DISTANCE_M` = 1.0 m (`core/config.py`), but the microphone of the board is approximately 0.5 m to 0.7 m from the ball (1.5 ms to 2.0 ms; vision-design.md section 8.10). A delay from this default has an error of +0.9 ms to +1.4 ms: between the rows +600 µs and +1500 µs, and near +1000 µs or more it is worse than no delay. The app needs a measured distance first. No real microphone time was examined.
- The analysis does not use a microphone time that is possibly late (`mic_possibly_late`, `analysis/pipeline.py`) as evidence of the launch time. Such shots get no gain from the delay.

**A search for near-symmetries.** 400 orientations of the ball (a uniform grid of all orientations), cameras A and B, 0.5 m and 0.7 m, at places of real shots; `ideal`: the nominal dots and the true circle; `real`: the dots moved by 1.5 degrees and a circle error of 0.25 px. For each image a search with 5 times the starts of the analysis finds the wrong orientation (more than 12 degrees from the truth) with the highest fine score. The margin is the score of the true orientation less that score:

| Pattern | Kind | Images | Margin, median | Margin, 1 % value (0.5 m / 0.7 m) | Margin, least | The wrong one wins | Margin < 0.05 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `a1` | ideal | 1600 | 0.45 | 0.30 / 0.31 | 0.274 | 0 | 0 |
| `a1` | real | 1600 | 0.32 | 0.16 / 0.18 | 0.090 | 0 | 0 |
| `a1-small` | real | 240 | 0.27 to 0.28 | 0.06 / 0.08 | 0.007 | 0 | 1 image |
| `a1-12` | real | 240 | 0.16 | -0.03 / -0.01 | -0.087 | 5 images (2 %) | 12 images (5 %) |
| `a1-6large` (control) | ideal | 240 | 0.04 to 0.05 | -0.10 / -0.25 | -0.316 | 68 images (28 %) | 130 images (54 %) |

`a1` has no near-symmetry: in 3200 images no wrong orientation has a score that is less than 0.09 below the true one. The control shows that the method finds an ambiguity when there is one. The strongest wrong turns of `a1` (only in the `real` images) are at 123, 177, 132, 104 and 118 degrees, with a largest score of 0.72; none is at 23 to 69 degrees with a high score. A test has a pattern with an exact symmetry: the search finds it.

**Can mixed orientations give a wrong spin?** Yes, if they occur. They were not found without forcing them.

- The fit alone (`spin.fit_spin` and the selection of the turns; two cameras, 6 assumed turns of 20 to 180 degrees about random axes, 4 spin rates, 240 tries for each value; a wrong spin has an error of 10 % or 3 degrees or more):

  | Turned images | 3 flashes | 4 flashes | 6 flashes | 8 flashes |
  | --- | --- | --- | --- | --- |
  | One image | 6 of 240 wrong | 0 | 0 | 0 |
  | One flash (2 images), the last | 231 | 210 | 114 | 0 |
  | One flash (2 images), the first | 217 | 189 | 112 | 65 |
  | One camera | 13 | 14 | 13 | 11 |
  | The last half of the flashes | 227 | 219 | 184 | 161 |
  | All images | 0 | 0 | 0 | 0 |

  Thus the smallest part that the fit does not remove is one flash (the two images of one flash agree). For one image in a shot of 3 flashes the fit removes the wrong image in 4 of the 6 cases, and the scatter of the few images gives the error. In 3097 of the 3122 wrong results `chi2 / dof` is more than 10, but the spin step does not refuse a high `chi2 / dof`: it only makes the uncertainty larger. A limit of 10 has a cost: 1566 of the 5154 right results also have a `chi2 / dof` of more than 10 (874 of them "one camera", thus each right result of that part, and 350 "each second flash", also each one). A right result has a `chi2 / dof` of approximately 1 (3.1 at most) only when the images that the fit uses are all right or all have the same turn (3587 results). When the fit uses right and turned images together (1567 results), the median is 124: the spin can be right, but the fit is not good.
- The real spin step on 400 rendered shots (200 low drivers of 1800 RPM to 2600 RPM, 200 of all clubs; half `ideal`, half `real`): 0 of 4058 used images wrong, 0 wrong spins. The 192 benchmark shots: 0 wrong spins.
- The same shots with a FORCED fault: the search of an anchor gives the best wrong orientation that this search can give, in place of its result. Source: `tracker.csv`. The two faults are not equal:

  | Forced fault | Tries | The checks stop it | The checks accept it | Wrong spin |
  | --- | --- | --- | --- | --- |
  | `forced1`: the first anchor. Its search examines all orientations, thus it can give each wrong orientation of the image | 400 | 336 | 64 (16 %) | 26 (25 from 2 flashes, 1 from 5 flashes) |
  | `forced2`: the second anchor. Its first search examines only the region of 45 degrees around the prediction of the spin model | 385 | 384 | 1 (0.3 %) | 1 (from 2 flashes) |

  The checks are a score of 0.6 or more and the two cameras within 6 degrees. A spin from 2 flashes gets the flag `spin_few_flashes`, which makes the values `estimated`; thus a wrong spin without this flag (3 flashes or more) came from 1 of the 785 tries. In the other 38 accepted first anchors all images have the same turn and the spin is right. The limit of 0.6 is below the largest wrong scores of the first anchor (0.71).

  For `forced2` the refinement of a start can go some degrees out of the region (the study permits 10 degrees). The one accepted orientation is 46.6 degrees from the middle of the region. Of the wrong orientations that are inside the 45 degrees, the largest score is 0.596, just below the limit of 0.6: the checks stop all of them. The first version of this study gave `forced2` the best wrong orientation of ALL orientations. The analysis cannot do that, and the numbers of that version (134 accepted, 95 wrong spins, 18 of them from 3 flashes or more) were too large.
- A fault of the first anchor can come from the search, not from the pattern. The search of the analysis lost the true orientation in 30 of 8000 images (0.4 %; 23 of the 30 in `real` images, 23 at 0.5 m); the true orientation had the higher score in each lost image of the search above. In 13 of 4000 anchors this was the first image, and in 3 of 4000 the checks accepted the wrong anchor. The spin step on the whole shots of these 3 views took another image as the anchor and gave the right spin. With 4 times the starts (`keep` 48, `starts` 16) none of the 13 is lost. At 0.5 m the share does not depend clearly on the pixels of the coarse level: 12 of 2272 images with 500 pixels or fewer, 11 of 1728 with more. This can change with issue #324.

**A prototype of a check** (`symmetry_shots.check_shot`; not in the analysis). The pixels of all used images of the shot are put together in the ball frame of the result, and one `search_global` on them examines all turns. On the benchmark records it changes no shot: 0 corrected (there is no wrong orientation), 0 made wrong, and rule 4 against the flash number given still fails. The margin of the result against the best other turn is 0.44 (median) and 0.13 (least). Time: median 0.20 s and largest 1.39 s for each shot (an earlier run: 0.51 s and 1.15 s), measured with a load of 12 to 30 on 4 cores, thus not reliable. In the forced tries it corrects each of the 38 shots with the same wrong turn in all images (their spin is right without it), but it changes only 3 of the 27 shots with a wrong spin (it was not examined if it corrects these 3). A list of known turns was not made, because there is no near-symmetry to put in it.

**The options of issue #305 with these numbers.** The decision is of the owner.

| Option | What it corrects | Cost | What stays |
| --- | --- | --- | --- |
| 1. A new pattern | Nothing of the 7 cases: rule 4 still fails, because the flash number stays wrong. `a1` already has the property that a new pattern needs (no margin below 0.05 in the views of this study) | The two halves of the jig are printed: other dot positions need a new print of the two halves (the clips fit the ears and stay; the README of the jig gives no print time and no material, thus the number is not known), and the checks of the jig, the benchmark of Vision 8 and the documents again. The pattern is provisional until #134 in each case. A part of the dots of `a1` needs no print, but is worse: `a1-12` has 5 of 240 `real` images where the wrong orientation wins | The shifted flash numbers |
| 2. A check of the symmetric orientations | Nothing of the 7 cases: 0 of 208 shots change | Approximately 0.2 s to 0.5 s for each shot (not reliable), more code | The shifted flash numbers |
| 3. Accept | - | None | Rule 4 fails at 0.5 m by 1 shot of 52. The spin, the ball speed and the launch angles of the shot are right; the flash numbers, the launch time and the impact time are wrong by one flash time (the text below) |
| A1. Correct the cause in the benchmark: the benchmark gives the sound delay to the analysis | The 7 cases; rule 4 passes at 0.5 m and 0.7 m without a change of the rule | A small change of the benchmark, and its report again. Safe: the delay of the synthetic records is exact (2915 µs) | The result is then for a shot with a known microphone distance. Shots without a microphone time, or with one that is possibly late, get no gain |
| A2. The app gives the sound delay to the analysis (not necessary for rule 4) | The same shift in real shots, if it occurs there (not examined) | **The microphone distance must be known to approximately 0.1 m (300 µs).** With the default of 1.0 m and a microphone at 0.5 m to 0.7 m the error is +0.9 ms to +1.4 ms: at +1000 µs, 10 of 208 shots are shifted (2 without a delay) and 206 are `partial`. With a delay that is 1000 µs too short, 46 shots are shifted, 37 of them `ok` with no reason | The same shots as in A1 |
| B. Correct the comparison in the benchmark: the truth of the flash that the image shows | The 7 cases in rule 4 | A small change of the benchmark, and its report again | The flash numbers in the analysis; the benchmark must then report them apart |

What is wrong in the result of the 7 cases (option 3; `known_shots.csv` and `record_shots.csv`, without and with the exact sound delay): the launch time and the impact time are one flash time early (1.55 ms to 2.00 ms from the truth of the launch). The flag `few_ball_images` is set in all 7; in 6 of them only because of the shift (it goes away with the delay). The ball speed (error of 0.03 m/s at most) and the launch angles (0.08 degrees at most) are equal with and without the shift. The spin is also right. No case shows if the club values stay right: no case has a measured club speed, also not `full-irons`, and the club step uses the impact time.

Not a part of the 7 cases, but found here: a wrong first anchor of the search passes the checks in approximately 3 of 4000 views, and the whole shots of these 3 views had the right spin. On these data the possible remedies have little to correct: more starts for the anchor (4 times), a higher `score_min`, or a limit of `chi2 / dof`. Only the first was tested in the analysis, and only on the 13 lost anchors and on the 192 benchmark shots (no change of a result). A limit of `chi2 / dof` of 10 also refuses right results (1566 of 5154 in the study of the fit).

The limits of this study: synthetic images only; a mark albedo of 0.08; one draw of the moved dots for each view; the turns of the fit study are assumed; the search with 5 times the starts can also miss a wrong orientation. Two separate checks of this have no command and no result file in the repository. The build agent: in 1 of 40 images a still wider search found a score that was 0.06 higher (0.54). The reviewer of pull request #446 (100 other images with another seed, a grid of 32768 orientations, 500 starts): the least margin is 0.307 (`ideal`) and 0.192 (`real`), the highest wrong score is 0.70, the best wrong orientation is at 12 to 72 degrees in no image, and the search of the study missed more than 0.02 in 1 image (0.036). A real ball surface makes all scores and margins smaller.

## 7. The number of turns

### 7.1 The problem

Two orientations of the ball give the change of the orientation between two flashes. The same change of orientation is also the rotation plus or minus one or more full turns. The spin step of vision-design.md 8.7.1 takes the smallest rotation (0 to 180 degrees). This is correct only when the true rotation between two flashes is less than 180 degrees. **The pattern does not solve the turn count.** Each pattern of this study gives the same orientation for a rotation of φ and of φ + 360 degrees. Only the time between the flashes and a prior on the spin solve it.

### 7.2 The rotation at 1750 µs and the limits

The rotation between two flashes at the largest spin of some clubs, and the spin limits (source: `tables.md`, table "The turn count", calculated by `tables.py` from `CLUB_DATA`; the rotation is spin (rpm) / 60 × 360 × dt):

| dt (µs) | Limit with the smallest rotation (180 degrees) | Limit with the back spin prior (360 degrees) | DR, 4500 rpm | 7i, 7600 rpm | PW, 9800 rpm | SW and LW, 10 500 rpm |
| --- | --- | --- | --- | --- | --- | --- |
| 1750 | 17 143 rpm | 34 286 rpm | 47° | 80° | 103° | 110° |
| 3500 | 8571 rpm | 17 143 rpm | 94° | 160° | 206° | 220° |
| 4400 | 6818 rpm | 13 636 rpm | 119° | 201° | 259° | 277° |
| 8500 | 3529 rpm | 7059 rpm | 229° | 388° | 500° | 535° |

With the flash pattern of today (1750 µs) the largest spin of `CLUB_DATA` (10 500 rpm) gives 110 degrees between two flashes. This is less than 180 degrees: the smallest rotation is correct for each full shot of the synthetic sets. The limit of the smallest rotation is 17 143 rpm.

**The back spin prior** (`measure.py`, columns `..._prior_...`): a golf shot has back spin. Of the two rotations that give the same change of orientation (φ n and (φ − 360°) n), the prior takes the one with a positive component along the back spin direction `b = u × Z` (vision-frames.md 8.3; `u` the direction of the ball). This gives the true rotation up to 360 degrees between two flashes: 34 286 rpm at 1750 µs. The prior is correct while the spin vector has a positive component along `b` (a spin axis less than 90 degrees from pure back spin). A top spin shot is not possible for a full swing or a chip (vision-design.md 8.7.1).

### 7.3 A longer time between the flashes

The open decisions of #98 and #286 can change the time between the flashes for slow shots: the flash pattern study (pull request #290, [vision-flash-pattern-study.md](vision-flash-pattern-study.md)) uses 3500, 4400 and 8500 µs. The sweep `dt` uses these times with the shots of this study as they are: the first 10 shots of the list (full swings, DR to 5W, 22 m/s to 58 m/s), not chips. This is a stress test of the pattern and of the turn count: the flash pattern study gives the long times to slow shots only (see "The shots that get a long time" below), not to full swings. With these full swings a fast ball leaves the view after few flashes: the mean count of images for each shot and camera is 3.4 (3500 µs), 2.8 (4400 µs) and 1.6 (8500 µs); at 8500 µs only 57 % of the rows have 2 images or more. A slow chip at these times has more images and less spin; the study did not run chips. Source: `tables.md`, section "Sweep `dt`" (folder `sweep/dt/`; 137, 112 and 65 images and 40 rows from 10 balls for each pattern and value).

| `a1` | 1750 µs | 3500 µs | 4400 µs | 8500 µs |
| --- | --- | --- | --- | --- |
| Orientation error of one flash, median / 95 % | 1.59° / 2.86° | 1.67° / 3.18° | 1.72° / 2.98° | 1.63° / 3.10° |
| Turn count wrong with the smallest rotation | 0 % | 30 % | 40 % | 80 % |
| Turn count wrong with the back spin prior | 0 % | 0 % | 0 % | 40 % |
| In the targets, smallest rotation (all flashes) | 100 % | 70 % | 60 % | 10 % |
| In the targets, back spin prior (all flashes) | 100 % | 100 % | 100 % | 22 % |
| Rate error 95 %, back spin prior | 2.04 % (1) | 2.12 % | 1.49 % | 98.93 % |
| RMS rate error of two flashes, rows with less than 180°, no gross error (rpm) | - (2) | 38 | 35 | 43 (4 rows) |

(1) The run `realistic` with the same 10 shots (the smallest rotation and the prior are the same at 1750 µs). (2) The value at 1750 µs depends on the rows: the next table compares the same rows.

The RMS rate error of two flashes at a longer time against the SAME rows (shot, camera, distance) at 1750 µs (source: `tables.md`, sweep `dt`, the last table; the rows with 2 images or more, no gross error, and less than 180 degrees between two flashes at the longer time):

| `a1` | Rows | At 1750 µs | At the longer time | Ratio | 1750 / dt |
| --- | --- | --- | --- | --- | --- |
| 3500 µs | 28 | 57 rpm | 38 rpm | 0.66 | 0.50 |
| 4400 µs | 24 | 61 rpm | 35 rpm | 0.58 | 0.40 |
| 8500 µs | 4 | 54 rpm | 43 rpm | 0.78 | 0.21 |

For `lines-3-wide` the ratios are 0.60, 0.53 and 0.09 (4 rows at 8500 µs).

The readings:

- **The orientation of one flash does not depend on the time between the flashes** (1.59 to 1.72 degrees median for `a1`). The pattern does not change with dt.
- **The spin error decreases with a longer time, but less than 1 / dt** when the turn count is correct: on the same rows, the RMS rate error of two flashes of `a1` falls to 0.66 (3500 µs) and 0.58 (4400 µs) of its value at 1750 µs, against 0.50 and 0.40 for 1 / dt. A part of the error is not an independent error of each flash. The 4 rows at 8500 µs are too few for a statement.
- **The turn count becomes ambiguous.** The limits are in the table of section 7.2: with the smallest rotation 8571 rpm (3500 µs), 6818 rpm (4400 µs) and 3529 rpm (8500 µs); with the back spin prior 17 143, 13 636 and 7059 rpm. At 3500 µs and 4400 µs each shot of the sweep is below the limit with the prior, and the prior gives 100 % of the rows of `a1` in the targets. At 8500 µs the shots with more than 7059 rpm are above the limit also with the prior: 4 of the 10 shots (SW 9436 rpm, 9i 8580 rpm, PW 7145 rpm, LW 8846 rpm; 40 % of the rows). No full swing of `CLUB_DATA` gets 8500 µs in option 1 of the flash pattern study: the slowest club speed of `CLUB_DATA` is 17 / 1.22 = 13.9 m/s (LW), above the step of 12 m/s (next paragraph).
- **The line patterns behave the same** (`lines-3-wide`: 70 %, 60 %, 10 % with the smallest rotation; 100 %, 100 %, 22 % with the prior).

**The shots that get a long time in the flash pattern study** (vision-flash-pattern-study.md, sections 5, 6 and 9; the chips set `chips` of `flopshot.synth.sets.plan`: ball speed 5 m/s to 33 m/s, spin 100 rpm to 220 rpm for each m/s of ball speed, club speed = ball speed / smash, smash 1.0 to 1.15). The rotation between two flashes is spin / 60 × 360 × dt:

| Option of the flash pattern study | Shots and time | Largest spin of these shots | Rotation | Method for the turn count |
| --- | --- | --- | --- | --- |
| Option 1 (`opt1-t3x4`): the step from the club speed | Club speed below 12 m/s: 8500 µs. Ball speed up to 12 × 1.15 = 13.8 m/s | 13.8 × 220 = 3036 rpm | 155° | The smallest rotation (less than 180°) |
| Option 1 | Club speed 12 m/s to 25 m/s: 4400 µs. Ball speed up to 25 × 1.15 = 28.75 m/s | 28.75 × 220 = 6325 rpm (chips) | 167° | The smallest rotation |
| Option 1 | Full wedges with a club speed below 25 m/s also get 4400 µs (the flash pattern study: 4 of its 10 full wedges turn more than one half turn in the shortest interval) | 10 500 rpm (`CLUB_DATA`) | 277° | The back spin prior (limit 13 636 rpm at 4400 µs) |
| Option 2 (`opt2-mix8`): intervals 1750, 2550, 2500, 2950, 5250, 7600, 7650 µs | The shortest interval: the flash pattern study gives at most 145° (chips) and 154° (full swings) | - | - | The smallest rotation in the short intervals; the longest interval turns more than one half turn for each full wedge, 98 % of the irons and 28 % of the chips: a second method (the short pair first, method 3 below) |
| The option `multi` (`multi-1x4`) | Frame 0: the pattern of today (1750 µs). A later frame: 4 flashes 4000 µs apart (92 % of the full wedges and 10 % of the irons turn more than one half turn) | 10 500 rpm | 252° | Frame 0 with the smallest rotation; the later frame with the back spin prior (limit 15 000 rpm) or with the spin of frame 0; the interval from frame 0 to the later frame needs the spin of frame 0 |
| 7 × 4400 µs (withdrawn by the owner) | Each shot | 10 500 rpm | 277° | The back spin prior |

The numbers 155°, 167°, 277° and 252° are calculations of this document from the ranges above; the other values are from the flash pattern study (it gives a largest turn of 134° for the chips with the radar speed of option 1, 160° with an error of the radar speed of ±20 %). With the bound of the chips set, the chips of option 1 stay below 180 degrees also at 8500 µs: the smallest rotation is sufficient for them. Thus the 8500 µs results of the sweep `dt` (full swings) do not apply to option 1. A second method is necessary for fixed patterns with long intervals (`opt2-mix8`, its interval of 2950 µs at 10 500 rpm is 186°) and for the intervals across the frames of the option `multi`.

**The methods that can solve the turn count** (the pattern does not solve it; #104 must select one):

1. **The back spin prior** (this study): up to 360 degrees between two flashes. It needs only the direction of the ball.
2. **The spin model of the club as a prior** (vision-design.md 8.7.2, task V4-T8): the model gives an expected spin for the club and the ball speed; the analysis takes the turn count that is nearest to it. This can go above 360 degrees if the model error is less than half a turn (at 8500 µs half a turn is 3529 rpm).
3. **Unequal times between the flashes** (option 2 of the flash pattern study, `opt2-mix8`, and the option `multi`): two different intervals give two different aliases. Only the true spin agrees with both. The first interval of `opt2-mix8` is 1750 µs: it gives the turn count of the slower interval.
4. Two flashes near each other at the start of the frame, for the same reason.

The pattern of this study (each candidate) gives the same orientation for each time between the flashes. Thus the selection of the pattern does not depend on the decision of #98 and #286, but the spin step of #104 does.

## 8. How the user puts the pattern on a ball

### 8.1 Dots: the jig of #261 and a paint marker

The ball marking jig ([`hardware/ball-marking-jig/`](../../hardware/ball-marking-jig/README.md), pull request #261) puts the 24 dots of A1 on a ball: a printed shell in two halves with 24 conical holes, and a paint marker (carbon black acrylic, chisel nib of 2 mm; the nib width is not measured). The jig README gives the procedure. The owner printed the two halves and an earlier clip. No person printed the clip of the present files, and no marked ball is recorded.

- **For `a1`: no change of the jig.** The holes are 3.5 mm and 5.5 mm at the inside surface.
- For `a1-big` (4.5 / 7.0 mm) or `a1-equal` (4.5 mm): only the hole diameters change (the pattern file `dot-pattern-a1.json` and `make_ball_marking_jig.py`). The script checks the distances between the holes; the smallest gap between two dot edges of these candidates is 1.2 mm or more (`tests/test_synth_marked_dotset.py`, `test_no_two_dots_of_a_candidate_overlap`).
- For `a1-small` (2.5 / 4.0 mm): the small hole is 2.5 mm. A nib of 2 mm must go into it and touch the ball. This is tight, and the nib width is not measured (jig README, "If the nib is not 2 mm"). A finer marker can be necessary.
- For `a1-12`: the user leaves 12 holes of the jig empty (the dots 3, 4, 6, 8, 9, 12, 13, 15, 16, 19, 21 and 23 of the jig table), or a jig with 12 holes is printed. The pattern file must then have 12 dots.

How accurate the jig must be. The model of the study (`--placement-sigma-deg`) moves each dot centre by a Gaussian with a standard deviation σ in each of two directions of the surface, a new draw for each ball. With σ = 1.5 degrees (0.56 mm in each direction) the distance of a dot from its nominal position has an RMS of 0.79 mm and a mean of 0.70 mm, and 95 % of the dots are within 1.37 mm. This kept the targets for each row of the run `realistic` with all flashes (section 5.2). The sweep `placement` (section 5.4; 211 images and 40 rows from 10 balls for each value):

| σ in each direction | σ on the surface | 95 % of the dots within (2.45 σ) | `a1`: orientation median / 95 % | `a1`: gross | `a1`: rows in the targets, all flashes (balls with a row outside) | `lines-3-wide`: the same |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5° | 0.19 mm | 0.46 mm | 0.69° / 1.29° | 0 % | 40 of 40 (0 of 10) | 40 of 40 (0 of 10) |
| 1.5° (realistic) | 0.56 mm | 1.37 mm | 1.59° / 2.86° | 0 % | 40 of 40 (0 of 10) | 40 of 40 (0 of 10) |
| 3.0° | 1.12 mm | 2.74 mm | 3.50° / 7.94° | 1 % | 37 of 40 (2 of 10) | 31 of 40 (3 of 10) |
| 5.0° | 1.86 mm | 4.56 mm | 14.30° / 164.34° | 39 % | 15 of 40 (7 of 10) | 27 of 40 (5 of 10) |

(On the ball surface 1 degree is 0.372 mm. For a 2D Gaussian with σ in each direction, the distance has an RMS of √2 σ, a mean of 1.25 σ, and 95 % of the values are within 2.45 σ.)

Thus the tolerance that passed in the study is σ = 1.5 degrees in each direction: 95 % of the dots within approximately 1.4 mm of their nominal positions. At σ = 3 degrees 2 of 10 balls of `a1` have a row outside the targets; at 5 degrees the pattern does not work. Between `a1` and `lines-3-wide` the difference at 3 degrees is 1 ball (noise); at 5 degrees `lines-3-wide` keeps more rows. **The 1.5 degrees is an assumption, not a property of the jig**: the accuracy of the printed jig is not measured, and its README gives no angular accuracy (only the clearance of the pad, 0.10 mm). A person with a pen and no jig probably cannot reach it, but this is not measured.

**Not tested:** errors that move many dots together, for example one half of the jig turned against the other half, or the play of the clips. The model moves each dot independently. A common turn of all dots is not an error (it is a different orientation at rest), but a turn of one half of the dots against the other half changes the pattern. #136 (section 8.5) can measure the real pattern of each ball.

**Dots and bands do not have the same demand for the same number.** For a band, the model turns the normal of the band by the same 2D Gaussian. The points of the band then move from 0 (at the two points where the tilted band crosses the nominal band) to the full tilt. For a dot, the full distance applies to the whole dot. Thus the same σ asks less of a line tool than of a dot jig.

A dot in the wrong position, a missing dot and a false dot (a smear, a dot of paint at the wrong place): section 8.3.

### 8.2 Lines: a line tool and why three great circles are more difficult

A great circle on a ball is easy to draw: a line-marking tool holds the ball in a cup and turns it under a fixed pen (as for the alignment line of a putt). The difficulty of `lines-3` is the relative position of the three circles: the angles between their planes must be 40, 61 and 80 degrees. The normal of each band was turned by σ = 1.5 degrees in each direction in the realistic run (section 8.1 tells why this asks less than the same σ for a dot); at σ = 3 degrees `lines-3-wide` keeps 31 of 40 rows in the targets (3 of 10 balls with a row outside). The user must put the ball back in the tool two times, each time turned by a known angle about a known axis. A tool that turns the ball in a cup does not hold such an angle; a second tool (a jig with three slots, or a printed cap that sets the ball for each line) is necessary. In addition, a pen that is not in the plane through the centre gives a small circle, not a great circle (the sweep `band-offset`, section 8.3). No such tool exists for this project, and the study did not design one.

### 8.3 A mark in the wrong position

The measurement always uses the nominal pattern. Each row below also has the placement error of 1.5 degrees and the circle error of 0.25 px. Source: `tables.md`, sections "Sweep `defect`" and "Sweep `band-offset`" (folders `sweep/defect-*/` and `sweep/band-offset-*/`; 211 images and 40 rows from 10 balls for each row). In the targets, all flashes / gross share:

| Pattern | No defect | One missing dot | One false dot (the median dot size, a random position) |
| --- | --- | --- | --- |
| `a1` | 100 % / 0 % | 100 % / 0 % | 100 % / 0 % |
| `a1-small` | 100 % / 0 % | 100 % / 0 % | 100 % / 0 % |
| `a1-12` | 90 % / 3 % | 65 % / 11 % | 88 % / 4 % |

| Pattern | Great circles | Offset 0.5 mm (standard deviation) | Offset 1.0 mm |
| --- | --- | --- | --- |
| `lines-3` | 88 % / 4 % | 82 % / 5 % | 62 % / 13 % |
| `lines-3-wide` | 100 % / 0 % | 100 % / 0 % | 95 % / 0 % |
| `lines-3-mixed` | 95 % / 1 % | 98 % / 0 % | 82 % / 3 % |

- **With 24 dots, one missing or one false dot does not change the result.** The other dots in view hold the orientation. The orientation error of `a1` stays at 1.56 to 1.59 degrees (median). Thus a dot that the club wore off, or a small smear, is not critical for A1. Two or more defects were not tested.
- **With 12 dots, a missing dot is critical** (65 % of the rows in the targets, 11 % gross): some views then have one dot only.
- **A band that is not a great circle** (the pen not in the plane through the centre): an offset of 1.0 mm increases the orientation error of `lines-3-wide` from 2.38 to 4.29 degrees (median) and keeps 95 % of the rows in the targets (38 of 40); the narrow band of `lines-3` loses more (62 %).

### 8.4 A bought ball

The study did not compare bought balls with a printed pattern (decision of the owner). A ball with one printed alignment line is like `ref-line`: one great circle is ambiguous (93 % gross errors in the run `full`, section 6). A ball with only a logo is like `ref-logo` (41 % gross errors). Thus a bought ball needs a pattern on all sides, without a symmetry, and its pattern must be known to the analysis.

### 8.5 An idea for #103: measure the real pattern of each ball once

The placement error is a property of each ball: it does not change from shot to shot. If the analysis measures the real positions of the dots of each ball once (for example the static check of #136: the ball turned by known angles in front of the cameras), the placement error goes away, and the error of the realistic run decreases to the circle error part. This is an idea for #103. The study did not do it.

## 9. How much a dark mark cuts the image of the ball into pieces

This section is for #135 (marked balls in the capture app) and for #103. Sections 9.1 to 9.4 tell what the finders of the time of the study (before pull request #297; analysis detector 1.6.1) do with a marked ball. The study corrected nothing. Pull request #297 (issues #295 and #135) corrected the analysis detector and the tee watcher: section 9.5 has the same run with the corrected finders.

### 9.1 The run

`uv run python -m flopshot.synth.study.marking.fragment --mark-albedo 0.08,0.3,0.5` (folder `fragment/`; the run of the build agent of the fragment study; 1 hour). All 13 patterns, 0.5 m and 0.7 m, cameras A and B, 8 random orientations of the ball and 3 worst orientations (the most mark area in the centre of the ball image, the smallest largest bright piece, the most mark area on the outline). One full iron shot (60 m/s, 12 degrees, 3000 rpm). The same scene with a plain ball is the reference. The finders, without a change:

- the ball finder of the checks (`flopshot.core.ballfind.find_balls`) on the ball at rest and on each ball image in flight;
- the check `ball_seen` (`check_ball_seen`) on the full shot frame: it decides the automatic extension of the arm time;
- the tee watcher (`flopshot.teewatch`) on 26 watch frames of the ball at rest on the tee;
- the analysis detector (`ClassicDetector`) on each ball image in flight.

A finder found the ball if one of its results is within 0.25 × the true radius of the true centre.

### 9.2 The found share

Found share at 0.5 m / 0.7 m, the 8 random orientations; the plain ball in brackets (source: `fragment/fragment_summary.csv`, the column `found_share` and `found_plain_share`; `tables.md`, section "Fragment"). The ball at rest of the ball finder of the checks is not in the table: at 0.5 m the finder does not find the ball at rest also for the plain ball (0 % plain, the bright mat), thus those rows tell nothing about the marks; at 0.7 m it finds 100 % for all dot patterns, and 75 % (`lines-3`), 12 % (`lines-3-wide`) and 31 % (`lines-3-mixed`) for black lines.

| Pattern | Mark albedo | Ball finder of the checks, in flight | Check `ball_seen` | Tee watcher | Analysis detector, in flight |
| --- | --- | --- | --- | --- | --- |
| Plain ball | - | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `a1` | 0.08 | 100 % / 100 % | 100 % / 100 % | 0 % / 0 % | 25 % / 29 % |
| `a1-big` | 0.08 | 100 % / 100 % | 100 % / 100 % | 0 % / 0 % | 20 % / 11 % |
| `a1-small` | 0.08 | 100 % / 100 % | 100 % / 100 % | 0 % / 0 % | 70 % / 61 % |
| `a1-equal` | 0.08 | 100 % / 100 % | 100 % / 100 % | 0 % / 0 % | 25 % / 18 % |
| `a1-12` | 0.08 | 100 % / 100 % | 100 % / 100 % | 0 % / 0 % | 77 % / 78 % |
| `a1-6large` | 0.08 | 100 % / 100 % | 100 % / 100 % | 38 % / 31 % | 93 % / 91 % |
| `lines-3` | 0.08 | 27 % / 16 % | 31 % / 56 % | 0 % / 0 % | 30 % / 21 % |
| `lines-3-wide` | 0.08 | 7 % / 11 % | 38 % / 38 % | 0 % / 0 % | 23 % / 12 % |
| `lines-3-mixed` | 0.08 | 12 % / 11 % | 31 % / 38 % | 0 % / 0 % | 21 % / 14 % |
| `lines-2` | 0.08 | 48 % / 31 % | 56 % / 94 % | 6 % / 0 % | 32 % / 21 % |
| `a1` | 0.3 | 100 % / 100 % | 100 % / 100 % | 38 % / 0 % | 62 % / 56 % |
| `a1-small` | 0.3 | 100 % / 100 % | 100 % / 100 % | 38 % / 6 % | 91 % / 95 % |
| `a1-12` | 0.3 | 100 % / 100 % | 100 % / 100 % | 50 % / 6 % | 93 % / 94 % |
| `lines-3` | 0.3 | 95 % / 86 % | 100 % / 100 % | 6 % / 0 % | 50 % / 30 % |
| `a1` | 0.5 | 100 % / 100 % | 100 % / 100 % | 75 % / 69 % | 96 % / 92 % |
| `a1-small` | 0.5 | 100 % / 100 % | 100 % / 100 % | 75 % / 88 % | 100 % / 100 % |
| `a1-12` | 0.5 | 100 % / 100 % | 100 % / 100 % | 75 % / 69 % | 100 % / 99 % |
| `lines-3` | 0.5 | 100 % / 100 % | 100 % / 100 % | 62 % / 38 % | 52 % / 44 % |

The counts: 56 (0.5 m) and 80 (0.7 m) ball images in flight, 16 shot frames, 16 tee scenes for each row (`fragment_summary.csv`, column `count`). `tables.md` has all the patterns and the worst orientations. With the worst orientations at albedo 0.08, the ball finder of the checks in flight finds 0 % of `lines-3` and `lines-3-wide` (6 images each); the check `ball_seen` stays at 100 % for each dot pattern.

**How many pieces.** The bright mask of the ball finder of the checks inside the true disc of the ball image in flight, black ink (albedo 0.08), the 8 random orientations (source: `fragment/fragment_summary.csv`, columns `pieces_*` and `largest_piece_share_*`; `tables.md`, section "Fragment", table "The bright pieces"; 56 images at 0.5 m and 80 at 0.7 m for each pattern). Pieces: the connected bright pieces of 4 px or more. Largest piece: its pixels as a share of the pixels of the disc. The plain ball also has a dark part (the side away from the strobe): its largest piece is 76 % (0.5 m) and 66 % (0.7 m) of the disc at the smallest.

| Pattern | Pieces at 0.5 m: median / largest | Largest piece at 0.5 m: median / smallest | Pieces at 0.7 m: median / largest | Largest piece at 0.7 m: median / smallest |
| --- | --- | --- | --- | --- |
| `a1` | 1 / 1 | 80 % / 71 % | 1 / 1 | 72 % / 60 % |
| `a1-small` | 1 / 1 | 81 % / 73 % | 1 / 1 | 74 % / 63 % |
| `a1-12` | 1 / 1 | 80 % / 72 % | 1 / 1 | 73 % / 62 % |
| Each other dot pattern (`a1-big`, `a1-equal`, `a1-6large`) | 1 / 1 | 78 % to 80 % / 67 % to 72 % | 1 / 1 | 69 % to 74 % / 56 % to 63 % |
| `lines-3` | 2 / 5 | 52 % / 27 % | 3.5 / 6 | 39 % / 20 % |
| `lines-3-wide` | 4 / 7 | 41 % / 25 % | 4 / 7 | 33 % / 18 % |
| `lines-3-mixed` | 2 / 6 | 51 % / 33 % | 2 / 6 | 40 % / 20 % |
| `lines-2` | 2 / 4 | 70 % / 23 % | 2 / 4 | 49 % / 21 % |

A dot pattern does not cut the bright image: it stays one piece (the dots are holes in it). A three-line pattern cuts it into 2 to 4 pieces (median) and up to 7, and the largest piece can be less than one fifth of the disc.

### 9.3 The causes

- **Dots and the finders of the capture app.** A dot does not cut the bright image of the ball: the bright part around the dots stays one piece. The ball finder of the checks and `ball_seen` find 100 % of each black dot pattern.
- **Lines and the finders of the capture app.** A black great circle across the ball image cuts it into pieces that are not round. The ball finder of the checks then does not find the ball in flight (7 % to 27 % at 0.5 m for the three-line patterns), and `ball_seen` falls to 31 % to 56 %. A mark albedo of 0.3 or more removes most of this (`lines-3`: 95 % / 86 % in flight, `ball_seen` 100 %).
- **The tee watcher fails for each black pattern.** Its first step is the largest disc inside the bright region (a distance transform). One dark dot near the centre of the ball image halves this disc, without a cut. The largest bright disc inside the ball image, as a share of the ball radius, is 0.49 (median) and 0.40 (smallest) for `a1` at 0.5 m, against 0.82 (smallest) for the plain ball (`fragment_summary.csv`, column `inscribed_share_*`). For `a1-6large` it is 0.70 (median) and 0.47 (smallest). With a mark albedo of 0.5 the tee watcher finds 56 % (`a1-big` at 0.7 m) to 94 % (`a1-6large` at 0.5 m) of the dot patterns (16 tee scenes for each value).
- **The analysis detector rejects the circle of a ball with dark dots.** The edges of the dots give false edge points inside the ball image. The circle fit then has a large RMS (more than the gate of the detector), and the detector rejects the circle: it gives no circle near the ball, not a wrong circle (reviewer 1 of pull request #291 examined `a1`, black ink, 0.5 m, camera B: 13 to 15 of the 46 to 53 edge points were on the edges of the dots, and the RMS of the fit was 9.2 px to 11.4 px). It finds 25 % / 29 % of the flight images of `a1`, 70 % / 61 % of `a1-small`, 77 % / 78 % of `a1-12` and 93 % / 91 % of `a1-6large`. Fewer and smaller dots help; a weaker ink helps more (`a1` at albedo 0.5: 96 % / 92 %). When it finds the ball, the circle is good (section 5.4).

### 9.4 What the later tasks must correct

- **#135, the tee watcher:** the rule of the largest disc must accept a ball with dark marks inside it (for example: close the dark marks inside the bright region before the distance transform, or fit the outline). With the recommended pattern and a black ink, the tee watcher of the study finds no marked ball. Done in pull request #297 (section 9.5).
- **#135, the ball finder of the checks and `ball_seen`:** no change is necessary for dots. For lines, the roundness test must accept a ball that a line cuts into pieces.
- **#103 (and the detector of the analysis, task V4-T1):** the edge points of the dark dots must not stop the detector (for example: ignore the edge points inside the ball image, or fit the outline only). The orientation code of #103 needs the circle of the ball image with an error of 0.25 px or less (section 5.4); a detector that finds 25 % of the images of a marked ball is not usable for marked balls. Done in pull request #297 for dots (section 9.5).

### 9.5 The same run with the corrected finders (pull request #297, issues #295 and #135)

Pull request #297 corrected the analysis detector (detector 1.7.0: the edge of a dark mark is not an edge point, a second fit without the inner points, and the refinement does not use the dark pixels of marks; [vision design](vision-design.md), section 7.3) and the tee watcher (it fills the small holes and the narrow dents of a bright region before the largest disc; [capture app design](capture-app-design.md), section 18). The ball finder of the checks and the check `ball_seen` were not changed.

The run is the command of section 9.1, with the same seed, scenes and noise, on the corrected code (a run of the main session of pull request #297; the script reported 2606 s, and one test run used the same computer during the run). Its files are in the folder `fragment-corrected/` (`fragment.csv`, `fragment_summary.csv`). The folder `fragment/` keeps the files of the study (the finders before the correction). `tables.md` has the tables of `fragment/` only.

**What did not change.** All 312 summary rows of the ball finder of the checks and all 156 rows of the check `ball_seen` are the same in each column as in `fragment/`. The found share of the plain ball is the same in each row of each finder.

**The found share**, 0.5 m / 0.7 m, the 8 random orientations, before (`fragment/`) and after (`fragment-corrected/`); the column `found_share` of the finders `teewatch` (scene `tee`) and `classic` (scenes `flight` and `rest`). The counts are those of section 9.2; the ball at rest has 16 images for each row.

| Pattern | Mark albedo | Tee watcher, before | Tee watcher, after | Analysis detector in flight, before | Analysis detector in flight, after | Analysis detector, ball at rest, before | Analysis detector, ball at rest, after |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `a1` | 0.08 | 0 % / 0 % | 100 % / 100 % | 25 % / 29 % | 100 % / 100 % | 81 % / 69 % | 100 % / 100 % |
| `a1-big` | 0.08 | 0 % / 0 % | 94 % / 100 % | 20 % / 11 % | 95 % / 98 % | 50 % / 62 % | 100 % / 100 % |
| `a1-small` | 0.08 | 0 % / 0 % | 100 % / 100 % | 70 % / 61 % | 100 % / 100 % | 94 % / 94 % | 100 % / 100 % |
| `a1-equal` | 0.08 | 0 % / 0 % | 94 % / 100 % | 25 % / 18 % | 95 % / 99 % | 62 % / 62 % | 100 % / 100 % |
| `a1-12` | 0.08 | 0 % / 0 % | 100 % / 100 % | 77 % / 78 % | 100 % / 100 % | 94 % / 88 % | 100 % / 100 % |
| `a1-6large` | 0.08 | 38 % / 31 % | 100 % / 100 % | 93 % / 91 % | 100 % / 100 % | 94 % / 94 % | 100 % / 100 % |
| `lines-3` | 0.08 | 0 % / 0 % | 0 % / 0 % | 30 % / 21 % | 46 % / 32 % | 31 % / 38 % | 75 % / 94 % |
| `lines-3-wide` | 0.08 | 0 % / 0 % | 0 % / 0 % | 23 % / 12 % | 27 % / 31 % | 12 % / 56 % | 38 % / 56 % |
| `lines-3-mixed` | 0.08 | 0 % / 0 % | 0 % / 0 % | 21 % / 14 % | 52 % / 51 % | 6 % / 50 % | 69 % / 69 % |
| `lines-2` | 0.08 | 6 % / 0 % | 6 % / 0 % | 32 % / 21 % | 39 % / 34 % | 19 % / 50 % | 75 % / 94 % |
| `a1` | 0.3 | 38 % / 0 % | 100 % / 100 % | 62 % / 56 % | 100 % / 100 % | 94 % / 88 % | 100 % / 100 % |
| `a1-big` | 0.3 | 31 % / 0 % | 88 % / 100 % | 30 % / 22 % | 100 % / 100 % | 88 % / 75 % | 100 % / 100 % |
| `a1-small` | 0.3 | 38 % / 6 % | 100 % / 100 % | 91 % / 95 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `a1-equal` | 0.3 | 38 % / 0 % | 94 % / 100 % | 50 % / 31 % | 100 % / 100 % | 94 % / 88 % | 100 % / 100 % |
| `a1-12` | 0.3 | 50 % / 6 % | 100 % / 100 % | 93 % / 94 % | 100 % / 100 % | 94 % / 100 % | 100 % / 100 % |
| `a1-6large` | 0.3 | 69 % / 44 % | 100 % / 100 % | 100 % / 98 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `lines-3` | 0.3 | 6 % / 0 % | 44 % / 0 % | 50 % / 30 % | 84 % / 62 % | 38 % / 50 % | 100 % / 88 % |
| `lines-3-wide` | 0.3 | 6 % / 0 % | 50 % / 0 % | 27 % / 21 % | 80 % / 56 % | 12 % / 25 % | 62 % / 88 % |
| `lines-3-mixed` | 0.3 | 6 % / 0 % | 62 % / 0 % | 39 % / 22 % | 80 % / 56 % | 6 % / 44 % | 81 % / 88 % |
| `lines-2` | 0.3 | 19 % / 0 % | 75 % / 12 % | 48 % / 32 % | 89 % / 74 % | 62 % / 69 % | 94 % / 94 % |
| `a1` | 0.5 | 75 % / 69 % | 100 % / 100 % | 96 % / 92 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `a1-big` | 0.5 | 62 % / 56 % | 94 % / 100 % | 80 % / 76 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `a1-small` | 0.5 | 75 % / 88 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `a1-equal` | 0.5 | 75 % / 69 % | 100 % / 100 % | 89 % / 89 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `a1-12` | 0.5 | 75 % / 69 % | 100 % / 100 % | 100 % / 99 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `a1-6large` | 0.5 | 94 % / 81 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| `lines-3` | 0.5 | 62 % / 38 % | 88 % / 88 % | 52 % / 44 % | 93 % / 88 % | 44 % / 50 % | 100 % / 88 % |
| `lines-3-wide` | 0.5 | 56 % / 19 % | 88 % / 81 % | 39 % / 38 % | 73 % / 75 % | 31 % / 38 % | 50 % / 88 % |
| `lines-3-mixed` | 0.5 | 62 % / 6 % | 88 % / 88 % | 48 % / 42 % | 88 % / 81 % | 38 % / 75 % | 88 % / 94 % |
| `lines-2` | 0.5 | 62 % / 44 % | 94 % / 88 % | 61 % / 54 % | 95 % / 92 % | 62 % / 75 % | 100 % / 100 % |

**The worst orientations of `a1`** (6 scenes or images for each value, 0.5 m / 0.7 m): the tee watcher finds 100 % / 100 % at each albedo (before: 0 % / 0 % with black ink); the analysis detector finds 100 % / 100 % of the flight images at each albedo (before: 17 % / 17 % with black ink) and 100 % / 100 % of the balls at rest.

**The circle of the analysis detector for `a1`**, the 8 random orientations (the columns `centre_err_median_px`, `centre_err_worst_px` and `radius_err_worst_px`):

| Mark albedo | Scene | Centre error at 0.5 m: median / largest | Centre error at 0.7 m: median / largest | Largest radius error, 0.5 m / 0.7 m |
| --- | --- | --- | --- | --- |
| 0.08 | flight | 0.066 px / 0.237 px | 0.049 px / 0.179 px | 0.100 px / 0.155 px |
| 0.3 | flight | 0.073 px / 0.340 px | 0.050 px / 0.187 px | 0.143 px / 0.129 px |
| 0.5 | flight | 0.082 px / 0.272 px | 0.053 px / 0.161 px | 0.204 px / 0.169 px |
| 0.08 | at rest | 0.114 px / 0.281 px | 0.052 px / 0.077 px | 0.284 px / 0.086 px |
| 0.3 | at rest | 0.188 px / 0.308 px | 0.040 px / 0.096 px | 0.309 px / 0.084 px |
| 0.5 | at rest | 0.211 px / 0.268 px | 0.051 px / 0.111 px | 0.270 px / 0.095 px |

The median centre error of each row is less than 0.25 px, the value that the spin numbers of this study assume (section 5.4). For the other black dot patterns in flight the largest centre error is 0.25 px to 0.52 px (`a1-big` at 0.5 m: 0.519 px).

**The tee watcher and the truth.** The columns of the centre error and of the radius error of the tee watcher compare with the true outline of the ball: the centre error is 5.9 px / 3.7 px (median) and the radius is 10.0 px / 6.6 px too small for `a1` with black ink, and the plain ball has the same values. The cause is the light model, not the marks: the side of the ball away from the strobe is dark. The tests of pull request #297 compare the marked ball with the plain ball in the same scene: the centre is within 1.5 px and the radius within 2.5 % ([capture app design](capture-app-design.md), section 18.5).

**The limits of these numbers.**

- **The line patterns are not corrected.** The corrections are for dots. With black lines the tee watcher still finds 0 % to 6 %. The analysis detector finds more line balls than before (27 % to 52 % in flight with black ink), but its circles are often wrong by some pixels: the largest centre error of a found circle is 5 px to 15 px. A wrong circle is worse than no circle. The ball finder of the checks and `ball_seen` are as in section 9.2.
- **Other orientations.** The 8 random orientations are those of seed 102. With other seeds the tee watcher misses some black `a1` balls on camera B at 0.5 m (3 of 40 scenes over 5 seeds; 40 of 40 on camera A and at 0.7 m), and the plain ball in the same scenes is found. The plain ball is very near the limit of the ring test on that camera ([capture app design](capture-app-design.md), section 18.5). The analysis detector finds 99 % to 100 % with two other seeds (reviewer 1 of pull request #297).
- **`a1-big` and `a1-equal`** are not at 100 % for the tee watcher at 0.5 m (88 % to 94 %; one or two of 16 scenes, camera B).
- **The path for ball images that overlap** (steps 10 to 12 of the detector) was measured only, on one slow shot; see [vision design](vision-design.md), section 7.3.
- All images are synthetic, the pattern is provisional, and the real contrast of the marker at 850 nm is not known until #134. The synthetic ball has no dimples and no gloss. Nobody operated the tee watcher with a marked ball and the real cameras (#53).

## 10. To confirm with #134

The infrared examination (#134, task V3-T11) must show these items before the pattern is used. Until then the recommendation stays provisional.

1. **The contrast of the mark at 850 nm.** In this study the measurement keeps the targets with a mark albedo up to 0.7 for `a1` (a contrast (0.90 − 0.7) / 0.90 = 22 %), with the same numbers as a black mark (sweep `albedo`, section 5.4): the sweep found no contrast limit for `a1` down to 22 %. At 22 % the smaller marks lose: `a1-small` (33 of 40 rows in the targets), `a1-12` (80 %) and `lines-3-mixed` (82 %); `a1` and `lines-3-wide` do not. This is a synthetic ball without dimples and without gloss: a real surface possibly needs more contrast, but this is not known. **Thus the study does not give a lower limit of the contrast for real images. The value of 44 % or more (albedo 0.5 or less) is a choice with a margin: it is one step of the sweep (albedo 0.5) above the albedo where the small marks lose (0.7, a contrast of 22 %).** The ink strength is an open item for #134, not a part of the recommended pattern. In the synthetic data a black mark (contrast 91 %) is not necessary for the orientation, and it was bad for the finders of the study (section 9: the tee watcher found 0 % of the black dot patterns, the analysis detector 25 % / 29 % of `a1`). A mark with an albedo of 0.5 gave 75 % / 69 % (tee watcher) and 96 % / 92 % (detector) for `a1`, with the same spin numbers. The corrected finders of pull request #297 find 100 % / 100 % of `a1` with an albedo of 0.08, 0.3 and 0.5 (section 9.5), on synthetic images. #134 must measure the albedo of the marker at 850 nm.
2. **The smallest mark in pixels.** The smallest ball image of the run `realistic` is 72.3 px (camera A at 0.7 m, the profile `measured`, at the far end of the view; `tables.md`, table "The ball image diameter"). There one pixel is 0.590 mm on the ball: the small dot of A1 (3.5 mm) is 5.9 px wide, and the small dot of `a1-small` (2.5 mm) 4.2 px. The run `low-spin` has one image of 68.9 px (0.619 mm for each px: 5.7 px and 4.0 px). In the nominal ball image of 81 px (camera geometry study) the same dots are 6.6 px and 4.7 px (section 3). #134 must show that a dot of 3.5 mm is a dark disc of approximately 6 px in a real image at 0.7 m (5.7 px at the far end of the view), with a sharp edge (the lens blur of the study is 0.31 px).
3. **The marker.** The owner ordered a paint marker with carbon black acrylic (pigment PBk7). Carbon black is usually dark also in near infrared, but this is not measured: #134 must show that the dots are dark through the 850 nm filters.
4. **The ball surface.** The dimples (small shadows) and the gloss (a specular spot of the strobe on the ball) are not in the study. #134 must show that they do not look like a mark of the size of a dot.
5. **The static check of #136.** A marked ball turned by known angles in front of the cameras: the orientation change that the measurement gives must agree with the known angle. This is the first real check of the orientation, before the spin of a moving ball.

## 11. Open items, decisions for the owner, and what is not done

### 11.1 Decisions for the owner

1. **The pattern.** The recommendation is `a1` (section 2). The second-best pattern is `a1-small`; the best pattern of the other kind (lines) is `lines-3-wide`. The accuracy of `a1`, `a1-small` and `lines-3-wide` is equal inside the noise of the study; the reasons are the finders, the margin against a false orientation and how the user makes the pattern (section 2). The selection changes the design. It stays provisional until #134. Decided (owner, 17 December 2026): `a1`, provisional until #134 (section 1).
2. **The ink strength.** It is not a part of the recommended pattern. The black marker that the owner ordered, or a dark grey mark (albedo approximately 0.5) with the same spin numbers in the synthetic data (section 5.4). The finders are no longer a reason for a weaker ink in the synthetic data: the corrected finders find a black `a1` as they find a plain ball (section 9.5). A statement that a real ball needs a black mark has no data. This decision needs the result of #134.
3. **The correction of the placement error** (section 8.5): measure the real dots of each ball once, or accept the placement error of the jig. This is for #103. Decided (owner, 17 December 2026): the analysis uses the nominal pattern and does not measure the dots of each ball (vision-design.md 8.7.1).
4. **The turn count with a longer time between the flashes** (section 7.3): with the shots that get the long times in the flash pattern study, the smallest rotation is sufficient for the chips of option 1 (at most 155° at 8500 µs and 167° at 4400 µs, calculated from the chips set), and the back spin prior for the full wedges at 4400 µs. A second method (the short pair first) is necessary for fixed patterns with long intervals (`opt2-mix8`) and for the intervals across the frames of the option `multi`. This depends on #98 and #286, and is for #104.

### 11.2 Open items for the later tasks

- #103 and #104: done in pull request #303 ([vision design](vision-design.md), section 8.7.1): the orientation of each image from the circle of the detector on the full frame (the uncertainty of the circle is not used; the scatter of the fit gives the uncertainty), an outlier rejection of the orientations, the fit of all flashes of the two cameras with the real times, and the number of turns selected by the spin model. The low-spin driver (1800 RPM to 2600 RPM, all flashes, dots with 1.5 degrees error): the largest axis error is 0.7 degrees in 16 shots. The formula of vision-design.md 8.7.1 is now told as an upper value; the method uses the uncertainty of the fit. Step 4 of the old text ("less than 180 degrees") is replaced by the selection of the turns by the spin model.
- #105: done in pull request #304 ([the benchmark of Vision 8](vision-benchmark-vision-8.md)): the spin sets with the nominal dots and with a placement error of 1.5 degrees, the targets in CI (the small part).
- #135: done in pull request #297 (the tee watcher and a marked ball, section 9.5; the ball types `marked` and `radar-marked` in the labels). The line patterns stay not corrected (section 9.5).
- #134: the items of section 10, with the ink strength. #136: the static check.
- #305: the study is done (section 6.1). The owner decided on 25 December 2026 for option B: the benchmark of Vision 8 compares the orientation of an image with the truth of the flash that the image really shows, and it reports the shots with shifted flash numbers (pull request #495, which also corrects the texts that called the 7 cases a near-symmetry). The flash numbers of the associate step are not corrected: issue #494.
- The jig (the two halves are printed): print the present clip and do the checks of the jig README (the nib width is not measured); measure its angular accuracy against the assumption of 1.5 degrees (section 8.1).

### 11.3 What is not done

- No real image. No dimples, no gloss, no dirt, no wear of the dots. The light model of the measurement is the light model of the renderer (section 4.4).
- The circle error is a Gaussian error, independent for each flash. A bias of the real detector (for example the bias toward the strobe of the risks table of vision-plan.md) is not in the study.
- The ball is alone in the crop: no club, no mat, no other ball image of the same frame.
- Seed 102 for all runs, and one check run with seed 7 (12 balls, section 5.5). 24 balls (96 rows) in the runs `full` and `realistic`, 10 balls (40 rows) in the sweeps, 12 balls in `seed7` and `low-spin`. The 4 rows of a ball are not independent. The 95 % values of a group of 12 to 40 rows are not accurate. A difference of up to approximately 3 of 10 balls between two patterns is noise.
- The placement error is independent for each dot. Errors that move many dots together (one half of the jig against the other half, the play of the clips) are not tested (section 8.1). The 1.5 degrees of the realistic run is an assumption.
- The sweeps change one value at a time. Combinations (for example a weak contrast and a large placement error) are not tested.
- The sweep `dt` uses full swings, not chips. The slow chips of the flash pattern study were not run; section 7.3 gives their rotation by calculation.
- Two or more missing or false dots were not tested.
- `a1-big` and `a1-equal` are not in the sweeps (they are equal to `a1` in the realistic run).
- The fragment study uses the finders of the time of the study. The study corrected no finder; pull request #297 corrected two of them later (section 9.5).
- The patches and bought printed balls were not compared (decision of the owner).
- Two reviewers examined the first version (pull request #291). The runs `seed7` and `low-spin` and the corrections of this version are of the fix agent.
