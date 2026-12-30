/*
 * FlopShot radar: I2S reception, ring buffer, club detection. See radar.h.
 */
#include "radar.h"
#include <string.h>
#include <stdatomic.h>
#include "freertos/semphr.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_rom_gpio.h"
#include "driver/gpio.h"
#include "driver/i2s_std.h"
#include "soc/i2s_periph.h"
#include "soc/gpio_sig_map.h"
#include "board.h"
#include "blank.h"
#include "radar_run.h"

static const char *TAG = "radar";

#define DMA_DESC_NUM       8           /* 8 x 5 ms = 40 ms of DMA buffering */
#define READ_TIMEOUT_MS    100
#define RESTART_OFF_MS     20          /* clocks off during a restart (first value) */
#define RING_MARGIN        8           /* blocks the copy keeps away from the writer (40 ms) */
#define READER_STACK       4096
#define READER_PRIO        19          /* below esp_timer (22) and the sequencer (20) */

/* Ring: written only by the reader task. s_head = number of blocks written since start-up. */
static radar_block_t *s_ring;
static atomic_uint s_head;

/* Window buffer: written only by radar_copy_window() (sequencer task). */
static int32_t *s_win_q;
static int32_t *s_win_i;

/* Reader task state: owned by the reader task. */
static i2s_chan_handle_t s_rx;
static uint32_t s_dma[RADAR_BLOCK_FRAMES * 2];   /* one DMA buffer: L, R, L, R ... */
static uint64_t s_n_total;
static int64_t s_off_us = INT64_MAX;
static uint32_t s_ovf_seen;
static radar_run_t s_run;                       /* 0.11.0: the detector and its state */
static radar_measure_t s_meas;                  /* 0.13.0: the club speed after a detection */
static radar_predict_t s_predict;               /* 0.14.0: the curve fit, club_auto 2 */
static int64_t s_predict_det_us = INT64_MIN;    /* the detection of its comparison */
static StaticTask_t s_reader_tcb;
static StackType_t s_reader_stack[READER_STACK];
static TaskHandle_t s_reader;                    /* written one time, by radar_init() */

/* Written in the I2S interrupt. */
static volatile uint32_t s_ovf_isr;

/* Restart request: console task sets it, reader task executes it. */
static volatile bool s_restart_req;
static SemaphoreHandle_t s_restart_done;
static StaticSemaphore_t s_restart_done_buf;
static esp_err_t s_restart_err;

/* Shared: protected by s_mux. */
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static radar_stats_t s_st;
static radar_run_cfg_t s_cfg;                    /* 0.11.0: what the settings select; radar_init() fills it */
static bool s_armed;
static int64_t s_det_us = INT64_MIN;
static TaskHandle_t s_notify_task;
static uint32_t s_notify_bit;
static uint32_t s_speed_bit;
static bool s_speed_known = true;                /* 0.13.0: false while a measurement of the club speed runs */
static float s_speed_mps;                        /* 0: no value */
static bool s_curve_known;                       /* 0.14.0: the last estimate of the curve fit since the detection */
static int64_t s_curve_pass_us;
static float s_curve_mps;
static uint32_t s_curve_seq;                     /* never starts again */

static bool IRAM_ATTR ovf_cb(i2s_chan_handle_t h, i2s_event_data_t *e, void *ctx)
{
    s_ovf_isr = s_ovf_isr + 1;   /* one DMA buffer lost */
    return false;
}


