/*
 * FlopShot cameras. See camera.h.
 */
#include "camera.h"
#include <string.h>
#include "esp_attr.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "driver/gpio.h"
#include "driver/mcpwm_cap.h"
#include "soc/gpio_reg.h"
#include "soc/soc.h"
#include "board.h"

static const char *TAG = "camera";

/* The two trigger pins in the GPIO output registers (GPIO0 to GPIO31). */
#define TRIG_MASK   ((1u << PIN_FSIN_A) | (1u << PIN_FSIN_B))
_Static_assert(PIN_FSIN_A < 32 && PIN_FSIN_B < 32, "both trigger pins must be in the first output register");
/* H1: this module never writes the flash command or ARM. */
_Static_assert((TRIG_MASK & ((1u << PIN_FLASH) | (1u << PIN_ARM))) == 0, "the trigger mask must not hold GPIO8 or GPIO9");

#define CAL_WAIT_US  200

static mcpwm_cap_timer_handle_t s_timer;
static mcpwm_cap_channel_handle_t s_ch[2];
static uint32_t s_res_hz;
static esp_timer_handle_t s_low_timer;

/* Calibration: written by camera_calibrate() and the capture interrupt (camera A channel). */
static volatile bool s_cal_pending;
static volatile uint32_t s_cal_cap;
static uint32_t s_ref_cap;          /* sequencer only */
static int64_t s_ref_us = INT64_MIN;

/* Capture window: protected by s_mux. */
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static bool s_window;
static uint32_t s_open_level;
static uint32_t s_cap[2][SHOT_EDGES_MAX];
static uint8_t s_lvl[2][SHOT_EDGES_MAX];
static uint32_t s_n[2];
static bool s_open_seen[2];
static TaskHandle_t s_task;
static uint32_t s_bit[2];

/* Minimum work: keep the capture value and the edge; notify at the first opening edge. */
static bool IRAM_ATTR cap_cb(mcpwm_cap_channel_handle_t ch, const mcpwm_capture_event_data_t *e, void *ctx)
{
    int cam = (int)(intptr_t)ctx;
    if (cam == 0 && s_cal_pending) {
        s_cal_cap = e->cap_value;    /* software capture for the calibration, not an edge */
        s_cal_pending = false;
        return false;
    }
    uint8_t level = (e->cap_edge == MCPWM_CAP_EDGE_POS) ? 1 : 0;
    bool notify = false;
    BaseType_t woken = pdFALSE;
    portENTER_CRITICAL_ISR(&s_mux);
    if (s_window) {
        uint32_t n = s_n[cam];
        if (n < SHOT_EDGES_MAX) {
            s_cap[cam][n] = e->cap_value;
            s_lvl[cam][n] = level;
        }
        s_n[cam] = n + 1;
        if (!s_open_seen[cam] && level == s_open_level) {
            s_open_seen[cam] = true;
            notify = (s_task != NULL);
        }
    }
    TaskHandle_t task = s_task;
    uint32_t bit = s_bit[cam];
    portEXIT_CRITICAL_ISR(&s_mux);
    if (notify) {
        xTaskNotifyFromISR(task, bit, eSetBits, &woken);
    }
    return woken == pdTRUE;
}

static void IRAM_ATTR low_cb(void *arg)
{
    REG_WRITE(GPIO_OUT_W1TC_REG, TRIG_MASK);
}

esp_err_t camera_init(void)
{
    /* Triggers: low first (board_pins_safe made them outputs, low), then maximum drive strength. */
    REG_WRITE(GPIO_OUT_W1TC_REG, TRIG_MASK);
    esp_err_t err = gpio_set_drive_capability(PIN_FSIN_A, GPIO_DRIVE_CAP_3);
    if (err == ESP_OK) err = gpio_set_drive_capability(PIN_FSIN_B, GPIO_DRIVE_CAP_3);
    esp_timer_create_args_t targs = { .callback = low_cb, .arg = NULL, .dispatch_method = ESP_TIMER_TASK,
                                      .name = "cam_low" };
    if (err == ESP_OK) err = esp_timer_create(&targs, &s_low_timer);

    /* Shutters: MCPWM capture group 1, both edges, no internal pull (H2). */
    mcpwm_capture_timer_config_t tcfg = { .group_id = 1, .clk_src = MCPWM_CAPTURE_CLK_SRC_DEFAULT };
    if (err == ESP_OK) err = mcpwm_new_capture_timer(&tcfg, &s_timer);
    if (err == ESP_OK) err = mcpwm_capture_timer_get_resolution(s_timer, &s_res_hz);
    const gpio_num_t pins[2] = { PIN_STB_A, PIN_STB_B };
    for (int c = 0; c < 2 && err == ESP_OK; c++) {
        mcpwm_capture_channel_config_t ccfg = { .gpio_num = pins[c], .prescale = 1,
            .flags = { .pos_edge = 1, .neg_edge = 1, .pull_up = 0, .pull_down = 0 } };
        err = mcpwm_new_capture_channel(s_timer, &ccfg, &s_ch[c]);
        mcpwm_capture_event_callbacks_t cbs = { .on_cap = cap_cb };
        if (err == ESP_OK) err = mcpwm_capture_channel_register_event_callbacks(s_ch[c], &cbs, (void *)(intptr_t)c);
        if (err == ESP_OK) err = mcpwm_capture_channel_enable(s_ch[c]);
    }
    /* Make sure: inputs with no pull, whatever the driver did. */
    gpio_set_pull_mode(PIN_STB_A, GPIO_FLOATING);
    gpio_set_pull_mode(PIN_STB_B, GPIO_FLOATING);
    if (err == ESP_OK && s_res_hz == 0) err = ESP_ERR_INVALID_STATE;
    if (err == ESP_OK) err = mcpwm_capture_timer_enable(s_timer);
    if (err == ESP_OK) err = mcpwm_capture_timer_start(s_timer);   /* runs for the life of the firmware */
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "start-up failed: %s", esp_err_to_name(err));
    }
    return err;
}

