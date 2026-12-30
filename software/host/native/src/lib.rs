//! The edge between Python (`flopshot/native.py`, ctypes) and the kernels (`kernels.rs`,
//! `dimfit.rs`, `dimcircle.rs`).
//!
//! All the `unsafe` code of the library is here: the change of a pointer and a length to a slice,
//! and the call of the code for AVX2. The caller promises that each pointer has the given number
//! of elements and that an output array is not a different argument also. The library examines
//! the remainder: null pointers, the alignment, the lengths, and each index in the arrays.
//!
//! A function returns a number that is not negative, or one of the values `ERROR_...`. A panic
//! does not go into Python.
//!
//! **Increase `ABI` with each change of a function, of an argument or of a result.** Python uses
//! NumPy when the number is not the number that it knows.

mod dimcircle;
mod dimfit;
mod kernels;

use std::panic::{catch_unwind, AssertUnwindSafe};

use kernels::{Rays, Sphere, Work, DERIVATIVES, SPHERE_VALUES, WORK_ARRAYS};

/// The version of this interface: `ABI` of `flopshot/native.py`.
pub const ABI: u32 = 4;
/// The hashes of the sources of this library and of the NumPy code with the same results
/// (`built_text` of `flopshot/native_sources.py`). `build_library.py` gives them to the compiler.
/// It is empty after a `cargo build` without that script: Python then does not use the library in
/// a checkout.
const SOURCES: &str = match option_env!("FLOPSHOT_NATIVE_SOURCES") {
    Some(hash) => hash,
    None => "",
};
/// A null pointer, a wrong alignment, or lengths that do not agree.
pub const ERROR_ARGUMENT: i64 = -1;
/// A panic: for example an index out of its array.
pub const ERROR_PANIC: i64 = -2;

/// The argument `code`: the best code for the processor, or the code for each processor.
pub const CODE_BASELINE: u32 = 0;

/// The slice of a C array.
///
/// # Safety
/// `p` is null, or it has `n` elements that nothing writes during the call.
unsafe fn view<'a, T>(p: *const T, n: usize) -> Option<&'a [T]> {
    (!p.is_null() && p.is_aligned()).then(|| unsafe { std::slice::from_raw_parts(p, n) })
}

/// The slice of a C array for the results.
///
/// # Safety
/// `p` is null, or it has `n` elements that only this slice uses during the call.
unsafe fn view_mut<'a, T>(p: *mut T, n: usize) -> Option<&'a mut [T]> {
    (!p.is_null() && p.is_aligned()).then(|| unsafe { std::slice::from_raw_parts_mut(p, n) })
}

fn has_avx2() -> bool {
    #[cfg(target_arch = "x86_64")]
    return std::arch::is_x86_feature_detected!("avx2");
    #[cfg(not(target_arch = "x86_64"))]
    false
}

/// Runs `$body` two times in the library: compiled for each processor, and compiled for AVX2 (the
/// closure is inlined there). AVX2 without FMA: the bits are the same.
fn dispatch<R>(code: u32, body: impl FnOnce() -> R) -> R {
    #[cfg(target_arch = "x86_64")]
    {
        #[target_feature(enable = "avx2")]
        unsafe fn with_avx2<R>(body: impl FnOnce() -> R) -> R {
            body()
        }
        if code != CODE_BASELINE && has_avx2() {
            // SAFETY: the processor has AVX2.
            return unsafe { with_avx2(body) };
        }
    }
    let _ = code;
    body()
}

/// The status of a call: a panic becomes `ERROR_PANIC`.
fn guarded(body: impl FnOnce() -> Option<i64>) -> i64 {
    match catch_unwind(AssertUnwindSafe(body)) {
        Ok(status) => status.unwrap_or(ERROR_ARGUMENT),
        Err(_) => ERROR_PANIC,
    }
}

/// The five arrays of `Work` in one array of `WORK_ARRAYS` x `n` elements.
fn split_work(all: &mut [f64], n: usize) -> Option<Work<'_>> {
    let (u, all) = all.split_at_mut_checked(n)?;
    let (ndot, all) = all.split_at_mut_checked(n)?;
    let (uu, all) = all.split_at_mut_checked(n)?;
    let (sq, t) = all.split_at_mut_checked(n)?;
    (t.len() == n).then_some(Work { u, ndot, uu, sq, t })
}