static void process_block(int64_t t_read)
{
    /* Lost DMA buffers come before this block: keep the sample count in step with the time. */
    uint32_t ovf = s_ovf_isr;
    uint32_t lost = ovf - s_ovf_seen;
    s_ovf_seen = ovf;
    if (lost != 0) {
        s_n_total += (uint64_t)lost * RADAR_BLOCK_FRAMES;
        s_off_us = INT64_MAX;   /* the model starts again from the next reads */
    }
    unsigned h = atomic_load_explicit(&s_head, memory_order_relaxed);
    radar_block_t *b = &s_ring[h % RADAR_RING_BLOCKS];
    for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
        b->q[k] = radar_s24_from_slot(s_dma[2 * k]);       /* LEFT = Q */
        b->i[k] = radar_s24_from_slot(s_dma[2 * k + 1]);   /* RIGHT = I */
    }
    uint64_t n_first = s_n_total;
    s_n_total += RADAR_BLOCK_FRAMES;
    /* The read cannot return before the last sample of the block exists, so the smallest offset is the best. */
    int64_t cand = t_read - radar_sample_offset_us(s_n_total);
    if (cand < s_off_us) {
        s_off_us = cand;
    }
    radar_block_stats_t bs;
    radar_block_stats(b->q, b->i, RADAR_BLOCK_FRAMES, &bs);
    b->n_first = n_first;
    b->t_us = s_off_us + radar_sample_offset_us(n_first) - RADAR_FILTER_DELAY_US;

    int64_t t0 = b->t_us, t1 = b->t_us + RADAR_BLOCK_US;

    portENTER_CRITICAL(&s_mux);
    radar_run_cfg_t cfg = s_cfg;
    int64_t clocks = s_st.clocks_start_us;
    portEXIT_CRITICAL(&s_mux);

    /* Blank the detector, not the recording: start-up of the clocks and each flash (+1.5 ms). */
    bool blanked = (t0 < clocks + RADAR_START_BLANK_US) || blank_overlaps(t0, t1);
    bool started = radar_run_prepare(&s_run, &cfg);   /* a new detector or parameter: starts the detector again */
    radar_det_result_t res;
    int64_t t_step = esp_timer_get_time();
    radar_run_step(&s_run, b->q, b->i, RADAR_BLOCK_FRAMES, blanked, &res);
    float mps;
    bool speed_end = radar_measure_block(&s_meas, &s_run, started, lost, blanked, &mps);   /* 0.13.0 */
    /* 0.14.0: the curve fit gets each block, also a blanked one: it repairs the samples near a flash. The flashes of the
     * block before come again: they are then complete (blank.h, blank_flash_starts()). */
    radar_curve_est_t est;
    int32_t flash_us[RC_FLASHES_MAX];
    size_t n_flash = cfg.curve ? blank_flash_starts(t0 - RADAR_BLOCK_US, t1, t0, flash_us, RC_FLASHES_MAX) : 0;
    bool curve_new = radar_predict_block(&s_predict, &cfg, started, lost, b->q, b->i, flash_us, n_flash, &est);
    bool curve_start = false;
    int64_t step_us = esp_timer_get_time() - t_step;   /* 0.13.0: with the club speed; 0.14.0: with the curve fit */
    bool det = res.detected;

    /* The block goes to the readers of the ring with its detector value, thus after the step. */
    b->det = res.value;
    atomic_store_explicit(&s_head, h + 1, memory_order_release);

    TaskHandle_t notify = NULL;
    uint32_t bit = 0;
    portENTER_CRITICAL(&s_mux);
    s_st.rms_q = bs.rms_q;
    s_st.rms_i = bs.rms_i;
    s_st.power = bs.power;
    s_st.detector = s_run.det->name;
    s_st.det_value = res.value;
    s_st.det_freq_hz = res.freq_hz;
    if (started) {
        s_st.step = (radar_step_time_t){ 0 };
    }
    if (!blanked || cfg.curve) {
        radar_step_time_add(&s_st.step, step_us);
    }
    s_st.blocks++;
    s_st.dropped += lost;
    if (speed_end) {
        s_speed_known = true;
        s_speed_mps = mps;
        notify = s_notify_task;
        bit = s_speed_bit;
    }
    /* Not after the next arm: it removed the detection of this comparison. */
    if (curve_new && s_det_us != INT64_MIN && s_det_us == s_predict_det_us) {
        s_curve_known = true;
        s_curve_pass_us = s_det_us + (int64_t)(est.pass_ms * 1000.0f);
        s_curve_mps = est.speed_mps;
        s_curve_seq++;
        notify = s_notify_task;
        bit |= s_speed_bit;
    }
    if (det) {
        s_st.detections++;
        if (s_armed) {
            s_armed = false;     /* one detection per arm */
            s_det_us = t1;
            /* 0.13.0: only this detection starts a measurement: the next arm comes after the shot. */
            s_speed_known = !radar_measure_start(&s_meas, &cfg);
            s_speed_mps = 0.0f;
            s_curve_known = false;
            curve_start = true;
            notify = s_notify_task;
            bit |= s_notify_bit;
        }
    }
    portEXIT_CRITICAL(&s_mux);
    if (curve_start) {           /* only the detection that starts a shot, as the club speed */
        s_predict_det_us = t1;
        radar_predict_start(&s_predict, &cfg);
    }
    if (notify != NULL) {
        xTaskNotify(notify, bit, eSetBits);
    }
}

