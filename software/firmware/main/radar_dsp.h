/*
 * FlopShot radar: block mathematics. Pure code: no hardware access, no allocation, no lock.
 *
 * DETECTION v0 IS A PLACEHOLDER. Since 0.11.0 it is not the default: the setting radar_detector 0 selects it. It
 * finds "more signal power than usual", not a club. It does not separate a
 * swing from other movement (critical-path.md, section 6: 20 of 20 non-swing movements must give no detection).
 * With the first real swing it detected 1.2 s before the impact (issue #413). Detector v1 is in radar_det_v1.h. The
 * threshold and the block count are FIRST VALUES.
 *
 * Method v0, per 5 ms block:
 *  1. Remove DC: subtract the mean of the block from each channel.
 *  2. Power: mean of (Q^2 + I^2), samples scaled to full scale = 1.0.
 *  3. Noise floor: slow mean of the power (time constant RADAR_FLOOR_BLOCKS blocks; much slower while above
 *     the threshold, so that a swing does not raise the floor).
 *  4. A block is "over" if power > threshold x floor. 'blocks' consecutive over-blocks give one detection.
 *  5. A blanked block (flash, start-up) does not change the floor and resets the count.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define RADAR_FS_HZ            48000
#define RADAR_BLOCK_FRAMES     240        /* 5 ms at 48 kHz */
#define RADAR_BLOCK_US         5000
#define RADAR_FILTER_DELAY_US  363        /* PCM1808 digital filter delay (hardware-interface.md, section 6) */
#define RADAR_FLOOR_BLOCKS     200        /* 1 s: first value */
#define RADAR_FLOOR_SLOW       2000       /* 10 s while over the threshold: first value */
#define RADAR_FLOOR_MIN        1e-12f     /* floor limit for a silent input (all zeros) */

typedef struct {
    float floor;
    bool floor_valid;
    uint32_t run;
} radar_det_t;

typedef struct {
    float rms_q;    /* after DC removal, full scale = 1.0 */
    float rms_i;
    float power;    /* mean of Q^2 + I^2 */
} radar_block_stats_t;

/* A 24-bit sample from a 32-bit I2S slot (the PCM1808 data is in the upper 24 bits). */
static inline int32_t radar_s24_from_slot(uint32_t word)
{
    return ((int32_t)word) >> 8;
}

/* Time of sample n with the time model t = offset_us + n x 125 / 6 (48 kHz). */
static inline int64_t radar_sample_offset_us(uint64_t n)
{
    return (int64_t)((n * 125u) / 6u);
}

void radar_det_reset(radar_det_t *d);
void radar_block_stats(const int32_t *q, const int32_t *i, size_t n, radar_block_stats_t *out);
/* Returns true for a detection (then the count starts again). */
bool radar_det_step(radar_det_t *d, float power, float threshold, uint32_t blocks, bool blanked);
/*
 * 0.4.0, controller-link.md section 7.5: the detector value of a block, power / noise floor. This is the value
 * that radar_det_step() compares with the threshold. Call it BEFORE radar_det_step() for the same block (the step
 * changes the floor). Returns 0 before the floor exists (the first block after a reset).
 */
float radar_det_value(const radar_det_t *d, float power);
