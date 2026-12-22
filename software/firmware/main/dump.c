/*
 * FlopShot: the missed-shot dump. See dump.h.
 */
#include "dump.h"
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_console.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "cmdline.h"
#include "link.h"
#include "radar.h"
#include "mic.h"
#include "shot.h"
#include "strobe.h"
#include "settings.h"

#define TASK_STACK   6144

/* Review F1: a record that waits for the link lock must wait longer than one dump line can hold it (DUMP_STALL_MS
 * plus one tick, plus the console text before the line). Else a slow computer makes the firmware drop 'fault',
 * 'state' and shot lines during a dump. */
#define HOLD_MARGIN_MS 100
_Static_assert(LINK_LOCK_WAIT_MS >= DUMP_STALL_MS + HOLD_MARGIN_MS,
               "records must wait longer for the link lock than one dump line can hold it");
/* The reason texts below (and controller-link.md section 7.10) give these values in words. */
_Static_assert(DUMP_STALL_MS == 500 && DUMP_LOCK_WAIT_MS == 2000, "change the reason texts with the values");
/* The help of 'dump' (dump_register_command) names these values. */
_Static_assert(DUMP_SECONDS_MAX == 10 && DUMP_SECONDS_DEFAULT == 10, "change the help of 'dump' with the values");
#define DET_MAX      (DUMP_SECONDS_MAX * (1000000 / RADAR_BLOCK_US) + 1)
#define SAMPLES_MAX  ((uint32_t)DUMP_SECONDS_MAX * RADAR_FS_HZ)

/* The request: written by the console task while s_busy is false, read by the dump task while it is true. */
typedef struct {
    uint32_t dump;
    uint32_t req;
    uint32_t seconds;
    int64_t cmd_us;
    const char *state;
    uint32_t faults;       /* strobe_fault_count() at the command */
    settings_t settings;
} dump_req_t;

static dump_req_t s_req;
static atomic_bool s_busy;
static uint32_t s_count;              /* console task only */
static TaskHandle_t s_task;
static StaticTask_t s_tcb;
static StackType_t s_stack[TASK_STACK];

/* Dump task only. */
static link_dump_info_t s_info;
static char s_buf[LINK_LINE_MAX];
static int32_t s_q[LINK_RADAR_CHUNK];
static int32_t s_i[LINK_RADAR_CHUNK];
static float *s_det;                  /* PSRAM or internal RAM, DET_MAX values */
static int64_t *s_det_t;

/*
 * Sends one line from s_buf. Returns NULL, or the reason to stop the dump.
 * The line holds the link lock for at most DUMP_STALL_MS (500 ms) plus one tick. The other records wait up to
 * LINK_LOCK_WAIT_MS (600 ms) for the lock, so a slow dump line does not make them drop (review F1). The dump
 * waits up to DUMP_LOCK_WAIT_MS (2 s) for the lock.
 */
static const char *send(jsonw_t *w)
{
    link_result_t r = link_send_bulk(w, DUMP_LOCK_WAIT_MS, DUMP_STALL_MS);
    link_bulk_pause(20);   /* let the waiting records (shot, fault, ack) go first */
    switch (r) {
    case LINK_SENT:     return NULL;
    case LINK_BUSY:     return "The link was busy for more than 2 s.";
    case LINK_TOO_LONG: return "A line was too long (firmware error).";
    default:            return "The link stalled: one line took more than 500 ms, or no computer read the port.";
    }
}

static const char *check_continue(const dump_req_t *rq)
{
    if (strobe_fault_count() != rq->faults) {
        return "The strobe monitor found a fault.";
    }
    return NULL;
}

