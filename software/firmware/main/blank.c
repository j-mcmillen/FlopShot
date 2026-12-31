#include "blank.h"
#include "freertos/FreeRTOS.h"
#include "esp_attr.h"
#include "esp_timer.h"
#include "strobe.h"

/* Radar: the window [s_from_us, s_until_us + BLANK_AFTER_FLASH_US]. Protected by s_mux. INT64_MAX = no end yet.
 * Microphone (0.6.0): s_mic, s_gen, s_per_flash, s_late. Protected by s_mux. */
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static int64_t s_from_us = INT64_MAX;     /* no window at start-up */
static int64_t s_until_us = INT64_MIN;
static bool s_open;
static blank_mic_t s_mic = {
    .from_us = INT64_MAX, .until_us = INT64_MIN, .tail_us = INT64_MIN, .after_us = BLANK_MIC_AFTER_DEFAULT_US,
};   /* the same values as blank_mic_init() */
static uint32_t s_gen;
static bool s_per_flash;
static uint32_t s_late;
/* 0.14.0: the starts of the flashes for the curve fit of the radar. Protected by s_mux. */
static blank_log_t s_log;
static int64_t s_call_us;                 /* the last blank_begin() */
static bool s_logged;                     /* blank_seq_start() came after it */

void blank_begin(bool mic_on, uint32_t mic_after_us, bool per_flash)
{
    int64_t now = esp_timer_get_time();
    portENTER_CRITICAL(&s_mux);
    /* Merge with a recent window: the radar reader evaluates blocks some milliseconds late. */
    if (!s_open && (s_from_us == INT64_MAX || now > s_until_us + BLANK_MERGE_US)) {
        s_from_us = now;
    }
    s_until_us = INT64_MAX;
    s_open = true;
    s_call_us = now;
    s_logged = false;
    /* 0.6.1: with mic_blank 0, s_mic keeps the window of the call before: a finished window ends as planned, and
     * an open end (an overlapping call with mic_blank 1) closes at the next blank_end_after_strobe(). */
    if (mic_on) {
        blank_mic_begin(&s_mic, now, mic_after_us);
        s_gen++;
    }
    s_per_flash = mic_on && per_flash;
    portEXIT_CRITICAL(&s_mux);
}

void blank_seq_start(uint32_t count, uint32_t width_us, uint32_t period_us)
{
    portENTER_CRITICAL(&s_mux);
    /* The time is read inside the lock: no interrupt on this core comes between the time and the plan. The RMT
     * starts after this time (the caller transmits after this call), so lo_us is never after the real start. */
    int64_t now = esp_timer_get_time();
    blank_log_add(&s_log, now, count, period_us);   /* before the transmission: see blank_flash_starts() */
    s_logged = true;
    if (s_per_flash && s_open) {
        (void)blank_mic_plan(&s_mic, now, count, width_us, period_us);
    }
    portEXIT_CRITICAL(&s_mux);
}

void blank_end_after_strobe(void)
{
    int64_t start_us = 0, end_us = 0;
    int64_t now = esp_timer_get_time();
    bool any = strobe_last_sequence(&start_us, &end_us);
    portENTER_CRITICAL(&s_mux);
    /* If the call was refused, the last sequence is older than the window: close the window now. */
    s_until_us = (any && end_us >= s_from_us) ? end_us : now;
    s_open = false;
    if (any && !s_logged && start_us >= s_call_us) {   /* a flash with no blank_seq_start(): the watch flash, a test */
        blank_log_add(&s_log, start_us, 1, 0);
        s_logged = true;
    }
    /* 0.6.1: finish the microphone window only if its end is open. This end does not know if its call had
     * mic_blank 1, and two flash calls can overlap: blank_mic_end_call() in blank_logic.h gives the rule for each
     * order. A finished window does not change (its blank ends as planned, no wrong late count). */
    if (blank_mic_end_call(&s_mic, any, start_us, end_us, now)) {
        s_late++;
    }
    s_per_flash = false;
    portEXIT_CRITICAL(&s_mux);
}

bool IRAM_ATTR blank_overlaps(int64_t t0_us, int64_t t1_us)
{
    portENTER_CRITICAL_SAFE(&s_mux);
    int64_t from = s_from_us;
    int64_t until = s_until_us;
    portEXIT_CRITICAL_SAFE(&s_mux);
    if (from == INT64_MAX) {
        return false;
    }
    int64_t end = (until == INT64_MAX) ? INT64_MAX : until + BLANK_AFTER_FLASH_US;
    return t1_us >= from && t0_us <= end;
}

uint32_t IRAM_ATTR blank_mic_key(int64_t t_us, uint32_t *gen)
{
    /* O(1) under the lock (blank_mic_check() is inline): no copy of the state is necessary. */
    portENTER_CRITICAL_SAFE(&s_mux);
    uint32_t key = blank_mic_check(&s_mic, t_us);
    *gen = s_gen;
    portEXIT_CRITICAL_SAFE(&s_mux);
    return key;
}

size_t blank_flash_starts(int64_t from_us, int64_t to_us, int64_t base_us, int32_t *out, size_t max)
{
    portENTER_CRITICAL(&s_mux);
    const blank_log_t log = s_log;      /* 260 bytes: the search is not under the lock */
    portEXIT_CRITICAL(&s_mux);
    return blank_log_find(&log, from_us, to_us, base_us, out, max);
}

uint32_t blank_late_count(void)
{
    portENTER_CRITICAL(&s_mux);
    uint32_t n = s_late;
    portEXIT_CRITICAL(&s_mux);
    return n;
}
