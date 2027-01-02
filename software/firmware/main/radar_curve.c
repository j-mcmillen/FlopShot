/*
 * FlopShot radar: the time of the pass from the radar curve (issue #546). Pure code, no hardware access. See
 * radar_curve.h.
 */
#include "radar_curve.h"
#include <math.h>
#include <string.h>
#include "radar_speed.h"

/* The table is in the internal RAM: from the flash memory, the cache misses take more time than the calculation. */
#ifdef ESP_PLATFORM
#include "esp_attr.h"
#define RCT_ATTR DRAM_ATTR
#else
#define RCT_ATTR
#endif
/* The replay tool compiles this file with other tables (a table without the session under test). */
#ifdef RADAR_CURVE_TABLE
#include RADAR_CURVE_TABLE
#else
#include "radar_curve_table.h"
#endif

_Static_assert(RCT_N_POS == RC_N_POS && RCT_N_NEG == RC_N_NEG && RCT_N_SPEED == RC_N_SPEED && RCT_RANK == RC_RANK,
               "radar_curve.h must have the sizes of the table");
_Static_assert((int)RCT_SPEED_MIN == RC_SPEED_MIN_MPS, "RC_EST_MIN_CMPS needs the lowest reference speed of the table");
_Static_assert((int)RCT_SPEED_MAX == RC_SPEED_MAX_MPS, "the highest reference speed of the table changed");
_Static_assert(RC_SLOW_FIRST + 2 < RC_N_T0 && RC_FAST_LAST + 1 < RC_N_T0, "the pass times of a speed are a part of all");
_Static_assert(RC_RANK == 10, "distance() has 10 products");
_Static_assert(RADAR_BLOCK_FRAMES % (2 * RC_DECIM) == 0 && RC_WINDOW == 2 * RC_OUT && RC_TAPS % 2 == 0,
               "the window is two blocks, and a step is half a block");
_Static_assert(RC_HISTORY == 2 * RC_CATCH_UP, "the comparison uses each second slice of the history");

#define PI_F     3.14159265359f
#define LOG_MIN  (-2.5f)
#define STEP_OUT (RC_OUT / 2)                      /* samples of 12 kHz in a step */
#define LAG_MS   (18.0f * 1000.0f / RADAR_FS_HZ)   /* from the end of the window to the end of the step */
#define NEW      (RC_RAW - RADAR_BLOCK_FRAMES)     /* the first sample of this block in raw[] */

void radar_curve_init(radar_curve_t *c)
{
    memset(c, 0, sizeof(*c));
    /* Low-pass filter: a sinc with a Hamming window, 6 kHz, sum 1. tap[k] is k + 0.5 samples from the centre. */
    float sum = 0.0f;
    for (size_t k = 0; k < RC_TAPS / 2; k++) {
        const float x = (float)k + 0.5f, a = PI_F * x / (float)RC_DECIM;
        c->tap[k] = sinf(a) / a * (0.54f + 0.46f * cosf(2.0f * PI_F * x / (float)RC_TAPS));
        sum += 2.0f * c->tap[k];
    }
    for (size_t k = 0; k < RC_TAPS / 2; k++) {
        c->tap[k] /= sum;
    }
    for (size_t b = 0; b < RC_N_POS; b++) {
        const float w = 2.0f * PI_F * (RCT_BAND_MIN + RCT_BAND_STEP * (float)b) * RADAR_SPEED_HZ_PER_MPS /
                        (float)RADAR_FS_HZ;        /* for each sample of 48 kHz */
        float h = 0.0f;
        for (size_t k = 0; k < RC_TAPS / 2; k++) {
            h += 2.0f * c->tap[k] * cosf(w * ((float)k + 0.5f));
        }
        c->gain[b] = 1.0f / (h * h);
        for (size_t k = 0; k < RC_WINDOW / 2; k++) {
            const float x = (float)RC_DECIM * ((float)k + 0.5f);     /* from the centre of the window */
            const float hann = 0.5f + 0.5f * cosf(2.0f * PI_F * x / (float)(RC_DECIM * RC_WINDOW));
            c->cos_w[b][k] = hann * cosf(w * x);
            c->sin_w[b][k] = hann * sinf(w * x);
        }
    }
}

