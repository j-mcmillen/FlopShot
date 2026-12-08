"""Join the radar and detector chunks of a shot or a dump into arrays.

Shot record format sections 5.5 and 8: the radar array has the shape (n, 2), column 0 is Q,
column 1 is I. The rows of a lost chunk are 0. The detector values are one value for each
5 ms block, ``<f4``. Pure functions: no I/O.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

import numpy as np

from flopshot.link.protocol import RadarChunk

#: Samples in a full radar chunk (controller link section 4.4) and values in a full detector
#: chunk (section 7.7). Used only when a chunk has no usable ``first_us``.
RADAR_CHUNK = 450
DET_CHUNK = 200
DEFAULT_FS = 48_000
DEFAULT_BLOCK_US = 5000


@dataclass(slots=True)
class RadarResult:
    samples: np.ndarray | None
    fs: int | None
    first_us: int | None
    n: int | None
    received: int  # chunks that are in the array
    errors: list[str] = field(default_factory=list)


def _offset_samples(chunk: RadarChunk, first_us: int, fs: int) -> int:
    if chunk.first_us is not None:
        return round((chunk.first_us - first_us) * fs / 1_000_000)
    return (chunk.seq or 0) * RADAR_CHUNK


def join_radar(
    chunks: Mapping[int, RadarChunk],
    fs: int | None,
    first_us: int | None,
    n: int | None,
) -> RadarResult:
    """Put the chunks (by ``seq``) into one (n, 2) int32 array.

    ``fs``, ``first_us`` and ``n`` come from the ``shot`` or ``dump`` record. If they are not
    known (the record is lost), the window is found from the chunks: it starts ``seq`` full
    chunks before the first chunk that arrived and ends with the last sample that arrived.
    """
    errors: list[str] = []
    decoded: list[tuple[RadarChunk, np.ndarray]] = []
    for seq in sorted(chunks):
        chunk = chunks[seq]
        try:
            decoded.append((chunk, chunk.samples()))
        except ValueError as exc:
            errors.append(f"radar chunk {seq}: {exc}")
    if fs is None:
        fs = next((c.fs for c, _ in decoded if c.fs), DEFAULT_FS)
    if first_us is None or n is None:
        if not decoded:
            return RadarResult(None, fs, first_us, n, 0, errors)
        base, _ = decoded[0]
        if first_us is None:
            if base.first_us is None:
                first_us = None
            else:
                lead = (base.seq or 0) * RADAR_CHUNK
                first_us = base.first_us - round(lead * 1_000_000 / fs)
        if n is None:
            ref = first_us if first_us is not None else 0
            n = max(_offset_samples(c, ref, fs) + len(a) for c, a in decoded)
    if n <= 0:
        return RadarResult(None, fs, first_us, 0, 0, errors)
    out = np.zeros((n, 2), dtype=np.int32)
    received = 0
    for chunk, data in decoded:
        offset = _offset_samples(chunk, first_us if first_us is not None else 0, fs)
        if offset < 0 or offset + len(data) > n:
            errors.append(
                f"radar chunk {chunk.seq}: rows {offset} to {offset + len(data)} are outside "
                f"the window of {n} rows"
            )
            continue
        out[offset : offset + len(data)] = data
        received += 1
    return RadarResult(out, fs, first_us, n, received, errors)


@dataclass(slots=True)
class DetResult:
    values: np.ndarray | None
    first_us: int | None
    n: int | None
    received: int
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class DetChunk:
    seq: int
    of: int | None
    first_us: int | None
    values: list[float]


def join_detector(
    chunks: Iterable[DetChunk],
    first_us: int | None,
    n: int | None,
    block_us: int = DEFAULT_BLOCK_US,
) -> DetResult:
    """Put detector chunks into one float32 array; lost values are 0."""
    items = sorted(chunks, key=lambda c: c.seq)
    errors: list[str] = []
    if not items and (n is None or first_us is None):
        return DetResult(None, first_us, n, 0, errors)
    if first_us is None and items:
        base = items[0]
        first_us = (
            None if base.first_us is None else base.first_us - base.seq * DET_CHUNK * block_us
        )
    if n is None:
        ref = first_us or 0
        n = max(_det_offset(c, ref, block_us) + len(c.values) for c in items)
    out = np.zeros(max(n, 0), dtype=np.float32)
    received = 0
    for c in items:
        offset = _det_offset(c, first_us or 0, block_us)
        if offset < 0 or offset + len(c.values) > len(out):
            errors.append(f"detector chunk {c.seq}: values outside the window of {n} values")
            continue
        out[offset : offset + len(c.values)] = c.values
        received += 1
    return DetResult(out, first_us, n, received, errors)


def _det_offset(chunk: DetChunk, first_us: int, block_us: int) -> int:
    if chunk.first_us is not None:
        return round((chunk.first_us - first_us) / block_us)
    return chunk.seq * DET_CHUNK


def shot_det_values(
    chunks: Mapping[int, DetChunk], expected: int | None
) -> tuple[int | None, list[float] | None]:
    """``det_first_us`` and ``det`` of shot.json. ``(None, None)`` if a ``shot_det`` record is
    lost, or if there are none and their number is not known (protocol version 1)."""
    seqs = sorted(chunks)
    if expected is None:
        ofs = {c.of for c in chunks.values()}
        if not seqs or len(ofs) != 1:
            return None, None
        expected = ofs.pop()
    # len() first: a bad count (for example 2**40) must not build a huge list.
    if expected is None or len(seqs) != expected or seqs != list(range(expected)):
        return None, None
    if expected == 0:
        return None, []
    values: list[float] = []
    for s in seqs:
        values.extend(chunks[s].values)
    return chunks[0].first_us, values