/// The version of the interface.
#[no_mangle]
pub extern "C" fn flopshot_native_abi() -> u32 {
    ABI
}

/// Writes `SOURCES` (ASCII, no zero at the end) to `out`. Returns its length, or
/// `ERROR_ARGUMENT` if `size` is less than it.
///
/// # Safety
/// `out` has `size` elements.
#[no_mangle]
pub unsafe extern "C" fn flopshot_native_sources(out: *mut u8, size: usize) -> i64 {
    guarded(|| {
        let out = unsafe { view_mut(out, size)? };
        out.get_mut(..SOURCES.len())?
            .copy_from_slice(SOURCES.as_bytes());
        Some(SOURCES.len() as i64)
    })
}

/// 1: the calls with `code` = 1 use AVX2. 0: they use the code for each processor.
#[no_mangle]
pub extern "C" fn flopshot_native_avx2() -> u32 {
    u32::from(has_avx2())
}

/// `geometry.undistort` for `n` samples. `dist` has 5 values (k1, k2, p1, p2, k3).
///
/// # Safety
/// `xd`, `yd`, `x` and `y` have `n` elements. `x` and `y` are two arrays of their own.
#[no_mangle]
pub unsafe extern "C" fn flopshot_undistort(
    code: u32,
    n: usize,
    xd: *const f64,
    yd: *const f64,
    x: *mut f64,
    y: *mut f64,
    dist: *const f64,
    iterations: u32,
) -> i64 {
    guarded(|| {
        let (xd, yd, x, y, dist) = unsafe {
            (
                view(xd, n)?,
                view(yd, n)?,
                view_mut(x, n)?,
                view_mut(y, n)?,
                view(dist, 5)?,
            )
        };
        let dist: &[f64; 5] = dist.try_into().ok()?;
        dispatch(
            code,
            #[inline(always)]
            || kernels::undistort(xd, yd, x, y, dist, iterations),
        );
        Some(0)
    })
}

/// Step 1 of the light of `n` samples. Returns the number of the samples in `lit`; `on_edge` gets
/// the number of the values in `edge`.
///
/// # Safety
/// `sphere` has `SPHERE_VALUES` elements, `rays_*`, `lit` and `edge` have `n`, `work` has
/// `WORK_ARRAYS` x `n`, `on_edge` has 1. Each output is an array of its own.
#[no_mangle]
pub unsafe extern "C" fn flopshot_shade_find(
    code: u32,
    sphere: *const f64,
    n: usize,
    rays_x: *const f64,
    rays_y: *const f64,
    rays_z: *const f64,
    work: *mut f64,
    lit: *mut u32,
    edge: *mut f64,
    on_edge: *mut i64,
) -> i64 {
    guarded(|| {
        u32::try_from(n).ok()?; // the indices in ``lit`` have 32 bits
        let (sphere, rays, work, lit, edge, on_edge) = unsafe {
            (
                view(sphere, SPHERE_VALUES)?,
                Rays {
                    x: view(rays_x, n)?,
                    y: view(rays_y, n)?,
                    z: view(rays_z, n)?,
                },
                view_mut(work, WORK_ARRAYS * n)?,
                view_mut(lit, n)?,
                view_mut(edge, n)?,
                view_mut(on_edge, 1)?,
            )
        };
        let sphere = Sphere::of(sphere.try_into().ok()?);
        let mut work = split_work(work, n)?;
        let (found, edges) = dispatch(
            code,
            #[inline(always)]
            || kernels::shade_find(&sphere, rays, &mut work, lit, edge),
        );
        on_edge[0] = edges as i64;
        Some(found as i64)
    })
}

