/*
 * FlopShot radar: the detector that runs in the reader task. Pure code, no hardware access. See radar_run.h.
 */
#include "radar_run.h"
#include "radar_det_v1.h"

_Static_assert((uint64_t)RADAR_BAND_MIN_HZ * V1_FFT_N >= RADAR_FS_HZ,
               "the smallest speed band of the settings must have one bin of v1 or more");

void radar_run_config(const settings_t *s, radar_run_cfg_t *c)
{
    *c = (radar_run_cfg_t){ .detector = s->radar_detector,
                            .p = { .threshold = s->radar_threshold, .blocks = s->radar_blocks } };
    /* The extra parameters are those of v1. v0 has none: they stay 0, so that they do not start it again. */
    if (radar_detector_get(c->detector) == &radar_detector_v1) {
        c->p.extra[V1_MIN_HZ] = (float)s->radar_min_hz;
        c->p.extra[V1_MAX_HZ] = (float)s->radar_max_hz;
        c->p.extra[V1_DIR_RATIO] = s->radar_dir_ratio;
        c->p.extra[V1_DIRECTION] = (float)s->radar_direction;
        c->p.extra[V1_TRACK_HZ] = (float)s->radar_track_hz;
        c->speed = s->club_auto == 1;
        c->curve = s->club_auto == 2;
    }
}

void radar_run_reset(radar_run_t *r)
{
    r->det = NULL;
}

bool radar_run_prepare(radar_run_t *r, const radar_run_cfg_t *c)
{
    const radar_detector_t *det = radar_detector_get(c->detector);
    if (det == NULL) {
        det = &radar_detector_v0;
    }
    bool start = r->det != det;
    for (size_t k = 0; k < RADAR_DET_EXTRA; k++) {
        start = start || r->cfg.p.extra[k] != c->p.extra[k];
    }
    r->cfg = *c;
    if (start) {
        r->det = det;
        det->reset(&r->state);
    }
    return start;
}

void radar_run_step(radar_run_t *r, const int32_t *q, const int32_t *i, size_t n, bool blanked,
                    radar_det_result_t *out)
{
    r->det->step(&r->state, q, i, n, &r->cfg.p, blanked, out);
}

bool radar_measure_start(radar_measure_t *m, const radar_run_cfg_t *c)
{
    m->on = c->speed;
    if (m->on) {
        radar_speed_defaults(&m->p);
        m->p.direction = c->p.extra[V1_DIRECTION];   /* 0 (the two sides): no value */
        radar_speed_start(&m->s);
    }
    return m->on;
}

bool radar_measure_block(radar_measure_t *m, const radar_run_t *r, bool started, uint32_t lost, bool blanked,
                         float *mps)
{
    *mps = 0.0f;
    if (!m->on) {
        return false;
    }
    if (started || r->det != &radar_detector_v1) {
        m->on = false;
        return true;
    }
    bool done = false;
    for (uint32_t k = 0; k < lost && !done; k++) {   /* ends at the end of the window: 6 blocks */
        done = radar_speed_block(&m->s, &m->p, NULL, NULL, false);
    }
    if (!done) {
        done = radar_speed_block(&m->s, &m->p, radar_v1_power(&r->state), radar_v1_floor(&r->state), blanked);
    }
    if (done) {
        m->on = false;
        (void)radar_speed_get(&m->s, &m->p, mps);    /* 0 if there is no value */
    }
    return done;
}

void radar_predict_init(radar_predict_t *p)
{
    p->fed = false;
    radar_curve_init(&p->c);
}

bool radar_predict_block(radar_predict_t *p, const radar_run_cfg_t *c, bool started, uint32_t lost, const int32_t *q,
                         const int32_t *i, const int32_t *flash_us, size_t n_flash, radar_curve_est_t *est)
{
    if (!c->curve) {
        p->fed = false;
        *est = (radar_curve_est_t){ 0 };
        return false;
    }
    if (!p->fed || started) {
        radar_curve_reset(&p->c);
        p->fed = true;
    } else {
        radar_curve_lost(&p->c, lost);
    }
    return radar_curve_block(&p->c, q, i, c->p.extra[V1_DIRECTION], flash_us, n_flash, est);
}

void radar_predict_start(radar_predict_t *p, const radar_run_cfg_t *c)
{
    if (c->curve && p->fed) {
        radar_curve_start(&p->c);
    }
}

void radar_step_time_add(radar_step_time_t *t, int64_t us)
{
    uint32_t v = us < 0 ? 0u : us > UINT32_MAX ? UINT32_MAX : (uint32_t)us;
    t->steps++;
    t->sum_us += v;
    if (v > t->max_us) {
        t->max_us = v;
    }
}

uint32_t radar_step_time_mean(const radar_step_time_t *t)
{
    return t->steps == 0 ? 0u : (uint32_t)((t->sum_us + t->steps / 2u) / t->steps);
}
