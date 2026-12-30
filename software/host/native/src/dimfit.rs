//! The fit of the lit spheres of dim ball images. Safe Rust: each index is examined.
//!
//! The reference is `flopshot/analysis/detect/dimfit.py`, and the rule of `kernels.rs` applies: the
//! same operations in the same sequence, no `mul_add`, no function of the C library. The constants
//! of the method come from Python (`Settings`). The pixels go through in blocks of `LANES`: the
//! value of a block at the place `k` belongs to the lane `k` of the sums (`_lane_sum`). A block that
//! adds only zeros is not calculated: thus the bits are the same only for finite pixels.

use crate::kernels::{at_least, at_most};

/// The lanes of a sum, and the pixels of a block.
pub const LANES: usize = 64;
/// The parameters of one ball image.
pub const PARAMETERS: usize = 6;
/// `_PARTS_BITS`, `_COSINE_BITS` and `_SERIES_TERMS` of the reference: the form of the table.
const PARTS_BITS: u32 = 5;
const COSINE_BITS: u64 = 20;
const SERIES: usize = 5;
const POWER_PARTS: usize = (COSINE_BITS as usize) * (1 << PARTS_BITS) + 1;
/// The table: the powers of the parts, and then their inverse centres.
pub const POWER_TABLE: usize = 2 * POWER_PARTS;
const SHIFT: u32 = 52 - PARTS_BITS;
const FIRST_PART: u64 = (1023 - COSINE_BITS) << PARTS_BITS;

pub type Lane = [f64; LANES];
pub const ZERO: Lane = [0.0; LANES];

/// The number of the values of `Settings`.
pub const SETTINGS: usize = 13 + SERIES;

/// The lens and the constants of the method, in the sequence of `_settings` of the reference.
#[derive(Clone, Copy)]
pub struct Settings<'a> {
    fx: f64,
    fy: f64,
    cx: f64,
    cy: f64,
    black: f64,
    light_power: f64,
    tilt_max: f64,
    huber: f64,
    cost_rtol: f64,
    step_px: f64,
    radius_min: f64,
    parameter_max: f64,
    cosine_min: f64,
    series: [f64; SERIES],
    power: &'a [f64; POWER_PARTS],
    inverse: &'a [f64; POWER_PARTS],
    pub iterations: u32,
    pub trials: u32,
    /// False: the circles stay, only the light changes.
    pub moves: bool,
}

impl<'a> Settings<'a> {
    pub fn of(
        v: &[f64; SETTINGS],
        table: &'a [f64; POWER_TABLE],
        iterations: u32,
        trials: u32,
        moves: bool,
    ) -> Option<Self> {
        let mut series = [0.0; SERIES];
        series.copy_from_slice(&v[13..]);
        let (power, inverse) = table.split_at(POWER_PARTS);
        Some(Self {
            fx: v[0],
            fy: v[1],
            cx: v[2],
            cy: v[3],
            black: v[4],
            light_power: v[5],
            tilt_max: v[6],
            huber: v[7],
            cost_rtol: v[8],
            step_px: v[9],
            radius_min: v[10],
            parameter_max: v[11],
            cosine_min: v[12],
            series,
            power: power.try_into().ok()?,
            inverse: inverse.try_into().ok()?,
            iterations,
            trials,
            moves,
        })
    }
}

/// The pixels of one fit. The last block has zeros after the last pixel, and `usable` is false
/// there: such a value adds a zero to its lane.
pub struct Pixels {
    n: usize,
    blocks: Vec<Block>,
}

struct Block {
    rays: [Lane; 3],
    grey: Lane,
    background: Lane,
    hidden: Lane,
    usable: [bool; LANES],
}

impl Pixels {
    /// `arrays`: the rays (3), the grey level, the background and its hidden part. None: the lengths
    /// are not the same.
    pub fn of(arrays: [&[f64]; 6], usable: &[u8]) -> Option<Self> {
        let n = usable.len();
        if arrays.iter().any(|a| a.len() != n) {
            return None;
        }
        let lane = |a: &[f64], start: usize| {
            let mut out = ZERO;
            let part = &a[start..(start + LANES).min(n)];
            out[..part.len()].copy_from_slice(part);
            out
        };
        let blocks = (0..n)
            .step_by(LANES)
            .map(|start| {
                let mut ok = [false; LANES];
                for (o, &u) in ok.iter_mut().zip(&usable[start..]) {
                    *o = u != 0;
                }
                Block {
                    rays: [0, 1, 2].map(|k| lane(arrays[k], start)),
                    grey: lane(arrays[3], start),
                    background: lane(arrays[4], start),
                    hidden: lane(arrays[5], start),
                    usable: ok,
                }
            })
            .collect();
        Some(Self { n, blocks })
    }
}