void camera_set_notify(TaskHandle_t task, uint32_t bit_a, uint32_t bit_b)
{
    portENTER_CRITICAL(&s_mux);
    s_task = task;
    s_bit[0] = bit_a;
    s_bit[1] = bit_b;
    portEXIT_CRITICAL(&s_mux);
}

esp_err_t camera_calibrate(void)
{
    if (s_timer == NULL) {
        return ESP_ERR_INVALID_STATE;
    }
    s_cal_pending = true;
    int64_t t0 = esp_timer_get_time();
    esp_err_t err = mcpwm_capture_channel_trigger_soft_catch(s_ch[0]);
    int64_t t1 = esp_timer_get_time();
    while (err == ESP_OK && s_cal_pending && esp_timer_get_time() - t1 < CAL_WAIT_US) {
        /* the interrupt comes some microseconds later */
    }
    if (err == ESP_OK && s_cal_pending) {
        err = ESP_ERR_TIMEOUT;
    }
    s_cal_pending = false;
    if (err == ESP_OK) {
        s_ref_cap = s_cal_cap;
        s_ref_us = t0 + (t1 - t0) / 2;   /* uncertainty: about (t1 - t0) / 2, some microseconds */
    }
    return err;
}

void camera_window_open(uint32_t open_level)
{
    portENTER_CRITICAL(&s_mux);
    s_open_level = open_level ? 1 : 0;
    s_n[0] = s_n[1] = 0;
    s_open_seen[0] = s_open_seen[1] = false;
    s_window = true;
    portEXIT_CRITICAL(&s_mux);
}

static int64_t cap_to_us(uint32_t cap)
{
    uint32_t d = cap - s_ref_cap;   /* modulo 2^32: correct within 53 s after the calibration */
    return s_ref_us + (int64_t)(((uint64_t)d * 1000000u) / s_res_hz);
}

/* Copies the edges into a and b; closes the window if close is true. Sequencer task only (static buffers). */
static void window_read(shot_shutter_t *a, shot_shutter_t *b, bool close)
{
    static uint32_t cap[2][SHOT_EDGES_MAX];
    static uint8_t lvl[2][SHOT_EDGES_MAX];
    uint32_t n[2];
    portENTER_CRITICAL(&s_mux);
    if (close) {
        s_window = false;
    }
    uint32_t open_level = s_open_level;
    memcpy(cap, s_cap, sizeof(cap));
    memcpy(lvl, s_lvl, sizeof(lvl));
    n[0] = s_n[0];
    n[1] = s_n[1];
    portEXIT_CRITICAL(&s_mux);
    shot_shutter_t *out[2] = { a, b };
    for (int c = 0; c < 2; c++) {
        shot_shutter_t *s = out[c];
        s->n_total = n[c];
        s->n_kept = n[c] < SHOT_EDGES_MAX ? n[c] : SHOT_EDGES_MAX;
        s->open_us = INT64_MIN;
        s->close_us = INT64_MIN;
        for (uint32_t k = 0; k < s->n_kept; k++) {
            s->edge[k].t_us = (s_ref_us == INT64_MIN) ? INT64_MIN : cap_to_us(cap[c][k]);
            s->edge[k].level = lvl[c][k];
            if (s->open_us == INT64_MIN && lvl[c][k] == open_level) {
                s->open_us = s->edge[k].t_us;
            } else if (s->open_us != INT64_MIN && s->close_us == INT64_MIN && lvl[c][k] != open_level) {
                s->close_us = s->edge[k].t_us;
            }
        }
    }
}

void camera_window_read(shot_shutter_t *a, shot_shutter_t *b)
{
    window_read(a, b, false);
}

void camera_window_close(shot_shutter_t *a, shot_shutter_t *b)
{
    window_read(a, b, true);
}

int64_t camera_trigger(uint32_t high_us)
{
    (void)esp_timer_stop(s_low_timer);   /* an older pulse: its end does not matter any more */
    int64_t t = esp_timer_get_time();
    REG_WRITE(GPIO_OUT_W1TS_REG, TRIG_MASK);   /* ONE write: camera A and camera B rise at the same instant */
    if (esp_timer_start_once(s_low_timer, high_us) != ESP_OK) {
        REG_WRITE(GPIO_OUT_W1TC_REG, TRIG_MASK);   /* no timer: end the pulse now rather than never */
    }
    return t;
}

void camera_idle(void)
{
    (void)esp_timer_stop(s_low_timer);
    REG_WRITE(GPIO_OUT_W1TC_REG, TRIG_MASK);
}
