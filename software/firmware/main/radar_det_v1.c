/*
 * FlopShot radar: detector v1 (issue #413). Pure code, no hardware access. See radar_det_v1.h.
 */
#include "radar_det_v1.h"
#include <math.h>
#include <string.h>

#define N        V1_FFT_N
#define K_MAX    (N / 2 - 1)                       /* the largest positive bin */
#define FLOOR_MIN (RADAR_FLOOR_MIN / (float)N)     /* floor limit of one bin for a silent input (all zeros) */
#define TWO_PI   6.28318530718f

typedef struct {
    /* tables, made in reset() */
    float tw_re[N / 2], tw_im[N / 2];              /* exp(-j 2 pi k / N) */
    float window[RADAR_BLOCK_FRAMES];
    float scale;                                   /* |X[k]|^2 x scale = P[k] */
    /* detector */
    float floor[N];                                /* F[k]; k > N / 2 are the negative frequencies */
    uint32_t n_floor;                              /* blocks in the floor, RADAR_FLOOR_BLOCKS maximum */
    uint32_t run;
    float peak_hz;                                 /* the peak of the last over-block, if run > 0 */
    /* work memory of one step: not on the stack of the task */
    float re[N], im[N];
} v1_t;

_Static_assert(sizeof(v1_t) <= RADAR_DET_STATE_MAX, "the state of v1 must fit in radar_det_state_t");
_Static_assert((N & (N - 1)) == 0 && N >= RADAR_BLOCK_FRAMES, "the FFT is radix-2 and holds one block");

static void v1_reset(radar_det_state_t *s)
{
    v1_t *d = (v1_t *)(void *)s;
    memset(d, 0, sizeof(*d));
    for (size_t k = 0; k < N / 2; k++) {
        float a = TWO_PI * (float)k / (float)N;
        d->tw_re[k] = cosf(a);
        d->tw_im[k] = -sinf(a);
    }
    float sum = 0.0f;
    for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
        d->window[k] = 0.5f - 0.5f * cosf(TWO_PI * ((float)k + 0.5f) / (float)RADAR_BLOCK_FRAMES);
        sum += d->window[k] * d->window[k];
    }
    d->scale = 1.0f / ((float)N * sum);
}

void radar_v1_fft(const radar_det_state_t *s, float *re, float *im)
{
    const v1_t *d = (const v1_t *)(const void *)s;
    /* bit-reversed sequence */
    for (size_t a = 1, b = 0; a < N; a++) {
        size_t bit = N >> 1;
        for (; (b & bit) != 0; bit >>= 1) {
            b ^= bit;
        }
        b ^= bit;
        if (a < b) {
            float t = re[a]; re[a] = re[b]; re[b] = t;
            t = im[a]; im[a] = im[b]; im[b] = t;
        }
    }
    /* radix-2 butterflies */
    for (size_t half = 1; half < N; half *= 2) {
        const size_t stride = N / (2 * half);
        for (size_t j = 0; j < half; j++) {
            const float wr = d->tw_re[j * stride], wi = d->tw_im[j * stride];
            for (size_t a = j; a < N; a += 2 * half) {
                const size_t b = a + half;
                const float xr = re[b] * wr - im[b] * wi;
                const float xi = re[b] * wi + im[b] * wr;
                re[b] = re[a] - xr;
                im[b] = im[a] - xi;
                re[a] += xr;
                im[a] += xi;
            }
        }
    }
}

/* Steps 1 and 2: the power of each bin goes into d->re. */
static void spectrum(radar_det_state_t *s, const int32_t *q, const int32_t *i, size_t n)
{
    v1_t *d = (v1_t *)(void *)s;
    if (n > RADAR_BLOCK_FRAMES) {
        n = RADAR_BLOCK_FRAMES;   /* only a test gives another n */
    }
    /* 64-bit sums: 240 x 2^23 cannot overflow. */
    int64_t sq = 0, si = 0;
    for (size_t k = 0; k < n; k++) {
        sq += q[k];
        si += i[k];
    }
    const float mq = n > 0 ? (float)sq / (float)n : 0.0f;
    const float mi = n > 0 ? (float)si / (float)n : 0.0f;
    const float fs = 1.0f / 8388608.0f;
    for (size_t k = 0; k < N; k++) {
        const float w = k < n ? d->window[k] * fs : 0.0f;
        d->re[k] = k < n ? ((float)q[k] - mq) * w : 0.0f;
        d->im[k] = k < n ? ((float)i[k] - mi) * w : 0.0f;
    }
    radar_v1_fft(s, d->re, d->im);
    for (size_t k = 0; k < N; k++) {
        d->re[k] = (d->re[k] * d->re[k] + d->im[k] * d->im[k]) * d->scale;
    }
}

const float *radar_v1_power(const radar_det_state_t *s)
{
    return ((const v1_t *)(const void *)s)->re;
}

const float *radar_v1_floor(const radar_det_state_t *s)
{
    return ((const v1_t *)(const void *)s)->floor;
}

/* The band on one side of the spectrum. */
typedef struct {
    float power;     /* sum of P */
    float value;     /* sum of P / sum of F */
    float peak_hz;   /* the frequency of the bin with the largest P - F, with its sign */
} side_t;