/* Clocks off (MCLK pin to GPIO low), wait, clocks on: MCLK first, then BCLK and WS. Reader task only. */
static void do_restart(void)
{
    int64_t t0 = esp_timer_get_time();
    esp_err_t err = i2s_channel_disable(s_rx);   /* stops BCLK, WS and the DMA */
    gpio_set_level(PIN_I2S_MCLK, 0);
    esp_rom_gpio_connect_out_signal(PIN_I2S_MCLK, SIG_GPIO_OUT_IDX, false, false);   /* MCLK stops, pin low */
    vTaskDelay(pdMS_TO_TICKS(RESTART_OFF_MS));
    esp_rom_gpio_connect_out_signal(PIN_I2S_MCLK, i2s_periph_signal[I2S_NUM_0].mck_out_sig, false, false);
    if (err == ESP_OK) {
        err = i2s_channel_enable(s_rx);           /* immediately after MCLK */
    }
    int64_t t1 = esp_timer_get_time();
    s_n_total += (uint64_t)rring_us_to_samples_floor(t1 - t0);   /* keep the count near the time */
    s_off_us = INT64_MAX;
    radar_run_reset(&s_run);
    portENTER_CRITICAL(&s_mux);
    s_st.clocks_start_us = t1;
    s_st.running = (err == ESP_OK);
    portEXIT_CRITICAL(&s_mux);
    s_restart_err = err;
}

static void reader_task(void *arg)
{
    for (;;) {
        if (s_restart_req) {
            do_restart();
            s_restart_req = false;
            xSemaphoreGive(s_restart_done);
            continue;
        }
        size_t got = 0;
        esp_err_t err = i2s_channel_read(s_rx, s_dma, sizeof(s_dma), &got, pdMS_TO_TICKS(READ_TIMEOUT_MS));
        int64_t t_read = esp_timer_get_time();
        if (err != ESP_OK || got != sizeof(s_dma)) {
            portENTER_CRITICAL(&s_mux);
            s_st.read_errors++;
            portEXIT_CRITICAL(&s_mux);
            continue;
        }
        process_block(t_read);
    }
}