/// `_Ball` of the reference.
#[derive(Clone, Copy)]
struct Ball {
    axis: [f64; 3],
    sin_r: f64,
    inverse: f64,
    e1: [f64; 3],
    e2: [f64; 3],
    lx: f64,
    ly: f64,
    toward: f64,
    light: [f64; 3],
    level: f64,
}

impl Ball {
    #[inline(always)]
    fn of(s: &Settings, p: &[f64; PARAMETERS]) -> Self {
        let (x, y) = ((p[0] - s.cx) / s.fx, (p[1] - s.cy) / s.fy);
        let n = (x * x + y * y + 1.0).sqrt();
        let (ax, ay, az) = (x / n, y / n, 1.0 / n);
        let v = at_least(p[2], 1.0) / s.fx;
        let sin_r = v / (1.0 + v * v).sqrt();
        let n = (ax * ax + az * az).sqrt();
        let (ex, ez) = (az / n, -ax / n);
        let axis = [ax, ay, az];
        let e1 = [ex, 0.0, ez];
        let e2 = [ay * ez, az * ex - ax * ez, -(ay * ex)];
        let (lx, ly) = (p[3], p[4]);
        let toward = at_least(1.0 - lx * lx - ly * ly, 0.01).sqrt();
        Self {
            axis,
            sin_r,
            inverse: 1.0 / sin_r,
            e1,
            e2,
            lx,
            ly,
            toward,
            light: [0, 1, 2].map(|k| lx * e1[k] + ly * e2[k] - toward * axis[k]),
            level: p[5],
        }
    }
}

/// `SpherePart` of the reference, for one block.
struct Part {
    part: Lane,
    along: Lane,
    distance: Lane,
    cosine: Lane,
    shade: Lane,
}

impl Part {
    const NEW: Self = Self {
        part: ZERO,
        along: ZERO,
        distance: ZERO,
        cosine: ZERO,
        shade: ZERO,
    };
}

#[inline(always)]
fn dot(rays: &[Lane; 3], v: &[f64; 3], out: &mut Lane) {
    let [x, y, z] = rays;
    for k in 0..LANES {
        out[k] = x[k] * v[0] + y[k] * v[1] + z[k] * v[2];
    }
}

/// `power_of` of the reference.
#[inline(always)]
fn power_of(s: &Settings, cosine: &Lane, out: &mut Lane) {
    let (mut d, mut inverse, mut part) = (ZERO, ZERO, [0u32; LANES]);
    for k in 0..LANES {
        d[k] = at_most(at_least(cosine[k], s.cosine_min), 1.0);
        part[k] = (d[k].to_bits() >> SHIFT).wrapping_sub(FIRST_PART) as u32;
    }
    for k in 0..LANES {
        let part = (part[k] as usize).min(POWER_PARTS - 1);
        out[k] = s.power[part];
        inverse[k] = s.inverse[part];
    }
    for k in 0..LANES {
        d[k] = d[k] * inverse[k] - 1.0;
    }
    for k in 0..LANES {
        let mut v = s.series[0] * d[k] + s.series[1];
        for term in &s.series[2..] {
            v = v * d[k] + term;
        }
        out[k] *= v;
    }
}

/// `_part` of the reference.
#[inline(always)]
fn part_of(s: &Settings, px: &Block, b: &Ball, out: &mut Part) {
    let (mut light, mut cover, mut sin_sq) = (ZERO, ZERO, ZERO);
    dot(&px.rays, &b.axis, &mut out.along);
    let sin_r = b.sin_r;
    let mut some = false;
    for k in 0..LANES {
        sin_sq[k] = at_least(1.0 - out.along[k] * out.along[k], 0.0);
        let inside = (sin_r - sin_sq[k].sqrt()) * s.fx + 0.5;
        cover[k] = at_most(at_least(inside, 0.0), 1.0);
        some |= cover[k] != 0.0;
    }
    if !some {
        // No pixel of the block is in the disc: the light and its derivatives are zeros.
        (out.part, out.shade) = (ZERO, ZERO);
        (out.distance, out.cosine) = (ZERO, [1.0; LANES]);
        return;
    }
    dot(&px.rays, &b.light, &mut light);
    for k in 0..LANES {
        let distance = out.along[k] - at_least(sin_r * sin_r - sin_sq[k], 0.0).sqrt();
        out.distance[k] = distance;
        out.cosine[k] = at_least((distance * light[k] + b.toward) * b.inverse, s.cosine_min);
    }
    power_of(s, &out.cosine, &mut out.shade);
    for k in 0..LANES {
        out.shade[k] *= cover[k];
        out.part[k] = b.level * out.shade[k] - cover[k] * px.hidden[k];
    }
}

