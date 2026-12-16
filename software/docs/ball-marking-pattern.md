# FlopShot marking pattern of the ball

## 1. About this document

This document compares candidate marking patterns of the ball on synthetic images. It recommends one pattern, gives its expected accuracy, and gives the second-best pattern. It is the task V8-T1 of [the vision plan](vision-plan.md) (issue #102). The later tasks use it: #103 (the orientation of the ball from the pattern, V8-T2), #104 (the spin rate and the spin axis, V8-T3), #105 (the benchmark, V8-T4) and #135 (marked balls in the capture app, V8-T5).

**Status: research. The recommended pattern is PROVISIONAL. The owner selects the pattern.** The selection changes the design, thus it is a decision of the owner. This document recommends, with the numbers. It does not select.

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
| `software/host/src/flopshot/synth/objects/marked.py` | The candidates (`candidate_names()`, `candidate_pattern()`) |
| `software/host/src/flopshot/synth/study/marking/` | The code of the study: `render.py`, `orient.py`, `measure.py`, `fragment.py`, `tables.py` |

Who made the numbers: three build agents made the code of the candidates, of the orientation measurement and of the fragment study. The build agent of the fragment study made the run in `fragment/`. The join build agent made the runs `full`, `realistic` and `sweep/*` and wrote this document. No reviewer examined the numbers at the time of this version. A number of this document has its source file next to it, or in the title of its table. Each table with a source in `tables.md` is a copy of that table, rounded.

Related documents:

| Document | What this study uses from it |
| --- | --- |
| [Vision plan](vision-plan.md) | Section "Vision 8" (the targets: spin rate error less than 10 percent, spin axis error less than 3 degrees), the risks table ("Marked balls in the capture app", "Light for the camera calibration and the ball marks") |
| [Vision design](vision-design.md) | Section 5 (the facts of one frame), 7.3 (the first detector and its centre error), 8.7 and 8.7.1 (the spin from a marked ball, the formula of the rate error) |
| [Camera geometry study](camera-geometry-study.md) | Section 10 (the ball image: 113.8 px at 0.5 m, 81.3 px at 0.7 m), section 9 (the centre error of 0.25 px), the profile `measured` |
| [Ball marking jig](../../hardware/ball-marking-jig/README.md) | Pattern A1, the dot sizes, the marker |
| [Flash pattern study](vision-flash-pattern-study.md) | The longer times between the flashes (3500, 4400 and 8500 µs) of issues #98 and #286 |

## 2. The recommendation in short

(This section is written after the runs.)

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
| `ref-logo` | 1 logo | 8.0 (half height) | 15.2 | 21.4 | 3.9 % | - | - | None, but the logo is on one side of the ball only |

The ball images of the runs are larger than the nominal values: the median diameter is approximately 117 px at 0.5 m and 84 px at 0.7 m (`full/orientation.csv`, column `ball_diameter_px`; the profile `measured` with its lens distortion, and the ball moves along the flight).

## 4. The method

### 4.1 The arrangement

- The unit: the profile `measured` (the measured unit of the owner, with the lens distortion), the ball at 0.5 m and at 0.7 m, cameras A and B.
- The flash pattern of today: 8 flashes of 12 µs, 1750 µs apart, 2 before the impact. The study uses the 6 flashes after the launch. A ball image is used if it is fully in the image.
- The strobe of the enclosure (0.10 m below the centre of the baseline). The energy: the brightest pixel of a moving white ball image at 0.5 m is 220 grey levels without noise. The same energy at 0.7 m. The lens blur (approximately 0.31 px), the shot noise and the read noise (8 bits) are added.
- The ball albedo is 0.90. The mark albedo is 0.08 (a black ink), if the text does not name another value.

### 4.2 The shots

- `--size full`: 24 shots. Shot `i` uses the club `CLUB_CYCLE[i mod 12]`: DR, SW, 3W, 4H, 5i, 7i, 9i, PW, LW, 5W, 6i, GW. Thus each club comes 2 times. Ball speed, VLA and spin rate are uniform in the ranges of `CLUB_DATA` (`flopshot.synth.sets.clubs`); the spin axis and the HLA are uniform in the ranges of the synthetic sets; the orientation of the ball at rest is uniform on all orientations.
- `--shots 8`: the first 8 shots of the same list (DR, SW, 3W, 4H, 5i, 7i, 9i, PW).
- The shots, the orientations and the noise depend only on the seed (102) and the shot number. Thus each pattern, distance, camera and option sees the same shots.
- The spin groups of the tables: **low spin** = DR, 3W, 5W (1800 rpm to 5500 rpm in `CLUB_DATA`; 6 of the 24 shots); **high spin** = PW, GW, SW, LW (6800 rpm to 10 500 rpm; 8 of the 24 shots). The other clubs are in "all".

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

A gross error is an orientation error of more than 20 degrees. "Second close": the best orientation that is more than 20 degrees from the result has a score less than 0.01 below the result (a symmetry or a false match). "Search miss": the score at the true orientation is more than 0.002 above the score of the result; this is a fault of the search of the script, not of the pattern.

### 4.4 The limits of the measurement

- **The ideal run is a lower bound.** The light model of the measurement is the light model of the renderer. Thus with the true circle the orientation error is approximately 0.06 degree for each good pattern (section 5.1): this number does not separate the patterns, and a real ball gives larger errors.
- **The errors of the circle and of the mark positions decide.** For this reason the main table (section 5.2) is the run `realistic`, with a circle error of 0.25 px and a placement error of 1.5 degrees.
- The ball is alone in the crop: no mat, no club, no other ball image of the same frame (two images touch below 24.4 m/s at 1750 µs).
- The ball has no dimples and no gloss. The marks have sharp edges and one albedo.
- One seed. The 95 % values of small groups (for example 6 low-spin shots × 2 distances × 2 cameras = 24 rows) are not accurate; the tables give the count.
- The fragment study (section 9) uses the real finders of the capture app and the analysis detector of today, without a change.

### 4.5 The commands

Run in `software/host`, with `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`. The module is `python -m flopshot.synth.study.marking` (below: `M`). The README of the result folder gives the same list.

(The list of the runs comes after the runs.)

## 5. The results

(This section is written after the runs.)

## 6. Ambiguity

A pattern is ambiguous when two different orientations give the same image. Then the measurement can give the wrong one: a gross error, frequently near 180 degrees. The run `full` (true circle, 524 images for each pattern) shows it best, because no other error hides it. Source: `full/orientation.csv`; `tables.md`, run `full`, table "Orientation error for one flash, all distances and cameras". The score gap is the score of the result less the score of the best other orientation more than 20 degrees from it (a score of 1 is a perfect match).

| Pattern | Gross errors | Gross errors near 180° (more than 170°) | Of them, a search miss | Second close (gap < 0.01) | Score gap to the second, median | Second orientation at, median |
| --- | --- | --- | --- | --- | --- | --- |
| `a1` | 0 of 524 | 0 | 0 | 0 % | 0.46 | 145° |
| `a1-big` | 0 | 0 | 0 | 0 % | 0.45 | 157° |
| `a1-small` | 0 | 0 | 0 | 0 % | 0.47 | 141° |
| `a1-equal` | 0 | 0 | 0 | 0 % | 0.45 | 122° |
| `a1-12` | 0 | 0 | 0 | 0 % | 0.20 | 121° |
| `a1-6large` | 169 | 8 | 23 | 40 % | 0.04 | 28° |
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
- **The 24 dots of A1 and its size variants have the largest margin.** No gross error, and the best other orientation is 0.45 to 0.47 below the result (median). `a1-12` has no gross error, but its margin is less than half (0.20).
- **The three-line patterns have a second orientation at 180 degrees.** Its score gap is 0.16 to 0.17 (median), approximately one third of the gap of A1. In this run it gave one gross error of `lines-3` (camera B at 0.5 m, a lob wedge, the score gap 0.00001: the visible parts of the circles were nearly symmetric in that view), and two search misses of `lines-3-mixed`. A smaller margin means that a real image (dimples, gloss, a circle error) can change the order of the two orientations more easily. Sections 5.2 and 5.3 show this with the realistic errors.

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

(The numbers of the run `sweep/dt` come after the run.)

## 8. How the user puts the pattern on a ball

(This section is written after the runs.)

## 9. How much a dark mark cuts the image of the ball into pieces

This section is for #135 (marked balls in the capture app) and for #103. It tells what the finders of today do with a marked ball. It corrects nothing.

### 9.1 The run

`python -m flopshot.synth.study.marking.fragment --mark-albedo 0.08,0.3,0.5` (folder `fragment/`; the run of the build agent of the fragment study; 1 hour). All 13 patterns, 0.5 m and 0.7 m, cameras A and B, 8 random orientations of the ball and 3 worst orientations (the most mark area in the centre of the ball image, the smallest largest bright piece, the most mark area on the outline). One full iron shot (60 m/s, 12 degrees, 3000 rpm). The same scene with a plain ball is the reference. The finders, without a change:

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

### 9.3 The causes

- **Dots and the finders of the capture app.** A dot does not cut the bright image of the ball: the bright part around the dots stays one piece. The ball finder of the checks and `ball_seen` find 100 % of each black dot pattern.
- **Lines and the finders of the capture app.** A black great circle across the ball image cuts it into pieces that are not round. The ball finder of the checks then does not find the ball in flight (7 % to 27 % at 0.5 m for the three-line patterns), and `ball_seen` falls to 31 % to 56 %. A mark albedo of 0.3 or more removes most of this (`lines-3`: 95 % / 86 % in flight, `ball_seen` 100 %).
- **The tee watcher fails for each black pattern.** Its first step is the largest disc inside the bright region (a distance transform). One dark dot near the centre of the ball image halves this disc, without a cut. The largest bright disc inside the ball image, as a share of the ball radius, is 0.49 (median) and 0.40 (smallest) for `a1` at 0.5 m, against 0.82 (smallest) for the plain ball (`fragment_summary.csv`, column `inscribed_share_*`). For `a1-6large` it is 0.70 (median) and 0.47 (smallest). With a mark albedo of 0.5 the tee watcher finds 62 % to 94 % of the dot patterns.
- **The analysis detector takes the edge of a dark dot for the outline of the ball.** It finds 25 % / 29 % of the flight images of `a1`, 70 % / 61 % of `a1-small`, 77 % / 78 % of `a1-12` and 93 % / 91 % of `a1-6large`. Fewer and smaller dots help; a weaker ink helps more (`a1` at albedo 0.5: 96 % / 92 %).

### 9.4 What the later tasks must correct

- **#135, the tee watcher:** the rule of the largest disc must accept a ball with dark marks inside it (for example: close the dark marks inside the bright region before the distance transform, or fit the outline). With the recommended pattern and a black ink, the tee watcher of today finds no marked ball.
- **#135, the ball finder of the checks and `ball_seen`:** no change is necessary for dots. For lines, the roundness test must accept a ball that a line cuts into pieces.
- **#103 (and the detector of the analysis, task V4-T1):** the detector must not take a dark dot for the outline of the ball. The orientation code of #103 needs the circle of the ball image with an error of approximately 0.25 px (section 5.2); a detector that finds 25 % of the images of a marked ball is not usable for marked balls.

## 10. To confirm with #134

(This section is written after the runs.)

## 11. Open items, decisions for the owner, and what is not done

(This section is written after the runs.)