static void run_dump(const dump_req_t *rq)
{
    link_dump_info_t *d = &s_info;
    memset(d, 0, sizeof(*d));
    d->dump = rq->dump;
    d->req = rq->req;
    d->cmd_us = rq->cmd_us;
    d->to_us = rq->cmd_us;
    d->from_us = rq->cmd_us - (int64_t)rq->seconds * 1000000;
    d->state = rq->state;
    d->settings = rq->settings;

    /* The data up to the time of the command: the reader task is late by up to some blocks. */
    int64_t wait_end = esp_timer_get_time() + (int64_t)DUMP_DATA_WAIT_MS * 1000;
    for (;;) {
        radar_stats_t st;
        radar_get_stats(&st);
        int64_t newest = radar_newest_end_us();
        if (!st.running || (newest != INT64_MIN && newest >= d->to_us) || esp_timer_get_time() >= wait_end) {
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }

    const char *reason = NULL;
    radar_span_t sp;
    uint32_t n_det = 0;
    if (!radar_span_open(d->from_us, d->to_us, SAMPLES_MAX, &sp, s_det, s_det_t, s_det != NULL ? DET_MAX : 0,
                         &n_det)) {
        reason = "New radar data overwrote data that the firmware did not send.";
        sp.n = 0;
        n_det = 0;
    }
    d->radar_first_us = sp.n ? sp.first_us : INT64_MIN;
    d->radar_n = sp.n;
    d->radar_missing = sp.missing;
    d->radar_chunks = link_chunks(sp.n, LINK_RADAR_CHUNK);
    d->det_first_us = n_det ? s_det_t[0] : INT64_MIN;
    d->det_n = n_det;
    d->det_chunks = link_chunks(n_det, LINK_DET_CHUNK);
    d->n_mic = mic_events(d->from_us, d->to_us, d->mic_us, DUMP_MIC_MAX, d->mic_blank_us, DUMP_MIC_MAX,
                          &d->n_mic_blank);   /* 0.6.0: also the blanked marks */
    d->n_ignored = shot_ignored(d->from_us, d->to_us, d->ignored_us, d->ignored_src, DUMP_IGNORED_MAX);
    d->n_shots = shot_starts(d->from_us, d->to_us, d->shots, DUMP_SHOTS_MAX);
    d->n_gated = shot_gated(d->from_us, d->to_us, d->gated_us, d->gated_src, DUMP_GATED_MAX);   /* 0.5.0 */

    uint32_t radar_sent = 0, det_sent = 0;
    int64_t t0 = esp_timer_get_time();
    jsonw_t w;
    if (reason == NULL) {
        link_line_start(&w, s_buf, sizeof(s_buf));
        linkf_dump(&w, d);
        link_line_finish(&w);
        reason = send(&w);
    }
    for (uint32_t k = 0; reason == NULL && k < d->radar_chunks; k++) {
        reason = check_continue(rq);
        if (reason != NULL) break;
        uint32_t first = k * LINK_RADAR_CHUNK;
        uint32_t cnt = (sp.n - first < LINK_RADAR_CHUNK) ? sp.n - first : LINK_RADAR_CHUNK;
        if (!radar_span_read(&sp, first, cnt, s_q, s_i)) {
            reason = "New radar data overwrote data that the firmware did not send.";
            break;
        }
        link_line_start(&w, s_buf, sizeof(s_buf));
        linkf_radar(&w, "dump_radar", "dump", d->dump, k, d->radar_chunks,
                    sp.first_us + ((int64_t)first * 125) / 6, s_q, s_i, cnt);
        link_line_finish(&w);
        reason = send(&w);
        if (reason == NULL) radar_sent++;
    }
    for (uint32_t k = 0; reason == NULL && k < d->det_chunks; k++) {
        reason = check_continue(rq);
        if (reason != NULL) break;
        uint32_t first = k * LINK_DET_CHUNK;
        uint32_t cnt = (n_det - first < LINK_DET_CHUNK) ? n_det - first : LINK_DET_CHUNK;
        link_line_start(&w, s_buf, sizeof(s_buf));
        linkf_det(&w, "dump_det", "dump", d->dump, k, d->det_chunks, s_det_t[first], s_det + first, cnt);
        link_line_finish(&w);
        reason = send(&w);
        if (reason == NULL) det_sent++;
    }
    if (reason == NULL) {
        reason = check_continue(rq);
    }
    if (reason == NULL) {
        /* 0.5.0, section 8.5: the gated triggers of the window, also an empty list, before dump_end. */
        link_line_start(&w, s_buf, sizeof(s_buf));
        linkf_dump_gated(&w, d->gated_us, d->gated_src, d->n_gated);
        link_line_finish(&w);
        reason = send(&w);
    }
    uint32_t send_ms = (uint32_t)((esp_timer_get_time() - t0) / 1000);
    link_line_start(&w, s_buf, sizeof(s_buf));
    linkf_dump_end(&w, d->dump, reason == NULL, reason, radar_sent, det_sent, send_ms);
    link_line_finish(&w);
    (void)link_send_bulk(&w, DUMP_LOCK_WAIT_MS, DUMP_STALL_MS);
    printf("\nDump %u %s: %u radar records, %u detector records, %u ms.%s%s\n", (unsigned)d->dump,
           reason == NULL ? "complete" : "stopped", (unsigned)radar_sent, (unsigned)det_sent, (unsigned)send_ms,
           reason == NULL ? "" : " ", reason == NULL ? "" : reason);
}

static void task(void *arg)
{
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        run_dump(&s_req);
        atomic_store(&s_busy, false);
    }
}

