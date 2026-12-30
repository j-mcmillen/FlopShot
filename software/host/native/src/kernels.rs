//! The calculations. Safe Rust: each index is examined.
//!
//! The rule of this file: each value has the bits that the NumPy code gives
//! (`flopshot/analysis/geometry.py`, `flopshot/analysis/detect/shading.py`). Thus the operations
//! have the same sequence, a sum is not written in a different sequence, and there is no fused
//! multiply-add (`mul_add`). The compiler does not change the sequence and does not fuse. The
//! results do not depend on the instruction set: +, -, *, / and the square root are exact to the
//! last bit in IEEE 754. The arc cosine is not: Python calculates it with NumPy.

/// The samples of one block. The arrays of a block stay in the L1 cache.
const BLOCK: usize = 512;
/// `_LIMB_SQ_MIN` of `shading.py`.
const LIMB_SQ_MIN: f64 = 1e-12;
/// The limit of the last Newton step of `geometry.undistort`.
const NEWTON_LIMIT: f64 = 1e-15;

/// `numpy.maximum(v, limit)`: a NaN stays a NaN (`f64::max` drops it).
#[inline(always)]
pub fn at_least(v: f64, limit: f64) -> f64 {
    if v < limit {
        limit
    } else {
        v
    }
}

/// `numpy.minimum(v, limit)`: a NaN stays a NaN.
#[inline(always)]
pub fn at_most(v: f64, limit: f64) -> f64 {
    if v > limit {
        limit
    } else {
        v
    }
}

/// Copies the elements `index` of `from`.
#[inline(always)]
fn gather(from: &[f64], index: &[u32], to: &mut [f64; BLOCK]) {
    for (v, &i) in to.iter_mut().zip(index) {
        *v = from[i as usize];
    }
}

/// Newton iterations of `geometry.undistort`. All the slices have the same length. The stop rule
/// is for all the samples together, as in NumPy: a sample gets the iterations of the slowest one.
#[inline(always)]
pub fn undistort(
    xd: &[f64],
    yd: &[f64],
    x: &mut [f64],
    y: &mut [f64],
    dist: &[f64; 5],
    iterations: u32,
) {
    let [k1, k2, p1, p2, k3] = *dist;
    x.copy_from_slice(xd);
    y.copy_from_slice(yd);
    for _ in 0..iterations {
        // Python examines max(max |dx|, max |dy|) < limit. A NaN in dx makes the result false. A
        // NaN only in dy does not: max(a, NaN) is a.
        let (mut dx_large, mut dy_large, mut dy_nan) = (false, false, false);
        let blocks = xd.chunks(BLOCK).zip(yd.chunks(BLOCK));
        let results = x.chunks_mut(BLOCK).zip(y.chunks_mut(BLOCK));
        for ((xd, yd), (x, y)) in blocks.zip(results) {
            let n = xd.len();
            let (yd, x, y) = (&yd[..n], &mut x[..n], &mut y[..n]);
            let (mut large_x, mut large_y, mut nan_y) = (0u64, 0u64, 0u64);
            for i in 0..n {
                let (u, v) = (x[i], y[i]);
                let r2 = u * u + v * v;
                let radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3));
                let g = 2.0 * k1 + r2 * (4.0 * k2 + 6.0 * k3 * r2);
                let fx = u * radial + 2.0 * p1 * u * v + p2 * (r2 + 2.0 * u * u) - xd[i];
                let fy = v * radial + p1 * (r2 + 2.0 * v * v) + 2.0 * p2 * u * v - yd[i];
                let a = radial + g * u * u + 2.0 * p1 * v + 6.0 * p2 * u;
                let b = g * u * v + 2.0 * p1 * u + 2.0 * p2 * v;
                let d = radial + g * v * v + 6.0 * p1 * v + 2.0 * p2 * u;
                let det = a * d - b * b;
                let dx = (d * fx - b * fy) / det;
                let dy = (a * fy - b * fx) / det;
                x[i] = u - dx;
                y[i] = v - dy;
                large_x |= u64::from(dx.abs() >= NEWTON_LIMIT) | u64::from(dx.is_nan());
                large_y |= u64::from(dy.abs() >= NEWTON_LIMIT);
                nan_y |= u64::from(dy.is_nan());
            }
            dx_large |= large_x != 0;
            dy_large |= large_y != 0;
            dy_nan |= nan_y != 0;
        }
        if !dx_large && (dy_nan || !dy_large) {
            break;
        }
    }
}

