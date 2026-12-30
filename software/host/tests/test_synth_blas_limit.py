"""The limit of the BLAS threads does not change the files of a session (issue #374).

The render workers and the main process write a session with one BLAS thread
(``flopshot.blasthreads``). The manifest has pixel hashes only for one platform. This test
shows on each platform that the limit changes no byte: it writes sessions of the size ``ci``
with the limit and with no limit, in this process, and compares all the files.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path

import pytest
from blas_rig import blas_threads as _blas_threads
from blas_rig import more_blas_threads

from flopshot.synth import session as synth_session
from flopshot.synth.sets import build as sets_build
from flopshot.synth.sets import jobs
from flopshot.synth.sets.build import write_job
from flopshot.synth.sets.manifest import bytes_digest

#: Sets with different objects in the frame: a full swing, a slow shot with ball images that
#: touch, a club that covers the ball, and two ball images in one exposure.
SETS = ("full-driver", "chips", "club-cover", "two-images")


def test_the_files_are_the_same_with_the_limit_and_with_no_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    todo = jobs(sets=list(SETS), profiles=["study"], size="ci", distances=[0.5])
    assert {job.set_name for job in todo} == set(SETS)

    seen: list[int] = []
    real = synth_session.one_blas_thread

    def limit_and_note():  # noqa: ANN202
        block = real()

        class Noted:
            def __enter__(self) -> None:
                block.__enter__()
                seen.extend(_blas_threads())

            def __exit__(self, *exc: object) -> bool | None:
                return block.__exit__(*exc)

        return Noted()

    monkeypatch.setattr(synth_session, "one_blas_thread", limit_and_note)
    limited = [write_job(job, tmp_path / "limited") for job in todo]
    assert seen and set(seen) == {1}

    def free():  # noqa: ANN202
        seen_free.extend(_blas_threads())
        return nullcontext()

    seen_free: list[int] = []
    monkeypatch.setattr(synth_session, "one_blas_thread", free)
    monkeypatch.setattr(sets_build, "one_blas_thread", nullcontext)
    with more_blas_threads():  # the process of the tests has one BLAS thread
        unlimited = [write_job(job, tmp_path / "free") for job in todo]
    assert seen_free

    files = 0
    for a, b in zip(limited, unlimited, strict=True):
        assert bytes_digest(a.folder) == bytes_digest(b.folder), a.folder.name
        names = sorted(p.relative_to(a.folder) for p in a.folder.rglob("*") if p.is_file())
        assert names == sorted(p.relative_to(b.folder) for p in b.folder.rglob("*") if p.is_file())
        for name in names:
            if name.name != "session.lock":
                assert (a.folder / name).read_bytes() == (b.folder / name).read_bytes(), name
                files += 1
    assert files > 4 * len(todo)
    if max(seen_free) < 2:
        pytest.skip("the BLAS library has one thread on this computer: the files are equal")
