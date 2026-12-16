# Flash pattern study: contract of the benchmark

Written by the main session (Claude Code) for issues #98 (V7-T1) and #286, 16 December 2026, before the build agents started. Each build agent uses this contract. An agent does not change it. If an agent finds a fault in it, the agent tells the main session.

The study compares flash patterns for slow shots. Each option is one or more **variants**. All variants are measured on the same shots, with the same timing model, the same analysis and the same tables. The common code (section 8) does this; an agent of an option writes only its variants.

Owner decisions of the interview of 16 December 2026 are in the comments of #98.

## 1. Shots

| Item | Value |
| --- | --- |
| Main set | `chips`, size `full`: the 100 shots of `flopshot.synth.sets.plan` (seed 72101), 5 m/s to 33 m/s. The shot data do not change. |
| Control sets | `full-wedges` and `full-driver`: the first 10 shots of each (`RunSpec(count=10)`), at the image scale 1.0. The size `ci` has only 2 shots: too few for a control. |
| Unit | Profile `measured` (the measured unit of the owner): the cameras and the placement only. The flash pattern of the profile is not used; the variant gives the pattern. |
| Distances | 0.5 m and 0.7 m. |
| Image scale | 1.0 (full size). |
| Noise seed | `flopshot.synth.sets.build.session_seed(set, "measured", distance, index)`: the same for each variant. |
| Scene | The objects of the set (`scene_options(session.objects)`), as `flopshot.synth.sets.build.session_spec`. |

The rendered images are not committed. Only tables and a small number of example images go in the repository.

## 2. Timing model

A variant does not know the impact time. The firmware starts the flashes from a trigger.

`phase` is the value `ShotPlan.phase` of the shot (0 to 1). `impact_us` is `ShotSpec.impact_us`.

| Case | Name | Start of the first flash of the shot |
| --- | --- | --- |
| Radar start | `radar` | The image time of the first flash (start + half the flash width) is `impact_us` − `lead_us`, with `lead_us` = 3400 − `phase` × 1550 (1850 µs to 3400 µs before the impact). Corrected after part 0: the first text gave the start of the flash, which is 6 µs different from the profile. |
| Microphone start | `mic` | `impact_us` + 3200 µs (sound delay 2915 µs of the synthetic sets, plus the camera and the flash delay) |
| Microphone start, late | `mic-late` | `impact_us` + 8000 µs (a camera that needs approximately 5 ms to open: not measured) |

- With the reference pattern (8 flashes, 1750 µs), the case `radar` gives exactly the pattern of the profile `measured` (2 flashes before the impact, the first flash after it 100 µs to 1650 µs after the impact). The common code has a test for this.
- A variant can add a fixed delay before its first flash (`extra_delay_us`, 0 or more). It applies to each shot. The variant table tells it.
- In the cases `mic` and `mic-late` the firmware has no radar speed. A variant that uses the radar speed uses its fallback pattern.
- The case "no trigger" has no benchmark.

## 3. Radar speed model

The firmware has no speed measurement today. The study assumes one:

- The firmware knows the **club speed before the impact**: `ShotPlan.club_speed_mps` × (1 + `e`).
- Error cases: `exact` (`e` = 0), `err10` (`e` uniform in −0.10 to +0.10), `err20` (`e` uniform in −0.20 to +0.20). `e` comes from `numpy.random.default_rng([seed of the set, 286, shot_index])` (chips: 72101): one uniform value `u`, `e` = limit × (2 `u` − 1). The same `u` for `err10` and `err20`, and for each variant.
- Case `absent`: no radar speed. The variant uses its fallback.
- The mapping is a table with 4 steps or fewer: club speed limits, and one pattern for each step.
- The three fallbacks to compare (owner decision 8): `today` (8 flashes, 1750 µs), `slowest` (the pattern of the slowest step of the variant), `fixed-unequal` (one fixed pattern with different intervals, short at the start and long at the end). The agent of option 2 designs `fixed-unequal`; before the join, another agent can use its own first version and tell this in its report.

## 4. Limits of a pattern

A variant must obey the firmware rules (controller link, section 7.7), for all flashes of one shot together:

