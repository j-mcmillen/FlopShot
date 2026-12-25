/*
 * FlopShot radar: the list of the club detectors, and detection v0 behind the detector interface
 * (radar_detector.h, issue #413). Pure code, no hardware access.
 */
#include "radar_detector.h"
#include "radar_det_v1.h"
#include <string.h>

_Static_assert(sizeof(radar_det_t) <= RADAR_DET_STATE_MAX, "the state of v0 must fit in radar_det_state_t");

static void v0_reset(radar_det_state_t *s)
{
    radar_det_reset((radar_det_t *)(void *)s);
}

static void v0_step(radar_det_state_t *s, const int32_t *q, const int32_t *i, size_t n,
                    const radar_det_params_t *p, bool blanked, radar_det_result_t *out)
{
    radar_det_t *d = (radar_det_t *)(void *)s;
    radar_block_stats_t bs;
    radar_block_stats(q, i, n, &bs);
    /* The value before the step, because the step changes the floor (radar.c has the same sequence). For a blanked
     * block the value is 0, as radar_detector.h specifies. This is different from radar.c, which stores the real
     * value of a blanked block. The detections are the same. */
    out->value = blanked ? 0.0f : radar_det_value(d, bs.power);
    out->freq_hz = 0.0f;
    out->aux = 0.0f;
    out->detected = radar_det_step(d, bs.power, p->threshold, p->blocks, blanked);
}

const radar_detector_t radar_detector_v0 = {
    .name = "v0",
    .aux_name = "",
    .state_size = sizeof(radar_det_t),
    .n_extra = 0,
    .extra = NULL,
    .threshold_def = 6.0f,   /* the defaults of the settings radar_threshold and radar_blocks */
    .blocks_def = 3,
    .warmup_blocks = 1,      /* the first block sets the floor */
    .reset = v0_reset,
    .step = v0_step,
};

/* The list. A new detector gets one line here. */
static const radar_detector_t *const s_detectors[] = {
    &radar_detector_v0,
    &radar_detector_v1,
};

void radar_detector_defaults(const radar_detector_t *det, radar_det_params_t *p)
{
    p->threshold = det->threshold_def;
    p->blocks = det->blocks_def;
    for (size_t k = 0; k < RADAR_DET_EXTRA; k++) {
        p->extra[k] = k < det->n_extra ? det->extra[k].def : 0.0f;
    }
}

size_t radar_detector_count(void)
{
    return sizeof(s_detectors) / sizeof(s_detectors[0]);
}

const radar_detector_t *radar_detector_get(size_t k)
{
    return k < radar_detector_count() ? s_detectors[k] : NULL;
}

const radar_detector_t *radar_detector_find(const char *name)
{
    for (size_t k = 0; k < radar_detector_count(); k++) {
        if (strcmp(s_detectors[k]->name, name) == 0) {
            return s_detectors[k];
        }
    }
    return NULL;
}