esp_err_t dump_init(void)
{
    s_det = heap_caps_calloc(DET_MAX, sizeof(float), MALLOC_CAP_SPIRAM);
    s_det_t = heap_caps_calloc(DET_MAX, sizeof(int64_t), MALLOC_CAP_SPIRAM);
    if (s_det == NULL || s_det_t == NULL) {
        heap_caps_free(s_det);
        heap_caps_free(s_det_t);
        s_det = NULL;   /* the dump then sends no detector values */
        s_det_t = NULL;
    }
    atomic_store(&s_busy, false);
    s_task = xTaskCreateStatic(task, "dump", TASK_STACK, NULL, DUMP_TASK_PRIO, s_stack, &s_tcb);
    return s_task != NULL ? ESP_OK : ESP_FAIL;
}

/* Runs in the console task after the ack record (section 7.6: the ack comes first). */
static void start_after_ack(void)
{
    xTaskNotifyGive(s_task);
}

static int cmd_dump(int argc, char **argv)
{
    uint32_t seconds = DUMP_SECONDS_DEFAULT;
    if (argc > 2) {
        cmd_printf("Refused: Use: dump [seconds].\n");
        return 1;
    }
    if (argc == 2 && !settings_parse_u32(argv[1], 1, DUMP_SECONDS_MAX, &seconds)) {
        cmd_printf("Refused: The time must be a whole number of seconds from 1 to %u.\n", (unsigned)DUMP_SECONDS_MAX);
        return 1;
    }
    if (s_task == NULL) {
        cmd_printf("Refused: The dump task did not start.\n");
        return 1;
    }
    radar_stats_t st;
    radar_get_stats(&st);
    if (!st.psram_ok) {
        cmd_printf("Refused: The radar ring buffer does not exist (no PSRAM).\n");
        return 1;
    }
    bool expected = false;
    if (!atomic_compare_exchange_strong(&s_busy, &expected, true)) {
        cmd_printf("Refused: A dump is in progress. Wait for its dump_end record.\n");
        return 1;
    }
    s_req.dump = ++s_count;
    s_req.req = cmd_request();
    s_req.seconds = seconds;
    s_req.cmd_us = cmd_line_us();
    s_req.state = shot_state_v2();
    s_req.faults = strobe_fault_count();
    settings_get(&s_req.settings);
    cmd_after_ack(start_after_ack);
    cmd_printf("Dump %u: the last %u s. The records follow.\n", (unsigned)s_req.dump, (unsigned)seconds);
    return 0;
}

void dump_register_command(void)
{
    const esp_console_cmd_t cmd = {
        .command = "dump",
        .help = "dump [seconds]: send the radar data, the detector values and the triggers of the last 1 to 10 s "
                "(default 10)",
        .func = &cmd_dump,
    };
    ESP_ERROR_CHECK(esp_console_cmd_register(&cmd));
}