void radar_curve_reset(radar_curve_t *c)
{
    c->good_blocks = 0;
    c->n_hist = 0;
    c->on = false;
    for (size_t k = 0; k < RC_HISTORY; k++) {
        c->hist[k].ok = false;
    }
}

static radar_curve_slice_t *next_slice(radar_curve_t *c)
{
    return &c->hist[c->n_hist++ % RC_HISTORY];
}

/* The pass times of the reference speed v: from the first one to the one before the end. */
static inline size_t first_t0(size_t v)
{
    const size_t slow = rct_speed[v] > RC_SLOW_MAX_MPS ? 0 : RC_SLOW_FIRST;
    const float early = ((float)RC_PASS_MIN_MM / rct_speed[v] - RC_T0_MIN_MS) / RC_T0_STEP_MS;
    const size_t far = early > 0.0f ? (size_t)early + 1 : 0;
    return far > slow ? far : slow;
}

static inline size_t end_t0(size_t v)
{
    return rct_speed[v] > RC_SLOW_MAX_MPS ? RC_FAST_LAST + 1 : RC_N_T0;
}

static void forget(radar_curve_t *c, float f)
{
    c->cost_none *= f;
    for (size_t v = 0; v < RC_N_SPEED; v++) {
        for (size_t t = first_t0(v), end = end_t0(v); t < end; t++) {
            c->cost[v][t] *= f;
        }
    }
}

void radar_curve_lost(radar_curve_t *c, uint32_t n)
{
    if (n == 0) {
        return;
    }
    c->good_blocks = 0;
    const uint32_t steps = n < RC_HISTORY ? 2 * n : 2 * RC_HISTORY;    /* more steps change nothing in the history */
    for (uint32_t k = 0; k < steps; k++) {
        next_slice(c)->ok = false;
    }
    if (c->on) {
        const uint32_t limit = (uint32_t)(RC_END_MS / RC_STEP_MS);
        if (n >= limit) {
            c->on = false;                 /* the comparison is over */
            return;
        }
        c->steps += 2 * n;
        forget(c, powf(RC_FORGET, (float)(2 * n)));
    }
}

/* The samples a to b - 1 of raw[] become a line from a - 1 to b, or a constant if there is only one of them. */
static void repair(radar_curve_t *c, int32_t a, int32_t b)
{
    for (size_t ch = 0; ch < 2; ch++) {
        float *x = c->raw[ch];
        const bool left = a > 0, right = b < RC_RAW;
        float from = left ? x[a - 1] : right ? x[b] : 0.0f;
        const float to = right ? x[b] : from;
        const int32_t first = left ? a : 0, last = right ? b : RC_RAW;
        const float slope = (to - from) / (float)(last - first + 1);
        for (int32_t k = first; k < last; k++) {
            from += slope;
            x[k] = from;
        }
    }
}

/* Step 1. Return: true if samples of the block before changed. */
static bool repair_flashes(radar_curve_t *c, const int32_t *flash_us, size_t n)
{
    bool before = false;
    if (n > RC_FLASHES_MAX) {
        n = RC_FLASHES_MAX;
    }
    for (size_t k = 0; k < n;) {
        const int64_t start = (int64_t)flash_us[k] - RC_REPAIR_BEFORE_US;
        int64_t end = (int64_t)flash_us[k] + RC_REPAIR_AFTER_US;
        /* Flashes with no clean sample between them make one line. */
        for (k++; k < n && (int64_t)flash_us[k] - RC_REPAIR_BEFORE_US <= end + 42; k++) {
            end = (int64_t)flash_us[k] + RC_REPAIR_AFTER_US;
        }
        /* Limits first: a time far away must not go out of the range. 48 samples are 1000 us. */
        const int64_t lo = -2 * RADAR_BLOCK_US, hi = 2 * RADAR_BLOCK_US;
        if (end <= lo || start >= hi) {
            continue;
        }
        const int32_t a = NEW + (int32_t)(((start < lo ? lo : start) - lo) * 6 / 125) - 2 * RADAR_BLOCK_FRAMES;
        const int32_t b = NEW + (int32_t)(((end > hi ? hi : end) - lo) * 6 / 125) + 1 - 2 * RADAR_BLOCK_FRAMES;
        if (b <= 0 || a >= RC_RAW) {
            continue;
        }
        /* A flash of the block before: the line is made again. It is then complete, and a flash that was not known at the
         * end of that block gets its line now. The samples at its two ends did not change. */
        repair(c, a, b);
        before = before || a < NEW;
    }
    return before;
}

