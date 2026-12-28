/*
 * FlopShot shot sequencer: pure checks. No hardware access.
 */
#include "shot_logic.h"

bool shot_flashes_in_exposure(const shot_record_t *r)
{
    if (r->n_flash == 0) {
        return false;
    }
    for (int c = 0; c < 2; c++) {
        const shot_shutter_t *s = &r->shutter[c];
        if (s->open_us == INT64_MIN || s->close_us == INT64_MIN) {
            return false;
        }
        for (uint32_t k = 0; k < r->n_flash; k++) {
            int64_t start = r->flash_us[k];
            int64_t end = start + (int64_t)r->set.flash_width_us;
            if (start < s->open_us || end > s->close_us) {
                return false;
            }
        }
    }
    return true;
}

bool shot_exposure_known(const shot_record_t *r)
{
    return r->set.camera_sync != CAMERA_SYNC_DELAY;
}

uint32_t shot_ball_count(const shot_record_t *r)
{
    return r->auto_count > 0 ? r->auto_count : r->set.flash_count;
}

uint32_t shot_ball_period_us(const shot_record_t *r)
{
    return r->auto_count > 0 ? r->auto_period_us : r->set.flash_period_us;
}

int64_t shot_both_open_us(const shot_record_t *r)
{
    int64_t a = r->shutter[0].open_us;
    int64_t b = r->shutter[1].open_us;
    if (a == INT64_MIN || b == INT64_MIN) {
        return INT64_MIN;
    }
    return a > b ? a : b;
}
