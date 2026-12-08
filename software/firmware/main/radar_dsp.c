/*
 * FlopShot radar: block mathematics. Pure code, no hardware access. See radar_dsp.h.
 * DETECTION v0 IS A PLACEHOLDER.
 */
#include "radar_dsp.h"
#include <math.h>

void radar_det_reset(radar_det_t *d)
{
    d->floor = RADAR_FLOOR_MIN;
    d->floor_valid = false;
    d->run = 0;
}

void radar_block_stats(const int32_t *q, const int32_t *i, size_t n, radar_block_stats_t *out)
{
    out->rms_q = 0.0f;
    out->rms_i = 0.0f;
    out->power = 0.0f;
    if (n == 0) {
        return;
    }
    /* Step 1: DC of this block. 64-bit sums: 240 x 2^23 cannot overflow. */
    int64_t sq = 0, si = 0;
    for (size_t k = 0; k < n; k++) {
        sq += q[k];
        si += i[k];
    }
    float mq = (float)sq / (float)n;
    float mi = (float)si / (float)n;
    /* Step 2: power after DC removal, full scale = 1.0. */
    const float scale = 1.0f / 8388608.0f;
    float pq = 0.0f, pi = 0.0f;
    for (size_t k = 0; k < n; k++) {
        float a = ((float)q[k] - mq) * scale;
        float b = ((float)i[k] - mi) * scale;
        pq += a * a;
        pi += b * b;
    }
    pq /= (float)n;
    pi /= (float)n;
    out->rms_q = sqrtf(pq);
    out->rms_i = sqrtf(pi);
    out->power = pq + pi;
}

bool radar_det_step(radar_det_t *d, float power, float threshold, uint32_t blocks, bool blanked)
{
    if (blanked) {
        d->run = 0;
        return false;
    }
    if (!d->floor_valid) {
        d->floor = power > RADAR_FLOOR_MIN ? power : RADAR_FLOOR_MIN;
        d->floor_valid = true;
        return false;
    }
    bool over = power > threshold * d->floor;
    /* Step 3: the floor follows slowly; much more slowly while over the threshold. */
    d->floor += (power - d->floor) / (over ? (float)RADAR_FLOOR_SLOW : (float)RADAR_FLOOR_BLOCKS);
    if (d->floor < RADAR_FLOOR_MIN) {
        d->floor = RADAR_FLOOR_MIN;
    }
    /* Step 4 */
    d->run = over ? d->run + 1 : 0;
    if (blocks > 0 && d->run >= blocks) {
        d->run = 0;
        return true;
    }
    return false;
}

float radar_det_value(const radar_det_t *d, float power)
{
    if (!d->floor_valid || !(d->floor > 0.0f)) {
        return 0.0f;
    }
    return power / d->floor;
}
