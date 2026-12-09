/*
 * FlopShot 0.5.0: the ball gate and the watch frames, pure part. See watch_logic.h.
 */
#include "watch_logic.h"
#include <string.h>

const char *watch_gate_name(watch_gate_t g)
{
    switch (g) {
    case WATCH_GATE_CLOSED: return "closed";
    case WATCH_GATE_OPEN:   return "open";
    default:                return NULL;
    }
}

void watch_gate_start(watch_gate_state_t *g, strobe_mode_t mode, uint32_t ball_gate)
{
    /* R12: bench arm has no gate; ball_gate 0 switches the feature off (0.4.0 behaviour). */
    g->gate = (mode == STROBE_MODE_NORMAL && ball_gate == 1) ? WATCH_GATE_CLOSED : WATCH_GATE_NONE;
    g->open_us = INT64_MIN;
    g->until_us = INT64_MIN;
}

bool watch_gate_close(watch_gate_state_t *g)
{
    bool was_open = (g->gate == WATCH_GATE_OPEN);
    if (was_open) {
        g->gate = WATCH_GATE_CLOSED;
    }
    g->open_us = INT64_MIN;
    g->until_us = INT64_MIN;
    return was_open;
}

void watch_gate_end(watch_gate_state_t *g)
{
    g->gate = WATCH_GATE_NONE;
    g->open_us = INT64_MIN;
    g->until_us = INT64_MIN;
}

void watch_gate_open(watch_gate_state_t *g, int64_t now_us, uint32_t hold_s)
{
    if (g->gate != WATCH_GATE_CLOSED) {
        return;   /* only from CLOSED: never in bench arm, never with ball_gate 0 */
    }
    g->gate = WATCH_GATE_OPEN;
    g->open_us = now_us;
    g->until_us = now_us + (int64_t)hold_s * 1000000;
}

bool watch_gate_hold_over(const watch_gate_state_t *g, int64_t now_us)
{
    return g->gate == WATCH_GATE_OPEN && now_us >= g->until_us;
}

watch_trig_t watch_trigger(watch_gate_state_t *g, int64_t t_event_us)
{
    if (g->gate == WATCH_GATE_NONE) {
        return WATCH_TRIG_SHOT;
    }
    /* R12: only while the gate is open. A trigger from before the gate opened (it waited in the task) or after
     * ball_hold_s is gated, also if the task sees it late. */
    if (g->gate == WATCH_GATE_OPEN && t_event_us >= g->open_us && t_event_us < g->until_us) {
        return WATCH_TRIG_SHOT;
    }
    g->gated++;
    return WATCH_TRIG_GATED;
}

bool watch_frames_run(strobe_mode_t mode, bool seq_ready, uint32_t ball_gate, watch_gate_t gate,
                      uint32_t watch_hz)
{
    return mode == STROBE_MODE_NORMAL && seq_ready && ball_gate == 1 && gate == WATCH_GATE_CLOSED && watch_hz > 0;
}

watch_ball_t watch_ball_present(bool seq_idle, bool seq_ready, strobe_mode_t mode, uint32_t ball_gate,
                                watch_gate_t gate, const char **why)
{
    *why = NULL;
    if (seq_idle) {
        *why = "The sequencer is IDLE. The ball gate is only in a normal arm.";
        return WATCH_BALL_REFUSE;
    }
    if (mode == STROBE_MODE_BENCH) {
        *why = "A bench arm has no ball gate.";
        return WATCH_BALL_REFUSE;
    }
    if (mode != STROBE_MODE_NORMAL) {
        *why = "The arm mode of the session is not known.";
        return WATCH_BALL_REFUSE;
    }
    if (ball_gate != 1) {
        *why = "The ball gate is off (ball_gate 0).";
        return WATCH_BALL_REFUSE;
    }
    if (!seq_ready) {
        *why = "A shot or the lock-out is in progress.";
        return WATCH_BALL_REFUSE;
    }
    if (gate == WATCH_GATE_OPEN) {
        return WATCH_BALL_ALREADY;   /* no change; ball_hold_s does not start again */
    }
    if (gate != WATCH_GATE_CLOSED) {
        *why = "The ball gate is not active in this arm.";
        return WATCH_BALL_REFUSE;
    }
    return WATCH_BALL_OPEN;
}