/* Step 2: the samples of 12 kHz, for this block (first = 0) or also for the block before (first = -RC_OUT). */
static void decimate(radar_curve_t *c, int32_t first)
{
    for (size_t ch = 0; ch < 2; ch++) {
        for (int32_t m = first; m < (int32_t)RC_OUT; m++) {
            const float *lo = &c->raw[ch][NEW + m * RC_DECIM + RC_DECIM - RC_TAPS / 2 - 1], *hi = lo + 1;
            float s = 0.0f;
            for (size_t k = 0; k < RC_TAPS / 2; k++) {
                s += c->tap[k] * (*lo-- + *hi++);
            }
            c->dec[ch][RC_WINDOW + m] = s;
        }
    }
}

/* log10 with an error of less than 0.0002, for a positive normal number. */
static inline float quick_log10(float x)
{
    uint32_t u;
    memcpy(&u, &x, sizeof(u));
    const float e = (float)((int32_t)(u >> 23) - 127);
    u = (u & 0x007FFFFFu) | 0x3F800000u;
    float m;
    memcpy(&m, &u, sizeof(m));                     /* 1 to 2 */
    const float t = m - 1.0f;
    /* log2(1 + t) */
    const float l = t * (1.4387256f + t * (-0.6777834f + t * (0.3211880f + t * -0.0821302f)));
    return 0.30103f * (e + l);
}

/* Steps 3 to 5, for the window that starts at sample 'from' of dec[]. */
static void make_slice(radar_curve_t *c, size_t from, bool negative, radar_curve_slice_t *out)
{
    enum { HALF = RC_WINDOW / 2 };
    float (*sum)[HALF] = c->sum, (*dif)[HALF] = c->dif;
    for (size_t ch = 0; ch < 2; ch++) {
        const float *x = &c->dec[ch][from];
        float mean = 0.0f;
        for (size_t k = 0; k < RC_WINDOW; k++) {
            mean += x[k];
        }
        mean *= 2.0f / (float)RC_WINDOW;
        const float sign = ch == 1 && !negative ? -1.0f : 1.0f;     /* the conjugate: the other direction */
        for (size_t k = 0; k < HALF; k++) {
            const float a = x[HALF + k], b = x[HALF - 1 - k];
            sum[ch][k] = sign * (a + b - mean);
            dif[ch][k] = sign * (a - b);
        }
    }
    float *p = c->work, top = 0.0f;
    for (size_t b = 0; b < RC_N_POS; b++) {
        const float *co = c->cos_w[b], *si = c->sin_w[b];
        float qc = 0.0f, ic = 0.0f, qs = 0.0f, is = 0.0f;
        for (size_t k = 0; k < HALF; k++) {
            qc += sum[0][k] * co[k];
            ic += sum[1][k] * co[k];
            qs += dif[0][k] * si[k];
            is += dif[1][k] * si[k];
        }
        /* z = Q + jI. Approaching: a negative frequency, so the sum of z x exp(+j w x). */
        const float ar = qc - is, ai = ic + qs, br = qc + is, bi = ic - qs;
        p[b] = (ar * ar + ai * ai) * c->gain[b];
        top = p[b] > top ? p[b] : top;
        if (b < RC_N_NEG) {
            p[RC_N_POS + b] = (br * br + bi * bi) * c->gain[b];
            top = p[RC_N_POS + b] > top ? p[RC_N_POS + b] : top;
        }
    }
    /* A power, in counts of 24 bits: below 100 there is no signal. A constant input gives up to 0.6 (the rounding), and it
     * is near the row of a slow swing long before the pass. White noise of 2000 counts gives 6e7. The comparison is also
     * false for "not a number". */
    out->ok = top > 100.0f && top < 1e30f;
    if (!out->ok) {
        return;
    }
    const float log_top = quick_log10(top), low = top * 0.0031622777f;        /* 10^LOG_MIN */
    float mean = 0.0f;
    for (size_t b = 0; b < RC_N_POS + RC_N_NEG; b++) {
        p[b] = p[b] > low ? quick_log10(p[b]) - log_top : LOG_MIN;
        mean += p[b];
    }
    mean /= (float)(RC_N_POS + RC_N_NEG);
    out->pp = 0.0f;
    memset(out->c, 0, sizeof(out->c));
    for (size_t b = 0; b < RC_N_POS + RC_N_NEG; b++) {
        const float x = p[b] - mean, *basis = rct_basis[b];
        out->pp += x * x;
        for (size_t r = 0; r < RC_RANK; r++) {
            out->c[r] += x * basis[r];
        }
    }
}

