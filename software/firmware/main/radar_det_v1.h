/*
 * FlopShot radar: detector v1, a candidate (issue #413). Pure code: no hardware access, no allocation, no lock.
 *
 * THE FIRMWARE DOES NOT USE v1. v0 stays the default. The defaults of v1 are FIRST VALUES from the model data of
 * the radar bench (software/docs/radar-detector-bench.md). They are not from real swings.
 *
 * v1 finds a fast reflector that comes nearer to the radar. It does not know the time to the impact.
 *
 * Method v1, per 5 ms block (240 frames of z = Q + jI, full scale = 1.0):
 *  1. Remove DC: subtract the mean of the block from each channel. Multiply by a Hann window.
 *  2. A 256-point FFT (240 frames and 16 zeros). One bin is 187.5 Hz (approximately 1.2 m/s). P[k] is the power of
 *     bin k, with a scale that makes the sum of all P[k] the mean power of the block.
 *  3. Noise floor F[k] for each bin: a slow mean of P[k] (time constant 1 s; 10 s while the band is over the
 *     threshold, so that a swing does not raise the floor). The first V1_WARMUP blocks after reset() only make the
 *     floor (a mean of all blocks up to then).
 *  4. The band has the bins with a centre from min_hz to max_hz, on the approaching side. The same bins of the
 *     negative frequencies are the receding side.
 *     value = (sum of P in the band) / (sum of F in the band).
 *  5. A block is "over" if value > threshold and the band has more power than dir_ratio x the receding side.
 *     With the parameter direction = 0 the side with the larger value counts, and there is no comparison.
 *  6. 'blocks' consecutive over-blocks give one detection. Then the count starts again.
 *  7. Track rule (off by default): if track_hz > 0, the peak frequency of an over-block must be track_hz or less
 *     from the peak of the over-block before it. If it is not, the count starts again with this block as number 1.
 *  8. A blanked block changes no floor and resets the count.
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
