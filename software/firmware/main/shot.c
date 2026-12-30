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
 *
 * 0.5.0 (controller-link.md section 8): the ball gate (R12) and the watch frames (R13).
 * - The gate: s_gate (watch_logic.h) under the spinlock s_gate_mux. The task decides each trigger with
 *   watch_trigger() and the event time. A spinlock, not a mutex: the trigger path stays free of waits.
 * - The watch frames: this task makes them, on a fixed schedule, only while the gate is closed (R13). Thus a
 *   trigger during the watch frames is always gated, and the shot path never waits for a watch frame. The watch
 *   flash goes only through strobe_watch_flash() (R11).
 * - Records: this task sends the 'watch' start and stop records and the 'state' records of the gate. The bank
 *   task sends the 'watch' tick records, so that a slow link never delays a watch frame. s_wrec_mx keeps the
 *   order start, tick, stop. The task sends a record only while the gate is closed, so a slow link can delay
 *   the watch frames but never a shot: at 'ball present' the records go first, then the gate opens.
 *
 * 0.8.0 (controller-link.md section 11): the calibration frames (command 'calframes'). This task makes them in READY
 * with the gate closed, in place of the watch frames. The flashes go only through strobe_cal_flash() (R14). The
 * frames never arm, never extend the arm time and never open the gate. The gate stays closed, so a trigger is gated.
 *
 * 0.12.0 (controller-link.md section 13, issue #504): the club flashes of a shot that the radar started. The decisions
 * are in club_logic.c. The flashes go only through strobe_flash(), one flash in each call.
 *
 * 0.13.0 (controller-link.md section 14, issue #286): with club_auto 1, the club speed that the radar task measures gives
 * the times of the flashes (club_speed() in club_logic.c).
 *
 * 0.14.0 (controller-link.md section 15, issue #546): with club_auto 2, each new estimate of the radar curve moves the
 * predicted impact (club_curve() in club_logic.c). A microphone edge that comes too early does not start the ball flashes.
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
#include "watch_logic.h"
#include "cal_logic.h"
#include "club_logic.h"

#define BIT_RADAR    (1u << 0)
#define BIT_MIC      (1u << 1)
#define BIT_MANUAL   (1u << 2)
#define BIT_STOP     (1u << 3)
#define BIT_READY    (1u << 4)
#define BIT_SHUT_A   (1u << 5)
#define BIT_SHUT_B   (1u << 6)
#define BIT_BALL     (1u << 7)   /* 0.5.0: 'ball present' (s_breq) */
#define BIT_GATE     (1u << 8)   /* 0.5.0: the console closed the gate ('ball absent') */
#define BIT_DISARM   (1u << 9)   /* 0.5.0: the command 'disarm' */
#define BIT_CAL      (1u << 10)  /* 0.8.0: 'calframes' (s_creq) */
#define BIT_SPEED    (1u << 11)  /* 0.13.0: a measurement of the club speed ended (radar_club_speed() has the value).
                                  * 0.14.0: also a new estimate of the radar curve (radar_club_curve()) */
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
#define CURVE_AFTER_PASS_US 10000       /* 0.14.0: the curve fit continues until this time after the pass */
#define FRAME_SPIN_US       1500        /* watch frames: the last part of the wait for a frame is a busy wait */
#define WATCH_LEAD_US       5000        /* frame 0 is this long after the watch start (first value) */
#define RADAR_GATED_HOLDOFF_US 250000   /* X1: after a gated radar trigger, the detector listens again after this
                                         * time (first value), so that a person at the tee gives few gated triggers */
#define BALL_DONE_WAIT_MS   3000        /* 'ball present': the task took the request; its records can wait */
#define BALL_LAST_WAIT_MS   50          /* recheck R4: after a failed cancel, the answer of the task comes soon */
#define BALL_STOP_TEXT      "The command 'stop' or 'disarm' came first. The ball gate stays closed."

/* TEMPORARY (issue #546): the real function is in radar.c, from the part of the radar curve. Remove it at the join. */
bool radar_club_curve(int64_t *pass_us, float *speed_mps, uint32_t *seq);
__attribute__((weak)) bool radar_club_curve(int64_t *pass_us, float *speed_mps, uint32_t *seq)
{
    (void)pass_us;
    (void)speed_mps;
    (void)seq;
    return false;
}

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
/* 0.5.0: 'stop' or 'disarm' came. The busy waits of the watch frames end at once. Cleared at the next arm. */
enum { HALT_NONE = 0, HALT_STOP, HALT_DISARM };
static atomic_int s_halt;               /* HALT_STOP or HALT_DISARM: which one came (the 'why' of a watch stop) */

/*
 * 0.5.0: the ball gate (R12) and the state of the watch frames, under s_gate_mux (a spinlock: the task reads it
 * on the trigger path). The console closes the gate ('ball absent', 'stop', 'disarm'); the task does the rest.
 */
static portMUX_TYPE s_gate_mux = portMUX_INITIALIZER_UNLOCKED;
static watch_gate_state_t s_gate;           /* gate NONE at start-up and in IDLE */
static bool s_watch_on;                     /* the watch frames run (copy of s_w_on for the console) */

/* 0.5.0: the last 64 gated triggers (tag: link_src_t), under s_hist_mux. */
static evring_t s_gated_ring;

/* 0.5.0: the counts of the running watch frames (s_wc_mux) and the order of the watch records (s_wrec_mx). */
static portMUX_TYPE s_wc_mux = portMUX_INITIALIZER_UNLOCKED;
static link_watch_counts_t s_wc;
static uint32_t s_w_refused;                /* s_wc_mux: watch flashes that the strobe module refused */
static const char *s_w_refused_why;         /* s_wc_mux */
static SemaphoreHandle_t s_wrec_mx;
static StaticSemaphore_t s_wrec_mx_buf;
static bool s_wtick_on;                     /* s_wrec_mx: the bank task sends tick records */
static int64_t s_wtick_next_us;             /* s_wrec_mx */

/* 0.5.0: 'ball present'. The console sets PENDING; the task takes it (TAKEN) at the end of a watch frame, or the
 * console cancels it after its wait. Only one of the two compare-and-swap operations can succeed. */
enum { BREQ_NONE = 0, BREQ_PENDING, BREQ_TAKEN, BREQ_OPENED, BREQ_CANCELLED, BREQ_DONE };
static atomic_int s_breq;
static SemaphoreHandle_t s_ball_done;
static StaticSemaphore_t s_ball_done_buf;
static const char *s_ball_why;              /* written by the task before s_ball_done */
static watch_ball_t s_ball_act;

/* 0.8.0: 'calframes'. The console writes s_cal_req, then sets PENDING. The task sets RUNNING, then NONE. The console
 * writes s_cal_req only while the state is NONE. */
enum { CREQ_NONE = 0, CREQ_PENDING, CREQ_RUNNING };
static atomic_int s_creq;
typedef struct {
    uint32_t cal;          /* number of the command, from 1 */
    uint32_t frames;
    uint32_t count;        /* the three calibration settings, read one time at the command */
    uint32_t width_us;
    uint32_t period_us;
} cal_req_t;
static cal_req_t s_cal_req;

/* 0.5.0: the gate and watch values of the last 'state' ready record (s_rec_mx). */
static link_gate_t s_sent_gate;
static bool s_sent_watch;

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
/* 0.5.0: the arm session (task-owned): mode and the settings at the start of the session. The five watch
 * settings cannot change outside IDLE (settings.c), so they stay the same for the session. */
static strobe_mode_t s_sess_mode;
static settings_t s_sess;
/* 0.5.0: the watch frames (task-owned). */
static bool s_w_on;
static int64_t s_w_start_us;
static uint32_t s_w_period_us;
static int64_t s_w_last_idx;
static bool s_w_have_flash;
static int64_t s_w_last_flash_us;
/* 0.8.0: the camera trigger of the last watch frame, for cal_start_us(). It stays through a stop of the watch frames
 * and a new arm, as s_w_period_us (the period of those frames). */
static bool s_w_have_cam;
static int64_t s_w_last_cam_us;
/* 0.8.0: the calibration frames (task-owned). The times of the last camera trigger and of the last sequence start stay
 * through 'stop', a fault and a new arm (as the times of R14 in the strobe module): the next frame, also of the next
 * command, keeps its distance to them. */
static bool s_c_have_cam;
static int64_t s_c_last_cam_us;
static bool s_c_have_flash;
static int64_t s_c_last_flash_us;       /* the start estimate of the strobe module: never early */
static shot_record_t s_cal_rec;         /* one calibration frame, for linkf_calframe() */
static int64_t s_radar_rearm_us;        /* X1: 0, or the time to arm the radar detector again after a gated trigger */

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
/* 0.5.0: ball gate and watch frames                                                                          */

static const char *disarm_reason(void);   /* defined with go_idle() */

static void gate_copy(watch_gate_state_t *g, bool *watch_on)
{
    portENTER_CRITICAL(&s_gate_mux);
    *g = s_gate;
    if (watch_on != NULL) *watch_on = s_watch_on;
    portEXIT_CRITICAL(&s_gate_mux);
}

static link_gate_t to_link_gate(watch_gate_t g)
{
    return g == WATCH_GATE_OPEN ? LINK_GATE_OPEN : g == WATCH_GATE_CLOSED ? LINK_GATE_CLOSED : LINK_GATE_NULL;
}

/* R12: closes the gate now (console or task). Returns true if it was open. */
static bool gate_close_now(void)
{
    portENTER_CRITICAL(&s_gate_mux);
    bool was_open = watch_gate_close(&s_gate);
    portEXIT_CRITICAL(&s_gate_mux);
    return was_open;
}

/* A gated trigger (console or task): its time and source in the ring, and the count of the watch frames. */
static void record_gated(uint32_t src, int64_t t_us)
{
    hist_push(&s_gated_ring, t_us, src);
    portENTER_CRITICAL(&s_wc_mux);
    s_wc.gated++;   /* the 'watch' records give the count since their start (reset at each start) */
    portEXIT_CRITICAL(&s_wc_mux);
}

/* The event time of a trigger bit (task). */
static int64_t trigger_time(uint32_t bit)
{
    int64_t t = (bit == BIT_RADAR) ? radar_detection_us() : (bit == BIT_MIC) ? mic_edge_us() : s_manual_us;
    return t != INT64_MIN ? t : esp_timer_get_time();
}

static uint32_t trigger_src(uint32_t bit)
{
    return bit == BIT_RADAR ? LINK_SRC_RADAR : bit == BIT_MIC ? LINK_SRC_MIC : LINK_SRC_MANUAL;
}

/* After a gated trigger the detector listens again (each detector gives one trigger per arm). */
static void rearm_detector(uint32_t bit)
{
    if (bit == BIT_RADAR && s_radar_on) {
        /* X1: with the gate closed, not at once. A person who puts the ball on the tee moves in the beam; the
         * detector listens again after RADAR_GATED_HOLDOFF_US (ready_housekeeping). Thus 'gated' counts
         * detections. Recheck R1: with the gate open (a trigger from before the opening), at once, as 0.4.0. */
        watch_gate_state_t g;
        gate_copy(&g, NULL);
        int64_t now = esp_timer_get_time();
        int64_t at = watch_radar_rearm_us(g.gate, now, RADAR_GATED_HOLDOFF_US);
        if (at <= now) {
            s_radar_rearm_us = 0;
            settings_t s;
            settings_get(&s);
            radar_detect_arm(s.radar_threshold, s.radar_blocks);
        } else {
            s_radar_rearm_us = at;
        }
    } else if (bit == BIT_MIC && s_mic_on) {
        mic_enable();
    }
}

/* Watch frames: waits for the two shutters, as wait_all(), but also ends at once on 'disarm'. */
static bool watch_wait_shutters(int64_t deadline_us)
{
    for (;;) {
        if ((s_pend & BITS_SHUT) == BITS_SHUT) return true;
        if ((s_pend & (BIT_STOP | BIT_DISARM)) || atomic_load(&s_halt)) return false;
        if (esp_timer_get_time() >= deadline_us) return false;
        absorb(ticks_until(deadline_us, READY_POLL_MS));
    }
}

/*
 * Watch frames: a precise wait for target_us. Blocking first, then a busy wait for the last FRAME_SPIN_US.
 * False at once on 'stop' or 'disarm' (also during the busy wait).
 */
static bool watch_wait_until(int64_t target_us)
{
    for (;;) {
        absorb(0);
        if ((s_pend & (BIT_STOP | BIT_DISARM)) || atomic_load(&s_halt)) return false;
        int64_t rem = target_us - esp_timer_get_time();
        if (rem <= 0) return true;
        if (rem > FRAME_SPIN_US + 1000) {
            absorb(pdMS_TO_TICKS((uint32_t)((rem - FRAME_SPIN_US) / 1000)));
        } else {
            while (esp_timer_get_time() < target_us) {
                if (atomic_load(&s_halt)) return false;   /* busy wait: at most FRAME_SPIN_US + 1 ms on core 1 */
            }
            return true;
        }
    }
}

/*
 * A 'state' ready record with the pair (gate, watch), if the pair is not the pair of the last record (section
 * 8.5). seconds: the arm time that remains, rounded up. No record if the strobe is not armed any more (the
 * sequencer goes to IDLE and sends 'state' idle). Task only; never with the gate open (it can wait for the link).
 */
static void send_state_if_changed(link_gate_t gate, bool watch)
{
    xSemaphoreTake(s_rec_mx, portMAX_DELAY);
    if (gate != s_sent_gate || watch != s_sent_watch) {
        strobe_status_t st;
        strobe_get_status(&st);
        if (strcmp(st.state, "armed") == 0) {
            link_state_ready(strobe_mode_name(s_sess_mode), st.seconds_left, gate, watch);
            s_sent_gate = gate;
            s_sent_watch = watch;
        }
    }
    xSemaphoreGive(s_rec_mx);
}

static void watch_start(void)
{
    s_w_period_us = watch_period_us(s_sess.watch_hz);
    /* 0.8.0: one watch period or more after the last calibration camera trigger. No change in any other case. */
    s_w_start_us = cal_watch_start_us(esp_timer_get_time() + WATCH_LEAD_US, s_c_have_cam, s_c_last_cam_us,
                                      s_w_period_us);
    s_w_last_idx = -1;
    s_w_on = true;
    portENTER_CRITICAL(&s_gate_mux);
    s_watch_on = true;
    portEXIT_CRITICAL(&s_gate_mux);
    xSemaphoreTake(s_wrec_mx, portMAX_DELAY);
    portENTER_CRITICAL(&s_wc_mux);
    memset(&s_wc, 0, sizeof(s_wc));
    portEXIT_CRITICAL(&s_wc_mux);
    s_wtick_on = true;
    s_wtick_next_us = s_w_start_us + 1000000;
    link_watch_start(s_w_start_us, s_w_period_us, s_sess.watch_flash_div, s_sess.watch_flash_width_us);
    xSemaphoreGive(s_wrec_mx);
}

/* why: "ball present", "disarm", "stop", "fault" (section 8.5) or "calibration" (0.8.0, section 11.4). */
static void watch_stop(const char *why)
{
    if (!s_w_on) {
        return;
    }
    s_w_on = false;
    portENTER_CRITICAL(&s_gate_mux);
    s_watch_on = false;
    portEXIT_CRITICAL(&s_gate_mux);
    xSemaphoreTake(s_wrec_mx, portMAX_DELAY);
    /* Recheck R5: a 'stop' or 'disarm' that came during a 'ball present' gives its own why. */
    int halt = atomic_load(&s_halt);
    if (strcmp(why, "ball present") == 0 && halt != HALT_NONE) {
        why = (halt == HALT_STOP) ? "stop" : "disarm";
    }
    s_wtick_on = false;
    link_watch_counts_t c;
    portENTER_CRITICAL(&s_wc_mux);
    c = s_wc;
    portEXIT_CRITICAL(&s_wc_mux);
    link_watch_stop(&c, why);
    xSemaphoreGive(s_wrec_mx);
}

/* Bank task: one 'watch' tick record each second while the watch frames run (counts from the start). */
static void watch_tick_poll(void)
{
    if (s_wrec_mx == NULL) {
        return;
    }
    xSemaphoreTake(s_wrec_mx, portMAX_DELAY);
    int64_t now = esp_timer_get_time();
    if (s_wtick_on && now >= s_wtick_next_us) {
        while (s_wtick_next_us <= now) {
            s_wtick_next_us += 1000000;   /* a late tick does not cause more ticks */
        }
        link_watch_counts_t c;
        portENTER_CRITICAL(&s_wc_mux);
        c = s_wc;
        portEXIT_CRITICAL(&s_wc_mux);
        link_watch_tick(&c);
    }
    xSemaphoreGive(s_wrec_mx);
}

/*
 * READY, gate closed or after a change of the gate: R13 decides if the watch frames run. The 'state' record of a
 * new pair goes first, then the 'watch' start record. Task only, never with the gate open.
 */
static void watch_update(const char *stop_why)
{
    watch_gate_state_t g;
    gate_copy(&g, NULL);
    bool want = watch_frames_run(s_sess_mode, true, s_sess.ball_gate, g.gate, s_sess.watch_hz);
    if (!want) {
        watch_stop(stop_why);
    } else {
        /* M3 (b): an extension record between the 'state' record and watch_start() shows watch true. */
        portENTER_CRITICAL(&s_gate_mux);
        s_watch_on = true;
        portEXIT_CRITICAL(&s_gate_mux);
    }
    send_state_if_changed(to_link_gate(g.gate), want);
    if (want && !s_w_on) {
        watch_start();
    }
}

/* Answers a 'ball present' that waits, if the task can take it. why NULL: the answer of the task is act. */
static bool ball_take(void)
{
    int expected = BREQ_PENDING;
    return atomic_compare_exchange_strong(&s_breq, &expected, BREQ_TAKEN);
}

/* Recheck R4: DONE, not NONE: the console sets NONE after it read the answer, so a new request of the console is
 * never overwritten by the task. */
static void ball_answer(watch_ball_t act, const char *why)
{
    s_ball_act = act;
    s_ball_why = why;
    atomic_store(&s_breq, BREQ_DONE);
    xSemaphoreGive(s_ball_done);
}

/* A 'ball present' that came when the task cannot open the gate (IDLE, a shot, the lock-out). */
static void ball_refuse_pending(const char *why)
{
    s_pend &= ~BIT_BALL;
    if (ball_take()) {
        ball_answer(WATCH_BALL_REFUSE, why);
    }
}

/*
 * Section 8.4, 'ball present', in the task, at the end of a watch frame: stop the watch frames, send the 'watch'
 * stop record and the 'state' record, then open the gate for ball_hold_s. The records go first: until the gate
 * opens, a trigger is gated, so a slow link never delays a shot.
 */
static void ball_present_task(void)
{
    s_pend &= ~BIT_BALL;
    if (!ball_take()) {
        return;   /* the console cancelled it */
    }
    const char *why = NULL;
    watch_gate_state_t g;
    gate_copy(&g, NULL);
    watch_ball_t act = watch_ball_present(false, true, s_sess_mode, s_sess.ball_gate, g.gate, &why);
    if (act == WATCH_BALL_OPEN && ((s_pend & (BIT_STOP | BIT_DISARM)) || atomic_load(&s_halt))) {
        act = WATCH_BALL_REFUSE;
        why = BALL_STOP_TEXT;
    }
    if (act == WATCH_BALL_OPEN && !strobe_is_armed()) {
        act = WATCH_BALL_REFUSE;
        why = "The strobe is not armed. The ball gate stays closed.";
    }
    if (act == WATCH_BALL_OPEN) {
        watch_stop("ball present");
        send_state_if_changed(LINK_GATE_OPEN, false);
        /* F1: no stale shutter bits of the watch frames into the next shot. */
        absorb(0);
        s_pend &= ~BITS_SHUT;
        /* F3, F5: the records can wait for the link. Open only if no 'stop' or 'disarm' came in this time
         * (stop_now() and shot_on_disarm() set s_halt before they close the gate) and the console still waits. */
        bool opened = false;
        int taken = BREQ_TAKEN;
        portENTER_CRITICAL(&s_gate_mux);
        /* Recheck R4: TAKEN -> OPENED by compare-and-swap, so the console cannot cancel after this point. */
        if (atomic_load(&s_halt) == HALT_NONE && atomic_compare_exchange_strong(&s_breq, &taken, BREQ_OPENED)) {
            watch_gate_open(&s_gate, esp_timer_get_time(), s_sess.ball_hold_s);
            opened = (s_gate.gate == WATCH_GATE_OPEN);
        }
        portEXIT_CRITICAL(&s_gate_mux);
        if (opened) {
            /* Recheck R1: no radar hold-off with the gate open: the detector listens at once. */
            if (s_radar_rearm_us != 0) {
                s_radar_rearm_us = 0;
                if (s_radar_on) {
                    settings_t rs;
                    settings_get(&rs);
                    radar_detect_arm(rs.radar_threshold, rs.radar_blocks);
                }
            }
        } else {
            act = WATCH_BALL_REFUSE;
            why = BALL_STOP_TEXT;
            if (!atomic_load(&s_halt)) {
                watch_update("stop");   /* F5: the console gave up: a 'state' record corrects the "open" record */
            }
        }
    }
    ball_answer(act, why);
}

/*
 * One watch frame (section 8.3): frame idx at due_us. Both camera triggers with one register write; a watch flash
 * if the frame is lit; then the end of the frame: the trigger low, and the two shutters closed or
 * shutter_timeout_us. Returns at once on 'stop' or 'disarm'. Triggers that come during the frame stay in s_pend
 * (the gate is closed, so the loop gates them after the frame).
 */
static void watch_frame(int64_t idx, int64_t due_us)
{
    settings_t s;
    settings_get(&s);   /* camera timing: the values now (they can change in READY); watch values: the session */
    bool lit = watch_frame_lit(idx, s_sess.watch_flash_div);
    if (!watch_wait_until(due_us)) {
        return;
    }
    if (watch_frame_too_late(due_us, s_w_period_us, esp_timer_get_time())) {
        s_w_last_idx = idx;   /* contract section 6: skipped, so that the app finds the right index */
        return;
    }
    s_pend &= ~BITS_SHUT;
    camera_window_open(s.shutter_open_level);
    int64_t t_cam = camera_trigger(s.trigger_high_us);
    s_w_have_cam = true;
    s_w_last_cam_us = t_cam;
    s_w_last_idx = idx;
    portENTER_CRITICAL(&s_wc_mux);
    s_wc.frames++;
    portEXIT_CRITICAL(&s_wc_mux);

    shot_shutter_t a, b;
    if (lit) {
        int64_t flash_at = INT64_MIN;
        if (s.camera_sync == CAMERA_SYNC_STROBE) {
            if (watch_wait_shutters(t_cam + s.shutter_timeout_us)) {
                camera_window_read(&a, &b);
                int64_t both = (a.open_us != INT64_MIN && b.open_us != INT64_MIN)
                               ? (a.open_us > b.open_us ? a.open_us : b.open_us) : esp_timer_get_time();
                flash_at = both + s.flash_delay_us;
            } else if (!(s_pend & (BIT_STOP | BIT_DISARM)) && !atomic_load(&s_halt)) {
                portENTER_CRITICAL(&s_wc_mux);
                s_wc.no_shutter++;   /* as a shot: no flash if the shutters are not open in time */
                portEXIT_CRITICAL(&s_wc_mux);
            }
        } else {
            flash_at = t_cam + s.camera_delay_us;
        }
        if (flash_at != INT64_MIN && !watch_flash_plan(flash_at, s_w_have_flash, s_w_last_flash_us, &flash_at)) {
            /* Contract section 7: R11 would move the flash more than 200 us: no flash on this frame. */
            portENTER_CRITICAL(&s_wc_mux);
            s_wc.late++;
            portEXIT_CRITICAL(&s_wc_mux);
            flash_at = INT64_MIN;
        }
        if (flash_at != INT64_MIN) {
            if (watch_wait_until(flash_at)) {
                strobe_record_t sr;
                /* the microphone and the radar ignore the watch flash too (whole form, blank.h) */
                blank_begin(s.mic_blank != 0, s.mic_blank_after_us, false);
                const char *why = strobe_watch_flash(s_sess.watch_flash_width_us, &sr);   /* R11: H1 */
                blank_end_after_strobe();
                portENTER_CRITICAL(&s_wc_mux);
                if (why == NULL) {
                    s_wc.flashes++;
                } else {
                    s_w_refused++;
                    s_w_refused_why = why;
                }
                portEXIT_CRITICAL(&s_wc_mux);
                if (why == NULL) {
                    s_w_have_flash = true;
                    s_w_last_flash_us = sr.first_start_us;
                }
            }
        }
    }

    /* The end of the frame (section 8.4): the trigger low, and both shutters closed or shutter_timeout_us. */
    int64_t end_min = t_cam + s.trigger_high_us;
    int64_t end_max = t_cam + s.shutter_timeout_us;
    if (end_max < end_min) end_max = end_min;
    for (;;) {
        if ((s_pend & (BIT_STOP | BIT_DISARM)) || atomic_load(&s_halt)) break;
        int64_t now = esp_timer_get_time();
        if (now >= end_max) break;
        if (now >= end_min) {
            camera_window_read(&a, &b);
            if (a.close_us != INT64_MIN && b.close_us != INT64_MIN) break;
        }
        absorb(pdMS_TO_TICKS(1));
    }
    camera_window_close(&a, &b);
    absorb(0);                 /* F1: the shutter bits of this frame do not go into a later shot */
    s_pend &= ~BITS_SHUT;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* 0.8.0: calibration frames (controller-link.md section 11, rule R14)                                        */

/* Ends the command that waits, if there is one: nothing was triggered. The 'cal' end record gives the reason. */
static void cal_refuse_pending(const char *why)
{
    s_pend &= ~BIT_CAL;
    int expected = CREQ_PENDING;
    if (atomic_compare_exchange_strong(&s_creq, &expected, CREQ_RUNNING)) {
        uint32_t cal = s_cal_req.cal;
        atomic_store(&s_creq, CREQ_NONE);
        link_cal_end(cal, 0, 0, false, why);
    }
}

/*
 * Why the calibration frames must end now, or NULL: a fault, 'stop', 'disarm', or the end of the arm time. The text
 * of a fault comes first, as in go_idle(). Takes the mutex of the strobe module for a short time.
 */
static const char *cal_abort_why(void)
{
    static char text[360];
    bool armed = strobe_is_armed();   /* before the fault count: the monitor changes both under one lock */
    if (strobe_fault_count() != s_ready_faults) {
        strobe_fault_text(text, sizeof(text));
        return text;
    }
    if (!armed) {
        strobe_status_t st;
        strobe_get_status(&st);
        if (st.fault_latched) {   /* a fault that the monitor did not report, for example the pulse generator */
            snprintf(text, sizeof(text), "The strobe module has a fault: %s Type 'status'.", st.last_fault);
            return text;
        }
    }
    int halt = atomic_load(&s_halt);
    if (halt == HALT_STOP || (s_pend & BIT_STOP)) {
        return "The command 'stop' was given.";
    }
    if (halt == HALT_DISARM || (s_pend & BIT_DISARM) || !armed) {
        return disarm_reason();
    }
    return NULL;
}

/*
 * Waits until target_us (a camera trigger). Examines cal_abort_why() at least every READY_POLL_MS, and 'stop',
 * 'disarm' and s_halt also in the busy wait at the end (watch_wait_until()). Returns NULL at target_us, or the reason.
 */
static const char *cal_wait_until(int64_t target_us)
{
    for (;;) {
        absorb(0);
        const char *why = cal_abort_why();
        if (why != NULL) return why;
        int64_t early = target_us - FRAME_SPIN_US - 1000;
        if (esp_timer_get_time() >= early) break;
        absorb(ticks_until(early, READY_POLL_MS));
    }
    if (!watch_wait_until(target_us)) {
        const char *why = cal_abort_why();
        return why != NULL ? why : disarm_reason();
    }
    return NULL;
}

/*
 * One calibration frame: frame k with the due time due_us (cal_frame_due_us()). The camera trigger and the time of the
 * flashes are those of a shot; the end of the frame is that of a watch frame. *frames and *flashes count what the
 * firmware gave. Returns NULL if the next frame can come, or the reason why the frames end. A frame that was
 * triggered always gives its 'calframe' record. *lit: false if the frame got no flashes.
 */
static const char *cal_frame(const cal_req_t *q, uint32_t k, int64_t due_us, uint32_t *frames, uint32_t *flashes,
                             bool *lit)
{
    shot_record_t *r = &s_cal_rec;
    const char *why = cal_wait_until(due_us);
    if (why != NULL) {
        return why;
    }
    if (cal_frame_too_late(k, due_us, esp_timer_get_time())) {
        return CAL_TEXT_LATE;
    }
    memset(r, 0, sizeof(*r));
    settings_get(&r->set);   /* the camera timing: the values now. The flashes: the values of the command. */
    r->set.flash_count = q->count;
    r->set.flash_width_us = q->width_us;
    r->set.flash_period_us = q->period_us;
    const settings_t *s = &r->set;

    s_pend &= ~BITS_SHUT;
    camera_window_open(s->shutter_open_level);
    r->t_camera_us = camera_trigger(s->trigger_high_us);
    s_c_have_cam = true;
    s_c_last_cam_us = r->t_camera_us;
    (*frames)++;
    portENTER_CRITICAL(&s_bank_mux);
    r->bank_mv = s_bank_mv;
    r->bank_t_us = s_bank_t_us;
    portEXIT_CRITICAL(&s_bank_mux);

    /* The time of the first flash: the rules of a shot (run_shot()). */
    int64_t flash_at = INT64_MIN;
    if (s->camera_sync == CAMERA_SYNC_STROBE) {
        if (watch_wait_shutters(r->t_camera_us + s->shutter_timeout_us)) {
            camera_window_read(&r->shutter[0], &r->shutter[1]);
            int64_t both = shot_both_open_us(r);
            flash_at = (both != INT64_MIN ? both : esp_timer_get_time()) + s->flash_delay_us;
        } else if (!(s_pend & (BIT_STOP | BIT_DISARM)) && !atomic_load(&s_halt)) {
            r->shutter_timeout = true;
            r->flash_error = "The two shutters were not open within shutter_timeout_us. No flash was given.";
        }
    } else {
        flash_at = r->t_camera_us + s->camera_delay_us;
    }
    /* A start too near the last sequence moves by 5 ms or less, or the frame gets no flash and the next frames come. */
    if (flash_at != INT64_MIN && !cal_flash_plan(flash_at, s_c_have_flash, s_c_last_flash_us, &flash_at)) {
        r->flash_error = CAL_TEXT_TOO_NEAR;
        flash_at = INT64_MIN;
    }
    /* False at once on 'stop' or 'disarm'. After a fault or the end of the arm time the strobe module refuses. */
    if (flash_at != INT64_MIN && watch_wait_until(flash_at)) {
        strobe_record_t sr;
        /* The microphone and the radar ignore the flashes, as those of a shot (blank.h, the per-flash form). */
        blank_begin(s->mic_blank != 0, s->mic_blank_after_us, true);
        const char *refused_why = strobe_cal_flash(q->count, q->width_us, q->period_us, &sr);   /* R14: H1 */
        blank_end_after_strobe();
        if (refused_why != NULL) {
            r->flash_error = refused_why;
            why = CAL_TEXT_REFUSED;
        } else {
            s_c_have_flash = true;
            s_c_last_flash_us = sr.first_start_us;
            r->n_flash = sr.count;
            for (uint32_t i = 0; i < sr.count && i < STROBE_COUNT_MAX; i++) {
                r->flash_us[i] = sr.first_start_us + sr.start_offset_us[i];
            }
            *flashes += sr.count;
        }
    }

    /* The end of the frame, as a watch frame: the trigger low, and both shutters closed or shutter_timeout_us. A
     * sequence that ends later than that gets CLOSE_EXTRA_US for the close edges, as a shot. */
    int64_t end_min = r->t_camera_us + s->trigger_high_us;
    int64_t end_max = r->t_camera_us + s->shutter_timeout_us;
    if (r->n_flash > 0) {
        int64_t last_end = r->flash_us[r->n_flash - 1] + s->flash_width_us + CLOSE_EXTRA_US;
        if (end_max < last_end) end_max = last_end;
    }
    if (end_max < end_min) end_max = end_min;
    for (;;) {
        if ((s_pend & (BIT_STOP | BIT_DISARM)) || atomic_load(&s_halt)) break;
        int64_t now = esp_timer_get_time();
        if (now >= end_max) break;
        if (now >= end_min) {
            camera_window_read(&r->shutter[0], &r->shutter[1]);
            if (r->shutter[0].close_us != INT64_MIN && r->shutter[1].close_us != INT64_MIN) break;
        }
        absorb(pdMS_TO_TICKS(1));
    }
    camera_window_close(&r->shutter[0], &r->shutter[1]);
    absorb(0);                 /* F1: the shutter bits of this frame do not go into a later frame or shot */
    s_pend &= ~BITS_SHUT;
    r->flashes_in_exposure = shot_flashes_in_exposure(r);
    if (r->n_flash == 0) {
        /* No flash: 'stop', 'disarm', a fault or the end of the arm time gives the reason of the end, if one of them
         * occurred. A frame without its shutters, or with a sequence too near the last one, does not end the frames. */
        *lit = false;
        const char *halt_why = cal_abort_why();
        if (halt_why != NULL) {
            why = halt_why;
        }
        if (r->flash_error == NULL) {
            r->flash_error = why != NULL ? why : disarm_reason();
        }
    }
    link_calframe(q->cal, k, q->frames, r);
    return why;
}

/*
 * Section 11.3, 'calframes', in the task, in READY: stop the watch frames, make the calibration frames, then the
 * watch frames again. If the state changed since the console accepted the command, only the 'cal' end record goes out.
 * It never arms, never changes the arm time and never opens the gate. After 'stop', 'disarm', a fault or the end of
 * the arm time, the READY loop goes to IDLE as usual.
 */
static void cal_frames_task(void)
{
    watch_gate_state_t g;
    gate_copy(&g, NULL);
    const char *why = cal_abort_why();
    if (why == NULL && (s_sess_mode != STROBE_MODE_NORMAL || s_sess.ball_gate != 1 || g.gate != WATCH_GATE_CLOSED)) {
        why = CAL_TEXT_NOT_READY;
    }
    if (why != NULL) {
        cal_refuse_pending(why);
        return;
    }
    s_pend &= ~BIT_CAL;
    int expected = CREQ_PENDING;
    if (!atomic_compare_exchange_strong(&s_creq, &expected, CREQ_RUNNING)) {
        return;
    }
    const cal_req_t q = s_cal_req;   /* the console does not write it while the state is RUNNING */

    if (s_w_on) {
        watch_stop("calibration");   /* the last watch frame has ended: this task made it */
    }
    /* Also without watch frames: after a 'ball absent' that this task did not serve yet, the last record has the open
     * gate. No record if the pair is the same. */
    send_state_if_changed(LINK_GATE_CLOSED, false);
    uint32_t used = strobe_cal_used();
    int64_t start_us = cal_start_us(esp_timer_get_time() + WATCH_LEAD_US, s_c_have_cam, s_c_last_cam_us,
                                    s_w_have_cam, s_w_last_cam_us, s_w_period_us);
    link_cal_start(q.cal, q.frames, start_us, q.count, q.width_us, q.period_us, used);

    uint32_t frames = 0, flashes = 0;
    bool lit = true;
    for (uint32_t k = 0; k < q.frames && why == NULL; k++) {
        /* A late frame moves the frames after it: never less than CAL_FRAME_PERIOD_US from the last real trigger. */
        int64_t due_us = cal_frame_due_us(start_us, k, s_c_have_cam, s_c_last_cam_us);
        why = cal_frame(&q, k, due_us, &frames, &flashes, &lit);
    }
    /* A 'stop', a disarm, a fault or the end of the arm time in the last frame after its flashes: cal_frame() gives no
     * reason, but the frame can be cut and the session ends. The end record tells it. */
    if (why == NULL) {
        why = cal_abort_why();
    }
    /* NONE before the record: when the computer reads the record, the console accepts the next command. */
    atomic_store(&s_creq, CREQ_NONE);
    link_cal_end(q.cal, frames, flashes, why == NULL && lit, why);
    if (cal_abort_why() == NULL) {
        watch_update("stop");   /* the gate is closed: the 'state' record and the watch frames again, new counts */
    }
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

/* watch_why (0.5.0): the 'why' of the 'watch' stop record: "stop" or "disarm"; a fault gives "fault". */
static void go_idle(const char *reason, const char *watch_why)
{
    strobe_disarm();          /* ARM low whenever the system does not wait for a shot. Always succeeds. */
    detectors_off();
    camera_idle();
    shot_shutter_t a, b;
    camera_window_close(&a, &b);
    s_pend &= ~(BITS_TRIG | BITS_SHUT | BIT_STOP | BIT_GATE | BIT_DISARM | BIT_CAL);
    s_active = false;
    s_bank_on = false;
    /* 0.5.0, R12: the end of the arm closes the gate; a 'ball present' that waits is refused. */
    portENTER_CRITICAL(&s_gate_mux);
    watch_gate_end(&s_gate);
    portEXIT_CRITICAL(&s_gate_mux);
    ball_refuse_pending("The sequencer went to IDLE. The ball gate stays closed.");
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
    cal_refuse_pending(reason);   /* 0.8.0: a 'calframes' that waits gets its 'cal' end record */
    watch_stop(fault ? "fault" : watch_why);   /* 0.5.0: the 'watch' stop record comes before 'state' idle */
    xSemaphoreTake(s_rec_mx, portMAX_DELAY);
    set_state(SQ_IDLE);
    s_sent_gate = LINK_GATE_NULL;
    s_sent_watch = false;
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
    s_active = true;
    s_bank_on = true;
    set_state(SQ_READY);
    /* 0.5.0: the gate is closed (R12: closed at the start of the shot). The 'state' record of the new pair and
     * the watch frames come before the detectors listen; until then, no trigger can come (as review F1). */
    watch_update("stop");
    detectors_arm(&s);
    s_next_cal_us = 0;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* One shot                                                                                                   */

/* 0.12.0: with camera_sync delay the controller does not know the exposures (shot_exposure_known()). */
static const char *exposure_text(const shot_record_t *r)
{
    return !shot_exposure_known(r) ? "not known" : r->flashes_in_exposure ? "yes" : "no";
}

/* Gives one sequence through strobe_flash() (H1) with the blanks. Returns NULL or the reason of the refusal. */
static const char *shot_flash(const settings_t *s, uint32_t count, uint32_t period_us, strobe_record_t *sr)
{
    /* 0.6.0 (issue #162): the microphone is blanked only near each flash (blank_logic.h). */
    blank_begin(s->mic_blank != 0, s->mic_blank_after_us, true);
    const char *why = strobe_flash(count, s->flash_width_us, period_us, sr);
    blank_end_after_strobe();
    return why;
}

/* 0.12.0: waits until until_us, or until 'stop' or the microphone edge arrives (0.13.0: or the club speed). The last part
 * is a busy wait that also looks for them, so that the ball flashes start immediately after the edge. */
static void club_wait(int64_t until_us)
{
    while (!(s_pend & (BIT_STOP | BIT_MIC | BIT_SPEED))) {
        int64_t rem = until_us - esp_timer_get_time();
        if (rem <= 0) return;
        absorb(rem > SPIN_US + 1000 ? pdMS_TO_TICKS((uint32_t)((rem - SPIN_US) / 1000)) : 0);
    }
}

/* 0.14.0: puts the last estimate of the radar curve into the record. True if it is a new one since the last call of this
 * step (*have and *seq are the state of the caller). No wait. */
static bool curve_update(shot_record_t *r, bool *have, uint32_t *seq)
{
    int64_t pass_us;
    float mps;
    uint32_t n;
    if (!r->curve || !radar_club_curve(&pass_us, &mps, &n) || (*have && n == *seq)) {
        return false;
    }
    *have = true;
    *seq = n;
    r->club_pass_us = pass_us;
    r->club_speed_mps = mps;
    return true;
}

/* 0.13.0: the values that the club speed or the curve gave to the plan. */
static void record_plan(shot_record_t *r, const club_plan_t *p)
{
    r->impact_pred_us = p->impact_us;
    if (p->impact_us != INT64_MIN) {
        r->auto_count = p->ball_count;
        r->auto_period_us = p->ball_period_us;
    }
}

/*
 * 0.12.0 (club_logic.h): the club flashes, until the microphone edge, the predicted time, the end of mic_wait_ms or
 * 'stop'. Returns the time of the first ball flash and what starts it (*start), or INT64_MIN if there are no ball flashes
 * (flash_error has the reason; NULL after 'stop').
 */
static int64_t club_flashes(shot_record_t *r, int64_t earliest_us, ball_start_t *start)
{
    club_plan_t p;
    club_begin(&p, &r->set, r->t_radar_us, earliest_us);
    bool have = false;      /* 0.14.0: curve_update() */
    uint32_t seq = 0;
    for (;;) {
        absorb(0);
        s_pend &= ~BIT_SPEED;   /* only a wake-up; before radar_club_speed(), so that no value is lost */
        bool edge = (s_pend & BIT_MIC) != 0;
        int64_t edge_us = edge ? mic_edge_us() : INT64_MIN;
        if (curve_update(r, &have, &seq)) {   /* 0.14.0: before the decision about the edge */
            club_curve(&p, &r->set, r->club_pass_us, r->club_speed_mps, esp_timer_get_time());
            record_plan(r, &p);
        }
        if (edge && !(s_pend & BIT_STOP) && club_edge_early(&p, edge_us)) {
            /* 0.14.0: not the impact. The next edge can still start the ball flashes. */
            s_pend &= ~BIT_MIC;
            if (r->mic_early++ == 0) r->t_mic_early_us = edge_us;
            mic_listen_again(CLUB_EARLY_HOLDOFF_US);
            continue;
        }
        if (p.curve) {
            int64_t now = esp_timer_get_time();
            if (p.speed_wait && !edge && now >= p.speed_until_us) {
                club_speed(&p, &r->set, 0.0f, now);   /* no estimate: the settings */
            }
        } else if (p.speed_wait && !edge) {   /* 0.13.0: an edge before the speed is known: the settings give the ball flashes */
            float mps;
            int64_t now = esp_timer_get_time();
            bool known = radar_club_speed(&mps);
            if (known || now >= p.speed_until_us) {
                club_speed(&p, &r->set, known ? mps : 0.0f, now);
                r->club_speed_mps = p.speed_mps;
                record_plan(r, &p);
            }
        }
        int64_t until;
        switch (club_next(&p, esp_timer_get_time(), (s_pend & BIT_STOP) != 0, edge, edge_us, &until)) {
        case CLUB_WAIT:
            club_wait(until);
            break;
        case CLUB_FLASH: {
            strobe_record_t sr;
            const char *why = shot_flash(&r->set, 1, r->set.flash_period_us, &sr);
            if (why != NULL) {
                r->club_flash_error = why;
                club_flash_refused(&p);
            } else {
                if (r->n_club < STROBE_COUNT_MAX) r->club_flash_us[r->n_club++] = sr.first_start_us;
                club_flash_given(&p, sr.first_start_us);
            }
            break;
        }
        case CLUB_BALL:
            s_pend &= ~BIT_MIC;
            r->t_mic_us = edge_us;
            r->mic_seen = true;
            *start = BALL_START_MIC;
            return club_ball_us(&p, esp_timer_get_time());
        case CLUB_PREDICTED:
            /* A later edge does not start the ball flashes. COLLECT still takes its time for the record. */
            *start = BALL_START_PREDICTED;
            return club_ball_us(&p, esp_timer_get_time());
        case CLUB_END:
            r->flash_error = club_end_text(&p);
            return INT64_MIN;
        case CLUB_STOP:
        default:
            return INT64_MIN;
        }
    }
}

/* gate_open (0.5.0): the ball gate was open for this shot (the record field 'gate'). */
static void run_shot(uint32_t src_bit, bool gate_open)
{
    shot_record_t *r = &s_rec;
    memset(r, 0, sizeof(*r));
    settings_get(&r->set);   /* the settings of this shot */
    r->id = ++s_shot_id;
    r->t_radar_us = r->t_mic_us = r->t_trigger_us = r->t_camera_us = INT64_MIN;
    r->radar_first_us = INT64_MIN;
    r->impact_pred_us = INT64_MIN;
    r->club_pass_us = r->t_mic_early_us = INT64_MIN;
    r->gate_open = gate_open;
    const settings_t *s = &r->set;

    /* TRIGGERED: the camera trigger first (no lock on this path), the record after. */
    s_pend &= ~BITS_SHUT;   /* F1: no stale shutter bit (watch_frame() and ball_present_task() also absorb them) */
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
        /* The microphone stays enabled: its edge is the impact time (wait up to mic_wait_ms).
         * 0.6.0: count the blanked edges of this shot only (not those of a watch flash before it). The flashes of
         * this shot come after this point. */
        mic_blank_clear();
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
    r->curve = r->trigger == TRIG_RADAR && club_curve_applies(s);   /* 0.14.0 */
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

    /* 0.12.0: the club flashes, if the radar started the shot and club_flash_count is not 0 (0.13.0: with club_auto, also
     * the wait for the edge with no club flash). camera_delay_us has no
     * effect then: club_delay_us and the microphone edge give the times. */
    bool club = club_applies(s, r->trigger);
    ball_start_t start = BALL_START_NONE;
    if (club && flash_at != INT64_MIN && !(s_pend & BIT_STOP)) {
        set_state(SQ_FLASH);
        flash_at = club_flashes(r, s->camera_sync == CAMERA_SYNC_STROBE ? flash_at : esp_timer_get_time(),
                                &start);
    }

    /* FLASH: only through strobe_flash() (H1). */
    if (flash_at != INT64_MIN && !(s_pend & BIT_STOP)) {
        set_state(SQ_FLASH);
        if (wait_until_us(flash_at)) {
            strobe_record_t sr;
            const char *why = shot_flash(s, shot_ball_count(r), shot_ball_period_us(r), &sr);
            if (why != NULL) {
                r->flash_error = why;
            } else {
                r->n_flash = sr.count;
                r->ball_start = start;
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
    /* With club flashes, the wait for the microphone is over (club_flashes()). If the shutters did not open, there was no
     * wait, so the shot waits here. After the predicted start, the shot waits here for the time of a later edge. */
    bool predicted = (start == BALL_START_PREDICTED);
    bool mic_done = (r->trigger != TRIG_RADAR || !s->mic_enable || r->mic_seen
                     || (club && !r->shutter_timeout && !predicted));
    bool close_done = false, radar_done = false;
    /* 0.14.0: the curve fit continues until CURVE_AFTER_PASS_US after the pass. The last estimate goes into the record.
     * Only the record waits for it: the ball flashes were given before this loop. */
    bool have = false;
    uint32_t seq = 0;
    while (!(mic_done && close_done && radar_done)) {
        absorb(pdMS_TO_TICKS(1));
        (void)curve_update(r, &have, &seq);
        now = esp_timer_get_time();
        if (s_pend & BIT_STOP) {
            r->aborted = true;
            break;
        }
        if (!mic_done) {
            /* 0.12.0: with predicted ball flashes, an edge after mic_wait_ms is not of this shot. */
            if ((s_pend & BIT_MIC) && (!predicted || mic_edge_us() <= mic_end)) {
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
            int64_t need = radar_end;
            if (r->club_pass_us != INT64_MIN && r->club_pass_us + CURVE_AFTER_PASS_US + RADAR_BLOCK_US > need) {
                need = r->club_pass_us + CURVE_AFTER_PASS_US + RADAR_BLOCK_US;   /* one block: the time of its fit */
            }
            radar_done = !rs.running || (newest != INT64_MIN && newest >= need)
                         || now >= radar_end + RADAR_WAIT_EXTRA_US;
        }
    }
    mic_disable();
    s_mic_on = false;
    if (!r->mic_seen && r->mic_early > 0) {   /* 0.14.0: only early edges came: the first one stays in the record */
        r->t_mic_us = r->t_mic_early_us;
        r->mic_seen = true;
    }
    /* 0.6.0: the blanked edges while this shot listened for the microphone (radar start only; mic_blank_clear()
     * above). A trigger from the microphone or 'trig' stops the listening before the flashes: none. */
    r->t_mic_blank_us = INT64_MIN;
    r->mic_blanked = 0;
    if (r->trigger == TRIG_RADAR) {
        mic_blank_get(&r->t_mic_blank_us, &r->mic_blanked);
    }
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
    printf("\nShot %u: trigger %s, %u club flash(es), %u flash(es), flashes in exposure: %s. Type 'shot' for the "
           "record.\n", (unsigned)r->id, shot_trigger_name(r->trigger), (unsigned)r->n_club, (unsigned)r->n_flash,
           exposure_text(r));
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Task                                                                                                       */

static void bank_task(void *arg)
{
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(BANK_PERIOD_US / 1000));
        watch_tick_poll();   /* 0.5.0: here, so that a slow link never delays a watch frame */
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
    if (s_radar_rearm_us != 0 && now >= s_radar_rearm_us) {
        s_radar_rearm_us = 0;
        if (s_radar_on) {
            radar_detect_arm(s.radar_threshold, s.radar_blocks);   /* X1: the end of the hold-off */
        }
    }
    if (now >= s_next_cal_us) {
        (void)camera_calibrate();
        s_next_cal_us = now + CAL_PERIOD_US;
    }
}

/*
 * READY with a trigger in s_pend (0.5.0): the gate decides (R12). A gated trigger is recorded and its detector
 * listens again. Returns the bit of a trigger that starts a shot (*gate_open: the gate was open), or 0.
 */
static uint32_t ready_triggers(bool *gate_open)
{
    *gate_open = false;
    for (;;) {
        uint32_t src = (s_pend & BIT_RADAR) ? BIT_RADAR : (s_pend & BIT_MIC) ? BIT_MIC
                     : (s_pend & BIT_MANUAL) ? BIT_MANUAL : 0;
        if (src == 0) {
            return 0;
        }
        portENTER_CRITICAL(&s_gate_mux);
        bool no_gate = (s_gate.gate == WATCH_GATE_NONE);
        portEXIT_CRITICAL(&s_gate_mux);
        if (no_gate) {
            return src;   /* bench arm or ball_gate 0: the path of 0.4.0, no time is read before the camera trigger */
        }
        int64_t t = trigger_time(src);
        bool fault = (strobe_fault_count() != s_ready_faults);   /* one 32-bit read, no lock */
        portENTER_CRITICAL(&s_gate_mux);
        if (fault) {
            (void)watch_gate_close(&s_gate);   /* R12: a fault closes the gate (the loop then goes to IDLE) */
        }
        bool was_open = (s_gate.gate == WATCH_GATE_OPEN);
        watch_trig_t act = watch_trigger(&s_gate, t);
        if (act == WATCH_TRIG_SHOT && was_open) {
            (void)watch_gate_close(&s_gate);   /* R12: the start of a shot closes the gate */
        }
        portEXIT_CRITICAL(&s_gate_mux);
        if (act == WATCH_TRIG_SHOT) {
            *gate_open = was_open;
            return src;
        }
        s_pend &= ~src;
        record_gated(trigger_src(src), t);
        rearm_detector(src);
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
            if (s_pend & BIT_BALL) {
                ball_refuse_pending("The sequencer is IDLE.");
            }
            /* 0.8.0: a 'calframes' that waits here came before this IDLE: it never runs in a new arm session. The
             * state s_creq decides, not the bit: the bit can come later. */
            cal_refuse_pending(CAL_TEXT_NOT_READY);
            /* A 'stop' before the 'ready' is old; a 'stop' after it has disarmed the strobe (checked in READY). */
            s_pend &= ~(BIT_STOP | BITS_SHUT | BIT_READY | BIT_GATE | BIT_DISARM);
            drop_triggers(BITS_TRIG);
            xSemaphoreTake(s_mx, portMAX_DELAY);
            bool ready = (s_state == SQ_READY);
            strobe_mode_t mode = s_ready_mode;
            uint32_t seconds = s_ready_seconds;
            xSemaphoreGive(s_mx);
            if (ready) {
                atomic_store(&s_halt, HALT_NONE);
                /* 0.5.0: the session. The gate starts closed in a normal arm with ball_gate 1 (R12). */
                s_sess_mode = mode;
                settings_get(&s_sess);
                portENTER_CRITICAL(&s_gate_mux);
                watch_gate_start(&s_gate, mode, s_sess.ball_gate);
                watch_gate_t gate = s_gate.gate;
                bool watch = watch_frames_run(mode, true, s_sess.ball_gate, gate, s_sess.watch_hz);
                s_watch_on = watch;   /* M3 (b): before the record, for an extension record in between */
                portEXIT_CRITICAL(&s_gate_mux);
                s_radar_rearm_us = 0;
                /* Review F1: the record first, then the detectors listen. The record can wait for the link (up to
                 * LINK_LOCK_WAIT_MS + LINK_WRITE_MS during a slow dump). While the task waits here, it cannot serve
                 * a trigger; with the detectors off, no trigger can come and start a shot late. A 'stop' or the end
                 * of the arm time during the wait is found in READY (BIT_STOP, strobe_is_armed). */
                xSemaphoreTake(s_rec_mx, portMAX_DELAY);
                printf("\nSequencer READY (%s arm, %u s).\n", strobe_mode_name(mode), (unsigned)seconds);
                link_state_ready(strobe_mode_name(mode), seconds, to_link_gate(gate), watch);
                s_sent_gate = to_link_gate(gate);
                s_sent_watch = watch;
                xSemaphoreGive(s_rec_mx);
                enter_ready();
            }
            continue;
        }

        /* READY. Order: stop, then 'ball present', then a trigger (no lock before the camera trigger; the gate is
         * a spinlock), then the gate, then the strobe state, then the next watch frame. */
        ready_housekeeping();
        int64_t now = esp_timer_get_time();
        int64_t wake = now + (int64_t)READY_POLL_MS * 1000;
        int64_t idx = -1, due = INT64_MAX;
        if (s_w_on) {
            idx = watch_next_index(s_w_start_us, s_w_period_us, s_w_last_idx, now);
            due = watch_frame_due_us(s_w_start_us, s_w_period_us, idx);
            if (due - FRAME_SPIN_US - 1000 < wake) wake = due - FRAME_SPIN_US - 1000;
        }
        watch_gate_state_t g;
        gate_copy(&g, NULL);
        if (g.gate == WATCH_GATE_OPEN && g.until_us < wake) wake = g.until_us;
        if (s_radar_rearm_us != 0 && s_radar_rearm_us < wake) wake = s_radar_rearm_us;   /* recheck R1 */
        absorb(ticks_until(wake, READY_POLL_MS));
        if (s_pend & BIT_STOP) {
            go_idle("The command 'stop' was given.", "stop");
            continue;
        }
        if (s_pend & BIT_DISARM) {
            go_idle(disarm_reason(), "disarm");
            continue;
        }
        if (s_pend & BIT_BALL) {
            ball_present_task();
            continue;
        }
        if (atomic_load(&s_creq) == CREQ_PENDING) {   /* 0.8.0: 'calframes' */
            cal_frames_task();
            continue;
        }
        s_pend &= ~BIT_CAL;   /* a bit without a request (the task took it before the bit came) */
        bool gate_open = false;
        uint32_t src = ready_triggers(&gate_open);
        if (src == 0) {
            now = esp_timer_get_time();
            bool closed = false;
            portENTER_CRITICAL(&s_gate_mux);
            if (watch_gate_hold_over(&s_gate, now)) {
                closed = watch_gate_close(&s_gate);   /* R12: ball_hold_s */
            }
            portEXIT_CRITICAL(&s_gate_mux);
            if (closed || (s_pend & BIT_GATE)) {
                s_pend &= ~BIT_GATE;
                watch_update("stop");   /* the gate closed: the 'state' record, then the watch frames again */
                continue;
            }
            if (!strobe_is_armed()) {
                bool fault = (strobe_fault_count() != s_ready_faults);
                go_idle(disarm_reason(), fault ? "fault" : "disarm");
                continue;
            }
            if (s_w_on && esp_timer_get_time() >= due - FRAME_SPIN_US - 1000) {
                watch_frame(idx, due);
            }
            continue;
        }
        run_shot(src, gate_open);   /* strobe_flash() refuses if the strobe is no longer armed (R4, R5) */
        if (s_pend & BIT_STOP) {
            go_idle("The command 'stop' was given during a shot.", "stop");
            continue;
        }
        if (s_pend & BIT_DISARM) {
            go_idle(disarm_reason(), "disarm");
            continue;
        }

        cal_refuse_pending(CAL_TEXT_NOT_READY);   /* 0.8.0: a shot started before the task took the command */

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
            if (s_pend & BIT_BALL) {
                ball_refuse_pending("A shot or the lock-out is in progress.");
            }
            s_pend &= ~BIT_GATE;   /* the gate is closed since the start of the shot */
            if (s_pend & BIT_STOP) {
                stop = true;
                break;
            }
            if ((s_pend & BIT_DISARM) || !strobe_is_armed()) {
                armed = false;
                break;
            }
        }
        if (stop) {
            go_idle("The command 'stop' was given.", "stop");
        } else if (!armed || !strobe_is_armed()) {
            go_idle(disarm_reason(), "disarm");
        } else {
            watch_gate_state_t gl;
            gate_copy(&gl, NULL);
            if (gl.gate != WATCH_GATE_NONE) {
                /* M3 (a): with a gate, the 'state' record after the lock-out always comes (section 8.5), also if an
                 * extension record during the shot sent the same pair. (open, watch) never occurs, so it differs. */
                xSemaphoreTake(s_rec_mx, portMAX_DELAY);
                s_sent_gate = LINK_GATE_OPEN;
                s_sent_watch = true;
                xSemaphoreGive(s_rec_mx);
            }
            s_radar_rearm_us = 0;   /* detectors_arm() in enter_ready() arms the radar detector */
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

uint32_t shot_gated(int64_t from_us, int64_t to_us, int64_t *us, uint32_t *src, uint32_t max)
{
    static evring_t copy;   /* one caller at a time: the dump task */
    portENTER_CRITICAL(&s_hist_mux);
    copy = s_gated_ring;
    portEXIT_CRITICAL(&s_hist_mux);
    uint32_t n = evring_window(&copy, from_us, to_us, us, src, max < EVRING_N ? max : EVRING_N);
    evring_sort(us, src, n);   /* M4: time order, the oldest first (the pushes are in the order of the decision) */
    return n;
}

esp_err_t shot_init(void)
{
    s_mx = xSemaphoreCreateMutexStatic(&s_mx_buf);
    s_rec_mx = xSemaphoreCreateMutexStatic(&s_rec_mx_buf);
    s_wrec_mx = xSemaphoreCreateMutexStatic(&s_wrec_mx_buf);
    s_ball_done = xSemaphoreCreateBinaryStatic(&s_ball_done_buf);
    atomic_store(&s_ignored, 0);
    atomic_store(&s_halt, HALT_NONE);
    atomic_store(&s_breq, BREQ_NONE);
    atomic_store(&s_creq, CREQ_NONE);
    s_task = xTaskCreateStaticPinnedToCore(task, "shot", TASK_STACK, NULL, TASK_PRIO, s_stack, &s_tcb, 1);
    if (s_task == NULL) {
        return ESP_FAIL;
    }
    if (xTaskCreateStaticPinnedToCore(bank_task, "bank", BANK_STACK, NULL, BANK_PRIO, s_bank_stack, &s_bank_tcb,
                                      0) == NULL) {
        return ESP_FAIL;
    }
    radar_set_notify(s_task, BIT_RADAR, BIT_SPEED);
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
    bool user = (kind != STROBE_READY_AUTO);   /* 'ready' and 'ready extend' (0.7.0) are user extensions */
    xSemaphoreTake(s_rec_mx, portMAX_DELAY);
    uint32_t granted = 0;
    const char *why = strobe_extend(seconds, user, s.auto_limit_s, &granted);
    if (why == NULL) {
        /* 0.5.0: the record has the gate and the watch frames of now (section 8.5). */
        watch_gate_state_t g;
        bool watch = false;
        gate_copy(&g, &watch);
        link_state_ready(strobe_mode_name(STROBE_MODE_NORMAL), granted, to_link_gate(g.gate), watch);
        s_sent_gate = to_link_gate(g.gate);
        s_sent_watch = watch;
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

/* The texts of cmd_ready() name these limits as literal numbers. A change of a limit stops the build here: change
 * the text with it. The texts of strobe_ready_parse() have their assert in strobe_logic.c. */
_Static_assert(STROBE_BANK_NORMAL_MIN_MV == 13000 && STROBE_BANK_MAX_MV == 15800,
               "cmd_ready: the text names 13.0 V and 15.8 V");

static int cmd_ready(int argc, char **argv)
{
    /* The form and the arm time: a pure function with host tests. Do not read argv here. */
    strobe_ready_kind_t kind = STROBE_READY_NORMAL;
    uint32_t seconds = STROBE_ARM_DEFAULT_S;
    const char *why = strobe_ready_parse(argc, argv, &kind, &seconds);
    if (why != NULL) return refused(why);
    if (s_task == NULL) return refused("The sequencer did not start.");
    strobe_mode_t mode = (kind == STROBE_READY_BENCH) ? STROBE_MODE_BENCH : STROBE_MODE_NORMAL;
    strobe_arm_info_t info;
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

/* The part of 'stop' that acts at once (also from cmd_wait(), section 8.4). No output, no wait for the link. */
static void stop_now(void)
{
    strobe_disarm();   /* first, and always: flash command low, then ARM low */
    atomic_store(&s_halt, HALT_STOP);   /* 0.5.0: the watch frames stop at once (also a busy wait) */
    camera_idle();
    (void)gate_close_now();        /* R12 */
    if (s_task != NULL) {
        xTaskNotify(s_task, BIT_STOP, eSetBits);
    }
}

void shot_on_disarm(void)
{
    if (atomic_load(&s_halt) != HALT_STOP) atomic_store(&s_halt, HALT_DISARM);
    (void)gate_close_now();        /* R12: 'disarm' closes the gate */
    if (s_task != NULL) {
        xTaskNotify(s_task, BIT_DISARM, eSetBits);
    }
}

void shot_urgent(cmdreq_urgent_t kind)
{
    if (kind == CMDREQ_URGENT_STOP) {
        stop_now();
    } else if (kind == CMDREQ_URGENT_DISARM) {
        strobe_disarm();
        shot_on_disarm();
    }
}

static int cmd_stop(int argc, char **argv)
{
    stop_now();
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
    /* 0.5.0, R12: with the gate closed, 'trig' is gated (counted, and in the list of the dump). */
    int64_t t = esp_timer_get_time();
    portENTER_CRITICAL(&s_gate_mux);
    watch_trig_t act = watch_trigger(&s_gate, t);
    portEXIT_CRITICAL(&s_gate_mux);
    if (act == WATCH_TRIG_GATED) {
        record_gated(LINK_SRC_MANUAL, t);
        return refused("The ball gate is closed. The trigger is gated and counted.");
    }
    s_manual_us = t;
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
           (unsigned)r.n_flash, (unsigned)r.set.flash_width_us, (unsigned)shot_ball_period_us(&r),
           (unsigned)r.set.flash_delay_us, r.set.camera_sync == CAMERA_SYNC_DELAY ? "delay" : "strobe");
    for (uint32_t k = 0; k < r.n_flash; k++) {
        cmd_printf("  flash %2u            %lld us (%+lld us)\n", (unsigned)(k + 1), (long long)r.flash_us[k],
               (long long)(r.flash_us[k] - ref));
    }
    if (r.flash_error != NULL) cmd_printf("No flash: %s\n", r.flash_error);
    if (r.ball_start != BALL_START_NONE) cmd_printf("Flashes started by   %s\n", shot_ball_start_name(r.ball_start));
    cmd_printf("Club flashes         %u of %u, period %u us, delay %u us\n", (unsigned)r.n_club,
               (unsigned)r.set.club_flash_count, (unsigned)r.set.club_flash_period_us, (unsigned)r.set.club_delay_us);
    for (uint32_t k = 0; k < r.n_club; k++) {
        cmd_printf("  club flash %2u       %lld us (%+lld us)\n", (unsigned)(k + 1), (long long)r.club_flash_us[k],
               (long long)(r.club_flash_us[k] - ref));
    }
    if (r.club_flash_error != NULL) cmd_printf("Club flash refused: %s\n", r.club_flash_error);
    if (r.club_speed_mps > 0.0f) cmd_printf("Club speed (radar)   %.2f m/s\n", (double)r.club_speed_mps);
    if (r.impact_pred_us != INT64_MIN) print_time("Predicted impact", r.impact_pred_us, ref);
    if (r.club_pass_us != INT64_MIN) print_time("Club pass at radar", r.club_pass_us, ref);   /* 0.14.0 */
    if (r.mic_early > 0) cmd_printf("Early mic edges      %u ignored\n", (unsigned)r.mic_early);
    if (r.bank_mv >= 0) cmd_printf("Bank voltage before  %d.%02d V\n", r.bank_mv / 1000, (r.bank_mv % 1000) / 10);
    else cmd_printf("Bank voltage before  not measured\n");
    cmd_printf("Flashes in exposure  %s\n", exposure_text(&r));
    cmd_printf("Shutter time-out     %s\n", r.shutter_timeout ? "yes" : "no");
    cmd_printf("Microphone seen      %s\n", r.mic_seen ? "yes" : "no");
    cmd_printf("Aborted              %s\n", r.aborted ? "yes" : "no");
    cmd_printf("Ball gate            %s\n", r.gate_open ? "open" : "none (ball_gate 0 or bench arm)");
    if (r.radar_ok) {
        cmd_printf("Radar window         %u samples per channel from %lld us, %u missing\n",
               (unsigned)r.radar_n, (long long)r.radar_first_us, (unsigned)r.radar_missing);
    } else {
        cmd_printf("Radar window         no data\n");
    }
    return 0;
}

void shot_print_ball(void)
{
    watch_gate_state_t g;
    bool watch = false;
    gate_copy(&g, &watch);
    link_watch_counts_t c;
    uint32_t refusedn;
    const char *refused_why;
    portENTER_CRITICAL(&s_wc_mux);
    c = s_wc;
    refusedn = s_w_refused;
    refused_why = s_w_refused_why;
    portEXIT_CRITICAL(&s_wc_mux);
    settings_t s;
    settings_get(&s);
    if (g.gate == WATCH_GATE_OPEN) {
        int64_t left = g.until_us - esp_timer_get_time();
        cmd_printf("Ball gate            open, %u s of ball_hold_s remain\n",
                   (unsigned)(left > 0 ? (left + 999999) / 1000000 : 0));
    } else if (g.gate == WATCH_GATE_CLOSED) {
        cmd_printf("Ball gate            closed (a trigger does not start a shot)\n");
    } else {
        cmd_printf("Ball gate            none (IDLE, bench arm or ball_gate 0)\n");
    }
    if (watch) {
        cmd_printf("Watch frames         running: %u Hz, a watch flash on every %u. frame (0: none), %u us\n",
                   (unsigned)s_sess.watch_hz, (unsigned)s_sess.watch_flash_div,
                   (unsigned)s_sess.watch_flash_width_us);
    } else {
        cmd_printf("Watch frames         not running (settings: watch_hz %u, watch_flash_div %u, ball_gate %u)\n",
                   (unsigned)s.watch_hz, (unsigned)s.watch_flash_div, (unsigned)s.ball_gate);
    }
    cmd_printf("Watch counts         %u frames, %u flashes, %u no shutter, %u late, %u gated (from the last watch "
               "start)\n", (unsigned)c.frames, (unsigned)c.flashes, (unsigned)c.no_shutter, (unsigned)c.late,
               (unsigned)c.gated);
    cmd_printf("Gated triggers       %u since start-up\n", (unsigned)g.gated);
    if (refusedn > 0) {
        cmd_printf("Watch flash refused  %u times. Last reason: %s\n", (unsigned)refusedn,
                   refused_why != NULL ? refused_why : "none");
    }
}

/* Section 8.4: 'ball present'. The ack comes after the gate opened. */
static int ball_present(void)
{
    if (s_task == NULL) return refused("The sequencer did not start.");
    settings_t s;
    settings_get(&s);
    xSemaphoreTake(s_mx, portMAX_DELAY);
    sq_t st = s_state;
    strobe_mode_t mode = s_ready_mode;
    xSemaphoreGive(s_mx);
    watch_gate_state_t g;
    gate_copy(&g, NULL);
    const char *why = NULL;
    /* In a session, ball_gate cannot change (settings.c), so the setting now is the setting of the session. */
    watch_ball_t act = watch_ball_present(st == SQ_IDLE, st == SQ_READY, mode, s.ball_gate, g.gate, &why);
    if (act == WATCH_BALL_REFUSE) return refused(why);
    if (act == WATCH_BALL_ALREADY) {
        cmd_printf("The ball gate is already open.\n");
        return 0;
    }
    if (atomic_load(&s_creq) != CREQ_NONE) return refused(CAL_TEXT_RUNNING);   /* 0.8.0, section 11.3 */
    (void)xSemaphoreTake(s_ball_done, 0);   /* an old answer */
    atomic_store(&s_breq, BREQ_PENDING);    /* the task stores DONE, never NONE: this request stays (recheck R4) */
    xTaskNotify(s_task, BIT_BALL, eSetBits);
    /* The task answers at the end of the running watch frame. 'stop' and 'disarm' act during the wait. */
    bool got = cmd_wait(s_ball_done, watch_ball_wait_ms(&s));
    if (!got) {
        int expected = BREQ_PENDING;
        if (atomic_compare_exchange_strong(&s_breq, &expected, BREQ_CANCELLED)) {
            atomic_store(&s_breq, BREQ_NONE);
            return refused("The last watch frame did not end in time. The ball gate stays closed.");
        }
        got = cmd_wait(s_ball_done, BALL_DONE_WAIT_MS);   /* the task took it: its records can wait for the link */
    }
    if (!got) {
        /* F5: the console gives up. The task then does not open the gate (it checks TAKEN) and sends a 'state'
         * record that corrects its "open" record. If the task answered just now, use its answer. */
        int taken = BREQ_TAKEN;
        if (atomic_compare_exchange_strong(&s_breq, &taken, BREQ_CANCELLED)) {
            return refused("The sequencer did not answer. Type 'ball' to see the gate.");
        }
        /* Recheck R4: the task opened the gate (OPENED) or answered just now: its answer comes in some ms. */
        got = cmd_wait(s_ball_done, BALL_LAST_WAIT_MS);
        if (!got) {
            atomic_store(&s_breq, BREQ_NONE);
            return refused("The sequencer did not answer. Type 'ball' to see the gate.");
        }
    }
    atomic_store(&s_breq, BREQ_NONE);       /* the answer is read below; DONE -> NONE */
    if (atomic_load(&s_halt)) {
        return refused(BALL_STOP_TEXT);   /* F3: a 'stop' or 'disarm' during the wait wins, also after the opening */
    }
    if (s_ball_act == WATCH_BALL_REFUSE) return refused(s_ball_why != NULL ? s_ball_why : "Not known.");
    if (s_ball_act == WATCH_BALL_ALREADY) {
        cmd_printf("The ball gate is already open.\n");
        return 0;
    }
    cmd_printf("Ball gate open for %u s.\n", (unsigned)s.ball_hold_s);
    return 0;
}

static int cmd_ball(int argc, char **argv)
{
    if (argc == 1) {
        shot_print_ball();
        return 0;
    }
    if (argc != 2) return refused("Use: ball, ball present or ball absent.");
    if (strcmp(argv[1], "present") == 0) {
        return ball_present();
    }
    if (strcmp(argv[1], "absent") == 0) {
        bool was_open = gate_close_now();   /* R12: at once; the task then starts the watch frames again */
        if (was_open && s_task != NULL) {
            xTaskNotify(s_task, BIT_GATE, eSetBits);
        }
        cmd_printf(was_open ? "The ball gate is closed.\n" : "The ball gate was not open.\n");
        return 0;
    }
    return refused("Use: ball, ball present or ball absent.");
}

/*
 * 0.8.0, section 11.3: 'calframes [frames]'. The console checks the command and gives it to the sequencer. It answers
 * at once and does not wait for the frames. The decision is cal_check_request() (cal_logic.c). The strobe module
 * decides each sequence again (R14).
 */
static int cmd_calframes(int argc, char **argv)
{
    static uint32_t s_cal_n;   /* console task only: the number of the last command */
    if (argc > 2) return refused("Too many arguments. Use: calframes [frames].");
    uint32_t frames = 1;
    if (argc == 2 && !settings_parse_u32(argv[1], 1, CAL_FRAMES_MAX, &frames)) {
        frames = 0;   /* not a number, or outside 1 to 8: cal_check_request() gives the reason */
    }
    if (s_task == NULL) return refused("The sequencer did not start.");
    settings_t s;
    settings_get(&s);
    xSemaphoreTake(s_mx, portMAX_DELAY);
    sq_t st = s_state;
    strobe_mode_t mode = s_ready_mode;
    xSemaphoreGive(s_mx);
    watch_gate_state_t g;
    gate_copy(&g, NULL);
    const char *why = cal_check_request(st == SQ_IDLE, st == SQ_READY, mode, s.ball_gate, g.gate,
                                        atomic_load(&s_creq) != CREQ_NONE, frames, strobe_cal_used());
    if (why != NULL) return refused(why);
    why = strobe_check_sequence(s.cal_flash_count, s.cal_flash_width_us, s.cal_flash_period_us);
    if (why != NULL) {
        cmd_printf("Refused: The calibration flash settings are not correct: %s\n", why);
        return 1;
    }
    s_cal_req = (cal_req_t){ .cal = ++s_cal_n, .frames = frames, .count = s.cal_flash_count,
                             .width_us = s.cal_flash_width_us, .period_us = s.cal_flash_period_us };
    atomic_store(&s_creq, CREQ_PENDING);   /* after s_cal_req: the task reads it after it sees PENDING */
    xTaskNotify(s_task, BIT_CAL, eSetBits);
    cmd_printf("Calibration frames: %u, %u flashes of %u us, %u us apart.\n", (unsigned)frames,
               (unsigned)s.cal_flash_count, (unsigned)s.cal_flash_width_us, (unsigned)s.cal_flash_period_us);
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
    cmd_printf("Block power          %.3e\n", (double)st.power);
    /* 0.11.0 (issue #413): the selected detector, and the time that its step needs of each block. */
    cmd_printf("Detector             %s, last block: value %.2f, frequency %.0f Hz\n",
               st.detector != NULL ? st.detector : "none", (double)st.det_value, (double)st.det_freq_hz);
    cmd_printf("Detector step        %u us longest, %u us mean, %u steps (one block is %d us)\n",
               (unsigned)st.step.max_us, (unsigned)radar_step_time_mean(&st.step), (unsigned)st.step.steps,
               RADAR_BLOCK_US);
    cmd_printf("Reader stack         %u bytes never used\n", (unsigned)radar_stack_free());
    cmd_printf("Detections           %u (detector %s)\n", (unsigned)st.detections, st.detect_armed ? "armed" : "not armed");
    cmd_printf("Blocks               %u received, %u dropped, %u read errors\n",
           (unsigned)st.blocks, (unsigned)st.dropped, (unsigned)st.read_errors);
    cmd_printf("Clocks started at    %lld us\n", (long long)st.clocks_start_us);
    cmd_printf("Microphone           %s, %u edges, %u blanked, %u events, %u kept as a trigger\n",
           ms.enabled ? "listening" : "not listening", (unsigned)ms.edges, (unsigned)ms.blanked,
           (unsigned)ms.events, (unsigned)ms.captures);
    /* 0.6.0 (issue #162): the blanked marks in the ring, and the per-flash blanks with a late start estimate. */
    cmd_printf("Microphone blank     %u marks recorded, %u sequences with a late start (more than %d us)\n",
           (unsigned)ms.blank_marks, (unsigned)blank_late_count(), BLANK_SLACK_US);
    cmd_printf("Ring buffer          %u s of radar data and detector values\n", (unsigned)RADAR_RING_S);
    cmd_printf("Link lines dropped   %u\n", (unsigned)link_dropped());
    cmd_printf("The threshold, the block count and the speed band are first values.\n");
    return 0;
}

void shot_register_commands(void)
{
    const esp_console_cmd_t commands[] = {
        { .command = "ready", .help = "ready [seconds] | ready bench [seconds]: arm and wait for shots (default 30 s, "
                                      "maximum 600 s); while armed: ready [seconds] | ready auto [seconds] | "
                                      "ready extend [seconds] gives a new arm time from now (auto and extend never "
                                      "arm)", .func = &cmd_ready },
        { .command = "stop", .help = "Disarm and stop the sequencer (always operates)", .func = &cmd_stop },
        { .command = "trig", .help = "Manual trigger (only in READY)", .func = &cmd_trig },
        { .command = "ball", .help = "ball | ball present | ball absent: the ball gate and the watch frames (0.5.0)",
          .func = &cmd_ball },
        { .command = "calframes", .help = "calframes [frames]: 1 to 8 calibration frames with calibration flashes, in a "
                                          "normal arm with the ball gate closed (0.8.0)", .func = &cmd_calframes },
        { .command = "shot", .help = "Show the sequencer state and the last shot record", .func = &cmd_shot },
        { .command = "radar", .help = "radar | radar restart: radar statistics, or start the radar clocks again",
          .func = &cmd_radar },
    };
    for (size_t k = 0; k < sizeof(commands) / sizeof(commands[0]); k++) {
        ESP_ERROR_CHECK(esp_console_cmd_register(&commands[k]));
    }
}
