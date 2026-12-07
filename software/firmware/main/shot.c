/*
 * FlopShot shot sequencer. See shot.h and README.md ("The shot sequence").
 *
 * Timing honesty
 * - Hardware-exact: the flash pulses (RMT, 0.1 us), the shutter edge times (MCPWM capture, 12.5 ns, related to
 *   esp_timer within a few microseconds by camera_calibrate()), the two camera triggers rise together (one
 *   register write), the radar sample times (sample clock and esp_timer share the crystal).
 * - Task-switch jitter: trigger event -> camera trigger (interrupt + notification + task switch), shutter open
 *   -> first flash (interrupt + notification + task switch + strobe_flash() set-up). The records hold the real
 *   times, so the computer sees the jitter; it does not hide it.
 * - The radar detection is late by up to one 5 ms block plus the read latency (detection is per block).
 */
#include "shot.h"
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_console.h"
#include "esp_timer.h"
#include "board.h"
#include "strobe.h"
#include "settings.h"
#include "blank.h"
#include "camera.h"
#include "mic.h"
#include "radar.h"
#include "link.h"
#include "shot_logic.h"
#include "evring.h"
#include "cmdline.h"

#define BIT_RADAR    (1u << 0)
#define BIT_MIC      (1u << 1)
#define BIT_MANUAL   (1u << 2)
#define BIT_STOP     (1u << 3)
#define BIT_READY    (1u << 4)
#define BIT_SHUT_A   (1u << 5)
#define BIT_SHUT_B   (1u << 6)
#define BITS_TRIG    (BIT_RADAR | BIT_MIC | BIT_MANUAL)
#define BITS_SHUT    (BIT_SHUT_A | BIT_SHUT_B)

#define TASK_STACK          6144
#define TASK_PRIO           20          /* below esp_timer (22): the camera trigger end uses an esp_timer */
#define READY_POLL_MS       50          /* strobe state check, settings */
#define BANK_STACK          2560
#define BANK_PRIO           3
#define BANK_PERIOD_US      200000
#define CAL_PERIOD_US       5000000     /* capture clock calibration (wraps after 53 s) */
#define SPIN_US             2000        /* the last part of a precise wait is a busy wait */
#define CLOSE_EXTRA_US      5000        /* after the last flash: wait for the close edges (first value) */
#define RADAR_WAIT_EXTRA_US 300000      /* longest wait for radar data after the window end */

typedef enum { SQ_IDLE, SQ_READY, SQ_TRIGGERED, SQ_WAIT_SHUTTER, SQ_FLASH, SQ_COLLECT, SQ_SEND, SQ_LOCKOUT } sq_t;

static const char *const STATE_NAME[] = {
    "IDLE", "READY", "TRIGGERED", "WAIT_SHUTTER", "FLASH", "COLLECT", "SEND", "LOCKOUT"
};

/* Shared (s_mx). */
static SemaphoreHandle_t s_mx;
static StaticSemaphore_t s_mx_buf;
static sq_t s_state = SQ_IDLE;
static strobe_mode_t s_ready_mode;
static uint32_t s_ready_seconds;
static uint32_t s_ready_faults;         /* 0.4.0: strobe_fault_count() at the start of the arm session */
static shot_record_t s_last;
static bool s_have_last;

/* Written by the console, read by the task after BIT_MANUAL. */
static volatile int64_t s_manual_us = INT64_MIN;
static atomic_uint s_ignored;

/*
 * 0.4.0: order of the 'state' records. The console (extension, section 7.4) and the task (READY, IDLE) send
 * them with this mutex held, so a 'state' idle after a disarm never comes before the 'state' ready of an
 * extension that came first. Never taken on the timed path of a shot.
 */
static SemaphoreHandle_t s_rec_mx;
static StaticSemaphore_t s_rec_mx_buf;

/* 0.4.0 (section 7.5): the last 64 ignored triggers (tag: link_src_t) and shot starts (tag: shot number). */
static portMUX_TYPE s_hist_mux = portMUX_INITIALIZER_UNLOCKED;
static evring_t s_ign_ring;
static evring_t s_start_ring;

/* 0.4.0 (section 7.7): detector values of the shot window. Task-owned. */
static float s_det[RADAR_WINDOW_DET_MAX];
static int64_t s_det_t[RADAR_WINDOW_DET_MAX];

/* Task-owned. */
static TaskHandle_t s_task;
static StaticTask_t s_tcb;
static StackType_t s_stack[TASK_STACK];
static uint32_t s_pend;                 /* notification bits received and not used yet */
static shot_record_t s_rec;
static uint32_t s_shot_id;
static int64_t s_next_cal_us;
static bool s_active;                   /* false in IDLE */
static bool s_radar_on;                 /* the task armed the radar detector */
static bool s_mic_on;

