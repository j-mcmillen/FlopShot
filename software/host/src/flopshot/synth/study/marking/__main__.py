"""``python -m flopshot.synth.study.marking``: the comparison of the marking patterns (issue
#102). See ``flopshot.synth.study.marking.measure`` for the options and the CSV files. The
files go into ``software/docs/vision-marking-pattern-study/<size>/`` of this repository
(``--out``: another folder)."""

from __future__ import annotations

from flopshot.synth.study.marking.measure import main

if __name__ == "__main__":
    raise SystemExit(main())
