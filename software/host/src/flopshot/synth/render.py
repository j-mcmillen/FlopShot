"""The renderer core: one frame of one camera from a scene and the flashes of the frame.

Method (ray casting, no rasteriser):

1. Static layer. The static objects (``SceneObject.static``) are cast one time for the full
   image. Their light is multiplied by the energy of all the flashes of the frame (an object
   that does not move gets the light of each flash: vision-design.md section 5, fact 1).
2. For each flash, the rectangles (``bounds``) of the objects that are not static are merged
   into regions. An object can also give smaller rectangles (``bounds_pieces``, optional, for
   example a long thin shaft across the image): then the renderer casts the union of the
   rectangles of the flash, in disjoint parts with a margin of 2 pixels, not the box around
   them, if this saves much area (``PIECES_AREA_RATIO``). A scene without such an object uses
   the merged regions as before. In each region,
   all the objects are cast again at the times of the flash, and
   the result replaces the static layer for that flash. With more than one time, the static
   objects of the region are cast one time and only the other objects at each time (the same
   result: a static object does not move).
3. Anti-aliasing. A pixel is an "edge pixel" if the object of its centre ray is different from
   the object of a neighbour, or changes during the flash, or if its albedo is different from
   the albedo of a neighbour (the edge of a pattern on one object: a marked ball, a target), and
   the pixels next to these. An
   edge pixel gets ``supersample x supersample`` rays at stratified positions in the pixel, with
   a fixed pseudo-random jitter (no grid error along straight edges). The value of the pixel is
   the mean: the area of the pixel that each object covers (box filter).
4. Motion blur. In a region with a moving object, the centre ray of each pixel is cast at
   ``blur_samples`` times in the flash, and each sub-pixel ray of an edge pixel gets its own
   stratified time in the flash. The image is the mean over the flash width.
5. Light: Lambert with inverse-square falloff from the strobe (``scene.Strobe``), or ``"flat"``
   (albedo only) for tests of the geometry.

The result is the signal in electrons (float32, no noise). ``expose`` adds the shot noise and
the read noise (seeded), limits to the full well and changes to 8-bit grey levels.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from flopshot.synth.camera import CAMERAS, Cam, SensorModel, StereoRig
from flopshot.synth.flash import Flash
from flopshot.synth.scene import Rect, Scene, SceneObject

_PATTERNS = 64
_PATTERN_SEED = 20261209
_MAX_RAYS_PER_CHUNK = 1 << 20


@dataclass(frozen=True, slots=True)
class RenderSettings:
    supersample: int = 8
    blur_samples: int = 8
    shading: Literal["lambert", "flat"] = "lambert"
    region_pad_px: int = 2

    def __post_init__(self) -> None:
        if self.supersample < 1 or self.blur_samples < 1 or self.region_pad_px < 0:
            raise ValueError("supersample and blur_samples must be 1 or more")
        if self.shading not in ("lambert", "flat"):
            raise ValueError(f"unknown shading {self.shading!r}")


_Hits = tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]
"""Distance, object index, normal and albedo of N rays."""


@dataclass(frozen=True, slots=True, eq=False)
class _Patterns:
    """Fixed sub-pixel positions (P, S, 2) in [0, 1) and time fractions (P, S) in [0, 1)."""

    xy: np.ndarray
    t: np.ndarray


def _make_patterns(n: int) -> _Patterns:
    rng = np.random.default_rng(_PATTERN_SEED)
    s = n * n
    gx, gy = np.meshgrid(np.arange(n), np.arange(n))
    base = np.stack([gx.ravel(), gy.ravel()], axis=1).astype(np.float64)
    xy = (base[None, :, :] + rng.random((_PATTERNS, s, 2))) / n
    t = np.empty((_PATTERNS, s))
    for p in range(_PATTERNS):
        t[p] = (rng.permutation(s) + rng.random(s)) / s
    return _Patterns(xy, t)


def _dilate(mask: np.ndarray) -> np.ndarray:
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    m2 = out.copy()
    out[:, 1:] |= m2[:, :-1]
    out[:, :-1] |= m2[:, 1:]
    return out


def _id_edges(ids: np.ndarray) -> np.ndarray:
    e = np.zeros(ids.shape, dtype=bool)
    dx = ids[:, 1:] != ids[:, :-1]
    dy = ids[1:, :] != ids[:-1, :]
    e[:, 1:] |= dx
    e[:, :-1] |= dx
    e[1:, :] |= dy
    e[:-1, :] |= dy
    return e


def _overlap(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def merge_rects(rects: list[Rect]) -> list[Rect]:
    """Merge rectangles that overlap until no two overlap."""
    out = list(rects)
    changed = True
    while changed:
        changed = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                if _overlap(out[i], out[j]):
                    a, b = out[i], out[j]
                    out[i] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    del out[j]
                    changed = True
                    break
            if changed:
                break
    return out


#: The pieces of an object (``bounds_pieces``) are used only if the cast area of their union is
#: less than this part of the area of the merged regions.
PIECES_AREA_RATIO = 0.6


def _area(r: Rect) -> int:
    return (r[2] - r[0]) * (r[3] - r[1])


def _grow(r: Rect, px: int, width: int, height: int) -> Rect:
    return (max(0, r[0] - px), max(0, r[1] - px), min(width, r[2] + px), min(height, r[3] + px))


def union_rects(rects: list[Rect]) -> list[Rect]:
    """Disjoint rectangles that cover exactly the union of ``rects``: a grid of all the edges,
    the covered cells merged along each row band, then equal spans of the next bands merged."""
    if not rects:
        return []
    xs = sorted({v for r in rects for v in (r[0], r[2])})
    ys = sorted({v for r in rects for v in (r[1], r[3])})
    xi = {v: i for i, v in enumerate(xs)}
    yi = {v: i for i, v in enumerate(ys)}
    cover = np.zeros((len(ys) - 1, len(xs) - 1), dtype=bool)
    for x0, y0, x1, y1 in rects:
        cover[yi[y0] : yi[y1], xi[x0] : xi[x1]] = True
    out: list[Rect] = []
    open_spans: dict[tuple[int, int], int] = {}  # span -> the first band
    for band in range(cover.shape[0] + 1):
        spans: set[tuple[int, int]] = set()
        if band < cover.shape[0]:
            row = cover[band]
            j = 0
            while j < row.size:
                if row[j]:
                    k = j
                    while k < row.size and row[k]:
                        k += 1
                    spans.add((j, k))
                    j = k
                else:
                    j += 1
        for span in list(open_spans):
            if span not in spans:
                first = open_spans.pop(span)
                out.append((xs[span[0]], ys[first], xs[span[1]], ys[band]))
        for span in spans:
            open_spans.setdefault(span, band)
    return sorted(out, key=lambda r: (r[1], r[0]))


@dataclass(slots=True)
class Renderer:
    """Renders frames for one rig. It keeps the centre rays of each camera (a cache)."""

    rig: StereoRig
    settings: RenderSettings = field(default_factory=RenderSettings)
    _rays: dict[str, np.ndarray] = field(default_factory=dict)
    _patterns: _Patterns | None = None

    # ------------------------------------------------------------------ rays

    def _centre_rays(self, cam: Cam) -> np.ndarray:
        if cam not in self._rays:
            m = self.rig.model(cam)
            ys, xs = np.mgrid[0 : m.height_px, 0 : m.width_px]
            d = self.rig.rays_unit(cam, xs.ravel().astype(float), ys.ravel().astype(float))
            self._rays[cam] = d.reshape(m.height_px, m.width_px, 3)
        return self._rays[cam]

    def _pattern(self) -> _Patterns:
        if self._patterns is None:
            self._patterns = _make_patterns(self.settings.supersample)
        return self._patterns

    # ------------------------------------------------------------------ casting

    def _cast(
        self,
        scene: Scene,
        cam: Cam,
        objects: list[tuple[int, SceneObject, Rect]],
        xs: np.ndarray,
        ys: np.ndarray,
        dirs: np.ndarray,
        t_us: np.ndarray,
        grid: Rect | None = None,
        start: _Hits | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Electrons per microsecond of flash, and the object index (-1: none), for N rays at
        pixel positions ``xs``, ``ys``. ``grid``: the rays are the pixel centres of this
        rectangle, row by row (a faster selection of the rays of each object). ``start``: the
        hits of objects that come before ``objects`` in the list of the scene (``_hits``)."""
        rad, ids, _ = self._cast_albedo(scene, cam, objects, xs, ys, dirs, t_us, grid, start)
        return rad, ids

    def _cast_albedo(
        self,
        scene: Scene,
        cam: Cam,
        objects: list[tuple[int, SceneObject, Rect]],
        xs: np.ndarray,
        ys: np.ndarray,
        dirs: np.ndarray,
        t_us: np.ndarray,
        grid: Rect | None = None,
        start: _Hits | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``_cast`` and the albedo of each ray (the edges of a pattern)."""
        best, ids, normal, albedo = self._hits(cam, objects, xs, ys, dirs, t_us, grid, start)
        return self._shade(scene, cam, dirs, best, normal, albedo), ids, albedo

    def _hits(
        self,
        cam: Cam,
        objects: list[tuple[int, SceneObject, Rect]],
        xs: np.ndarray,
        ys: np.ndarray,
        dirs: np.ndarray,
        t_us: np.ndarray,
        grid: Rect | None = None,
        start: _Hits | None = None,
    ) -> _Hits:
        """The nearest hit of ``objects`` for each ray: distance, object index, normal and
        albedo. The first object with the smallest distance wins (the order of the list)."""
        n = dirs.shape[0]
        origin = self.rig.pose(cam)[1]
        if start is None:
            best = np.full(n, np.inf)
            ids = np.full(n, -1, dtype=np.int32)
            normal = np.zeros((n, 3))
            albedo = np.zeros(n)
        else:
            best, ids, normal, albedo = (a.copy() for a in start)
        for idx, obj, (x0, y0, x1, y1) in objects:
            if grid is not None:
                gx0, gy0, gx1, gy1 = grid
                ax0, ay0 = max(x0, gx0) - gx0, max(y0, gy0) - gy0
                ax1, ay1 = min(x1, gx1) - gx0, min(y1, gy1) - gy0
                if ax0 >= ax1 or ay0 >= ay1:
                    continue
                if (ax0, ay0, ax1, ay1) == (0, 0, gx1 - gx0, gy1 - gy0):
                    sel = np.arange(n)
                else:
                    sel = np.arange(n).reshape(gy1 - gy0, gx1 - gx0)[ay0:ay1, ax0:ax1].ravel()
            else:
                sel = np.nonzero(
                    (xs >= x0 - 0.5) & (xs < x1 - 0.5) & (ys >= y0 - 0.5) & (ys < y1 - 0.5)
                )[0]
                if sel.size == 0:
                    continue
            if sel.size == n:
                hit = obj.intersect(origin, dirs, t_us)
                if not np.any(ids >= 0):
                    best = hit.dist_m.copy()
                    normal = np.array(hit.normal_unit, dtype=np.float64)
                    albedo = np.array(hit.albedo, dtype=np.float64)
                    ids = np.where(np.isfinite(best), idx, -1).astype(np.int32)
                    continue
                closer = hit.dist_m < best
                np.copyto(best, hit.dist_m, where=closer)
                np.copyto(ids, np.int32(idx), where=closer)
                np.copyto(normal, hit.normal_unit, where=closer[:, None])
                np.copyto(albedo, hit.albedo, where=closer)
                continue
            hit = obj.intersect(origin, dirs[sel], t_us[sel])
            closer = hit.dist_m < best[sel]
            k = sel[closer]
            best[k] = hit.dist_m[closer]
            ids[k] = idx
            normal[k] = hit.normal_unit[closer]
            albedo[k] = hit.albedo[closer]
        return best, ids, normal, albedo

    def _shade(
        self,
        scene: Scene,
        cam: Cam,
        dirs: np.ndarray,
        dist: np.ndarray,
        normal: np.ndarray,
        albedo: np.ndarray,
    ) -> np.ndarray:
        """Electrons per microsecond of flash (Lambert, inverse square; or flat)."""
        strobe = scene.strobe
        found = np.isfinite(dist)
        if self.settings.shading == "flat":
            return np.where(found, albedo * strobe.e_per_us_at_ref, 0.0)
        origin = self.rig.pose(cam)[1]
        p = origin[None, :] + dirs * np.where(found, dist, 0.0)[:, None]
        to_light = strobe.position_unit_m[None, :] - p
        d2 = np.where(found, np.einsum("ij,ij->i", to_light, to_light), 1.0)
        cos_d = np.maximum(np.einsum("ij,ij->i", normal, to_light), 0.0)
        # albedo x cos x (ref / d)^2 x e: cos = n.l / d, thus n.l x ref^2 / d^3.
        scale = strobe.e_per_us_at_ref * strobe.ref_distance_m**2
        rad = albedo * cos_d * scale / (d2 * np.sqrt(d2))
        return np.where(found, rad, 0.0)

    def _region(
        self,
        scene: Scene,
        cam: Cam,
        rect: Rect,
        objects: list[tuple[int, SceneObject, Rect]],
        times: np.ndarray,
        t0_us: float,
        width_us: float,
    ) -> np.ndarray:
        """Electrons per microsecond for the pixels of ``rect`` (mean over the times)."""
        x0, y0, x1, y1 = rect
        h, w = y1 - y0, x1 - x0
        ys, xs = np.mgrid[y0:y1, x0:x1]
        xs = xs.ravel().astype(np.float64)
        ys = ys.ravel().astype(np.float64)
        dirs = self._centre_rays(cam)[y0:y1, x0:x1].reshape(-1, 3)
        local = [(i, o, r) for i, o, r in objects if _overlap(r, rect)]
        # The static objects do not move: with more than one time, cast them one time. They
        # come first in the list (``render_electrons``), thus the result is the same.
        n_static = 0
        while n_static < len(local) and local[n_static][1].static:
            n_static += 1
        pre: _Hits | None = None
        cast_list = local
        if (
            len(times) > 1
            and 0 < n_static < len(local)
            and not any(o.static for _, o, _ in local[n_static:])
        ):
            t_mid = np.full(xs.size, float(np.mean(times)))
            pre = self._hits(cam, local[:n_static], xs, ys, dirs, t_mid, rect)
            cast_list = local[n_static:]
        acc = np.zeros(h * w)
        edge = np.zeros((h, w), dtype=bool)
        first_ids: np.ndarray | None = None
        for t in times:
            rad, ids, alb = self._cast_albedo(
                scene, cam, cast_list, xs, ys, dirs, np.full(xs.size, t), rect, start=pre
            )
            acc += rad
            ids2 = ids.reshape(h, w)
            edge |= _id_edges(ids2)
            # The edges of a pattern on one object (an albedo function: a marked ball, a
            # calibration target) are edges too. An object with one albedo has none.
            edge |= _id_edges(alb.reshape(h, w))
            if first_ids is None:
                first_ids = ids2
            else:
                edge |= ids2 != first_ids
        acc /= len(times)
        edge = _dilate(edge)
        ey, ex = np.nonzero(edge)
        if ey.size:
            acc.reshape(h, w)[ey, ex] = self._supersample(
                scene, cam, local, ex + x0, ey + y0, times, t0_us, width_us
            )
        return acc.reshape(h, w)

    def _supersample(
        self,
        scene: Scene,
        cam: Cam,
        objects: list[tuple[int, SceneObject, Rect]],
        px: np.ndarray,
        py: np.ndarray,
        times: np.ndarray,
        t0_us: float,
        width_us: float,
    ) -> np.ndarray:
        pat = self._pattern()
        s = pat.xy.shape[1]
        which = ((px.astype(np.int64) * 73856093) ^ (py.astype(np.int64) * 19349663)) % _PATTERNS
        out = np.empty(px.size)
        per_chunk = max(1, _MAX_RAYS_PER_CHUNK // s)
        for c0 in range(0, px.size, per_chunk):
            c1 = min(px.size, c0 + per_chunk)
            wsel = which[c0:c1]
            sx = (px[c0:c1, None] - 0.5 + pat.xy[wsel, :, 0]).ravel()
            sy = (py[c0:c1, None] - 0.5 + pat.xy[wsel, :, 1]).ravel()
            if times.size > 1:
                st = (t0_us + width_us * pat.t[wsel]).ravel()
            else:
                st = np.full(sx.size, float(times[0]))
            dirs = self.rig.rays_unit(cam, sx, sy)
            rad, _ = self._cast(scene, cam, objects, sx, sy, dirs, st)
            out[c0:c1] = rad.reshape(c1 - c0, s).mean(axis=1)
        return out

    # ------------------------------------------------------------------ frame

    def _times(self, moving: list[tuple[Rect, bool]], rect: Rect, flash: Flash) -> np.ndarray:
        """The times of a region: ``blur_samples`` times in the flash if a moving object is in
        the region, else the image time of the flash."""
        blur = any(mv for r, mv in moving if _overlap(r, rect))
        k = self.settings.blur_samples if blur else 1
        if k > 1:
            t0, t1 = float(flash.start_us), float(flash.end_us)
            return t0 + (t1 - t0) * (np.arange(k) + 0.5) / k
        return np.array([flash.t_us])

    def render_electrons(self, scene: Scene, cam: Cam, flashes: tuple[Flash, ...]) -> np.ndarray:
        """The signal of one frame of camera ``cam`` in electrons (float32, no noise)."""
        m = self.rig.model(cam)
        full: Rect = (0, 0, m.width_px, m.height_px)
        image = np.zeros((m.height_px, m.width_px))
        if not flashes:
            return image.astype(np.float32)
        t_first = float(min(f.start_us for f in flashes))
        t_last = float(max(f.end_us for f in flashes))
        statics: list[tuple[int, SceneObject, Rect]] = []
        for i, obj in enumerate(scene.objects):
            if obj.static:
                r = obj.bounds(self.rig, cam, t_first, t_last)
                if r is not None:
                    statics.append((i, obj, r))
        energy = np.array([float(f.width_us) for f in flashes])
        static_layer = np.zeros_like(image)
        if statics:
            t_mid = np.array([0.5 * (t_first + t_last)])
            static_layer = self._region(scene, cam, full, statics, t_mid, t_mid[0], 0.0)
            image += static_layer * energy.sum()
        pad = self.settings.region_pad_px

        def padded(r: Rect) -> Rect:
            return (
                max(0, r[0] - pad),
                max(0, r[1] - pad),
                min(m.width_px, r[2] + pad),
                min(m.height_px, r[3] + pad),
            )

        for flash, e in zip(flashes, energy, strict=True):
            t0, t1 = float(flash.start_us), float(flash.end_us)
            dyn: list[tuple[int, SceneObject, Rect]] = []
            moving = []
            pieces: list[Rect] = []
            has_pieces = False
            for i, obj in enumerate(scene.objects):
                if obj.static:
                    continue
                r = obj.bounds(self.rig, cam, t0, t1)
                if r is None:
                    continue
                r = padded(r)
                dyn.append((i, obj, r))
                moving.append((r, obj.moves(t0, t1)))
                more = getattr(obj, "bounds_pieces", None)
                own = more(self.rig, cam, t0, t1) if more is not None else None
                if own:
                    has_pieces = True
                    pieces.extend(padded(p) for p in own)
                else:
                    pieces.append(r)
            if not dyn:
                continue
            everything = statics + dyn

            merged = merge_rects([r for _, _, r in dyn])
            parts = union_rects(pieces) if has_pieces else []
            if has_pieces:
                # The parts are cast with a margin: use them only if they save much area.
                cost = sum(_area(_grow(p, 2, m.width_px, m.height_px)) for p in parts)
                if cost > PIECES_AREA_RATIO * sum(_area(r) for r in merged):
                    has_pieces = False
            if not has_pieces:
                for region in merged:
                    times = self._times(moving, region, flash)
                    sub = self._region(scene, cam, region, everything, times, t0, t1 - t0)
                    x0, y0, x1, y1 = region
                    image[y0:y1, x0:x1] += e * (sub - static_layer[y0:y1, x0:x1])
                continue
            # An object with pieces (``bounds_pieces``): cast the union of the pieces, not the
            # box around them. Each disjoint part is cast with a margin of 2 pixels, so that
            # the edge pixels (the neighbours and the dilation of ``_region``) are the same as
            # in one large region; only the pixels of the part are used.
            for part in parts:
                cast = _grow(part, 2, m.width_px, m.height_px)
                times = self._times(moving, cast, flash)
                sub = self._region(scene, cam, cast, everything, times, t0, t1 - t0)
                x0, y0, x1, y1 = part
                ox, oy = x0 - cast[0], y0 - cast[1]
                inner = sub[oy : oy + (y1 - y0), ox : ox + (x1 - x0)]
                image[y0:y1, x0:x1] += e * (inner - static_layer[y0:y1, x0:x1])
        return image.astype(np.float32)


def expose(
    electrons: np.ndarray, sensor: SensorModel, rng: np.random.Generator | None
) -> np.ndarray:
    """Electrons to an 8-bit frame: shot noise (Poisson) and read noise (Gaussian) if ``rng``
    is given, limit to the full well, gain, black level, rounding and limit to 0..255."""
    e = np.maximum(electrons.astype(np.float64), 0.0)
    if rng is not None:
        e = rng.poisson(e).astype(np.float64)
        e += rng.normal(0.0, sensor.read_noise_e, size=e.shape)
    e = np.minimum(e, sensor.full_well_e)
    dn = sensor.black_level_dn + sensor.gain_dn_per_e * e
    return np.clip(np.rint(dn), 0, sensor.max_dn).astype(np.uint8)


def camera_rng(seed: int, cam: Cam) -> np.random.Generator:
    """The random generator of the noise of one camera: the same seed gives the same bytes."""
    return np.random.default_rng([int(seed), CAMERAS.index(cam)])
