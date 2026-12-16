# Marking pattern study: the result files

The result files of the marking pattern study (issue #102, task V8-T1). The document of the
study is [`../ball-marking-pattern.md`](../ball-marking-pattern.md). All images are synthetic.

Run each command in `software/host`, with `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`. The
command of the orientation study is `uv run python -m flopshot.synth.study.marking`; it writes
`orientation.csv`, `spin.csv` and `summary.csv` (see the module text of
`flopshot.synth.study.marking.measure`). The option `--out` is necessary: without it, a run
writes into the folder of its size.

| Folder | What | Command (the arguments after the module name) |
| --- | --- | --- |
| `ci/` | The first small run: all 13 patterns, 3 shots | `--size ci --out ../docs/vision-marking-pattern-study/ci --workers 4` |
| `fragment/` | How much the marks cut the ball image (the real finders); `fragment.csv`, `fragment_summary.csv` | `uv run python -m flopshot.synth.study.marking.fragment --mark-albedo 0.08,0.3,0.5` |
