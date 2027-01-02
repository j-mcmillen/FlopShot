/*
 * FlopShot radar: the time of the pass, predicted from the radar curve of the swing (issue #546).
 * Pure code: no hardware access, no allocation, no lock. Design: software/docs/radar-impact-prediction.md, section 2.
 * The replay and the results: software/docs/radar-detector-bench.md, section 11.
 *
 * Firmware 0.14.0 used it with 13 reference speeds (from 7 m/s) for 14 swings on 30 December 2026. NO SHOT USED THE PRESENT
 * VALUES ON HARDWARE, and the step time with 16 reference speeds is an estimate (radar-detector-bench.md, section 11.4). All
 * values are FIRST VALUES from 71 swings of one person, with one club, in one room. Only 7 of them are slow chips.
 *
 * The radar speed of the club increases, decreases to zero when the club passes the radar, and changes its sign. The
 * time of the zero is the PASS TIME. This code compares the last 10 ms spectra with the mean curve of recorded swings
 * (radar_curve_table.h) and gives the pass time before it occurs.
 *
 * Method, for each block of 240 frames (5 ms):
 *  1. Repair: the samples from RC_REPAIR_BEFORE_US before to RC_REPAIR_AFTER_US after the start of each flash become
 *     a straight line. If the line ends after the block, the samples are a constant until the next block comes. Then
 *     the line is made, and the parts of the block before that used the constant are calculated again.
 *  2. A low-pass filter (RC_TAPS) and one of 4 samples: 12 kHz.
 *  3. Two steps, at the middle and at the end of the block. Window: 120 samples of 12 kHz (10 ms), Hann, mean removed.
 *     The window ends 18 samples of 48 kHz (0.375 ms) before the end of the step, because of the filter.
 *  4. The power of 72 bands: +/-(1.75 + k x 0.75) m/s, from -25.75 to +30.25 m/s; positive is approaching. The slice
 *     is log10(power / largest power), limited to -2.5 to 0, with its mean removed.
 *  5. The slice becomes RCT_RANK numbers (rct_basis). The numbers and the sum of the squares of the slice are
 *     sufficient for its squared distance to each row of the model, which the table has in the same form.
 *  6. Hypotheses: pass time (RC_T0_MIN_MS to RC_T0_MAX_MS after the detection, in steps of 2 ms) x reference speed
 *     (rct_speed: 4 to 34 m/s). The row of the model is (pass time - time of the step) x (speed / 12)^1.25: a slow
 *     swing is longer. Above 16 m/s the scale goes on in proportion to the speed: NO RECORDED SWING IS THAT FAST, and
 *     these rows are a model (the recorded swings, played faster). Each step multiplies the cost of each hypothesis by
 *     RC_FORGET and adds the squared distance. A time out of the table costs RC_OUTSIDE x the sum of the squares of the
 *     slice.
 *  7. The smallest cost, with a parabola through its neighbours, gives the pass time and the speed.
 *
 * The slices of the last 30 ms are always kept. A detection starts the comparison with 6 of them (each second one, with
 * the weight 2), three in each of the next two blocks, so that no block has too much work.
 *
 * After missing samples (radar_curve_lost()) there are no slices until the window has no missing sample (12.5 ms or
 * less). The time continues, and the hypotheses keep their cost.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "radar_dsp.h"

#define RC_REPAIR_BEFORE_US   50
#define RC_REPAIR_AFTER_US    350
#define RC_FLASHES_MAX        24          /* starts of flashes for one block: 10 ms with the shortest period */
#define RC_TAPS               40
#define RC_DECIM              4
#define RC_WINDOW             120         /* samples of 12 kHz */
#define RC_STEP_MS            2.5f
#define RC_T0_MIN_MS          9.0f
#define RC_T0_STEP_MS         2.0f
#define RC_N_T0               76
#define RC_T0_MAX_MS          (RC_T0_MIN_MS + RC_T0_STEP_MS * (RC_N_T0 - 1))    /* 159 ms */
/* 0.16.0 (issue #690): the pass times of a reference speed are a part of the RC_N_T0. A slow swing has no pass before
 * 25 ms, and a fast swing none after 99 ms. Reference speed x pass time is RC_PASS_MIN_MM or more: the recorded swings have
 * 439 mm or more, and without this limit a slow chip got its first estimate 100 ms too early (6 m/s, a pass after 29 ms).
 * This also keeps the work small: fewer than 1300 hypotheses in place of 22 x 76. */
