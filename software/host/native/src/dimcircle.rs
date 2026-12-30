//! The circle through the edge pixels of a dim ball image. Safe Rust: each index is examined.
//!
//! The reference is `flopshot/analysis/detect/dimfit.py` (`edge_circle`); the rules of `dimfit.rs`
//! apply.

use crate::dimfit::{solve, total, LANES, ZERO};
use crate::kernels::at_least;

pub const TOLERANCES: usize = 3;
pub const ARC_BINS: usize = 64;
const TANGENTS: usize = ARC_BINS / 8 - 1;
/// The number of the values of `CircleSettings`.
pub const CIRCLE_SETTINGS: usize = 8 + TOLERANCES + TANGENTS;

/// The constants of the method, in the sequence of `_circle_settings` of the reference.
#[derive(Clone, Copy)]
pub struct CircleSettings {
    huber: f64,
    reject_min: f64,
    reject_mads: f64,
    direction_cos: f64,
    step_end: f64,
    points_min: usize,
    fit_points_min: usize,
    iterations: usize,
    tolerances: [f64; TOLERANCES],
    tangents: [f64; TANGENTS],
    newton_steps: u32,
}

impl CircleSettings {
    pub fn of(v: &[f64; CIRCLE_SETTINGS], newton_steps: u32) -> Self {
        Self {
            huber: v[0],
            reject_min: v[1],
            reject_mads: v[2],
            direction_cos: v[3],
            step_end: v[4],
            points_min: v[5] as usize,
            fit_points_min: v[6] as usize,
            iterations: v[7] as usize,
            tolerances: std::array::from_fn(|k| v[8 + k]),
            tangents: std::array::from_fn(|k| v[8 + TOLERANCES + k]),
            newton_steps,
        }
    }
}

/// The edge pixels: the place and the direction of the gradient. All have the same length.
#[derive(Clone, Copy)]
pub struct Edges<'a> {
    pub x: &'a [f64],
    pub y: &'a [f64],
    pub dx: &'a [f64],
    pub dy: &'a [f64],
}

type Circle = [f64; 3];
type Points = Vec<[f64; 2]>;

/// `_near` of the reference: the points in place of their indices.
#[inline(always)]
fn near(s: &CircleSettings, e: &Edges, c: &Circle, tolerance: f64, out: &mut Points) {
    out.clear();
    let mut ok = [false; LANES];
    for start in (0..e.x.len()).step_by(LANES) {
        let end = (start + LANES).min(e.x.len());
        let (x, y) = (&e.x[start..end], &e.y[start..end]);
        let (dx, dy) = (&e.dx[start..end], &e.dy[start..end]);
        let m = x.len();
        let (y, dx, dy, ok) = (&y[..m], &dx[..m], &dy[..m], &mut ok[..m]);
        let mut any = false;
        for k in 0..m {
            let (vx, vy) = (c[0] - x[k], c[1] - y[k]);
            let d = (vx * vx + vy * vy).sqrt();
            let along = vx * dx[k] + vy * dy[k];
            ok[k] = ((d - c[2]).abs() < tolerance) & (along > s.direction_cos * d);
            any |= ok[k];
        }
        if any {
            for k in 0..m {
                if ok[k] {
                    out.push([x[k], y[k]]);
                }
            }
        }
    }
}

/// `_lane_sum` of `N` values of each point.
#[inline(always)]
fn sums<const N: usize>(n: usize, value: impl Fn(usize) -> [f64; N]) -> [f64; N] {
    let mut lanes = [ZERO; N];
    for k in 0..n {
        for (lane, v) in lanes.iter_mut().zip(value(k)) {
            lane[k % LANES] += v;
        }
    }
    lanes.map(total)
}

/// `_start_circle` of the reference.
#[inline(always)]
fn start_circle(s: &CircleSettings, p: &Points) -> Circle {
    let n = p.len() as f64;
    let [mean_x, mean_y] = sums(p.len(), |k| p[k]).map(|v| v / n);
    let [uu, vv, uv, uz, vz, zz] = sums(p.len(), |k| {
        let (u, v) = (p[k][0] - mean_x, p[k][1] - mean_y);
        let z = u * u + v * v;
        [u * u, v * v, u * v, u * z, v * z, z * z]
    })
    .map(|v| v / n);
    let mz = uu + vv;
    let (cov, var) = (uu * vv - uv * uv, zz - mz * mz);
    let (a3, a2) = (4.0 * mz, -3.0 * mz * mz - zz);
    let a1 = var * mz + 4.0 * cov * mz - uz * uz - vz * vz;
    let a0 = uz * (uz * vv - vz * uv) + vz * (vz * uu - uz * uv) - var * cov;
    let (mut root, mut value) = (0.0, a0);
    for _ in 0..s.newton_steps {
        let slope = a1 + root * (2.0 * a2 + 3.0 * a3 * root);
        if slope == 0.0 {
            break;
        }
        let new = root - value / slope;
        let got = a0 + new * (a1 + new * (a2 + new * a3));
        if got.is_nan() || value.is_nan() || got.abs() >= value.abs() {
            break;
        }
        (root, value) = (new, got);
    }
    let det = 2.0 * (root * root - root * mz + cov);
    if det == 0.0 {
        return [f64::NAN; 3];
    }
    let cx = (uz * (vv - root) - vz * uv) / det;
    let cy = (vz * (uu - root) - uz * uv) / det;
    [cx + mean_x, cy + mean_y, (cx * cx + cy * cy + mz).sqrt()]
}