/// Step 2: the light of `n_pixels` pixels from the `found` samples of step 1. Returns the number
/// of the samples that stay in `lit`.
///
/// # Safety
/// As `flopshot_shade_find`. `weight` and `owner` have `n` elements, `lit` and `cover` have
/// `found`, `angles` has `on_edge`, `pixels` has `n_pixels`.
#[no_mangle]
pub unsafe extern "C" fn flopshot_shade_light(
    code: u32,
    sphere: *const f64,
    n: usize,
    weight: *const f64,
    owner: *const i64,
    work: *mut f64,
    found: usize,
    lit: *mut u32,
    cover: *mut f64,
    on_edge: usize,
    angles: *const f64,
    n_pixels: usize,
    pixels: *mut f64,
) -> i64 {
    guarded(|| {
        let (sphere, weight, owner, work, lit, cover, angles, pixels) = unsafe {
            (
                view(sphere, SPHERE_VALUES)?,
                view(weight, n)?,
                view(owner, n)?,
                view_mut(work, WORK_ARRAYS * n)?,
                view_mut(lit, found)?,
                view_mut(cover, found)?,
                view(angles, on_edge)?,
                view_mut(pixels, n_pixels)?,
            )
        };
        let sphere = Sphere::of(sphere.try_into().ok()?);
        let work = split_work(work, n)?;
        let kept = dispatch(
            code,
            #[inline(always)]
            || kernels::shade_light(&sphere, weight, owner, &work, lit, angles, cover, pixels),
        );
        Some(kept as i64)
    })
}

/// Step 3: the derivatives of the light of `n_pixels` pixels, from the values of the steps 1 and 2.
///
/// # Safety
/// As `flopshot_shade_light`. `lit` and `cover` have `kept` elements, `out` has `DERIVATIVES` x
/// `n_pixels`.
#[no_mangle]
pub unsafe extern "C" fn flopshot_shade_derivatives(
    code: u32,
    sphere: *const f64,
    n: usize,
    rays_x: *const f64,
    rays_y: *const f64,
    rays_z: *const f64,
    weight: *const f64,
    owner: *const i64,
    work: *mut f64,
    kept: usize,
    lit: *const u32,
    cover: *const f64,
    n_pixels: usize,
    out: *mut f64,
) -> i64 {
    guarded(|| {
        let (sphere, rays, weight, owner, work, lit, cover, out) = unsafe {
            (
                view(sphere, SPHERE_VALUES)?,
                Rays {
                    x: view(rays_x, n)?,
                    y: view(rays_y, n)?,
                    z: view(rays_z, n)?,
                },
                view(weight, n)?,
                view(owner, n)?,
                view_mut(work, WORK_ARRAYS * n)?,
                view(lit, kept)?,
                view(cover, kept)?,
                view_mut(out, DERIVATIVES * n_pixels)?,
            )
        };
        let sphere = Sphere::of(sphere.try_into().ok()?);
        let work = split_work(work, n)?;
        dispatch(
            code,
            #[inline(always)]
            || {
                kernels::shade_derivatives(&sphere, rays, weight, owner, &work, lit, cover, out);
            },
        );
        Some(0)
    })
}