esp_err_t radar_init(void)
{
    if (s_ring != NULL) {
        return ESP_ERR_INVALID_STATE;
    }
    settings_t set;
    settings_get(&set);
    radar_detect_config(&set);   /* the reader task does not run yet */
    radar_run_reset(&s_run);
    radar_predict_init(&s_predict);
    s_restart_done = xSemaphoreCreateBinaryStatic(&s_restart_done_buf);
    /* The only allocations of the radar: one time, in PSRAM. */
    s_ring = heap_caps_calloc(RADAR_RING_BLOCKS, sizeof(radar_block_t), MALLOC_CAP_SPIRAM);
    s_win_q = heap_caps_calloc(RADAR_WINDOW_MAX, sizeof(int32_t), MALLOC_CAP_SPIRAM);
    s_win_i = heap_caps_calloc(RADAR_WINDOW_MAX, sizeof(int32_t), MALLOC_CAP_SPIRAM);
    if (s_ring == NULL || s_win_q == NULL || s_win_i == NULL) {
        ESP_LOGE(TAG, "no PSRAM for the ring buffer: the radar is off");
        return ESP_ERR_NO_MEM;
    }
    portENTER_CRITICAL(&s_mux);
    s_st.psram_ok = true;
    portEXIT_CRITICAL(&s_mux);

    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chan_cfg.dma_desc_num = DMA_DESC_NUM;
    chan_cfg.dma_frame_num = RADAR_BLOCK_FRAMES;
    esp_err_t err = i2s_new_channel(&chan_cfg, NULL, &s_rx);   /* RX only */
    if (err != ESP_OK) {
        return err;
    }
    i2s_std_config_t std_cfg = {
        /* Clock source: the 160 MHz PLL. 160 MHz / 12.288 MHz = 13 + 1/48 (hardware-interface.md, section 6). */
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(RADAR_FS_HZ),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = PIN_I2S_MCLK,
            .bclk = PIN_I2S_BCLK,
            .ws = PIN_I2S_WS,
            .dout = I2S_GPIO_UNUSED,
            .din = PIN_I2S_DIN,          /* input only: the driver connects it to the I2S input signal */
            .invert_flags = { .mclk_inv = false, .bclk_inv = false, .ws_inv = false },
        },
    };
    std_cfg.clk_cfg.mclk_multiple = I2S_MCLK_MULTIPLE_256;   /* 12.288 MHz; BCLK = MCLK / 4 with 32-bit slots */
    i2s_event_callbacks_t cbs = { .on_recv_q_ovf = ovf_cb };
    err = i2s_channel_init_std_mode(s_rx, &std_cfg);
    if (err == ESP_OK) err = i2s_channel_register_event_callback(s_rx, &cbs, NULL);
    if (err == ESP_OK) err = i2s_channel_enable(s_rx);   /* BCLK and WS immediately after MCLK */
    int64_t t_start = esp_timer_get_time();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2S start failed: %s", esp_err_to_name(err));
        return err;
    }
    portENTER_CRITICAL(&s_mux);
    s_st.clocks_start_us = t_start;
    s_st.running = true;
    portEXIT_CRITICAL(&s_mux);
    TaskHandle_t t = xTaskCreateStaticPinnedToCore(reader_task, "radar", READER_STACK, NULL, READER_PRIO,
                                                   s_reader_stack, &s_reader_tcb, 0);
    if (t == NULL) {
        portENTER_CRITICAL(&s_mux);
        s_st.running = false;
        portEXIT_CRITICAL(&s_mux);
        return ESP_FAIL;
    }
    s_reader = t;
    return ESP_OK;
}

void radar_set_notify(TaskHandle_t task, uint32_t bit, uint32_t speed_bit)
{
    portENTER_CRITICAL(&s_mux);
    s_notify_task = task;
    s_notify_bit = bit;
    s_speed_bit = speed_bit;
    portEXIT_CRITICAL(&s_mux);
}

void radar_detect_arm(float threshold, uint32_t blocks)
{
    portENTER_CRITICAL(&s_mux);
    s_cfg.p.threshold = threshold;
    s_cfg.p.blocks = blocks;
    s_det_us = INT64_MIN;
    s_curve_known = false;
    s_armed = true;
    portEXIT_CRITICAL(&s_mux);
}

void radar_detect_disarm(void)
{
    portENTER_CRITICAL(&s_mux);
    s_armed = false;
    portEXIT_CRITICAL(&s_mux);
}

void radar_detect_params(float threshold, uint32_t blocks)
{
    portENTER_CRITICAL(&s_mux);
    s_cfg.p.threshold = threshold;
    s_cfg.p.blocks = blocks;
    portEXIT_CRITICAL(&s_mux);
}

void radar_detect_config(const settings_t *s)
{
    radar_run_cfg_t c;
    radar_run_config(s, &c);
    portENTER_CRITICAL(&s_mux);
    s_cfg = c;
    portEXIT_CRITICAL(&s_mux);
}

int64_t radar_detection_us(void)
{
    portENTER_CRITICAL(&s_mux);
    int64_t t = s_det_us;
    portEXIT_CRITICAL(&s_mux);
    return t;
}

bool radar_club_speed(float *mps)
{
    portENTER_CRITICAL(&s_mux);
    bool known = s_speed_known;
    *mps = s_speed_mps;
    portEXIT_CRITICAL(&s_mux);
    return known;
}