/* Step 6: adds the distances of the slice of the time t_ms (after the detection) to the cost of each hypothesis. */
static void compare(radar_curve_t *c, const radar_curve_slice_t *s, float t_ms, float weight)
{
    if (!s->ok) {
        return;
    }
    c->cost_none += weight * s->pp;
    const float outside = weight * RC_OUTSIDE * s->pp;
    const float *a = s->c;
    for (size_t v = 0; v < RC_N_SPEED; v++) {
        const size_t first = first_t0(v), end = end_t0(v);
        float x = ((RC_T0_MIN_MS + RC_T0_STEP_MS * (float)first - t_ms) * rct_scale[v] - RCT_TAU_MIN) / RCT_TAU_STEP + 0.5f;
        const float dx = RC_T0_STEP_MS * rct_scale[v] / RCT_TAU_STEP;
        float *cost = c->cost[v];
        for (size_t t = first; t < end; t++, x += dx) {
            if (!(x >= 0.0f && x < (float)RCT_N_TAU)) {
                cost[t] += outside;
                continue;
            }
            const float *m = rct_row[v][(size_t)x];
            const float d0 = a[0] * m[0] + a[1] * m[1] + a[2] * m[2] + a[3] * m[3] + a[4] * m[4];
            const float d1 = a[5] * m[5] + a[6] * m[6] + a[7] * m[7] + a[8] * m[8] + a[9] * m[9];
            cost[t] += weight * (s->pp - 2.0f * (d0 + d1) + m[RC_RANK]);
        }
    }
}

/* The minimum of a parabola through three values at -1, 0 and 1, with the smallest value at 0. */
static float vertex(float l, float m, float r)
{
    const float d = l - 2.0f * m + r;
    return d > 0.0f ? 0.5f * (l - r) / d : 0.0f;
}