/// `dimfit.minimise` for `n` pixels and `balls` ball images. `p`: their parameters at the start,
/// and then the result. `res` gets the residuals and `matrix` the normal matrix.
///
/// # Safety
/// `settings` has `dimfit::SETTINGS` elements, `table` has `n_table`, the six arrays of the pixels,
/// `usable` and `res` have `n`, `p` has 6 x `balls`, `matrix` has (6 x `balls`)^2. Each output is
/// an array of its own.
#[no_mangle]
pub unsafe extern "C" fn flopshot_dim_minimise(
    code: u32,
    settings: *const f64,
    table: *const f64,
    n_table: usize,
    iterations: u32,
    trials: u32,
    moves: u32,
    n: usize,
    rays_x: *const f64,
    rays_y: *const f64,
    rays_z: *const f64,
    grey: *const f64,
    background: *const f64,
    hidden: *const f64,
    usable: *const u8,
    balls: usize,
    p: *mut f64,
    res: *mut f64,
    matrix: *mut f64,
) -> i64 {
    guarded(|| {
        let size = balls.checked_mul(dimfit::PARAMETERS)?;
        let (settings, table, arrays, usable, p, res, matrix) = unsafe {
            (
                view(settings, dimfit::SETTINGS)?,
                view(table, n_table)?,
                [
                    view(rays_x, n)?,
                    view(rays_y, n)?,
                    view(rays_z, n)?,
                    view(grey, n)?,
                    view(background, n)?,
                    view(hidden, n)?,
                ],
                view(usable, n)?,
                view_mut(p, size)?,
                view_mut(res, n)?,
                view_mut(matrix, size.checked_mul(size)?)?,
            )
        };
        let settings = dimfit::Settings::of(
            settings.try_into().ok()?,
            table.try_into().ok()?,
            iterations,
            trials,
            moves != 0,
        )?;
        let pixels = dimfit::Pixels::of(arrays, usable)?;
        let mut rows: Vec<[f64; dimfit::PARAMETERS]> = p
            .chunks_exact(dimfit::PARAMETERS)
            .map(|q| std::array::from_fn(|k| q[k]))
            .collect();
        dispatch(
            code,
            #[inline(always)]
            || dimfit::minimise(&settings, &pixels, &mut rows, res, matrix),
        );
        for (to, from) in p.chunks_exact_mut(dimfit::PARAMETERS).zip(&rows) {
            to.copy_from_slice(from);
        }
        Some(0)
    })
}