uint32_t watch_period_us(uint32_t hz)
{
    return hz == 0 ? 0u : 1000000u / hz;
}

int64_t watch_frame_due_us(int64_t start_us, uint32_t period_us, int64_t idx)
{
    return start_us + idx * (int64_t)period_us;
}

int64_t watch_next_index(int64_t start_us, uint32_t period_us, int64_t after, int64_t now_us)
{
    int64_t next = after + 1;
    if (period_us == 0) {
        return next;
    }
    /* First index i with start + i x period >= now - period / 4: i >= (now - period / 4 - start) / period,
     * rounded up. */
    int64_t num = now_us - (int64_t)(period_us / WATCH_LATE_DIV) - start_us;
    if (num > 0) {
        int64_t first = (num + (int64_t)period_us - 1) / (int64_t)period_us;
        if (first > next) {
            next = first;   /* skip the late frames; the index counts by the schedule */
        }
    }
    return next;
}

bool watch_frame_too_late(int64_t due_us, uint32_t period_us, int64_t now_us)
{
    return now_us - due_us > (int64_t)(period_us / WATCH_LATE_DIV);
}

int64_t watch_radar_rearm_us(watch_gate_t gate, int64_t now_us, uint32_t holdoff_us)
{
    return gate == WATCH_GATE_CLOSED ? now_us + (int64_t)holdoff_us : now_us;
}

bool watch_frame_lit(int64_t idx, uint32_t flash_div)
{
    return flash_div > 0 && idx >= 0 && idx % (int64_t)flash_div == 0;
}

const char *watch_check_rate(uint32_t watch_hz, uint32_t flash_div)
{
    /* The lit frames are flash_div x period_us apart: more than 100 ms with a margin (contract section 7). */
    if (watch_hz > 0 && flash_div > 0 && (uint64_t)flash_div * watch_period_us(watch_hz) < WATCH_LIT_SPACING_MIN_US) {
        return "watch_flash_div x 1000000 / watch_hz must be 101000 us or more (rule R11: less than 10 watch flashes "
               "per second). Lower the rate first.";
    }
    return NULL;
}

bool watch_is_watch_setting(const char *name)
{
    static const char *const NAMES[] = {
        "watch_hz", "watch_flash_div", "watch_flash_width_us", "ball_gate", "ball_hold_s",
    };
    for (size_t k = 0; k < sizeof(NAMES) / sizeof(NAMES[0]); k++) {
        if (strcmp(NAMES[k], name) == 0) {
            return true;
        }
    }
    return false;
}

uint32_t watch_ball_wait_ms(const settings_t *s)
{
    uint64_t us = (uint64_t)s->trigger_high_us + s->shutter_timeout_us;
    us += (s->camera_sync == CAMERA_SYNC_DELAY) ? s->camera_delay_us : s->flash_delay_us;
    us += s->watch_flash_width_us;
    return (uint32_t)((us + 999u) / 1000u) + WATCH_BALL_MARGIN_MS;
}

bool watch_flash_plan(int64_t nominal_us, bool have_last, int64_t last_start_us, int64_t *at_us)
{
    *at_us = nominal_us;
    if (!have_last) {
        return true;
    }
    int64_t earliest = last_start_us + (int64_t)STROBE_WATCH_PERIOD_MIN_US + WATCH_FLASH_MARGIN_US;
    if (earliest <= nominal_us) {
        return true;
    }
    if (earliest - nominal_us > (int64_t)WATCH_FLASH_LATE_MAX_US) {
        return false;   /* never a late flash: no flash on this frame */
    }
    *at_us = earliest;
    return true;
}
