/*
 * FlopShot: blanking of the microphone during the flashes, pure logic. See blank_logic.h.
 */
#include "blank_logic.h"

void blank_mic_init(blank_mic_t *b)
{
    *b = (blank_mic_t){
        .from_us = INT64_MAX,
        .until_us = INT64_MIN,
        .tail_us = INT64_MIN,
        .plan = false,
        .after_us = BLANK_MIC_AFTER_DEFAULT_US,
    };
}

int64_t blank_mic_end_us(const blank_mic_t *b)
{
    if (b->from_us == INT64_MAX) {
        return INT64_MIN;
    }
    if (b->plan) {
        int64_t last = (b->count > 1u) ? (int64_t)(b->count - 1u) * (int64_t)b->period_us : 0;
        return b->hi_us + last + (int64_t)b->width_us + (int64_t)b->after_us;
    }
    if (b->until_us == INT64_MAX) {
        return INT64_MAX;
    }
    return b->until_us + (int64_t)b->after_us;
}

void blank_mic_begin(blank_mic_t *b, int64_t now_us, uint32_t after_us)
{
    int64_t end = blank_mic_end_us(b);
    int64_t tail = b->tail_us;
    /* A window that is still open (no blank_end_after_strobe(): a caller error) gives no tail: the new window is
     * open too, so the blank continues. */
    if (end != INT64_MAX && end > tail) {
        tail = end;
    }
    b->tail_us = (tail >= now_us) ? tail : INT64_MIN;
    b->from_us = now_us;
    b->until_us = INT64_MAX;
    b->plan = false;
    b->lo_us = b->hi_us = 0;
    b->count = b->width_us = b->period_us = 0;
    b->after_us = after_us > BLANK_MIC_AFTER_MAX_US ? BLANK_MIC_AFTER_MAX_US : after_us;
}

bool blank_mic_plan(blank_mic_t *b, int64_t anchor_us, uint32_t count, uint32_t width_us, uint32_t period_us)
{
    if (b->from_us == INT64_MAX || b->until_us != INT64_MAX || b->plan) {
        return false;
    }
    if (strobe_check_sequence(count, width_us, period_us) != NULL) {
        return false;
    }
    b->plan = true;
    b->lo_us = anchor_us;
    b->hi_us = anchor_us + BLANK_SLACK_US;
    b->count = count;
    b->width_us = width_us;
    b->period_us = period_us;
    return true;
}

bool blank_mic_finish(blank_mic_t *b, bool any, int64_t start_us, int64_t end_us, int64_t now_us)
{
    if (b->from_us == INT64_MAX) {
        return false;
    }
    if (b->plan) {
        if (any && start_us >= b->lo_us) {
            if (start_us > b->hi_us) {
                b->hi_us = start_us;
            }
            b->until_us = end_us;   /* the end of the call; the per-flash intervals stay */
            return start_us - b->lo_us > BLANK_SLACK_US;
        }
        b->plan = false;            /* the transmission failed after the anchor: blank all of the call */
        b->until_us = now_us;
        return false;
    }
    b->until_us = (any && end_us >= b->from_us) ? end_us : now_us;
    return false;
}

bool blank_mic_open(const blank_mic_t *b)
{
    return b->from_us != INT64_MAX && b->until_us == INT64_MAX;
}

bool blank_mic_end_call(blank_mic_t *b, bool any, int64_t start_us, int64_t end_us, int64_t now_us)
{
    if (!blank_mic_open(b)) {
        return false;   /* no window, or a finished window: do not change it (blank_logic.h) */
    }
    return blank_mic_finish(b, any, start_us, end_us, now_us);
}
