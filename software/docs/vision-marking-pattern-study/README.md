# Marking pattern study: the result files

The result files of the marking pattern study (issue #102, task V8-T1). The document of the
study is [`../ball-marking-pattern.md`](../ball-marking-pattern.md). All images are synthetic.

Run each command in `software/host`, with `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`. The
command of the orientation study is `uv run python -m flopshot.synth.study.marking`; it writes
`orientation.csv`, `spin.csv` and `summary.csv` (see the module text of
`flopshot.synth.study.marking.measure`). The option `--out` is necessary: without it, a run
writes into the folder of its size.

`tables.md` is made from the CSV files of these folders by
`uv run python -m flopshot.synth.study.marking.tables`. Do not edit it.

| Folder | What | Command (the arguments after the module name) |
| --- | --- | --- |
| `ci/` | The first small run: all 13 patterns, 3 shots | `--size ci --out ../docs/vision-marking-pattern-study/ci --workers 4` |
| `full/` | The ideal run: all 13 patterns, 24 shots, the true circle, albedo 0.08, 1750 µs. 6812 images, 38 min on 4 cores | `--size full --out ../docs/vision-marking-pattern-study/full --workers 4` |
| `realistic/` | The main run: the 10 candidates (no `ref-*`), 24 shots, circle error 0.25 px, placement error 1.5 degrees, albedo 0.08. 5240 images, 29 min on 4 cores | `--size full --patterns a1,a1-big,a1-small,a1-equal,a1-12,a1-6large,lines-3,lines-3-wide,lines-3-mixed,lines-2 --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --mark-albedo 0.08 --out ../docs/vision-marking-pattern-study/realistic --workers 4` |
| `seed7/` | The check of the seed: seed 7, 12 shots (one cycle of the clubs), 5 patterns, the settings of `realistic`. 1315 images, 9 min on 4 cores (fix agent of the review) | `--seed 7 --shots 12 --patterns a1,a1-small,lines-3-wide,lines-3,a1-12 --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --out ../docs/vision-marking-pattern-study/seed7 --workers 4` |
| `low-spin/` | The low end of the driver spin: 12 driver shots with 1800 rpm to 2600 rpm (the speed and the angles from the range of DR), `a1`, `a1-small`, `lines-3-wide`, the settings of `realistic`. 630 images, 4 min on 4 cores (fix agent of the review) | `--clubs DR --spin-rpm 1800,2600 --shots 12 --patterns a1,a1-small,lines-3-wide --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --out ../docs/vision-marking-pattern-study/low-spin --workers 4` |
| `sweep/albedo/` | Mark albedo 0.3, 0.5, 0.7. 3798 images, 23 min | `--patterns a1,a1-small,a1-12,lines-3,lines-3-wide,lines-3-mixed --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --mark-albedo 0.3,0.5,0.7 --shots 10 --out ../docs/vision-marking-pattern-study/<folder> --workers 4` |
| `sweep/placement-0.5/, -3/, -5/` | Placement error 0.5, 3 and 5 degrees (three runs). 1266 images each, 8 min each | `--patterns a1,a1-small,a1-12,lines-3,lines-3-wide,lines-3-mixed --circle-sigma-px 0.25 --placement-sigma-deg 0.5 (3, 5) --shots 10 --out ../docs/vision-marking-pattern-study/<folder> --workers 4` |
| `sweep/circle-0.5/, -1.0/` | Circle error 0.5 and 1.0 px (two runs). 1266 images each, 8 min each | `--patterns a1,a1-small,a1-12,lines-3,lines-3-wide,lines-3-mixed --circle-sigma-px 0.5 (1.0) --placement-sigma-deg 1.5 --shots 10 --out ../docs/vision-marking-pattern-study/<folder> --workers 4` |
| `sweep/dt/` | Time between the flashes 3500, 4400, 8500 µs. 1884 images, 11 min | `--patterns a1,a1-small,a1-12,lines-3,lines-3-wide,lines-3-mixed --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --dt-us 3500,4400,8500 --shots 10 --out ../docs/vision-marking-pattern-study/<folder> --workers 4` |
| `sweep/defect-missing/, defect-false/` | One missing dot; one false dot (two runs). 633 images each, 4 min each | `--patterns a1,a1-small,a1-12 --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --defect missing (false) --shots 10 --out ../docs/vision-marking-pattern-study/<folder> --workers 4` |
| `sweep/band-offset-0.5/, -1.0/` | Bands that are not great circles, offset 0.5 and 1.0 mm (two runs). 633 images each, 4 min each | `--patterns lines-3,lines-3-wide,lines-3-mixed --circle-sigma-px 0.25 --placement-sigma-deg 1.5 --band-offset-mm 0.5 (1.0) --shots 10 --out ../docs/vision-marking-pattern-study/<folder> --workers 4` |
| `fragment/` | How much the marks cut the ball image (the real finders of the time of the study, analysis detector 1.6.1); `fragment.csv`, `fragment_summary.csv` | `uv run python -m flopshot.synth.study.marking.fragment --mark-albedo 0.08,0.3,0.5` |
| `fragment-corrected/` | The same run with the corrected finders of pull request #297 (analysis detector 1.7.0 and the corrected tee watcher; section 9.5 of the document). `tables.md` does not read this folder | `uv run python -m flopshot.synth.study.marking.fragment --mark-albedo 0.08,0.3,0.5 --out ../docs/vision-marking-pattern-study/fragment-corrected` |
| `symmetry/` | The near-symmetries of the dot patterns and the large orientation errors of issue #305, with an error of the sound delay of the microphone in `delay_shots.csv` (section 6.1 of the document); its tables are in `symmetry/symmetry.md` (`tables.md` does not read this folder) | `uv run python -m flopshot.synth.study.marking.symmetry_cli all --out ../docs/vision-marking-pattern-study/symmetry --sessions <folder> --workers 4`; `<folder>`: the work folder of `flopshot-benchmark-v8 run --part full` |