/// `_lane_sum` of the reference, after the values are in their lanes.
#[inline(always)]
pub fn total(mut lanes: Lane) -> f64 {
    let mut half = LANES / 2;
    while half > 0 {
        for k in 0..half {
            lanes[k] += lanes[k + half];
        }
        half /= 2;
    }
    lanes[0]
}

/// The residuals of all the pixels (`res`) and the cost.
#[inline(always)]
fn residuals(s: &Settings, px: &Pixels, balls: &[Ball], res: &mut [Lane]) -> f64 {
    let mut sums = ZERO;
    let mut one = Part::NEW;
    let h = s.huber;
    for (block, res) in px.blocks.iter().zip(res) {
        let mut light = block.background;
        for b in balls {
            part_of(s, block, b, &mut one);
            for k in 0..LANES {
                light[k] += one.part[k];
            }
        }
        for k in 0..LANES {
            let value = at_least(light[k], 0.0);
            res[k] = at_most(at_least(value - s.black, 0.0), 255.0) - block.grey[k];
        }
        for k in 0..LANES {
            let a = res[k].abs();
            let near = 0.5 * a * a;
            let far = h * (a - 0.5 * h);
            let v = if a < h { near } else { far };
            sums[k] += if block.usable[k] { v } else { 0.0 };
        }
    }
    total(sums)
}

/// `_derivatives` of the reference, for one block.
#[inline(always)]
fn derivatives(s: &Settings, px: &Block, b: &Ball, moved: &[Ball; 3], out: &mut [Lane]) {
    let mut here = Part::NEW;
    part_of(s, px, b, &mut here);
    let [px_x, px_y, px_r, by_right, by_down, by_level] = out else {
        unreachable!("one row for each parameter")
    };
    if s.moves {
        let mut there = Part::NEW;
        for (row, ball) in [px_x, px_y, px_r].into_iter().zip(moved) {
            part_of(s, px, ball, &mut there);
            for k in 0..LANES {
                row[k] = (there.part[k] - here.part[k]) / s.step_px;
            }
        }
    }
    let level = b.level * s.light_power;
    let (tilt_x, tilt_y) = (b.lx / b.toward, b.ly / b.toward);
    let (mut right, mut down) = (ZERO, ZERO);
    dot(&px.rays, &b.e1, &mut right);
    dot(&px.rays, &b.e2, &mut down);
    for k in 0..LANES {
        let distance = here.distance[k];
        let slope = level * here.shade[k] / here.cosine[k];
        let near = (1.0 - distance * here.along[k]) * b.inverse;
        by_right[k] = slope * (distance * right[k] * b.inverse - tilt_x * near);
        by_down[k] = slope * (distance * down[k] * b.inverse - tilt_y * near);
        by_level[k] = here.shade[k];
    }
}

/// The normal matrix (`size` x `size`) and the gradient. `sums`: one lane array for each pair of
/// rows, `rows`: the derivatives of a block and then its residuals.
#[inline(always)]
#[allow(clippy::too_many_arguments)]
fn normal_of(
    s: &Settings,
    px: &Pixels,
    p: &[[f64; PARAMETERS]],
    res: &[Lane],
    rows: &mut [Lane],
    sums: &mut [Lane],
    matrix: &mut [f64],
    gradient: &mut [f64],
) {
    let size = p.len() * PARAMETERS;
    let balls: Vec<(Ball, [Ball; 3])> = p
        .iter()
        .map(|p| {
            let moved = [0, 1, 2].map(|k| {
                let mut q = *p;
                q[k] += s.step_px;
                Ball::of(s, &q)
            });
            (Ball::of(s, p), moved)
        })
        .collect();
    sums.fill(ZERO);
    for (block, res) in px.blocks.iter().zip(res) {
        let mut weight = ZERO;
        let mut any = false;
        for k in 0..LANES {
            let value = res[k] + block.grey[k];
            let w = at_most(s.huber / at_least(res[k].abs(), 1e-9), 1.0);
            let ok = block.usable[k] & (value > 0.0) & (value < 255.0);
            weight[k] = if ok { w } else { 0.0 };
            any |= ok;
        }
        if !any {
            continue; // each product is a zero
        }
        for ((ball, moved), rows) in balls.iter().zip(rows.chunks_exact_mut(PARAMETERS)) {
            derivatives(s, block, ball, moved, rows);
        }
        rows[size] = *res;
        let mut pair = 0;
        for i in 0..size {
            let mut left = ZERO;
            let mut some = false;
            for k in 0..LANES {
                left[k] = rows[i][k] * weight[k];
                some |= left[k] != 0.0;
            }
            let count = size + 1 - i;
            if some {
                // Without it each product is a zero: the pixels are not of this ball image.
                for (sum, row) in sums[pair..pair + count].iter_mut().zip(&rows[i..]) {
                    for k in 0..LANES {
                        sum[k] += left[k] * row[k];
                    }
                }
            }
            pair += count;
        }
    }
    let mut pair = 0;
    for i in 0..size {
        for k in i..size {
            let v = total(sums[pair]);
            matrix[i * size + k] = v;
            matrix[k * size + i] = v;
            pair += 1;
        }
        gradient[i] = total(sums[pair]);
        pair += 1;
    }
}

