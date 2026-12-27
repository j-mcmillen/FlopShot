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
#include "radar_detector.h"
#include "settings.h"

/* What the settings select: the index in the detector list (0: v0, 1: v1) and the parameters. */
typedef struct {
    uint32_t detector;
    radar_det_params_t p;
} radar_run_cfg_t;

typedef struct {
    const radar_detector_t *det;   /* NULL: the next radar_run_prepare() starts the detector */
    radar_run_cfg_t cfg;           /* of the last block */
    radar_det_state_t state;
} radar_run_t;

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

void radar_step_time_add(radar_step_time_t *t, int64_t us);
/* The mean time of one step in microseconds, rounded; 0 if there was no step. */
uint32_t radar_step_time_mean(const radar_step_time_t *t);
