"""The flash pattern study for slow shots (issues #98 and #286).

The summary: ``software/docs/v7-research-and-findings.md``. The contract:
``software/docs/vision-flash-pattern-study/contract.md``. The results:
``software/docs/vision-flash-pattern-study/<option>/``.

Modules
-------

``common``
    The common code: the variants, the timing and radar models, the limits of a pattern, the
    render and the analysis, the metrics and the CSV files (contract section 8).
``reference``
    The reference row: the pattern of today.
``opt1``, ``opt2``, ``opt3``
    The variants of the three options of the task.
``multi``
    The pattern of today in frame 0 and more frames after it, for each shot.
``join``
    Full swings on 50 shots, and an equal long pattern, for the comparison.
``heldout``
    The chips set with another seed (its own command line, see the module).
``compare``
    Writes ``comparison.md`` from the tables of the options (its own command line).

Each option module has ``VARIANTS`` (a tuple of ``common.Variant``) and ``RUNS`` (a tuple of
``common.RunSpec``). The command::

    uv run python -m flopshot.synth.study.flashpattern <option> --work <folder>

runs ``RUNS`` of the module and writes the tables of the option again.
"""
