#include "blank.h"
#include "freertos/FreeRTOS.h"
#include "esp_attr.h"
#include "esp_timer.h"
#include "strobe.h"

/* The window [s_from_us, s_until_us + BLANK_AFTER_FLASH_US]. Protected by s_mux. INT64_MAX = no end yet. */
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static int64_t s_from_us = INT64_MAX;     /* no window at start-up */
static int64_t s_until_us = INT64_MIN;
static bool s_open;

void blank_begin(void)
{
    int64_t now = esp_timer_get_time();
    portENTER_CRITICAL(&s_mux);
    /* Merge with a recent window: the radar reader evaluates blocks some milliseconds late. */
    if (!s_open && (s_from_us == INT64_MAX || now > s_until_us + BLANK_MERGE_US)) {
        s_from_us = now;
    }
    s_until_us = INT64_MAX;
    s_open = true;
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