static side_t side(const v1_t *d, bool negative, size_t lo, size_t hi)
{
    side_t r = { 0.0f, 0.0f, 0.0f };
    float floor = 0.0f, best = 0.0f;
    for (size_t k = lo; k <= hi; k++) {
        const size_t b = negative ? N - k : k;
        const float over = d->re[b] - d->floor[b];
        r.power += d->re[b];
        floor += d->floor[b];
        if (k == lo || over > best) {
            best = over;
            r.peak_hz = (negative ? -V1_BIN_HZ : V1_BIN_HZ) * (float)k;
        }
    }
    r.value = floor > 0.0f ? r.power / floor : 0.0f;
    return r;
}

/* The bins with a centre from min_hz to max_hz. false: there are none (also if a value is not a number). */
static bool band(float min_hz, float max_hz, size_t *lo, size_t *hi)
{
    if (!(min_hz <= max_hz) || !(max_hz >= V1_BIN_HZ) || !(min_hz <= (float)K_MAX * V1_BIN_HZ)) {
        return false;
    }
    *lo = min_hz > V1_BIN_HZ ? (size_t)ceilf(min_hz / V1_BIN_HZ) : 1;
    *hi = max_hz < (float)K_MAX * V1_BIN_HZ ? (size_t)(max_hz / V1_BIN_HZ) : K_MAX;
    return *lo <= *hi;
}

static void v1_step(radar_det_state_t *s, const int32_t *q, const int32_t *i, size_t n,
                    const radar_det_params_t *p, bool blanked, radar_det_result_t *out)
{
    v1_t *d = (v1_t *)(void *)s;
    out->detected = false;
    out->value = 0.0f;
    out->freq_hz = 0.0f;
    out->aux = 0.0f;
    if (blanked) {
        d->run = 0;
        return;
    }
    spectrum(s, q, i, n);

    bool over = false;         /* step 5 */
    bool loud = false;         /* one of the two sides is over the threshold: slow floor */
    size_t lo = 0, hi = 0;
    if (d->n_floor >= V1_WARMUP && !isnan(p->extra[V1_DIRECTION]) &&
        band(p->extra[V1_MIN_HZ], p->extra[V1_MAX_HZ], &lo, &hi)) {
        const float direction = p->extra[V1_DIRECTION];
        const side_t pos = side(d, false, lo, hi), neg = side(d, true, lo, hi);
        const bool both = fabsf(direction) < 0.5f;
        const bool use_neg = both ? neg.value > pos.value : direction < 0.0f;
        const side_t *a = use_neg ? &neg : &pos, *r = use_neg ? &pos : &neg;
        loud = pos.value > p->threshold || neg.value > p->threshold;
        over = a->value > p->threshold && (both || a->power > p->extra[V1_DIR_RATIO] * r->power);
        out->value = a->value;
        out->freq_hz = a->peak_hz;
        out->aux = 10.0f * log10f((a->power + FLOOR_MIN) / (r->power + FLOOR_MIN));
    }

    /* Step 3 */
    float weight = 1.0f / (float)RADAR_FLOOR_SLOW;
    if (!loud) {
        if (d->n_floor < RADAR_FLOOR_BLOCKS) {
            d->n_floor++;
        }
        weight = 1.0f / (float)d->n_floor;
    }
    for (size_t k = 0; k < N; k++) {
        d->floor[k] += (d->re[k] - d->floor[k]) * weight;
        if (d->floor[k] < FLOOR_MIN) {
            d->floor[k] = FLOOR_MIN;
        }
    }

    /* Steps 6 and 7 */
    if (!over) {
        d->run = 0;
        return;
    }
    const float track = p->extra[V1_TRACK_HZ];
    if (d->run > 0 && track > 0.0f && fabsf(out->freq_hz - d->peak_hz) > track) {
        d->run = 0;
    }
    d->peak_hz = out->freq_hz;
    d->run++;
    if (p->blocks > 0 && d->run >= p->blocks) {
        d->run = 0;
        out->detected = true;
    }
}

static const radar_det_extra_t s_extra[] = {
    [V1_MIN_HZ] = { "min_hz", "Hz", "low limit of the band: 161 Hz is 1 m/s along the line of sight",
                    1500.0f, 200.0f, 5000.0f },
    [V1_MAX_HZ] = { "max_hz", "Hz", "high limit of the band", 10000.0f, 1000.0f, 23800.0f },
    [V1_DIR_RATIO] = { "dir_ratio", "", "the approaching band must have more than this x the receding power",
                       2.0f, 0.0f, 100.0f },
    [V1_DIRECTION] = { "direction", "", "sign of an approaching reflector: 0.5 or more: positive; -0.5 or less: "
                       "negative; between them: the two sides with no comparison",
                       /* the sign of the model data; the firmware setting radar_direction has -1 */
                       1.0f, -1.0f, 1.0f },
    [V1_TRACK_HZ] = { "track_hz", "Hz", "largest step of the peak between two over-blocks; 0 = off",
                      0.0f, 0.0f, 10000.0f },
};
_Static_assert(sizeof(s_extra) / sizeof(s_extra[0]) == V1_N_EXTRA && V1_N_EXTRA <= RADAR_DET_EXTRA,
               "the extra parameters of v1");

const radar_detector_t radar_detector_v1 = {
    .name = "v1",
    .aux_name = "direction ratio (dB)",
    .state_size = sizeof(v1_t),
    .n_extra = V1_N_EXTRA,
    .extra = s_extra,
    .threshold_def = 6.0f,
    .blocks_def = 3,
    .warmup_blocks = V1_WARMUP,
    .reset = v1_reset,
    .step = v1_step,
};