/// `_solve` of the reference: the solution in `x`. With `lam` the matrix has `lam` x `scale` more on
/// its diagonal. False: the matrix is not positive. `low`: the space for two matrices.
pub fn solve(
    matrix: &[f64],
    lam: Option<f64>,
    right: &[f64],
    low: &mut [f64],
    diagonal: &mut [f64],
    x: &mut [f64],
) -> bool {
    let n = right.len();
    let (low, low_d) = low.split_at_mut(n * n);
    for j in 0..n {
        for i in j..n {
            let mut v = matrix[i * n + j];
            if let (true, Some(lam)) = (i == j, lam) {
                v += lam * (v + 1e-6);
            }
            for k in 0..j {
                v -= low[i * n + k] * low_d[j * n + k];
            }
            if i == j {
                if v.is_nan() || v <= 0.0 {
                    return false;
                }
                diagonal[j] = v;
            } else {
                low_d[i * n + j] = v;
                low[i * n + j] = v / diagonal[j];
            }
        }
    }
    x.copy_from_slice(right);
    for i in 0..n {
        for k in 0..i {
            x[i] -= low[i * n + k] * x[k];
        }
    }
    for i in 0..n {
        x[i] /= diagonal[i];
    }
    for i in (0..n).rev() {
        for k in i + 1..n {
            x[i] -= low[k * n + i] * x[k];
        }
    }
    true
}

/// `minimise` of the reference. `p` gets the parameters, `out` the residuals of the pixels and
/// `matrix` the normal matrix.
#[inline(always)]
pub fn minimise(
    s: &Settings,
    px: &Pixels,
    p: &mut [[f64; PARAMETERS]],
    out: &mut [f64],
    matrix: &mut [f64],
) {
    let size = p.len() * PARAMETERS;
    matrix.fill(0.0);
    for i in 0..size {
        matrix[i * size + i] = 1.0;
    }
    let mut balls: Vec<Ball> = p.iter().map(|p| Ball::of(s, p)).collect();
    let mut res = vec![ZERO; px.blocks.len()];
    let mut got = res.clone();
    let mut rows = vec![ZERO; size + 1];
    let mut sums = vec![ZERO; size * (size + 1) / 2 + size];
    let (mut gradient, mut step) = (vec![0.0; size], vec![0.0; size]);
    let (mut low, mut diagonal) = (vec![0.0; 2 * size * size], vec![0.0; size]);
    let mut q = p.to_vec();
    let mut now = residuals(s, px, &balls, &mut res);
    let mut lam = 1e-3;
    for _ in 0..s.iterations {
        normal_of(s, px, p, &res, &mut rows, &mut sums, matrix, &mut gradient);
        let mut better = None;
        for _ in 0..s.trials {
            if !solve(
                matrix,
                Some(lam),
                &gradient,
                &mut low,
                &mut diagonal,
                &mut step,
            ) {
                lam *= 10.0;
                continue;
            }
            let gain = step.iter().zip(&gradient).fold(0.0, |v, (a, b)| v + a * b);
            if 0.5 * gain < s.cost_rtol * now {
                break;
            }
            for (i, (q, p)) in q.iter_mut().zip(p.iter()).enumerate() {
                for k in 0..PARAMETERS {
                    q[k] = p[k] - step[i * PARAMETERS + k];
                }
            }
            if q.iter()
                .all(|q| q.iter().all(|v| v.abs() < s.parameter_max) && q[2] > s.radius_min)
            {
                for (ball, q) in balls.iter_mut().zip(&mut q) {
                    let tilt = (q[3] * q[3] + q[4] * q[4]).sqrt();
                    let limit = at_least(tilt / s.tilt_max, 1.0);
                    q[3] /= limit;
                    q[4] /= limit;
                    *ball = Ball::of(s, q);
                }
                let c = residuals(s, px, &balls, &mut got);
                if c < now {
                    better = Some(c);
                    break;
                }
            }
            lam *= 10.0;
        }
        let Some(c) = better else { break };
        p.copy_from_slice(&q);
        std::mem::swap(&mut res, &mut got);
        lam = at_least(0.1 * lam, 1e-7);
        let stop = now - c < s.cost_rtol * now;
        now = c;
        if stop {
            break;
        }
    }
    for (out, res) in out[..px.n].chunks_mut(LANES).zip(&res) {
        out.copy_from_slice(&res[..out.len()]);
    }
}
