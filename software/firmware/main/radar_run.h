/*
 * FlopShot radar: the detector that runs in the reader task, selected by the settings (0.11.0, issue #413). Pure
 * code: no hardware access, no allocation, no lock.
 *
 * Ownership: the reader task of radar.c owns radar_run_t (the detector and its state). The other tasks change only a
 * radar_run_cfg_t, which radar.c protects with its spinlock. The reader takes a copy of it for each block.
 * radar_run_prepare() compares the copy with the values of the block before: a different detector or a different
 * parameter of the detector starts the detector again, before the step of that block. Thus no other task writes the
 * state, and no block uses the state of one detector with the parameters of another.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "radar_curve.h"
#include "radar_detector.h"
#include "radar_speed.h"
#include "settings.h"

/* What the settings select: the index in the detector list (0: v0, 1: v1) and the parameters. */
typedef struct {
    uint32_t detector;
    radar_det_params_t p;
    bool speed;                    /* 0.13.0: club_auto 1 with detector v1: measure the club speed after a detection. A
                                      change does not start the detector again. */
    bool curve;                    /* 0.14.0: club_auto 2 with detector v1: the curve fit (radar_curve.h). As speed, a
                                      change does not start the detector again. */
} radar_run_cfg_t;

typedef struct {
    const radar_detector_t *det;   /* NULL: the next radar_run_prepare() starts the detector */
    radar_run_cfg_t cfg;           /* of the last block */
    radar_det_state_t state;
} radar_run_t;

/*
 * 0.13.0 (issue #286): one measurement of the club speed (radar_speed.h) with the blocks of the reader task. The reader
 * task owns it. It starts at the detection that starts a shot: the detector is then not armed until the shot ends, so
 * the later detections of the same swing start no new measurement.
 */
typedef struct {
    bool on;
    radar_speed_params_t p;
    radar_speed_t s;
} radar_measure_t;

/*
 * 0.14.0 (issue #546): the curve fit with the blocks of the reader task. The reader task owns it. With 'curve' false it
 * does no work. With 'curve' true it gets EACH block, also before a detection and also the blocks that are blanked for the
 * detector, so that a detection starts the comparison with the last 30 ms.
 */
typedef struct {
    bool fed;                      /* the block before this one came here */
    radar_curve_t c;
} radar_predict_t;

/* The time of the steps. The blanked blocks are not in it: a detector does almost no work for them. */
typedef struct {
    uint32_t steps;
    uint32_t max_us;
    uint64_t sum_us;
} radar_step_time_t;

/* The configuration of the settings: radar_detector, radar_threshold, radar_blocks and the parameters of v1. */
void radar_run_config(const settings_t *s, radar_run_cfg_t *c);

/* The next radar_run_prepare() starts the detector again. */
void radar_run_reset(radar_run_t *r);

/*
 * Before each step. Starts the detector if it has not started or if the detector or one of its extra parameters
 * changed; then returns true. A change of the threshold or of the block count applies with no start. An index that is
 * not in the list selects v0.
 */
bool radar_run_prepare(radar_run_t *r, const radar_run_cfg_t *c);

/* One block, with the configuration of the last radar_run_prepare(). */
void radar_run_step(radar_run_t *r, const int32_t *q, const int32_t *i, size_t n, bool blanked,
                    radar_det_result_t *out);

/* At the detection, after radar_run_step() of its block. Return: true if a measurement runs now (radar_run_cfg_t.speed). */
bool radar_measure_start(radar_measure_t *m, const radar_run_cfg_t *c);

/*
 * After radar_run_step() of each block, before radar_measure_start(). started: radar_run_prepare() started the detector
 * before this block: the measurement ends with no value, because the noise floor is not ready. lost: the blocks that
 * the reader task did not get immediately before this one: they take their time in the window and do not count.
 * Return: true if the measurement ended with this block. *mps is then the speed, or 0 if there is no value.
 */
bool radar_measure_block(radar_measure_t *m, const radar_run_t *r, bool started, uint32_t lost, bool blanked,
                         float *mps);

/* Slow (some milliseconds): one time, before the reader task starts. */
void radar_predict_init(radar_predict_t *p);
/*
 * Each block, before radar_predict_start(). started: radar_run_prepare() started the detector before this block: the
 * samples and the comparison start again. lost: the blocks that the reader task did not get immediately before this one.
 * flash_us: the starts of the flashes from the start of the block before to the end of this block (radar_curve_block()).
 * Return: true if there is a new estimate.
 */
bool radar_predict_block(radar_predict_t *p, const radar_run_cfg_t *c, bool started, uint32_t lost, const int32_t *q,
                         const int32_t *i, const int32_t *flash_us, size_t n_flash, radar_curve_est_t *est);
/* The last block completed the detection that starts a shot. No effect with 'curve' false. */
void radar_predict_start(radar_predict_t *p, const radar_run_cfg_t *c);

void radar_step_time_add(radar_step_time_t *t, int64_t us);
/* The mean time of one step in microseconds, rounded; 0 if there was no step. */
uint32_t radar_step_time_mean(const radar_step_time_t *t);