/*
 * Bank voltage before the shot: a low-priority task (core 0) measures it every BANK_PERIOD_US while the
 * sequencer is not IDLE, so the ADC time never delays a trigger. Protected by s_bank_mux.
 */
static portMUX_TYPE s_bank_mux = portMUX_INITIALIZER_UNLOCKED;
static int s_bank_mv = -1;
static int64_t s_bank_t_us = INT64_MIN;
static volatile bool s_bank_on;
static StaticTask_t s_bank_tcb;
static StackType_t s_bank_stack[BANK_STACK];

static void set_state(sq_t st)
{
    xSemaphoreTake(s_mx, portMAX_DELAY);
    s_state = st;
    xSemaphoreGive(s_mx);
}

bool shot_is_idle(void)
{
    if (s_mx == NULL) return true;
    xSemaphoreTake(s_mx, portMAX_DELAY);
    bool idle = (s_state == SQ_IDLE);
    xSemaphoreGive(s_mx);
    return idle;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Waits. Every wait collects the notification bits into s_pend.                                              */

static void absorb(TickType_t ticks)
{
    uint32_t v = 0;
    if (xTaskNotifyWait(0, UINT32_MAX, &v, ticks) == pdTRUE) {
        s_pend |= v;
    }
}

static TickType_t ticks_until(int64_t deadline_us, uint32_t max_ms)
{
    int64_t rem = deadline_us - esp_timer_get_time();
    if (rem <= 0) return 0;
    int64_t ms = (rem + 999) / 1000;
    if (ms > max_ms) ms = max_ms;
    return pdMS_TO_TICKS((uint32_t)ms);
}

/* Waits until all bits of 'all' are in s_pend, BIT_STOP arrives, or the deadline. True if all arrived. */
static bool wait_all(uint32_t all, int64_t deadline_us)
{
    for (;;) {
        if ((s_pend & all) == all) return true;
        if ((s_pend & BIT_STOP) || esp_timer_get_time() >= deadline_us) return false;
        absorb(ticks_until(deadline_us, READY_POLL_MS));
    }
}

/* Precise wait until target_us: blocking first, then a busy wait for the last SPIN_US. False on BIT_STOP. */
static bool wait_until_us(int64_t target_us)
{
    for (;;) {
        absorb(0);
        if (s_pend & BIT_STOP) return false;
        int64_t rem = target_us - esp_timer_get_time();
        if (rem <= 0) return true;
        if (rem > SPIN_US + 1000) {
            absorb(pdMS_TO_TICKS((uint32_t)((rem - SPIN_US) / 1000)));
        } else {
            while (esp_timer_get_time() < target_us) {
                /* busy wait: at most SPIN_US + 1 ms on core 1 */
            }
            return true;
        }
    }
}

static void hist_push(evring_t *r, int64_t t_us, uint32_t tag)
{
    if (t_us == INT64_MIN) {
        return;
    }
    portENTER_CRITICAL(&s_hist_mux);
    evring_push(r, t_us, tag);
    portEXIT_CRITICAL(&s_hist_mux);
}

/* Counts and clears trigger bits that no step uses (a second trigger). 0.4.0: also records time and source. */
static void drop_triggers(uint32_t bits)
{
    uint32_t t = s_pend & bits;
    s_pend &= ~bits;
    for (uint32_t b = t; b != 0; b &= b - 1) {
        atomic_fetch_add(&s_ignored, 1);
    }
    if (t & BIT_RADAR) hist_push(&s_ign_ring, radar_detection_us(), LINK_SRC_RADAR);
    if (t & BIT_MIC) hist_push(&s_ign_ring, mic_edge_us(), LINK_SRC_MIC);
    /* A manual trigger ('trig') is counted only: the list has the sources radar and mic. */
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Detectors                                                                                                  */

static void detectors_arm(const settings_t *s)
{
    if (s->radar_enable) {
        radar_detect_arm(s->radar_threshold, s->radar_blocks);
    } else {
        radar_detect_disarm();
    }
    s_radar_on = s->radar_enable;
    if (s->mic_enable) {
        mic_enable();
    } else {
        mic_disable();
    }
    s_mic_on = s->mic_enable;
}

static void detectors_off(void)
{
    radar_detect_disarm();
    mic_disable();
    s_radar_on = false;
    s_mic_on = false;
}

/* READY: apply a change of the settings without a new arm of a detector that is already armed. */
static void detectors_update(const settings_t *s)
{
    radar_detect_params(s->radar_threshold, s->radar_blocks);
    if (s->radar_enable && !s_radar_on) radar_detect_arm(s->radar_threshold, s->radar_blocks);
    if (!s->radar_enable && s_radar_on) radar_detect_disarm();
    s_radar_on = s->radar_enable;
    if (s->mic_enable && !s_mic_on) mic_enable();
    if (!s->mic_enable && s_mic_on) mic_disable();
    s_mic_on = s->mic_enable;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* State changes                                                                                              */

static void go_idle(const char *reason)
{
    strobe_disarm();          /* ARM low whenever the system does not wait for a shot. Always succeeds. */
    detectors_off();
    camera_idle();
    shot_shutter_t a, b;
    camera_window_close(&a, &b);
    s_pend &= ~(BITS_TRIG | BITS_SHUT | BIT_STOP);
    s_active = false;
    s_bank_on = false;
    /* 0.4.0 (section 7.8): did a fault of the strobe cause the disarm? Then the reason is the fault message. */
    static char text[360];
    bool fault = false;
    xSemaphoreTake(s_mx, portMAX_DELAY);
    uint32_t faults0 = s_ready_faults;
    xSemaphoreGive(s_mx);
    if (strobe_fault_count() != faults0) {
        strobe_fault_text(text, sizeof(text));
        reason = text;
        fault = true;
    } else {
        strobe_status_t st;
        strobe_get_status(&st);
        if (st.fault_latched) {
            snprintf(text, sizeof(text), "The strobe module has a fault: %s Type 'status'.", st.last_fault);
            reason = text;
            fault = true;
        }
    }
    xSemaphoreTake(s_rec_mx, portMAX_DELAY);
    set_state(SQ_IDLE);
    printf("\nSequencer IDLE: %s\n", reason);
    link_state_idle(reason, fault);
    xSemaphoreGive(s_rec_mx);
}

/* Reason text after the strobe module disarmed by itself (go_idle() replaces it if a fault caused it). */
static const char *disarm_reason(void)
{
    return "The strobe is disarmed (the arm time ended, or a disarm occurred).";
}

static void enter_ready(void)
{
    settings_t s;
    settings_get(&s);
    drop_triggers(BITS_TRIG);   /* triggers from the lock-out */
    s_pend &= ~BITS_SHUT;
    detectors_arm(&s);
    s_next_cal_us = 0;
    s_active = true;
    s_bank_on = true;
    set_state(SQ_READY);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* One shot                                                                                                   */

static void run_shot(uint32_t src_bit)
{
    shot_record_t *r = &s_rec;
    memset(r, 0, sizeof(*r));
    settings_get(&r->set);   /* the settings of this shot */
    r->id = ++s_shot_id;
    r->t_radar_us = r->t_mic_us = r->t_trigger_us = r->t_camera_us = INT64_MIN;
    r->radar_first_us = INT64_MIN;
    const settings_t *s = &r->set;

    /* TRIGGERED: the camera trigger first (no lock on this path), the record after. */
    camera_window_open(s->shutter_open_level);
    r->t_camera_us = camera_trigger(s->trigger_high_us);
    set_state(SQ_TRIGGERED);
    portENTER_CRITICAL(&s_bank_mux);
    r->bank_mv = s_bank_mv;
    r->bank_t_us = s_bank_t_us;
    portEXIT_CRITICAL(&s_bank_mux);

    s_pend &= ~src_bit;
    if (src_bit == BIT_RADAR) {
        r->trigger = TRIG_RADAR;
        r->t_radar_us = r->t_trigger_us = radar_detection_us();   /* the detector disarmed itself */
        /* The microphone stays enabled: its edge is the impact time (wait up to mic_wait_ms). */
    } else if (src_bit == BIT_MIC) {
        r->trigger = TRIG_MIC;
        r->t_mic_us = r->t_trigger_us = mic_edge_us();
        r->mic_seen = true;
        radar_detect_disarm();
    } else {
        r->trigger = TRIG_MANUAL;
        r->t_trigger_us = s_manual_us;
        radar_detect_disarm();
        mic_disable();
    }
    s_radar_on = false;
    if (r->t_trigger_us == INT64_MIN) {
        r->t_trigger_us = r->t_camera_us;   /* cannot occur; keeps the radar window defined */
    }
    hist_push(&s_start_ring, r->t_trigger_us, r->id);   /* 0.4.0: the shots of a dump window */

    /* WAIT_SHUTTER (camera_sync strobe) or the fixed delay (camera_sync delay). */
    int64_t flash_at = INT64_MIN;
    if (s->camera_sync == CAMERA_SYNC_STROBE) {
        set_state(SQ_WAIT_SHUTTER);
        if (wait_all(BITS_SHUT, r->t_camera_us + s->shutter_timeout_us)) {
            camera_window_read(&r->shutter[0], &r->shutter[1]);
            int64_t both = shot_both_open_us(r);
            flash_at = (both != INT64_MIN ? both : esp_timer_get_time()) + s->flash_delay_us;
        } else if (!(s_pend & BIT_STOP)) {
            r->shutter_timeout = true;
            r->flash_error = "The two shutters were not open within shutter_timeout_us. No flash was given.";
        }
    } else {
        flash_at = r->t_camera_us + s->camera_delay_us;   /* the shutter signals are not used */
    }

    /* FLASH: only through strobe_flash() (H1). */
    if (flash_at != INT64_MIN && !(s_pend & BIT_STOP)) {
        set_state(SQ_FLASH);
        if (wait_until_us(flash_at)) {
            strobe_record_t sr;
            blank_begin();
            const char *why = strobe_flash(s->flash_count, s->flash_width_us, s->flash_period_us, &sr);
            blank_end_after_strobe();
            if (why != NULL) {
                r->flash_error = why;
            } else {
                r->n_flash = sr.count;
                for (uint32_t k = 0; k < sr.count && k < STROBE_COUNT_MAX; k++) {
                    r->flash_us[k] = sr.first_start_us + sr.start_offset_us[k];
                }
            }
        }
    }

    /* COLLECT: the microphone (after a radar start), the close edges, the radar data after the trigger. */
    set_state(SQ_COLLECT);
    int64_t now = esp_timer_get_time();
    int64_t mic_end = (r->trigger == TRIG_RADAR && s->mic_enable) ? r->t_trigger_us + (int64_t)s->mic_wait_ms * 1000
                                                                  : now;
    int64_t last_flash_end = r->n_flash ? r->flash_us[r->n_flash - 1] + s->flash_width_us : now;
    int64_t close_end = (last_flash_end > r->t_camera_us + s->shutter_timeout_us
                         ? last_flash_end : r->t_camera_us + s->shutter_timeout_us) + CLOSE_EXTRA_US;
    int64_t radar_end = r->t_trigger_us + (int64_t)s->radar_post_ms * 1000;
    bool mic_done = (r->trigger != TRIG_RADAR || !s->mic_enable);
    bool close_done = false, radar_done = false;
    while (!(mic_done && close_done && radar_done)) {
        absorb(pdMS_TO_TICKS(1));
        now = esp_timer_get_time();
        if (s_pend & BIT_STOP) {
            r->aborted = true;
            break;
        }
        if (!mic_done) {
            if (s_pend & BIT_MIC) {
                s_pend &= ~BIT_MIC;
                r->t_mic_us = mic_edge_us();
                r->mic_seen = true;
                mic_done = true;
            } else if (now >= mic_end) {
                mic_done = true;
            }
        }
        if (!close_done) {
            camera_window_read(&r->shutter[0], &r->shutter[1]);
            close_done = (r->shutter[0].close_us != INT64_MIN && r->shutter[1].close_us != INT64_MIN)
                         || now >= close_end;
        }
        if (!radar_done) {
            radar_stats_t rs;
            radar_get_stats(&rs);
            int64_t newest = radar_newest_end_us();
            radar_done = !rs.running || (newest != INT64_MIN && newest >= radar_end)
                         || now >= radar_end + RADAR_WAIT_EXTRA_US;
        }
    }
    mic_disable();
    s_mic_on = false;
    camera_window_close(&r->shutter[0], &r->shutter[1]);
    const int32_t *q = NULL, *i = NULL;
    uint32_t n_det = 0;
    r->radar_ok = radar_copy_window(r->t_trigger_us - (int64_t)s->radar_pre_ms * 1000, radar_end, &q, &i,
                                    &r->radar_n, &r->radar_first_us, &r->radar_missing,
                                    s_det, s_det_t, RADAR_WINDOW_DET_MAX, &n_det);
    if (!r->radar_ok) {
        r->radar_n = 0;
        n_det = 0;
    }
    r->flashes_in_exposure = shot_flashes_in_exposure(r);
    r->ignored_triggers = atomic_load(&s_ignored);

    /* SEND */
    set_state(SQ_SEND);
    link_shot(r, q, i, s_det, s_det_t, n_det);
    xSemaphoreTake(s_mx, portMAX_DELAY);
    s_last = *r;
    s_have_last = true;
    xSemaphoreGive(s_mx);
    printf("\nShot %u: trigger %s, %u flash(es), flashes in exposure: %s. Type 'shot' for the record.\n",
           (unsigned)r->id, shot_trigger_name(r->trigger), (unsigned)r->n_flash,
           r->flashes_in_exposure ? "yes" : "no");
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Task                                                                                                       */

static void bank_task(void *arg)
{
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(BANK_PERIOD_US / 1000));
        int pin_mv = 0;
        if (!s_bank_on || board_vbank_pin_mv_mean(16, &pin_mv) != ESP_OK) {
            continue;
        }
        int mv = strobe_bank_mv_from_pin_mv(pin_mv);
        int64_t t = esp_timer_get_time();
        portENTER_CRITICAL(&s_bank_mux);
        s_bank_mv = mv;
        s_bank_t_us = t;
        portEXIT_CRITICAL(&s_bank_mux);
    }
}

static void ready_housekeeping(void)
{
    int64_t now = esp_timer_get_time();
    settings_t s;
    settings_get(&s);
    detectors_update(&s);
    if (now >= s_next_cal_us) {
        (void)camera_calibrate();
        s_next_cal_us = now + CAL_PERIOD_US;
    }
}

static void task(void *arg)
{
    for (;;) {
        sq_t st;
        xSemaphoreTake(s_mx, portMAX_DELAY);
        st = s_state;
        xSemaphoreGive(s_mx);

        if (!s_active) {
            /* IDLE. Only the console moves the state to READY (command 'ready', after a successful arm). */
            if (st != SQ_READY) {
                absorb(portMAX_DELAY);
            }
            /* A 'stop' before the 'ready' is old; a 'stop' after it has disarmed the strobe (checked in READY). */
            s_pend &= ~(BIT_STOP | BITS_SHUT | BIT_READY);
            drop_triggers(BITS_TRIG);
            xSemaphoreTake(s_mx, portMAX_DELAY);
            bool ready = (s_state == SQ_READY);
            strobe_mode_t mode = s_ready_mode;
            uint32_t seconds = s_ready_seconds;
            xSemaphoreGive(s_mx);
            if (ready) {
                /* Review F1: the record first, then the detectors listen. The record can wait for the link (up to
                 * LINK_LOCK_WAIT_MS + LINK_WRITE_MS during a slow dump). While the task waits here, it cannot serve
                 * a trigger; with the detectors off, no trigger can come and start a shot late. A 'stop' or the end
                 * of the arm time during the wait is found in READY (BIT_STOP, strobe_is_armed). */
                xSemaphoreTake(s_rec_mx, portMAX_DELAY);
                printf("\nSequencer READY (%s arm, %u s).\n", strobe_mode_name(mode), (unsigned)seconds);
                link_state_ready(strobe_mode_name(mode), seconds);
                xSemaphoreGive(s_rec_mx);
                enter_ready();
            }
            continue;
        }

        /* READY. Order: stop, then a trigger (no lock before the camera trigger), then the strobe state. */
        ready_housekeeping();
        absorb(pdMS_TO_TICKS(READY_POLL_MS));
        if (s_pend & BIT_STOP) {
            go_idle("The command 'stop' was given.");
            continue;
        }
        uint32_t src = (s_pend & BIT_RADAR) ? BIT_RADAR : (s_pend & BIT_MIC) ? BIT_MIC
                     : (s_pend & BIT_MANUAL) ? BIT_MANUAL : 0;
        if (src == 0) {
            if (!strobe_is_armed()) {
                go_idle(disarm_reason());
            }
            continue;
        }
        run_shot(src);   /* strobe_flash() refuses if the strobe is no longer armed (R4, R5) */
        if (s_pend & BIT_STOP) {
            go_idle("The command 'stop' was given during a shot.");
            continue;
        }

        /* LOCKOUT: the detectors listen, every trigger is ignored and counted. */
        set_state(SQ_LOCKOUT);
        drop_triggers(BITS_TRIG);   /* second triggers during the shot */
        settings_t s;
        settings_get(&s);
        detectors_arm(&s);
        int64_t end = esp_timer_get_time() + (int64_t)s_rec.set.lockout_ms * 1000;
        bool stop = false, armed = true;
        while (esp_timer_get_time() < end) {
            absorb(ticks_until(end, READY_POLL_MS));
            drop_triggers(BITS_TRIG);
            if (s_pend & BIT_STOP) {
                stop = true;
                break;
            }
            if (!strobe_is_armed()) {
                armed = false;
                break;
            }
        }
        if (stop) {
            go_idle("The command 'stop' was given.");
        } else if (!armed || !strobe_is_armed()) {
            go_idle(disarm_reason());
        } else {
            enter_ready();
        }
    }
}

const char *shot_state_v2(void)
{
    if (s_mx == NULL) return "idle";
    xSemaphoreTake(s_mx, portMAX_DELAY);
    sq_t st = s_state;
    xSemaphoreGive(s_mx);
    switch (st) {
    case SQ_IDLE:    return "idle";
    case SQ_READY:   return "ready";
    case SQ_LOCKOUT: return "lockout";
    default:         return "shot";
    }
}

uint32_t shot_ignored(int64_t from_us, int64_t to_us, int64_t *us, uint32_t *src, uint32_t max)
{
    static evring_t copy;   /* one caller at a time: the dump task */
    portENTER_CRITICAL(&s_hist_mux);
    copy = s_ign_ring;
    portEXIT_CRITICAL(&s_hist_mux);
    return evring_window(&copy, from_us, to_us, us, src, max);
}

uint32_t shot_starts(int64_t from_us, int64_t to_us, uint32_t *ids, uint32_t max)
{
    static evring_t copy;   /* one caller at a time: the dump task */
    static int64_t t[EVRING_N];
    portENTER_CRITICAL(&s_hist_mux);
    copy = s_start_ring;
    portEXIT_CRITICAL(&s_hist_mux);
    return evring_window(&copy, from_us, to_us, t, ids, max < EVRING_N ? max : EVRING_N);
}

esp_err_t shot_init(void)
{
    s_mx = xSemaphoreCreateMutexStatic(&s_mx_buf);
    s_rec_mx = xSemaphoreCreateMutexStatic(&s_rec_mx_buf);
    atomic_store(&s_ignored, 0);
    s_task = xTaskCreateStaticPinnedToCore(task, "shot", TASK_STACK, NULL, TASK_PRIO, s_stack, &s_tcb, 1);
    if (s_task == NULL) {
        return ESP_FAIL;
    }
    if (xTaskCreateStaticPinnedToCore(bank_task, "bank", BANK_STACK, NULL, BANK_PRIO, s_bank_stack, &s_bank_tcb,
                                      0) == NULL) {
        return ESP_FAIL;
    }
    radar_set_notify(s_task, BIT_RADAR);
    mic_set_notify(s_task, BIT_MIC);
    camera_set_notify(s_task, BIT_SHUT_A, BIT_SHUT_B);
    return ESP_OK;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Console commands                                                                                           */

static int refused(const char *why)
{
    cmd_printf("Refused: %s\n", why);
    return 1;
}

/*
 * 0.4.0, section 7.4: a user extension or an automatic extension of a running normal arm. The strobe module
 * enforces the rules again (strobe_extend). The 'state' record with the new seconds follows the extension.
 */
static int extend(strobe_ready_kind_t kind, uint32_t seconds)
{
    settings_t s;
    settings_get(&s);
    bool user = (kind != STROBE_READY_AUTO);
    xSemaphoreTake(s_rec_mx, portMAX_DELAY);
    uint32_t granted = 0;
    const char *why = strobe_extend(seconds, user, s.auto_limit_s, &granted);
    if (why == NULL) {
        link_state_ready(strobe_mode_name(STROBE_MODE_NORMAL), granted);
    }
    xSemaphoreGive(s_rec_mx);
    if (why != NULL) return refused(why);
    cmd_printf("%s extension: the strobe stays armed for %u s from now.\n", user ? "User" : "Automatic",
               (unsigned)granted);
    if (granted < seconds) {
        cmd_printf("The automatic extension ends at auto_limit_s after the last user extension.\n");
    }
    strobe_status_t st;
    strobe_get_status(&st);
    if (s.auto_limit_s == 0) {
        cmd_printf("The automatic extension is off (auto_limit_s 0).\n");
    } else {
        uint32_t left = st.since_user_s < s.auto_limit_s ? s.auto_limit_s - st.since_user_s : 0;
        cmd_printf("Automatic extensions are permitted for %u s more.\n", (unsigned)left);
    }
    return 0;
}

static int cmd_ready(int argc, char **argv)
{
    strobe_ready_kind_t kind = STROBE_READY_NORMAL;
    int next = 1;
    if (argc >= 2 && strcmp(argv[1], "bench") == 0) {
        kind = STROBE_READY_BENCH;
        next = 2;
    } else if (argc >= 2 && strcmp(argv[1], "auto") == 0) {
        kind = STROBE_READY_AUTO;
        next = 2;
    }
    if (argc > next + 1) {
        return refused("Too many arguments. Use: ready [seconds], ready bench [seconds] or ready auto [seconds].");
    }
    uint32_t seconds = STROBE_ARM_DEFAULT_S;
    if (argc == next + 1 && !settings_parse_u32(argv[next], STROBE_ARM_MIN_S, STROBE_ARM_MAX_S, &seconds)) {
        return refused("The arm time must be a whole number of seconds from 1 to 600.");
    }
    if (s_task == NULL) return refused("The sequencer did not start.");
    strobe_mode_t mode = (kind == STROBE_READY_BENCH) ? STROBE_MODE_BENCH : STROBE_MODE_NORMAL;
    strobe_arm_info_t info;
    const char *why = NULL;
    xSemaphoreTake(s_mx, portMAX_DELAY);
    strobe_ready_action_t act = strobe_ready_decide(s_state == SQ_IDLE, s_ready_mode, kind, &why);
    if (act == STROBE_READY_DO_ARM) {
        uint32_t faults = strobe_fault_count();
        why = strobe_arm(mode, seconds, &info);   /* R1, R5, R6, R7 are checked there */
        if (why == NULL) {
            s_state = SQ_READY;
            s_ready_mode = mode;
            s_ready_seconds = seconds;
            s_ready_faults = faults;
        }
    }
    xSemaphoreGive(s_mx);
    if (why != NULL) return refused(why);
    if (act == STROBE_READY_DO_EXTEND) {
        return extend(kind, seconds);   /* not with s_mx held: the shot task takes it on its timed path */
    }
    xTaskNotify(s_task, BIT_READY, eSetBits);
    cmd_printf("ARMED (%s arm) for %u s. The sequencer waits for a trigger. Type 'stop' to stop.\n",
           strobe_mode_name(mode), (unsigned)seconds);
    if (mode == STROBE_MODE_BENCH) {
        cmd_printf("BENCH ARM: THE LOWER LIMIT OF 13.0 V IS NOT APPLICABLE. The upper limit of 15.8 V is applicable.\n");
    }
    cmd_printf("Bank voltage at arm: %d.%02d V\n", info.bank_mv / 1000, (info.bank_mv % 1000) / 10);
    return 0;
}

static int cmd_stop(int argc, char **argv)
{
    strobe_disarm();   /* first, and always: flash command low, then ARM low */
    camera_idle();
    if (s_task != NULL) {
        xTaskNotify(s_task, BIT_STOP, eSetBits);
    }
    cmd_printf("Disarmed. The flash command and ARM are low. The sequencer goes to IDLE.\n");
    if (argc != 1) cmd_printf("The command 'stop' has no arguments. The arguments were ignored.\n");
    return 0;
}

static int cmd_trig(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'trig' has no arguments.");
    xSemaphoreTake(s_mx, portMAX_DELAY);
    sq_t st = s_state;
    xSemaphoreGive(s_mx);
    if (st == SQ_IDLE) return refused("The sequencer is IDLE. Type 'ready bench 60' or 'ready' first.");
    if (st != SQ_READY) {
        atomic_fetch_add(&s_ignored, 1);
        return refused("A shot or the lock-out is in progress. The trigger is ignored and counted.");
    }
    s_manual_us = esp_timer_get_time();
    xTaskNotify(s_task, BIT_MANUAL, eSetBits);
    cmd_printf("Manual trigger.\n");
    return 0;
}

static void print_time(const char *label, int64_t t, int64_t ref)
{
    if (t == INT64_MIN) {
        cmd_printf("%-22s none\n", label);
    } else {
        cmd_printf("%-22s %lld us (%+lld us from the camera trigger)\n", label, (long long)t, (long long)(t - ref));
    }
}

static int cmd_shot(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'shot' has no arguments.");
    static shot_record_t r;
    xSemaphoreTake(s_mx, portMAX_DELAY);
    sq_t st = s_state;
    bool have = s_have_last;
    if (have) r = s_last;
    xSemaphoreGive(s_mx);
    cmd_printf("Sequencer state      %s\n", STATE_NAME[st]);
    cmd_printf("Ignored triggers     %u\n", (unsigned)atomic_load(&s_ignored));
    if (!have) {
        cmd_printf("No shot since start-up.\n");
        return 0;
    }
    int64_t ref = r.t_camera_us;
    cmd_printf("Shot                 %u, trigger %s\n", (unsigned)r.id, shot_trigger_name(r.trigger));
    print_time("Trigger event", r.t_trigger_us, ref);
    print_time("Radar detection", r.t_radar_us, ref);
    print_time("Microphone edge", r.t_mic_us, ref);
    print_time("Camera trigger", r.t_camera_us, ref);
    for (int c = 0; c < 2; c++) {
        const shot_shutter_t *s = &r.shutter[c];
        cmd_printf("Camera %c shutter      %u edge(s)\n", c == 0 ? 'A' : 'B', (unsigned)s->n_total);
        print_time("  open", s->open_us, ref);
        print_time("  close", s->close_us, ref);
    }
    cmd_printf("Flashes              %u x %u us, period %u us, delay %u us, camera_sync %s\n",
           (unsigned)r.n_flash, (unsigned)r.set.flash_width_us, (unsigned)r.set.flash_period_us,
           (unsigned)r.set.flash_delay_us, r.set.camera_sync == CAMERA_SYNC_DELAY ? "delay" : "strobe");
    for (uint32_t k = 0; k < r.n_flash; k++) {
        cmd_printf("  flash %2u            %lld us (%+lld us)\n", (unsigned)(k + 1), (long long)r.flash_us[k],
               (long long)(r.flash_us[k] - ref));
    }
    if (r.flash_error != NULL) cmd_printf("No flash: %s\n", r.flash_error);
    if (r.bank_mv >= 0) cmd_printf("Bank voltage before  %d.%02d V\n", r.bank_mv / 1000, (r.bank_mv % 1000) / 10);
    else cmd_printf("Bank voltage before  not measured\n");
    cmd_printf("Flashes in exposure  %s\n", r.flashes_in_exposure ? "yes" : "no");
    cmd_printf("Shutter time-out     %s\n", r.shutter_timeout ? "yes" : "no");
    cmd_printf("Microphone seen      %s\n", r.mic_seen ? "yes" : "no");
    cmd_printf("Aborted              %s\n", r.aborted ? "yes" : "no");
    if (r.radar_ok) {
        cmd_printf("Radar window         %u samples per channel from %lld us, %u missing\n",
               (unsigned)r.radar_n, (long long)r.radar_first_us, (unsigned)r.radar_missing);
    } else {
        cmd_printf("Radar window         no data\n");
    }
    return 0;
}

static int cmd_radar(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "restart") == 0) {
        const char *why = radar_restart();
        if (why != NULL) return refused(why);
        cmd_printf("The radar clocks started again. The detector is blanked for 5 s.\n");
        return 0;
    }
    if (argc != 1) return refused("Use: radar or radar restart.");
    radar_stats_t st;
    radar_get_stats(&st);
    mic_stats_t ms;
    mic_get_stats(&ms);
    cmd_printf("Radar                %s%s\n", st.running ? "running" : "NOT running", st.psram_ok ? "" : " (no PSRAM)");
    cmd_printf("Block RMS Q / I      %.6f / %.6f of full scale\n", (double)st.rms_q, (double)st.rms_i);
    cmd_printf("Block power          %.3e (noise floor %.3e)\n", (double)st.power, (double)st.floor);
    cmd_printf("Detections           %u (detector %s)\n", (unsigned)st.detections, st.detect_armed ? "armed" : "not armed");
    cmd_printf("Blocks               %u received, %u dropped, %u read errors\n",
           (unsigned)st.blocks, (unsigned)st.dropped, (unsigned)st.read_errors);
    cmd_printf("Clocks started at    %lld us\n", (long long)st.clocks_start_us);
    cmd_printf("Microphone           %s, %u edges, %u blanked, %u events, %u kept as a trigger\n",
           ms.enabled ? "listening" : "not listening", (unsigned)ms.edges, (unsigned)ms.blanked,
           (unsigned)ms.events, (unsigned)ms.captures);
    cmd_printf("Ring buffer          %u s of radar data and detector values\n", (unsigned)RADAR_RING_S);
    cmd_printf("Link lines dropped   %u\n", (unsigned)link_dropped());
    cmd_printf("Detection v0 is a placeholder. Its threshold and block count are first values.\n");
    return 0;
}

void shot_register_commands(void)
{
    const esp_console_cmd_t commands[] = {
        { .command = "ready", .help = "ready [seconds] | ready bench [seconds]: arm and wait for shots (default 30 s, "
                                      "maximum 600 s); while armed: ready [seconds] | ready auto [seconds] gives a "
                                      "new arm time from now", .func = &cmd_ready },
        { .command = "stop", .help = "Disarm and stop the sequencer (always operates)", .func = &cmd_stop },
        { .command = "trig", .help = "Manual trigger (only in READY)", .func = &cmd_trig },
        { .command = "shot", .help = "Show the sequencer state and the last shot record", .func = &cmd_shot },
        { .command = "radar", .help = "radar | radar restart: radar statistics, or start the radar clocks again",
          .func = &cmd_radar },
    };
    for (size_t k = 0; k < sizeof(commands) / sizeof(commands[0]); k++) {
        ESP_ERROR_CHECK(esp_console_cmd_register(&commands[k]));
    }
}