/// `_circle_run` of the reference. `keep`: the points with the weight 1.
#[inline(always)]
fn circle_run(s: &CircleSettings, p: &Points, keep: &[bool], mut c: Circle) -> Circle {
    let h = s.huber;
    for _ in 0..s.iterations {
        let mut lanes = [ZERO; 9];
        for (p, keep) in p.chunks(LANES).zip(keep.chunks(LANES)) {
            let mut values = [ZERO; 9];
            let m = p.len().min(LANES);
            let (p, keep) = (&p[..m], &keep[..m]);
            for k in 0..m {
                let (dx, dy) = (p[k][0] - c[0], p[k][1] - c[1]);
                let d = at_least((dx * dx + dy * dy).sqrt(), 1e-9);
                let res = d - c[2];
                let a = res.abs();
                let far = h / at_least(a, 1e-12);
                let robust = if a <= h { 1.0 } else { far };
                let w = if keep[k] { 1.0 } else { 0.0 } * robust;
                let (jx, jy) = (dx / d, dy / d);
                let (wx, wy) = (w * jx, w * jy);
                values[0][k] = wx * jx;
                values[1][k] = wx * jy;
                values[2][k] = wx;
                values[3][k] = wy * jy;
                values[4][k] = wy;
                values[5][k] = w;
                values[6][k] = wx * res;
                values[7][k] = wy * res;
                values[8][k] = w * res;
            }
            for (lane, value) in lanes.iter_mut().zip(&values) {
                for k in 0..LANES {
                    lane[k] += value[k];
                }
            }
        }
        let [xx, xy, x1, yy, y1, one, gx, gy, g1] = lanes.map(total);
        let matrix = [xx, xy, x1, xy, yy, y1, x1, y1, one];
        let (mut low, mut diagonal, mut step) = ([0.0; 18], [0.0; 3], [0.0; 3]);
        let right = [gx, gy, g1];
        if !solve(&matrix, None, &right, &mut low, &mut diagonal, &mut step) {
            break;
        }
        c = [c[0] + step[0], c[1] + step[1], c[2] + step[2]];
        let [a, b, d] = step.map(f64::abs);
        let large = if b > a { b } else { a };
        let large = if d > large { d } else { large };
        if large < s.step_end {
            break;
        }
    }
    c
}

/// `_robust_circle` of the reference.
#[inline(always)]
fn robust_circle(
    s: &CircleSettings,
    p: &Points,
    keep: &mut Vec<bool>,
    res: &mut Vec<f64>,
) -> Circle {
    keep.clear();
    keep.resize(p.len(), true);
    let c = circle_run(s, p, keep, start_circle(s, p));
    res.clear();
    res.extend(p.iter().map(|p| {
        let (dx, dy) = (p[0] - c[0], p[1] - c[1]);
        ((dx * dx + dy * dy).sqrt() - c[2]).abs()
    }));
    if res.iter().any(|v| v.is_nan()) {
        return [f64::NAN; 3];
    }
    let mut count = 0;
    // The median of numpy.median: the mean of the two values in the middle.
    let mut order = res.clone();
    let half = order.len() / 2;
    let (below, &mut above, _) = order.select_nth_unstable_by(half, f64::total_cmp);
    let median = if res.len() % 2 == 1 {
        above
    } else {
        (below.iter().copied().fold(0.0, f64::max) + above) / 2.0
    };
    let limit = at_least(s.reject_mads * 1.4826 * median, s.reject_min);
    for (keep, &res) in keep.iter_mut().zip(res.iter()) {
        *keep = res <= limit;
        count += usize::from(*keep);
    }
    if count < p.len() && count >= s.fit_points_min {
        circle_run(s, p, keep, c)
    } else {
        c
    }
}

/// `_arc` of the reference.
#[inline(always)]
fn arc(s: &CircleSettings, p: &Points, c: &Circle) -> f64 {
    let mut found = 0u64;
    for p in p {
        let (dx, dy) = (p[0] - c[0], p[1] - c[1]);
        let (a, b) = (dx.abs(), dy.abs());
        let (small, large) = if b > a { (a, b) } else { (b, a) };
        let tangent = small / at_least(large, 1e-9);
        let bin = s.tangents.iter().filter(|&&t| t <= tangent).count()
            + (TANGENTS + 1)
                * (usize::from(b > a) + 2 * usize::from(dx < 0.0) + 4 * usize::from(dy < 0.0));
        found |= 1 << bin;
    }
    f64::from(found.count_ones()) / ARC_BINS as f64
}

/// `edge_circle` of the reference: the circle and its arc. None: no circle.
#[inline(always)]
pub fn edge_circle(s: &CircleSettings, e: &Edges, mut c: Circle) -> Option<[f64; 4]> {
    let mut points = Points::new();
    let (mut keep, mut res) = (Vec::new(), Vec::new());
    for tolerance in s.tolerances {
        near(s, e, &c, tolerance, &mut points);
        if points.len() < s.points_min.max(1) {
            return None;
        }
        c = robust_circle(s, &points, &mut keep, &mut res);
        if !((c[0] + c[1] + c[2]).is_finite() && c[2] > 0.0) {
            return None;
        }
    }
    near(s, e, &c, s.tolerances[TOLERANCES - 1], &mut points);
    Some([c[0], c[1], c[2], arc(s, &points, &c)])
}