bool radar_club_curve(int64_t *pass_us, float *speed_mps, uint32_t *seq)
{
    portENTER_CRITICAL(&s_mux);
    bool known = s_curve_known;
    *pass_us = known ? s_curve_pass_us : 0;
    *speed_mps = known ? s_curve_mps : 0.0f;
    *seq = s_curve_seq;
    portEXIT_CRITICAL(&s_mux);
    return known;
}

const char *radar_restart(void)
{
    radar_stats_t st;
    radar_get_stats(&st);
    if (s_rx == NULL || !st.psram_ok) {
        return "The radar did not start, so it cannot restart.";
    }
    (void)xSemaphoreTake(s_restart_done, 0);
    s_restart_req = true;
    if (xSemaphoreTake(s_restart_done, pdMS_TO_TICKS(READ_TIMEOUT_MS + RESTART_OFF_MS + 500)) != pdTRUE) {
        return "The radar reader did not answer.";
    }
    return s_restart_err == ESP_OK ? NULL : "The I2S channel did not start again.";
}

void radar_get_stats(radar_stats_t *st)
{
    portENTER_CRITICAL(&s_mux);
    *st = s_st;
    st->detect_armed = s_armed;
    portEXIT_CRITICAL(&s_mux);
}

uint32_t radar_stack_free(void)
{
    /* The task never ends. */
    return s_reader != NULL ? (uint32_t)uxTaskGetStackHighWaterMark(s_reader) : 0u;
}

int64_t radar_newest_end_us(void)
{
    if (s_ring == NULL) {
        return INT64_MIN;
    }
    unsigned h = atomic_load_explicit(&s_head, memory_order_acquire);
    if (h == 0) {
        return INT64_MIN;
    }
    return s_ring[(h - 1) % RADAR_RING_BLOCKS].t_us + RADAR_BLOCK_US;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Readers of the ring: the logic is in radar_ring.c (pure, tested on a computer).                              */

static unsigned ring_head(void *ctx)
{
    return atomic_load_explicit(&s_head, memory_order_acquire);
}

static radar_ring_t ring(void)
{
    radar_ring_t r = { .blocks = s_ring, .n_blocks = RADAR_RING_BLOCKS, .margin = RING_MARGIN,
                       .head = ring_head, .ctx = NULL };
    return r;
}

bool radar_copy_window(int64_t from_us, int64_t to_us, const int32_t **q, const int32_t **i,
                       uint32_t *n, int64_t *first_us, uint32_t *missing,
                       float *det, int64_t *det_t, uint32_t det_max, uint32_t *det_n)
{
    *q = s_win_q;
    *i = s_win_i;
    if (s_ring == NULL) {
        *n = 0;
        *missing = 0;
        *det_n = 0;
        return false;
    }
    radar_ring_t r = ring();
    return rring_copy_window(&r, from_us, to_us, RADAR_WINDOW_MAX, s_win_q, s_win_i, n, first_us, missing,
                             det, det_t, det_max, det_n);
}

bool radar_span_open(int64_t from_us, int64_t to_us, uint32_t n_max, radar_span_t *sp,
                     float *det, int64_t *det_t, uint32_t det_max, uint32_t *det_n)
{
    if (s_ring == NULL) {
        memset(sp, 0, sizeof(*sp));
        sp->first_us = INT64_MIN;
        *det_n = 0;
        return false;
    }
    radar_ring_t r = ring();
    return rring_span_open(&r, from_us, to_us, n_max, sp, det, det_t, det_max, det_n);
}

bool radar_span_read(radar_span_t *sp, uint32_t offset, uint32_t cnt, int32_t *q, int32_t *i)
{
    radar_ring_t r = ring();
    return rring_span_read(&r, sp, offset, cnt, q, i);
}

size_t radar_psram_bytes(void)
{
    if (s_ring == NULL || s_win_q == NULL || s_win_i == NULL) {
        return 0;
    }
    return (size_t)RADAR_RING_BLOCKS * sizeof(radar_block_t) + 2u * RADAR_WINDOW_MAX * sizeof(int32_t);
}