- 16 flashes or fewer (owner decision 5).
- 400 µs or more from the end of one flash to the start of the next.
- 500 ms or less from the first flash to the last flash.
- Flash width 12 µs.

`docs/safety.md` section 2.4 covers 8 flashes or fewer, 1500 µs or more apart. For each pattern outside this range, the agent runs `hardware/timing-strobe-board/generator/eye_safety_shot_pattern.py` and gives the result. If the script cannot calculate a pattern (different intervals, two frames), the agent tells this and gives the nearest calculation that is more severe (the same count at the shortest interval). The agent does not change the script.

Two frames (option 3): frame period 20 000 µs, and 16 000 µs as a second case. The exposure of each frame must end before the next camera trigger.

## 5. Analysis

- The analysis is `flopshot.analysis` of the branch, without changes (owner decision 12). An agent does not change `overlap.py` or the detector.
- When a variant fails because of the analysis and not because of the images, the agent proves it (for example: the true image positions through the fit) and reports the necessary change. It does not make the change.
- Exception: a small correction if the analysis does not use the exact flash times of the record. The agent reports it.
- Analysis code does not read `truth.json`. The comparison code of the study reads it, as the benchmark does.

## 6. Metrics

For each variant, timing case, radar case and distance:

| Metric | Column | Definition |
| --- | --- | --- |
| Strict pass | `strict_pass` | A two-camera result; the errors of ball speed (1 %), VLA (0.5°) and HLA (0.5°) inside the targets of `flopshot.benchmark.targets`; the three values have the status `measured`. The rule of `flopshot.benchmark.vision4`. |
| Loose pass | `loose_pass` | The three errors inside the targets, with any status and any number of cameras. A value that is absent fails. |
| Share | `strict_share`, `loose_share` | Passes / shots. |
| Lowest speed that passes | `lowest_speed_95_mps` | The lowest true ball speed S of a shot of the set for which 95 % or more of the shots with a speed of S or more pass the strict rule. Empty if no S exists. A value near 33 m/s tells only that the fastest shot passes: then read the bands. |
| Slowest pass | `slowest_pass_mps` | The true ball speed of the slowest shot that passes the strict rule. |
| Bands | `band_5_9` ... `band_29_33` | Strict passes / shots for the true ball speed in 5–9, 9–13, 13–17, 17–21, 21–25, 25–29 and 29–33 m/s (lower limit included). |
| Step | `step_d_min`, `step_d_max` | For each shot: the distance between two consecutive ball images after the impact, in ball diameters (true speed × interval / 0.04267 m), the smallest and the largest of the pattern. |
| Half turn | `half_turn_share_min`, `half_turn_share_any` | The share of the shots with more than 180° of turn (true spin rate × interval) in the shortest interval of the pattern, and in any interval of the pattern. Calculation only. |
| Exposure | `exposure_us`, `exposure_log2`, `ambient_factor` | `flash_delay_us` (200) + the offset of the last flash of the frame + `flash_width_us` (12), for the longest pattern that the variant can give; the smallest integer `log2 s` step that contains it (#222); that step / 15 625 µs. For two frames: for each frame, and the sum for the ambient factor. |
| Flashes | `flash_count_max`, `gap_min_us`, `span_us`, `in_safety_2_4` | The largest count of one shot, the smallest interval, the first flash to the last flash, and yes or no for the range of `docs/safety.md` section 2.4. |

For a control set, only `strict_share` and `loose_share` count, with the number of shots.

## 7. Files and tables

Each agent writes into its own folder `software/docs/vision-flash-pattern-study/<option>/`, with `<option>` = `reference`, `opt1`, `opt2` or `opt3`:

- `variants.csv`: one row for each variant. Columns: `variant` (a short name that starts with the option, for example `opt1-table4`), `option`, `description`, `frames`, `flash_count_max`, `gap_min_us`, `span_us`, `in_safety_2_4`, `exposure_us`, `exposure_log2`, `ambient_factor`, `extra_delay_us`, `pattern` (the offsets in µs from the first flash, separated by spaces; the frames separated by `|`; the steps of a table separated by `;` with the upper club speed limit before a colon, for example `8.0:0 6000 12000;inf:0 1750 3500`).
- `shots.csv`: one row for each shot of each run. Columns: `variant`, `timing` (`radar`, `mic`, `mic-late`), `radar_case` (`exact`, `err10`, `err20`, `absent-today`, `absent-slowest`, `absent-fixed-unequal`, or `none` for a variant without the radar speed), `set`, `distance_m`, `record`, `ball_speed_mps`, `club_speed_mps`, `spin_rate_rpm`, `pattern` (the offsets of this shot), then for each of `ball_speed_mps`, `vla_deg`, `hla_deg`: `<key>_truth`, `<key>_value`, `<key>_status`, `<key>_error`; then `cameras`, `flags`, `strict_pass`, `loose_pass`, `step_d_min`, `step_d_max`, `turn_deg_min`, `turn_deg_max`.
- `summary.csv`: one row for each (`variant`, `timing`, `radar_case`, `set`, `distance_m`). Columns: these five, `shots`, then the metrics of section 6.
- `report.md`: the report of the agent (section 9).

The common code writes these files. The same inputs give the same files (no time, no path of a user folder).

## 8. Common code

Package `flopshot.synth.study.flashpattern` (`software/host/src/flopshot/synth/study/flashpattern/`). The agent of part 0 writes `common.py` (and its tests) and the reference row. The agents of the options do not change `common.py`; they add `opt1.py`, `opt2.py`, `opt3.py` and their tests. Interface:

```python
@dataclass(frozen=True)
class ShotContext:
    index: int                    # shot index in the set
    set_name: str
    distance_m: float
    timing: str                   # "radar", "mic", "mic-late"
    radar_case: str               # section 7
    club_speed_seen_mps: float | None   # what the firmware knows; None: absent or a microphone start
    ball_speed_mps: float         # truth: only for the metrics, a variant must not use it
    ...

@dataclass(frozen=True)
class Variant:
    name: str
    option: str
    description: str
    select: Callable[[float | None], tuple[tuple[int, ...], ...]]
    # club speed that the firmware knows (or None) -> the offsets (us, from the first flash of
    # the shot) of each frame. One frame: ((0, 1750, ...),).
    all_patterns: tuple[tuple[tuple[int, ...], ...], ...]   # each pattern that select can give
    extra_delay_us: int = 0
    uses_radar: bool = False

def run(variants, *, option, out_dir, work_dir, timings, radar_cases, sets, distances, workers) -> None
```

- `run` renders the sessions into `work_dir` (not in the repository), does the analysis, and writes the three CSV files into `out_dir`. A second call with more variants adds rows and keeps the rows of the variants that it did not run.
- One frame: the common code makes the session with the code of `flopshot.synth.sets.build`, with the pattern of the variant in place of the pattern of the profile.
- More than one frame: the common code has a hook (`render_and_analyse`) that the agent of option 3 writes in `opt3.py`. The metrics and the tables stay in the common code.
- A command: `uv run python -m flopshot.synth.study.flashpattern <option> --work <folder>` makes the tables of one option again.
- The tests of the package are in the tier "Light": small images or no images. No test renders the full set.

## 9. Report of an agent

`report.md` of the option folder, in simplified technical English:

1. The variants, and why each one.
2. The table of section 6 for each variant (chips, `radar` start; then the microphone starts; then the radar error cases and the fallbacks, if the variant uses the radar speed; then the control sets).
3. For each failure class: is the cause the images or the analysis, with the proof.
4. Spin, trigger, exposure, strobe limits: the numbers of section 6 and the safety calculation of section 4.
5. What the option needs from the firmware, the controller link, the shot record format, the app and the analysis. Which parts of #42.
6. The load of the computer during the measurements (other agents used it at the same time), and each number that is possibly wrong because of it.
7. What is not done.

## 10. Rules for each agent

- Do not change the firmware (`software/firmware`). Do not change the simulated controller (`flopshot.sim`). Do not change `flopshot.analysis`, the record format code, the app or the manifest of the sets.
- Do not open a real serial port. Do not write firmware to a real controller. Do not open real cameras. Do not send data to port 3111. A test does not read or write the real settings file of the app. Stop only the programs that you started.
- Do not change the safety logic of the strobe and of the shot.
- Commit and push your branch after each working part.
- Documents and code comments use simplified technical English. No personal data and no paths of a user folder in a commit.