/// The values of one sphere, its light and its lens. The sequence is that of
/// `flopshot.native.SPHERE_VALUES`.
#[derive(Clone, Copy)]
pub struct Sphere {
    /// The centre of the sphere (unit: its radius), and its unit direction.
    pub c: [f64; 3],
    pub c0: [f64; 3],
    pub dist: f64,
    pub sin_a: f64,
    pub alpha: f64,
    pub inv_r0: f64,
    pub dalpha_r: f64,
    pub ddist_r: f64,
    /// The light: its position, and its position in units of `dist`.
    pub light: [f64; 3],
    pub light_rel: [f64; 3],
    /// The smooth step of the outline.
    pub cos_lo: f64,
    pub cos_hi: f64,
    pub band: f64,
    pub fx: f64,
    pub fy: f64,
}

/// The number of the values of `Sphere`.
pub const SPHERE_VALUES: usize = 23;

impl Sphere {
    pub fn of(v: &[f64; SPHERE_VALUES]) -> Self {
        Self {
            c: [v[0], v[1], v[2]],
            c0: [v[3], v[4], v[5]],
            dist: v[6],
            sin_a: v[7],
            alpha: v[8],
            inv_r0: v[9],
            dalpha_r: v[10],
            ddist_r: v[11],
            light: [v[12], v[13], v[14]],
            light_rel: [v[15], v[16], v[17]],
            cos_lo: v[18],
            cos_hi: v[19],
            band: v[20],
            fx: v[21],
            fy: v[22],
        }
    }

    /// The light from the centre of the sphere.
    #[inline(always)]
    fn light_from_centre(&self) -> [f64; 3] {
        [
            self.light[0] - self.c[0],
            self.light[1] - self.c[1],
            self.light[2] - self.c[2],
        ]
    }
}

/// The unit rays of the samples (their components). All have the same length.
#[derive(Clone, Copy)]
pub struct Rays<'a> {
    pub x: &'a [f64],
    pub y: &'a [f64],
    pub z: &'a [f64],
}

/// The number of the arrays of `Work`.
pub const WORK_ARRAYS: usize = 5;

/// The values of each sample that the three steps share: the cosine from the axis (`u`), the
/// light on the surface x the length of the normal (`ndot`), the square of that length (`uu`),
/// the half of the chord (`sq`) and the distance along the ray (`t`).
pub struct Work<'a> {
    pub u: &'a mut [f64],
    pub ndot: &'a mut [f64],
    pub uu: &'a mut [f64],
    pub sq: &'a mut [f64],
    pub t: &'a mut [f64],
}

/// Step 1 of `shade_samples_chunk`: the values of each sample. Writes the indices of the samples
/// that get light to `lit`, and the cosine of those in the smooth step of the outline to `edge`.
/// Returns the two numbers.
#[inline(always)]
pub fn shade_find(
    s: &Sphere,
    rays: Rays,
    work: &mut Work,
    lit: &mut [u32],
    edge: &mut [f64],
) -> (usize, usize) {
    let n = rays.x.len();
    let [cx, cy, cz] = s.c;
    let [lcx, lcy, lcz] = s.light_from_centre();
    let c_dot_lc = cx * lcx + cy * lcy + cz * lcz;
    let q = s.dist * s.dist - 1.0;
    let mut found = 0;
    let mut start = 0;
    while start < n {
        let end = (start + BLOCK).min(n);
        let m = end - start;
        let (dx, dy, dz) = (
            &rays.x[start..end],
            &rays.y[start..end],
            &rays.z[start..end],
        );
        let (dy, dz) = (&dy[..m], &dz[..m]);
        let u = &mut work.u[start..end][..m];
        let ndot = &mut work.ndot[start..end][..m];
        let uu = &mut work.uu[start..end][..m];
        let sq = &mut work.sq[start..end][..m];
        let t = &mut work.t[start..end][..m];
        for i in 0..m {
            let b = dx[i] * cx + dy[i] * cy + dz[i] * cz;
            let delta = b * b - q;
            let half = at_least(delta, 0.0).sqrt();
            let along = b - half;
            let dlc = dx[i] * lcx + dy[i] * lcy + dz[i] * lcz;
            let square = 1.0 - at_most(delta, 0.0);
            u[i] = b * s.sin_a;
            sq[i] = half;
            t[i] = along;
            uu[i] = square;
            ndot[i] = along * dlc - c_dot_lc - square;
        }
        for i in 0..m {
            lit[found] = (start + i) as u32;
            found += usize::from((ndot[i] > 0.0) & (u[i] > s.cos_lo));
        }
        start = end;
    }
    let mut on_edge = 0;
    for &i in &lit[..found] {
        let v = work.u[i as usize];
        if v < s.cos_hi {
            edge[on_edge] = at_most(at_least(v, -1.0), 1.0);
            on_edge += 1;
        }
    }
    (found, on_edge)
}