/* Step 7 */
static void best(const radar_curve_t *c, radar_curve_est_t *est)
{
    size_t bv = 0, bt = first_t0(0);
    float low = c->cost[bv][bt];
    for (size_t v = 0; v < RC_N_SPEED; v++) {
        for (size_t t = first_t0(v), end = end_t0(v); t < end; t++) {
            if (c->cost[v][t] < low) {
                low = c->cost[v][t];
                bv = v;
                bt = t;
            }
        }
    }
    est->steps = c->steps;
    if (c->steps < RC_MIN_STEPS || !(c->cost_none > 0.0f)) {
        return;
    }
    est->score = 1.0f - low / c->cost_none;
    /* At the first or the last pass time, the real one is possibly outside the hypotheses. */
    if (bt == first_t0(bv) || bt == end_t0(bv) - 1 || !(est->score >= RC_MIN_SCORE)) {
        return;
    }
    const float *row = c->cost[bv];
    est->pass_ms = RC_T0_MIN_MS + RC_T0_STEP_MS * ((float)bt + vertex(row[bt - 1], row[bt], row[bt + 1]));
    /* The distance between two reference speeds is not always the same: the part of the step on the side of the vertex. A
     * neighbour that does not have this pass time gives no correction. */
    float mps = rct_speed[bv];
    if (bv > 0 && bv < RC_N_SPEED - 1 && bt < end_t0(bv + 1) && bt >= first_t0(bv - 1)) {
        const float d = vertex(c->cost[bv - 1][bt], low, c->cost[bv + 1][bt]);
        mps += d * (d < 0.0f ? mps - rct_speed[bv - 1] : rct_speed[bv + 1] - mps);
    }
    est->speed_mps = RC_SPEED_RATIO * mps;
    est->valid = isfinite(est->pass_ms) && isfinite(est->speed_mps);
}

bool radar_curve_block(radar_curve_t *c, const int32_t *q, const int32_t *i, float direction,
                       const int32_t *flash_us, size_t n_flash, radar_curve_est_t *est)
{
    *est = (radar_curve_est_t){ 0 };
    const int32_t *in[2] = { q, i };
    for (size_t ch = 0; ch < 2; ch++) {
        memmove(&c->raw[ch][0], &c->raw[ch][RADAR_BLOCK_FRAMES], NEW * sizeof(float));
        memmove(&c->dec[ch][0], &c->dec[ch][RC_OUT], RC_WINDOW * sizeof(float));
        for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
            c->raw[ch][NEW + k] = (float)in[ch][k];
        }
    }
    const bool again = repair_flashes(c, flash_us, n_flash);
    decimate(c, again ? -(int32_t)RC_OUT : 0);
    c->good_blocks += c->good_blocks < 3 ? 1 : 0;

    const bool negative = direction <= -0.5f;
    const bool ok = c->good_blocks >= 3 && (negative || direction >= 0.5f);
    for (size_t k = 1; k <= 2; k++) {
        radar_curve_slice_t *s = next_slice(c);
        s->ok = false;
        if (ok) {
            make_slice(c, k * STEP_OUT, negative, s);
        }
        if (c->on) {
            c->steps++;
            forget(c, RC_FORGET);
            compare(c, s, (float)c->steps * RC_STEP_MS - LAG_MS, 1.0f);
        }
    }
    if (!c->on) {
        return false;
    }
    /* The slices of the time before the detection: old[k] is 5 k ms before it. */
    for (size_t n = 0; n < RC_CATCH_UP / 2 && c->catch_up > 0; n++) {
        const uint32_t k = --c->catch_up;
        compare(c, &c->old[k], (float)k * -2.0f * RC_STEP_MS - LAG_MS,
                2.0f * powf(RC_FORGET, (float)(c->steps + 2 * k)));
    }
    best(c, est);
    const float t = (float)c->steps * RC_STEP_MS;
    if (t >= RC_END_MS || (est->valid && t >= est->pass_ms + RC_AFTER_PASS_MS)) {
        c->on = false;
    }
    return est->valid;
}

void radar_curve_start(radar_curve_t *c)
{
    memset(c->cost, 0, sizeof(c->cost));
    c->cost_none = 0.0f;
    c->steps = 0;
    for (size_t k = 0; k < RC_CATCH_UP; k++) {
        c->old[k].ok = false;
        if (c->n_hist >= 2 * k + 1) {
            c->old[k] = c->hist[(c->n_hist - 1 - 2 * k) % RC_HISTORY];
        }
    }
    c->catch_up = RC_CATCH_UP;
    c->on = true;
}

void radar_curve_stop(radar_curve_t *c)
{
    c->on = false;
}

bool radar_curve_running(const radar_curve_t *c)
{
    return c->on;
}
