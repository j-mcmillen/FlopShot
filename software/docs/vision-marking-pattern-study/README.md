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
| `fragment/` | How much the marks cut the ball image (the real finders); `fragment.csv`, `fragment_summary.csv` | `uv run python -m flopshot.synth.study.marking.fragment --mark-albedo 0.08,0.3,0.5` |
