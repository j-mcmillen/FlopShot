"""The marking pattern study (issue #102, task V8-T1): a measurement of the orientation of a
marked ball on synthetic images, and the spin error that the orientation error gives.

Modules
-------

``render``
    The image crop of one flying marked ball for one flash (the profile ``measured``).
``orient``
    The orientation measurement: a search of all orientations and a refinement (render and
    compare with a simple light model).
``measure``
    The runner: the shots, the images, the spin, and the CSV files.

The command::

    uv run python -m flopshot.synth.study.marking --patterns <names> [--out <folder>]
"""
