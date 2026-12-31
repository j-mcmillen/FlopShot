/*
 * FlopShot microphone trigger and microphone events. See mic.h.
 */
#include "mic.h"
#include "esp_attr.h"
#include "esp_timer.h"
#include "driver/gpio.h"
#include "hal/gpio_ll.h"
#include "soc/gpio_struct.h"
#include "board.h"
#include "blank.h"
#include "evring.h"

_Static_assert(PIN_MIC_TRIG_N < 32, "the status clear below uses the first GPIO status register");

static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static bool s_enabled;                  /* listening for a trigger */
static bool s_irq_on;                   /* the interrupt is on (not in the start blank or a hold-off) */
static bool s_timer_due;                /* the interrupt handler will start the hold-off timer (review F4) */
static int64_t s_edge_us = INT64_MIN;
static TaskHandle_t s_task;
static uint32_t s_bit;
static mic_stats_t s_st;
static evring_t s_events;               /* 0.4.0: the last 64 events; 0.6.0: also blanked marks (MIC_EV_BLANKED) */
static uint32_t s_bl_gen = UINT32_MAX;  /* 0.6.0: the blank window of s_bl_mask */
static uint32_t s_bl_mask;              /* 0.6.0: one bit for each interval of that window with a mark in s_events */
_Static_assert(BLANK_MIC_TAIL < 32u, "one bit of s_bl_mask for each interval key");
static int64_t s_lb_first_us = INT64_MIN;   /* 0.6.0: first blanked edge while listening, since mic_blank_clear() */
static uint32_t s_lb_n;                     /* 0.6.0: blanked edges while listening, since mic_blank_clear() */
static esp_timer_handle_t s_rearm;      /* end of the start blank and of each hold-off */

/*
 * Minimum work: read the time, check the flash blanking, record the event, turn the interrupt off for the
 * hold-off, keep the first event as the trigger when listening, notify the sequencer, then start the hold-off
 * timer (review F4: the notification first).
 *
 * 0.6.0 (issue #162), a blanked edge:
 * - It is never a trigger, never the impact time and never an event: the sequencer gets no notification.
 * - It does not start the hold-off. A hold-off of 20 ms would hide the real impact edge in the next gap between
 *   two flashes (the per-flash blank of blank_logic.h). The interrupt thus stays on during a blank interval, as in
 *   0.5.0, and the handler runs for each blanked edge. This work is O(1) and short (no timer, no notification).
 *   The intervals are short (the flash width plus mic_blank_after_us, at most 20 ms), so the number of these
 *   interrupts is limited by the edge rate of the comparator during the intervals, as in 0.5.0.
 * - Only the first blanked edge of each interval goes into the ring, with the value MIC_EV_BLANKED. Thus a burst
 *   of edges cannot push the real events out of the ring: one sequence adds at most STROBE_COUNT_MAX + 2 marks.
 * - While the module listens for a trigger, the handler keeps the time of the first blanked edge and counts the
 *   blanked edges (mic_blank_get()). The shot record shows them (mic_blank_us, mic_blanked).
 */