/// Step 2: the light of each pixel. `angles`: the arc cosine of `edge` of step 1. Removes the
/// samples with no cover from `lit` and writes the cover of the others. Returns their number.
#[inline(always)]
#[allow(clippy::too_many_arguments)]
pub fn shade_light(
    s: &Sphere,
    weight: &[f64],
    owner: &[i64],
    work: &Work,
    lit: &mut [u32],
    angles: &[f64],
    cover: &mut [f64],
    pixels: &mut [f64],
) -> usize {
    pixels.fill(0.0);
    let mut kept = 0;
    let mut on_edge = 0;
    for j in 0..lit.len() {
        let i = lit[j];
        let mut c = 1.0;
        if work.u[i as usize] < s.cos_hi {
            let step = 0.5 - (angles[on_edge] - s.alpha) * s.band;
            on_edge += 1;
            c = at_most(at_least(step, 0.0), 1.0);
            if c <= 0.0 {
                continue;
            }
        }
        lit[kept] = i;
        cover[kept] = c;
        kept += 1;
    }
    let [lcx, lcy, lcz] = s.light_from_centre();
    let lc2 = lcx * lcx + lcy * lcy + lcz * lcz;
    let dist2 = s.dist * s.dist;
    let (mut uu, mut ndot, mut w) = ([0.0; BLOCK], [0.0; BLOCK], [0.0; BLOCK]);
    let (mut cov, mut value) = ([0.0; BLOCK], [0.0; BLOCK]);
    for (lit, cover) in lit[..kept].chunks(BLOCK).zip(cover[..kept].chunks(BLOCK)) {
        gather(work.uu, lit, &mut uu);
        gather(work.ndot, lit, &mut ndot);
        gather(weight, lit, &mut w);
        let m = cover.len().min(BLOCK);
        cov[..m].copy_from_slice(&cover[..m]);
        for k in 0..m {
            let c = cov[k];
            let nn = at_least(uu[k].sqrt(), 1e-12);
            let udl = ndot[k] + uu[k];
            let d2 = at_least(lc2 - 2.0 * udl + uu[k], 1e-12);
            let inv = 1.0 / d2.sqrt();
            let inv3 = inv * inv * inv;
            value[k] = c * dist2 * w[k] * (ndot[k] / nn * inv3);
        }
        for (&i, &v) in lit.iter().zip(&value) {
            pixels[owner[i as usize] as usize] += v;
        }
    }
    kept
}

/// The number of the derivatives of step 3: the light (3), then `xc`, `yc`, `rc`.
pub const DERIVATIVES: usize = 6;

