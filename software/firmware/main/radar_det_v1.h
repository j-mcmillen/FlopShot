/*
 * FlopShot radar: detector v1 (issue #413). Pure code: no hardware access, no allocation, no lock.
 *
 * The firmware uses v1 since 0.11.0 (setting radar_detector, default 1). The defaults of v1 are FIRST VALUES from the
 * model data of the radar bench (software/docs/radar-detector-bench.md, section 8.4 has the first real swings).
 * THE DEFAULT OF direction IS DIFFERENT IN THE FIRMWARE. The descriptor has 1, the sign of the model data. The
 * setting radar_direction has -1: on the rev N board a club that comes nearer gives a negative frequency of Q + jI.
 *
 * v1 finds a fast reflector that comes nearer to the radar. It does not know the time to the impact.
 *
 * Method v1, per 5 ms block (240 frames of z = Q + jI, full scale = 1.0):
 *  1. Remove DC: subtract the mean of the block from each channel. Multiply by a Hann window.
 *  2. A 256-point FFT (240 frames and 16 zeros). One bin is 187.5 Hz (approximately 1.2 m/s). P[k] is the power of
 *     bin k, with a scale that makes the sum of all P[k] the mean power of the block.
 *  3. Noise floor F[k] for each bin: a slow mean of P[k] (time constant 1 s). The time constant is 10 s for all
 *     bins while the value (step 4) of one of the two sides, approaching or receding, is over the threshold, so
 *     that a swing does not raise the floor. The first V1_WARMUP blocks after reset() only make the floor (a mean
 *     of all blocks up to then).
 *  4. The band has the bins with a centre from min_hz to max_hz, on the approaching side. The same bins of the
 *     negative frequencies are the receding side.
 *     value = (sum of P in the band) / (sum of F in the band).
 *  5. A block is "over" if value > threshold and the band has more power than dir_ratio x the receding side.
 *     The parameter direction gives the approaching side: 0.5 or more: the positive frequencies; -0.5 or less:
 *     the negative frequencies. With a value between them (0), the side with the larger value counts, and there is
 *     no comparison.
 *  6. 'blocks' consecutive over-blocks give one detection. Then the count starts again.
 *  7. Track rule (off by default): if track_hz > 0, the peak frequency of an over-block must be track_hz or less
 *     from the peak of the over-block before it. If it is not, the count starts again with this block as number 1.
 *  8. A blanked block changes no floor and resets the count. It is not one of the V1_WARMUP blocks.
 *
 * A property of step 3: the V1_WARMUP blocks go into the floor with no check of their power. A strong movement in
 * the first 100 ms after a reset thus makes v1 insensitive for some seconds. The review of issue #413 measured it
 * with a tone of 4000 Hz in the warm-up, then noise, then a tone of 5000 counts: after 20 000 counts in the warm-up
 * the value was 0.07 at 0 s, 1.84 at 2 s and 11.7 at 4 s (the first detection at 4 s); after 50 000 counts the
 * first detection was at 6 s; after 2000 counts at 1 s.
 */
#pragma once
#include "radar_detector.h"

#define V1_FFT_N      256
#define V1_BIN_HZ     ((float)RADAR_FS_HZ / (float)V1_FFT_N)   /* 187.5 Hz */
#define V1_WARMUP     20      /* 100 ms: blocks after reset() that only make the floor (first value) */

/* The index of each extra parameter in radar_det_params_t.extra. */
enum { V1_MIN_HZ, V1_MAX_HZ, V1_DIR_RATIO, V1_DIRECTION, V1_TRACK_HZ, V1_N_EXTRA };

extern const radar_detector_t radar_detector_v1;

/* Step 2, also for the tests: the FFT of re + j im, in place, with the forward sign exp(-j 2 pi k n / 256).
 * The state gives the tables; reset() makes them. */
void radar_v1_fft(const radar_det_state_t *s, float *re, float *im);

/* The power P[k] of each of the V1_FFT_N bins (step 2) of the last block that was not blanked, all 0 after reset().
 * Bin k is k x V1_BIN_HZ; the bins above V1_FFT_N / 2 are the negative frequencies (k - V1_FFT_N) x V1_BIN_HZ. The
 * pointer is into the state: read it in the task that calls step(), before the next step. A blanked block does not
 * change it: the caller knows from its own 'blanked' that the values are old. */
const float *radar_v1_power(const radar_det_state_t *s);

/* 0.13.0: the noise floor F[k] of each of the V1_FFT_N bins (step 3) after the last block, all 0 after reset(). The same
 * sequence of the bins and the same rules as radar_v1_power(). A blanked block does not change it. */
const float *radar_v1_floor(const radar_det_state_t *s);