static void IRAM_ATTR mic_isr(void *arg)
{
    int64_t now = esp_timer_get_time();
    BaseType_t woken = pdFALSE;
    bool notify = false;
    bool holdoff = false;
    uint32_t gen = 0;
    uint32_t key = BLANK_MIC_NO;
    portENTER_CRITICAL_ISR(&s_mux);
    s_st.edges++;
    if (!s_irq_on) {
        gpio_ll_intr_disable(&GPIO, PIN_MIC_TRIG_N);   /* an edge that came while the interrupt went off */
    } else if ((key = blank_mic_key(now, &gen)) != BLANK_MIC_NO) {
        s_st.blanked++;
        if (gen != s_bl_gen) {
            s_bl_gen = gen;
            s_bl_mask = 0;
        }
        if ((s_bl_mask & (1u << key)) == 0) {   /* key <= BLANK_MIC_TAIL here */
            s_bl_mask |= 1u << key;
            evring_push(&s_events, now, MIC_EV_BLANKED);
            s_st.blank_marks++;
        }
        if (s_enabled) {
            if (s_lb_n == 0) {
                s_lb_first_us = now;
            }
            s_lb_n++;
        }
    } else {
        evring_push(&s_events, now, 0);
        s_st.events++;
        gpio_ll_intr_disable(&GPIO, PIN_MIC_TRIG_N);   /* hold-off: ignore the pin for MIC_HOLDOFF_US */
        s_irq_on = false;
        s_timer_due = true;
        holdoff = true;
        if (s_enabled) {
            s_edge_us = now;
            s_enabled = false;    /* one trigger per mic_enable() */
            s_st.captures++;
            notify = (s_task != NULL);
        }
    }
    TaskHandle_t task = s_task;
    uint32_t bit = s_bit;
    portEXIT_CRITICAL_ISR(&s_mux);
    if (notify) {
        /* Review F4: the sequencer first (core 1), so the timer start does not delay the camera trigger. */
        xTaskNotifyFromISR(task, bit, eSetBits, &woken);
    }
    if (holdoff) {
        bool started = (esp_timer_start_once(s_rearm, MIC_HOLDOFF_US) == ESP_OK);
        portENTER_CRITICAL_ISR(&s_mux);
        s_timer_due = false;
        if (!started) {
            s_st.rearm_errors++;  /* mic_enable() turns the interrupt on again */
        }
        portEXIT_CRITICAL_ISR(&s_mux);
    }
    if (woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

/* Interrupt on again: the edges of the hold-off (or of the start blank) are old, so clear them first. */
static void irq_on(void)
{
    portENTER_CRITICAL(&s_mux);
    gpio_ll_clear_intr_status(&GPIO, 1u << PIN_MIC_TRIG_N);
    s_irq_on = true;
    portEXIT_CRITICAL(&s_mux);
    gpio_intr_enable(PIN_MIC_TRIG_N);
}

/* esp_timer task: the end of the start blank or of a hold-off. */
static void rearm_cb(void *arg)
{
    irq_on();
}

esp_err_t mic_init(void)
{
    /* No change of direction or pull: GPIO18 is an input with no pull (board_pins_safe). */
    const esp_timer_create_args_t targs = { .callback = rearm_cb, .name = "mic_rearm" };
    esp_err_t err = esp_timer_create(&targs, &s_rearm);
    if (err == ESP_OK) err = gpio_install_isr_service(0);
    if (err == ESP_ERR_INVALID_STATE) err = ESP_OK;   /* already installed */
    if (err == ESP_OK) err = gpio_set_intr_type(PIN_MIC_TRIG_N, GPIO_INTR_NEGEDGE);
    if (err == ESP_OK) err = gpio_isr_handler_add(PIN_MIC_TRIG_N, mic_isr, NULL);
    if (err == ESP_OK) err = gpio_intr_disable(PIN_MIC_TRIG_N);   /* on after the start blank */
    if (err == ESP_OK) err = esp_timer_start_once(s_rearm, MIC_START_BLANK_US);
    return err;
}

void mic_set_notify(TaskHandle_t task, uint32_t bit)
{
    portENTER_CRITICAL(&s_mux);
    s_task = task;
    s_bit = bit;
    portEXIT_CRITICAL(&s_mux);
}

void mic_enable(void)
{
    portENTER_CRITICAL(&s_mux);
    s_edge_us = INT64_MIN;
    s_enabled = true;
    bool off = !s_irq_on && !s_timer_due;   /* not between the notification and the timer start */
    portEXIT_CRITICAL(&s_mux);
    /* Normally the timer turns the interrupt on. If the timer did not start (rearm_errors), do it here. */
    if (off && s_rearm != NULL && !esp_timer_is_active(s_rearm)) {
        irq_on();
    }
}

void mic_listen_again(uint32_t holdoff_us)
{
    /* The handler starts the timer after the notification, possibly on the other core: wait for it (some us). */
    bool due = true;
    while (due) {
        portENTER_CRITICAL(&s_mux);
        due = s_timer_due;
        if (!due) {
            s_edge_us = INT64_MIN;
            s_enabled = true;
        }
        portEXIT_CRITICAL(&s_mux);
    }
    if (s_rearm == NULL) {
        return;
    }
    if (esp_timer_stop(s_rearm) == ESP_OK) {
        if (esp_timer_start_once(s_rearm, holdoff_us) != ESP_OK) {
            irq_on();   /* no timer: listen now rather than never */
        }
        return;
    }
    /* The hold-off had ended (its callback turns the interrupt on), or its timer did not start: as mic_enable(). */
    portENTER_CRITICAL(&s_mux);
    bool off = !s_irq_on && !s_timer_due;
    portEXIT_CRITICAL(&s_mux);
    if (off && !esp_timer_is_active(s_rearm)) {
        irq_on();
    }
}

void mic_disable(void)
{
    portENTER_CRITICAL(&s_mux);
    s_enabled = false;
    portEXIT_CRITICAL(&s_mux);
}

int64_t mic_edge_us(void)
{
    portENTER_CRITICAL(&s_mux);
    int64_t t = s_edge_us;
    portEXIT_CRITICAL(&s_mux);
    return t;
}

void mic_get_stats(mic_stats_t *st)
{
    portENTER_CRITICAL(&s_mux);
    *st = s_st;
    st->enabled = s_enabled;
    portEXIT_CRITICAL(&s_mux);
}

void mic_blank_clear(void)
{
    portENTER_CRITICAL(&s_mux);
    s_lb_first_us = INT64_MIN;
    s_lb_n = 0;
    portEXIT_CRITICAL(&s_mux);
}

void mic_blank_get(int64_t *first_us, uint32_t *n)
{
    portENTER_CRITICAL(&s_mux);
    *first_us = s_lb_first_us;
    *n = s_lb_n;
    portEXIT_CRITICAL(&s_mux);
}

uint32_t mic_events(int64_t from_us, int64_t to_us, int64_t *t_out, uint32_t max, int64_t *blank_out,
                    uint32_t blank_max, uint32_t *n_blank)
{
    static evring_t copy;                /* one caller at a time: the dump task */
    static int64_t t_all[EVRING_N];
    static uint32_t tag_all[EVRING_N];
    portENTER_CRITICAL(&s_mux);
    copy = s_events;
    portEXIT_CRITICAL(&s_mux);
    uint32_t n_all = evring_window(&copy, from_us, to_us, t_all, tag_all, EVRING_N);
    return evring_split(t_all, tag_all, n_all, t_out, max, blank_out, blank_max, n_blank);
}