/// Step 3: the derivatives of the light of each pixel, from the values of the steps 1 and 2.
/// `out` has `DERIVATIVES` parts of the same length, one after the other.
#[inline(always)]
#[allow(clippy::too_many_arguments)]
pub fn shade_derivatives(
    s: &Sphere,
    rays: Rays,
    weight: &[f64],
    owner: &[i64],
    work: &Work,
    lit: &[u32],
    cover: &[f64],
    out: &mut [f64],
) {
    out.fill(0.0);
    let n_pixels = out.len() / DERIVATIVES;
    let [cx, cy, cz] = s.c;
    let [c0x, c0y, c0z] = s.c0;
    let [lcx, lcy, lcz] = s.light_from_centre();
    let [lrx, lry, lrz] = s.light_rel;
    let lc2 = lcx * lcx + lcy * lcy + lcz * lcz;
    let dist2 = s.dist * s.dist;
    let (dd, dist, sin_a, band, da) = (s.ddist_r, s.dist, s.sin_a, s.band, s.dalpha_r);
    // The derivatives of the centre of the sphere for the pinhole (xc, yc).
    let turn = s.dist * s.inv_r0;
    let (tx, ty) = (turn / s.fx, turn / s.fy);
    let (cx_x, cy_x, cz_x) = (tx * (1.0 - c0x * c0x), tx * (-c0x * c0y), tx * (-c0x * c0z));
    let (cx_y, cy_y, cz_y) = (ty * (-c0y * c0x), ty * (1.0 - c0y * c0y), ty * (-c0y * c0z));

    let (mut u, mut cov) = ([0.0; BLOCK], [0.0; BLOCK]);
    let (mut uu, mut ndot, mut sq, mut t) =
        ([0.0; BLOCK], [0.0; BLOCK], [0.0; BLOCK], [0.0; BLOCK]);
    let (mut dx, mut dy, mut dz, mut w) = ([0.0; BLOCK], [0.0; BLOCK], [0.0; BLOCK], [0.0; BLOCK]);
    let mut value = [[0.0; BLOCK]; DERIVATIVES];
    for (lit, cover) in lit.chunks(BLOCK).zip(cover.chunks(BLOCK)) {
        gather(work.u, lit, &mut u);
        gather(work.uu, lit, &mut uu);
        gather(work.ndot, lit, &mut ndot);
        gather(work.sq, lit, &mut sq);
        gather(work.t, lit, &mut t);
        gather(rays.x, lit, &mut dx);
        gather(rays.y, lit, &mut dy);
        gather(rays.z, lit, &mut dz);
        gather(weight, lit, &mut w);
        let [out_lx, out_ly, out_lz, out_x, out_y, out_r] = &mut value;
        let m = cover.len().min(BLOCK);
        cov[..m].copy_from_slice(&cover[..m]);
        for k in 0..m {
            let c = cov[k];
            let (x, y, z) = (dx[k], dy[k], dz[k]);
            let nn = at_least(uu[k].sqrt(), 1e-12);
            let udl = ndot[k] + uu[k];
            let d2 = at_least(lc2 - 2.0 * udl + uu[k], 1e-12);
            let inv = 1.0 / d2.sqrt();
            let inv3 = inv * inv * inv;
            let nl = ndot[k] / nn;
            let scale = c * dist2 * w[k];
            let phi = nl * inv3;
            // The point on the surface from the centre, its normal, and the light from it.
            let (ux, uy, uz) = (t[k] * x - cx, t[k] * y - cy, t[k] * z - cz);
            let inv_nn = 1.0 / nn;
            let (nx, ny, nz) = (ux * inv_nn, uy * inv_nn, uz * inv_nn);
            let (qx, qy, qz) = (lcx - ux, lcy - uy, lcz - uz);
            let inv5 = inv3 * inv * inv;
            let nl3 = 3.0 * nl * inv5;
            let gtx = nx * inv3 - nl3 * qx;
            let gty = ny * inv3 - nl3 * qy;
            let gtz = nz * inv3 - nl3 * qz;
            let s_dist = scale * dist;
            out_lx[k] = s_dist * gtx;
            out_ly[k] = s_dist * gty;
            out_lz[k] = s_dist * gtz;

            let inv3_nn = inv3 * inv_nn;
            let gux = inv3_nn * (qx - nl * nx);
            let guy = inv3_nn * (qy - nl * ny);
            let guz = inv3_nn * (qz - nl * nz);
            let sd = (gux - gtx) * x + (guy - gty) * y + (guz - gtz) * z;
            let bx = x * cx_x + y * cy_x + z * cz_x;
            let by = x * cx_y + y * cy_y + z * cz_y;
            let b = x * cx + y * cy + z * cz;
            let inside = sq[k] > 0.0;
            let inv_sq = 1.0 / at_least(sq[k], LIMB_SQ_MIN);
            let a_sd = (if inside { -t[k] * inv_sq } else { 1.0 }) * sd;
            let tr = if inside {
                (1.0 + t[k] * sq[k]) * inv_sq
            } else {
                b
            };
            let tr_d = dd * sin_a * tr;
            let phi_x = a_sd * bx - (gux * cx_x + guy * cy_x + guz * cz_x);
            let phi_y = a_sd * by - (gux * cx_y + guy * cy_y + guz * cz_y);
            let phi_r = tr_d * sd - dd * (gux * c0x + guy * c0y + guz * c0z);
            let phi_r = phi_r + dd * (gtx * lrx + gty * lry + gtz * lrz);
            let vx = scale * phi_x;
            let vy = scale * phi_y;
            let vr = scale * (phi_r + (2.0 * dd / dist) * phi);
            // The change of the cover. Only a sample in the smooth step has it.
            let step = c < 1.0;
            let fac = band * sin_a / at_least(1.0 - u[k] * u[k], 1e-18).sqrt();
            let full = dist2 * w[k] * phi;
            out_x[k] = if step { vx + fac * bx * full } else { vx };
            out_y[k] = if step { vy + fac * by * full } else { vy };
            out_r[k] = if step { vr + band * da * full } else { vr };
        }
        for (part, value) in out.chunks_exact_mut(n_pixels.max(1)).zip(&value) {
            for (&i, &v) in lit.iter().zip(value) {
                part[owner[i as usize] as usize] += v;
            }
        }
    }
}
