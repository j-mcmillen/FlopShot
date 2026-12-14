"""The fixed shot sets of the benchmark: task V2-T4 (issue #72) of vision-plan.md, milestone
"Vision 2". vision-plan.md section 4.8.1 describes the sets. No Qt import.

Each set is one or more synthetic sessions (``flopshot.synth.session``) with the set name in the
synthetic mark of ``session.json`` (shot record format section 6.1), at 0.5 m, 0.6 m and 0.7 m.
The sets come from fixed seeds: each run gives the same images.

Modules
-------

``clubs``
    The shot data ranges of each club (shot record format section 7) and the club groups.
``profiles``
    The camera arrangement and the flash pattern: ``default``, ``study``, ``study-7``, and
    ``measured`` and ``measured-7`` (the measured unit of the owner).
``plan``
    The sets (``SETS``): seeds, counts of the sizes ``full`` and ``ci``, and the shot data of
    each session (data only, the same on each platform).
``build``
    A plan to a ``SessionSpec``; the jobs of a run; the layout of the output folder.
``manifest``
    The hashes (spec, pixels, files), the index of an output folder, the manifest of the
    package (``manifest.json``) and the check.
``cli``
    The command ``flopshot-synth sets``.

Example::

    from flopshot.synth.sets import jobs, write_job

    for job in jobs(sets=["chips"], size="ci"):
        write_job(job, out)
"""

from __future__ import annotations

from flopshot.synth.sets.build import (
    Job,
    jobs,
    moved_geometry,
    scene_options,
    session_spec,
    set_label,
    write_job,
    write_sets,
)
from flopshot.synth.sets.plan import DISTANCES_M, SCALES, SETS, SIZES, plan_set
from flopshot.synth.sets.profiles import DEFAULT_PROFILE, PLAIN_NAME_PROFILE, PROFILES, Profile

__all__ = [
    "DEFAULT_PROFILE",
    "PLAIN_NAME_PROFILE",
    "DISTANCES_M",
    "PROFILES",
    "SCALES",
    "SETS",
    "SIZES",
    "Job",
    "Profile",
    "jobs",
    "moved_geometry",
    "plan_set",
    "scene_options",
    "session_spec",
    "set_label",
    "write_job",
    "write_sets",
]