/// `dimfit.edge_circle` for `n` edge pixels. `circle`: the circle at the start, and then the result
/// and the part of its outline. Returns 1, or 0: no circle. `n_settings`, `tolerances` and
/// `arc_bins`: the numbers of the NumPy code. If the arrays of this library have different sizes, the
/// result is `ERROR_ARGUMENT`, and nothing reads `settings`.
///
/// # Safety
/// `settings` has `n_settings` elements, the four arrays of the edge pixels have `n` and `circle` has
/// 4. `circle` is an array of its own.
#[no_mangle]
pub unsafe extern "C" fn flopshot_dim_circle(
    code: u32,
    settings: *const f64,
    n_settings: usize,
    tolerances: usize,
    arc_bins: usize,
    newton_steps: u32,
    n: usize,
    x: *const f64,
    y: *const f64,
    dx: *const f64,
    dy: *const f64,
    circle: *mut f64,
) -> i64 {
    guarded(|| {
        if (n_settings, tolerances, arc_bins)
            != (
                dimcircle::CIRCLE_SETTINGS,
                dimcircle::TOLERANCES,
                dimcircle::ARC_BINS,
            )
        {
            return None;
        }
        let (settings, edges, circle) = unsafe {
            (
                view(settings, n_settings)?,
                dimcircle::Edges {
                    x: view(x, n)?,
                    y: view(y, n)?,
                    dx: view(dx, n)?,
                    dy: view(dy, n)?,
                },
                view_mut(circle, 4)?,
            )
        };
        let settings = dimcircle::CircleSettings::of(settings.try_into().ok()?, newton_steps);
        let start = [circle[0], circle[1], circle[2]];
        let found = dispatch(
            code,
            #[inline(always)]
            || dimcircle::edge_circle(&settings, &edges, start),
        );
        if let Some(found) = found {
            circle.copy_from_slice(&found);
        }
        Some(i64::from(found.is_some()))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const DIST: [f64; 5] = [-0.12, 0.08, 0.001, -0.0007, 0.01];

    fn points(n: usize) -> (Vec<f64>, Vec<f64>) {
        let x = (0..n).map(|i| (i as f64 * 0.37).sin() * 0.5).collect();
        let y = (0..n).map(|i| (i as f64 * 0.91).cos() * 0.3).collect();
        (x, y)
    }

    fn undistorted(code: u32, xd: &[f64], yd: &[f64]) -> (Vec<u64>, Vec<u64>) {
        let (mut x, mut y) = (vec![9.0; xd.len()], vec![9.0; xd.len()]);
        let (px, py, dist) = (x.as_mut_ptr(), y.as_mut_ptr(), DIST.as_ptr());
        let status = unsafe {
            flopshot_undistort(code, xd.len(), xd.as_ptr(), yd.as_ptr(), px, py, dist, 12)
        };
        assert_eq!(status, 0);
        let bits = |v: Vec<f64>| v.into_iter().map(f64::to_bits).collect();
        (bits(x), bits(y))
    }

    #[test]
    fn undistort_is_the_inverse_and_has_the_same_bits_with_avx2() {
        for n in [0, 1, 3, 511, 512, 513, 2000] {
            let (xd, yd) = points(n);
            let base = undistorted(CODE_BASELINE, &xd, &yd);
            assert_eq!(base, undistorted(1, &xd, &yd));
            let [k1, k2, p1, p2, k3] = DIST;
            for i in 0..n {
                let (x, y) = (f64::from_bits(base.0[i]), f64::from_bits(base.1[i]));
                let r2 = x * x + y * y;
                let radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3));
                let back = x * radial + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x);
                assert!((back - xd[i]).abs() < 1e-14);
            }
        }
    }

    #[test]
    fn the_hash_of_the_sources_goes_only_into_a_sufficient_array() {
        let mut text = [b'?'; 200];
        let length = unsafe { flopshot_native_sources(text.as_mut_ptr(), text.len()) };
        assert_eq!(&text[..length as usize], SOURCES.as_bytes());
        assert!(text[length as usize..].iter().all(|&c| c == b'?'));
        let null = unsafe { flopshot_native_sources(std::ptr::null_mut(), 200) };
        assert_eq!(null, ERROR_ARGUMENT);
        if !SOURCES.is_empty() {
            let short = unsafe { flopshot_native_sources(text.as_mut_ptr(), SOURCES.len() - 1) };
            assert_eq!(short, ERROR_ARGUMENT);
        }
    }

    #[test]
    fn a_null_pointer_and_a_wrong_alignment_are_errors() {
        let (x, y) = points(4);
        let (mut u, mut v) = (vec![0.0; 4], vec![0.0; 4]);
        let null = std::ptr::null::<f64>();
        let odd = x.as_ptr().cast::<u8>().wrapping_add(1).cast::<f64>();
        for bad in [null, odd] {
            let (px, py, dist) = (u.as_mut_ptr(), v.as_mut_ptr(), DIST.as_ptr());
            let status = unsafe { flopshot_undistort(1, 4, bad, y.as_ptr(), px, py, dist, 12) };
            assert_eq!(status, ERROR_ARGUMENT);
        }
    }

    /// A sphere on the axis with the light at the camera: the samples are rays near the axis.
    fn shade(owner: &[i64], n_pixels: usize, code: u32) -> (i64, Vec<u64>) {
        let n = owner.len();
        let dist = 20.0;
        let alpha = (1.0f64 / dist).asin();
        let mut sphere = [0.0; SPHERE_VALUES];
        (sphere[2], sphere[5], sphere[6]) = (dist, 1.0, dist);
        (sphere[7], sphere[8], sphere[9]) = (1.0 / dist, alpha, 1.0);
        (sphere[18], sphere[19]) = ((alpha + 1e-3).cos(), (alpha - 1e-3).cos());
        (sphere[20], sphere[21], sphere[22]) = (500.0, 1000.0, 1000.0);
        let angle = |i: usize| 0.06 * i as f64 / n as f64;
        let x: Vec<f64> = (0..n).map(|i| angle(i).sin()).collect();
        let z: Vec<f64> = (0..n).map(|i| angle(i).cos()).collect();
        let y = vec![0.0; n];
        let weight = vec![1.0; n];
        let mut work = vec![0.0; WORK_ARRAYS * n];
        let (mut lit, mut edge, mut on_edge) = (vec![0u32; n], vec![0.0; n], 0i64);
        let mut cover = vec![0.0; n];
        let (sp, xp, yp, zp) = (sphere.as_ptr(), x.as_ptr(), y.as_ptr(), z.as_ptr());
        let found = unsafe {
            let (lit, edge) = (lit.as_mut_ptr(), edge.as_mut_ptr());
            flopshot_shade_find(
                code,
                sp,
                n,
                xp,
                yp,
                zp,
                work.as_mut_ptr(),
                lit,
                edge,
                &mut on_edge,
            )
        };
        assert!(found > 0 && on_edge > 0 && (found as usize) < n);
        let angles: Vec<f64> = edge[..on_edge as usize].iter().map(|v| v.acos()).collect();
        let mut pixels = vec![0.0; n_pixels * (1 + DERIVATIVES)];
        let (light, slopes) = pixels.split_at_mut(n_pixels);
        let kept = unsafe {
            flopshot_shade_light(
                code,
                sp,
                n,
                weight.as_ptr(),
                owner.as_ptr(),
                work.as_mut_ptr(),
                found as usize,
                lit.as_mut_ptr(),
                cover.as_mut_ptr(),
                angles.len(),
                angles.as_ptr(),
                n_pixels,
                light.as_mut_ptr(),
            )
        };
        if kept < 0 {
            return (kept, Vec::new());
        }
        assert!(kept <= found);
        let status = unsafe {
            flopshot_shade_derivatives(
                code,
                sp,
                n,
                xp,
                yp,
                zp,
                weight.as_ptr(),
                owner.as_ptr(),
                work.as_mut_ptr(),
                kept as usize,
                lit.as_ptr(),
                cover.as_ptr(),
                n_pixels,
                slopes.as_mut_ptr(),
            )
        };
        (status, pixels.into_iter().map(f64::to_bits).collect())
    }

    #[test]
    fn the_light_has_the_same_bits_with_avx2() {
        let owner: Vec<i64> = (0..3000).map(|i| i / 4).collect();
        let (status, base) = shade(&owner, 750, CODE_BASELINE);
        assert_eq!(status, 0);
        assert!(f64::from_bits(base[0]) > 0.0);
        assert_eq!((status, base), shade(&owner, 750, 1));
    }

    #[test]
    fn a_pixel_out_of_the_image_is_an_error_and_not_a_write() {
        for bad in [750, -1, i64::MAX] {
            let mut owner: Vec<i64> = (0..3000).map(|i| i / 4).collect();
            owner[5] = bad;
            assert_eq!(shade(&owner, 750, 1).0, ERROR_PANIC);
        }
    }

    /// A fit of two spheres with constants near those of `dimfit.py`.
    fn dim_fit(code: u32, n: usize, n_table: usize) -> (i64, Vec<u64>) {
        let mut settings = [0.0; dimfit::SETTINGS];
        settings[..13].copy_from_slice(&[
            800.0, 800.0, 640.0, 400.0, 7.0, 1.4, 0.5, 2.0, 1e-3, 0.3, 5.0, 1e9, 1e-6,
        ]);
        settings[13..].copy_from_slice(&[0.0224, -0.056, 0.28, 1.4, 1.0]);
        let parts = dimfit::POWER_TABLE / 2;
        let centre =
            |k: usize| 2f64.powi((k / 32) as i32 - 20) * (1.0 + ((k % 32) as f64 + 0.5) / 32.0);
        let mut table: Vec<f64> = (0..parts).map(|k| centre(k).powf(1.4)).collect();
        table.extend((0..parts).map(|k| 1.0 / centre(k)));
        table.truncate(n_table);
        let x: Vec<f64> = (0..n).map(|i| ((i % 90) as f64 - 45.0) / 800.0).collect();
        let y: Vec<f64> = (0..n).map(|i| ((i / 90) as f64 - 20.0) / 800.0).collect();
        let z: Vec<f64> = (0..n)
            .map(|i| 1.0 / (1.0 + x[i] * x[i] + y[i] * y[i]).sqrt())
            .collect();
        let right: Vec<f64> = (0..n).map(|i| x[i] * z[i]).collect();
        let down: Vec<f64> = (0..n).map(|i| y[i] * z[i]).collect();
        let grey: Vec<f64> = (0..n)
            .map(|i| if x[i].hypot(y[i]) < 0.05 { 20.0 } else { 0.0 })
            .collect();
        let (zero, usable) = (vec![0.0; n], vec![1u8; n]);
        let mut p = [
            641.0, 399.0, 38.0, 0.0, 0.0, 30.0, 670.0, 400.0, 40.0, 0.1, 0.0, 9.0,
        ];
        let (mut res, mut matrix) = (vec![0.0; n], vec![0.0; 144]);
        let status = unsafe {
            flopshot_dim_minimise(
                code,
                settings.as_ptr(),
                table.as_ptr(),
                n_table,
                4,
                4,
                1,
                n,
                right.as_ptr(),
                down.as_ptr(),
                z.as_ptr(),
                grey.as_ptr(),
                zero.as_ptr(),
                zero.as_ptr(),
                usable.as_ptr(),
                2,
                p.as_mut_ptr(),
                res.as_mut_ptr(),
                matrix.as_mut_ptr(),
            )
        };
        let all = p.iter().chain(&res).chain(&matrix);
        (status, all.map(|v| v.to_bits()).collect())
    }

    #[test]
    fn the_dim_fit_has_the_same_bits_with_avx2() {
        for n in [0, 1, 63, 64, 65, 3600] {
            let (status, base) = dim_fit(CODE_BASELINE, n, dimfit::POWER_TABLE);
            assert_eq!(status, 0);
            assert!(n < 3600 || f64::from_bits(base[0]) != 641.0, "no trial");
            assert_eq!((status, base), dim_fit(1, n, dimfit::POWER_TABLE));
        }
        assert_eq!(dim_fit(1, 10, dimfit::POWER_TABLE - 1).0, ERROR_ARGUMENT);
    }

    #[test]
    fn the_dim_circle_has_the_same_bits_with_avx2_and_examines_its_arguments() {
        let angle = |i: usize| i as f64 * 0.05;
        let far = |i: usize| 25.0 + 0.2 * (i as f64 * 1.7).sin();
        let dx: Vec<f64> = (0..200).map(|i| -angle(i).cos()).collect();
        let dy: Vec<f64> = (0..200).map(|i| -angle(i).sin()).collect();
        let x: Vec<f64> = (0..200).map(|i| 200.0 - far(i) * dx[i]).collect();
        let y: Vec<f64> = (0..200).map(|i| 150.0 - far(i) * dy[i]).collect();
        // The constants of `circlefit.py`, `clublight.py` and `dimfit.py`.
        let mut settings = vec![1.0, 2.0, 4.0, 0.94, 1e-7, 16.0, 3.0, 10.0, 5.0, 3.0, 2.0];
        settings.extend((1..8).map(|k| (f64::from(k) * std::f64::consts::PI / 32.0).tan()));
        let shape = (settings.len(), 3, 64);
        let run = |code: u32, n: usize, settings: *const f64, shape: (usize, usize, usize)| {
            let mut circle = [200.5, 149.5, 24.5, 0.0];
            let status = unsafe {
                flopshot_dim_circle(
                    code,
                    settings,
                    shape.0,
                    shape.1,
                    shape.2,
                    20,
                    n,
                    x.as_ptr(),
                    y.as_ptr(),
                    dx.as_ptr(),
                    dy.as_ptr(),
                    circle.as_mut_ptr(),
                )
            };
            (status, circle.map(f64::to_bits))
        };
        for n in [0, 10, 64, 65, 127, 200] {
            let base = run(CODE_BASELINE, n, settings.as_ptr(), shape);
            assert_eq!(base.0, i64::from(n >= 16));
            assert_eq!(base, run(1, n, settings.as_ptr(), shape));
            if n >= 127 {
                // More than one full turn: the circle moved from its start to the points.
                let [x, y, r, arc] = base.1.map(f64::from_bits);
                assert!((x - 200.0).abs() < 0.05 && (y - 150.0).abs() < 0.05);
                assert!((r - 25.0).abs() < 0.05 && arc == 1.0);
            }
        }
        assert_eq!(run(1, 200, std::ptr::null(), shape).0, ERROR_ARGUMENT);
        for bad in [(17, 3, 64), (19, 3, 64), (18, 5, 48), (18, 2, 64)] {
            assert_eq!(run(1, 200, settings.as_ptr(), bad).0, ERROR_ARGUMENT);
        }
    }
}