#define RC_PASS_MIN_MM        300
#define RC_SLOW_MAX_MPS       16.5f       /* above it: a fast reference speed */
#define RC_SLOW_FIRST         8           /* 25 ms */
#define RC_FAST_LAST          45          /* 99 ms */
#define RC_FORGET             0.9f
#define RC_OUTSIDE            1.3f
#define RC_MIN_STEPS          4           /* no estimate before 10 ms after the detection */
#define RC_AFTER_PASS_MS      10.0f       /* the comparison ends this time after the estimate of the pass */
#define RC_END_MS             170.0f      /* and always at this time after the detection */
#define RC_MIN_SCORE          0.45f       /* below it: no estimate */
#define RC_SPEED_RATIO_PCT    92          /* radar_speed_get() / reference speed, in %: the median of the recorded shots */
#define RC_SPEED_RATIO        ((float)RC_SPEED_RATIO_PCT / 100.0f)
#define RC_SPEED_MIN_MPS      4           /* the lowest reference speed, m/s. radar_curve.c compares it with the table */
#define RC_SPEED_MAX_MPS      34          /* the highest one (0.15.1: 19) */
/* The lowest speed of a valid estimate, in cm/s (3.68 m/s). club_logic.h uses it for the limit of mic_wait_ms. */
#define RC_EST_MIN_CMPS       (RC_SPEED_RATIO_PCT * RC_SPEED_MIN_MPS)

/* The sizes of the table. radar_curve.c compares them with radar_curve_table.h. */
#define RC_N_POS              39
#define RC_N_NEG              33
#define RC_N_SPEED            22
#define RC_RANK               10

#define RC_OUT                (RADAR_BLOCK_FRAMES / RC_DECIM)                   /* 60 samples of 12 kHz in a block */
#define RC_RAW                (2 * RADAR_BLOCK_FRAMES + RC_TAPS - RC_DECIM)     /* 516 */
#define RC_HISTORY            12          /* slices: 30 ms */
#define RC_CATCH_UP           6           /* slices of the history that the comparison uses */

typedef struct {
    bool valid;
    float pass_ms;      /* pass time after the END of the block that completes the detection */
    float speed_mps;    /* radar speed of the club, in the scale of radar_speed_get() */
    float score;        /* 1 - (cost of the best hypothesis / cost of a model with no signal): 1 is a perfect fit, 0 or
                           less is no similarity. Recorded swings have 0.6 to 0.8. */
    uint32_t steps;     /* steps since the detection */
} radar_curve_est_t;

typedef struct {
    bool ok;            /* false: no slice (missing samples, or no signal) */
    float c[RC_RANK];
    float pp;           /* the sum of the squares of the slice */
} radar_curve_slice_t;

/* The state. The caller owns it (approximately 31 KB). */
typedef struct {
    /* tables of radar_curve_init() */
    float cos_w[RC_N_POS][RC_WINDOW / 2];                  /* cosine and sine x Hann, from the centre of the window */
    float sin_w[RC_N_POS][RC_WINDOW / 2];
    float gain[RC_N_POS];                                  /* 1 / (power response of the low-pass filter) */
    float tap[RC_TAPS / 2];
    /* samples: [0] Q, [1] I */
    float raw[2][RC_RAW];                                  /* the end of the block before the last, the last, this one */
    float dec[2][RC_WINDOW + RC_OUT];
    uint32_t good_blocks;                                  /* blocks since the last missing sample, 3 at most */
    /* slices */
    radar_curve_slice_t hist[RC_HISTORY];                  /* ring */
    uint32_t n_hist;                                       /* slices since the reset (index of the next one) */
    /* the comparison */
    bool on;
    uint32_t steps;                                        /* since the detection */
    uint32_t catch_up;                                     /* slices of the history that are not in the cost yet */
    radar_curve_slice_t old[RC_CATCH_UP];
    float cost[RC_N_SPEED][RC_N_T0];
    float cost_none;
    /* work memory of one step: not on the stack of the task */
    float work[RC_N_POS + RC_N_NEG];
    float sum[2][RC_WINDOW / 2], dif[2][RC_WINDOW / 2];
} radar_curve_t;

/* Makes the tables and clears the state. Slow (some milliseconds): call it one time, before the reader task starts. */
void radar_curve_init(radar_curve_t *c);

/* No samples and no comparison: after a restart of the clocks, or if the blocks before did not come here. */
void radar_curve_reset(radar_curve_t *c);

/* n blocks are missing before the next radar_curve_block(). */
void radar_curve_lost(radar_curve_t *c, uint32_t n);

/*
 * The next block of RADAR_BLOCK_FRAMES frames, also a block that is blanked for the detector.
 * direction: the setting radar_direction: -0.5 or less: an approaching reflector gives a negative frequency of Q + jI;
 *   0.5 or more: a positive one. Another value (also one that is not a number): no estimate.
 * flash_us: the starts of the flashes, microseconds from the start of this block, in increasing sequence; also those of
 *   the block before (negative values), as they are known now. At most RC_FLASHES_MAX.
 * Return: true if there is a new valid estimate, in *est. If false, est->valid is false.
 */
bool radar_curve_block(radar_curve_t *c, const int32_t *q, const int32_t *i, float direction,
                       const int32_t *flash_us, size_t n_flash, radar_curve_est_t *est);

/* The last block completed the detection that starts a shot: starts the comparison. Quick. Later detections of the same
 * swing must not call it. */
void radar_curve_start(radar_curve_t *c);
void radar_curve_stop(radar_curve_t *c);
/* True from radar_curve_start() to the end of the comparison. */
bool radar_curve_running(const radar_curve_t *c);
