/*
 * FlopShot: link records to the computer. See link.h and software/docs/controller-link.md.
 */
#include "link.h"
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_timer.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "radar.h"

/* One write to the driver: the driver ring buffer takes a piece only when the whole piece fits. */
#define PIECE   512
_Static_assert(PIECE <= LINK_TX_BUFFER / 4, "a piece must fit in the driver buffer many times");

/* One line: CR LF, '@', the object, CR LF, the terminating zero. */
static char s_line[LINK_LINE_MAX];
static SemaphoreHandle_t s_lock;
static StaticSemaphore_t s_lock_buf;
static volatile uint32_t s_dropped;   /* written only with s_lock held, except the lock time-out; statistics */
static atomic_int s_waiters;          /* tasks that wait for s_lock in line_begin() */
static bool s_stalled;                /* s_lock: the last line did not go out completely */
static bool s_driver;                 /* the driver is installed */
static uint32_t s_boot;

esp_err_t link_init(void)
{
    if (s_lock != NULL) {
        return ESP_ERR_INVALID_STATE;
    }
    s_lock = xSemaphoreCreateMutexStatic(&s_lock_buf);
    if (s_lock == NULL) {
        return ESP_FAIL;
    }
    /* The console streams change from the polling VFS to the interrupt driver here. Text of the start-up that
     * is still in the stdout buffer goes out first. */
    fflush(stdout);
    usb_serial_jtag_driver_config_t cfg = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    cfg.tx_buffer_size = LINK_TX_BUFFER;
    cfg.rx_buffer_size = LINK_RX_BUFFER;
    esp_err_t err = usb_serial_jtag_driver_install(&cfg);
    if (err != ESP_OK) {
        return err;
    }
    usb_serial_jtag_vfs_set_tx_line_endings(ESP_LINE_ENDINGS_CRLF);   /* console text: '\n' becomes CR LF */
    usb_serial_jtag_vfs_use_driver();
    s_driver = true;
    return ESP_OK;
}

void link_set_boot(uint32_t boot)
{
    s_boot = boot;
}

uint32_t link_boot(void)
{
    return s_boot;
}

uint32_t link_dropped(void)
{
    return s_dropped;
}

/*
 * Writes one line to the driver, in pieces, within limit_ms. Holds the stdout stream lock, so console text of
 * other tasks waits. Returns true if all bytes went to the driver. Preconditions: s_lock held.
 */
static bool write_locked(const char *buf, size_t len, uint32_t limit_ms)
{
    if (!s_driver || !usb_serial_jtag_is_connected()) {
        return false;   /* no computer: the port refuses the data */
    }
    /* The limit starts here, so it includes the wait for the stdout stream and the console text before the line.
     * Thus s_lock is held for about limit_ms plus one tick (review F1: LINK_LOCK_WAIT_MS must be longer than the
     * limit of a dump line). */
    int64_t end = esp_timer_get_time() + (int64_t)limit_ms * 1000;
    flockfile(stdout);
    fflush(stdout);     /* console text that is in the stdout buffer goes first */
    size_t done = 0;
    bool ok = true;
    while (done < len) {
        size_t n = (len - done < PIECE) ? len - done : PIECE;
        int64_t rem = end - esp_timer_get_time();
        TickType_t ticks = rem > 0 ? pdMS_TO_TICKS((uint32_t)((rem + 999) / 1000)) : 0;
        if (usb_serial_jtag_write_bytes(buf + done, n, ticks) == 0) {
            ok = false;   /* the computer does not read: the rest of the line is dropped */
            break;
        }
        done += n;
    }
    funlockfile(stdout);
    return ok;
}

void link_line_start(jsonw_t *w, char *buf, size_t cap)
{
    jsonw_init(w, buf, cap);
    jsonw_raw(w, "\r\n@");
    jsonw_begin_obj(w);
}

void link_line_finish(jsonw_t *w)
{
    jsonw_end_obj(w);
    jsonw_raw(w, "\r\n");
}

/* Takes the lock and starts a line in s_line. Returns false (line dropped) if the lock stays busy. */
static bool line_begin(jsonw_t *w)
{
    if (s_lock == NULL) {
        s_dropped++;
        return false;
    }
    atomic_fetch_add(&s_waiters, 1);
    BaseType_t got = xSemaphoreTake(s_lock, pdMS_TO_TICKS(LINK_LOCK_WAIT_MS));
    atomic_fetch_sub(&s_waiters, 1);
    if (got != pdTRUE) {
        s_dropped++;   /* not exact without the lock; statistics only */
        return false;
    }
    link_line_start(w, s_line, sizeof(s_line));
    return true;
}

/* Ends the object, writes the line, releases the lock. */
static void line_end(jsonw_t *w)
{
    link_line_finish(w);
    if (w->overflow) {
        s_dropped++;   /* never send a cut line */
    } else {
        /* After a dropped line, do not wait for space: the computer probably does not read (as the VFS). */
        bool ok = write_locked(w->buf, w->len, link_write_limit_ms(s_stalled, LINK_WRITE_MS));
        s_stalled = link_stalled_after(s_stalled, false, ok);
        if (!ok) {
            s_dropped++;
        }
    }
    xSemaphoreGive(s_lock);
}

link_result_t link_send_bulk(const jsonw_t *w, uint32_t lock_wait_ms, uint32_t stall_ms)
{
    if (w->overflow) {
        s_dropped++;
        return LINK_TOO_LONG;
    }
    if (s_lock == NULL || xSemaphoreTake(s_lock, pdMS_TO_TICKS(lock_wait_ms)) != pdTRUE) {
        return LINK_BUSY;
    }
    bool ok = write_locked(w->buf, w->len, stall_ms);
    s_stalled = link_stalled_after(s_stalled, true, ok);   /* a dump line never sets it (review F1) */
    if (!ok) {
        s_dropped++;
    }
    xSemaphoreGive(s_lock);
    return ok ? LINK_SENT : LINK_STALL;
}

void link_bulk_pause(uint32_t max_ms)
{
    int64_t end = esp_timer_get_time() + (int64_t)max_ms * 1000;
    while (atomic_load(&s_waiters) > 0 && esp_timer_get_time() < end) {
        vTaskDelay(1);
    }
}

void link_hello(const char *fw_version, const char *reset, uint32_t failed)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_hello(&w, fw_version, esp_timer_get_time(), s_boot, RADAR_RING_S, reset, failed);
    line_end(&w);
}

void link_state_ready(const char *mode, uint32_t seconds, link_gate_t gate, bool watch)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_state_ready(&w, mode, seconds, gate, watch);
    line_end(&w);
}

void link_watch_start(int64_t start_us, uint32_t period_us, uint32_t flash_div, uint32_t width_us)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_watch_start(&w, start_us, period_us, flash_div, width_us);
    line_end(&w);
}

void link_watch_tick(const link_watch_counts_t *c)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_watch_tick(&w, c);
    line_end(&w);
}

void link_watch_stop(const link_watch_counts_t *c, const char *why)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_watch_stop(&w, c, why);
    line_end(&w);
}

void link_cal_start(uint32_t cal, uint32_t frames, int64_t start_us, uint32_t count, uint32_t width_us,
                    uint32_t period_us, uint32_t used)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_cal_start(&w, cal, frames, start_us, count, width_us, period_us, used);
    line_end(&w);
}

void link_cal_end(uint32_t cal, uint32_t frames, uint32_t flashes, bool complete, const char *reason)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_cal_end(&w, cal, frames, flashes, complete, reason);
    line_end(&w);
}

void link_calframe(uint32_t cal, uint32_t frame, uint32_t of, const shot_record_t *r)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_calframe(&w, cal, frame, of, r);
    line_end(&w);
}

void link_state_idle(const char *reason, bool fault)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_state_idle(&w, reason, fault);
    line_end(&w);
}

void link_fault(const char *text)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_fault(&w, text);
    line_end(&w);
}

void link_ack(uint32_t req, const char *cmd, bool ok, const char *text, link_ack_fields_fn extra)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    linkf_ack(&w, req, cmd, ok, text);
    if (extra != NULL) {
        extra(&w);   /* for example now_us (section 7.2): the time when the firmware makes the record */
    }
    line_end(&w);
}

void link_shot(const shot_record_t *r, const int32_t *q, const int32_t *i, const float *det,
               const int64_t *det_t, uint32_t n_det)
{
    uint32_t n = (r->radar_ok && q != NULL && i != NULL) ? r->radar_n : 0;
    uint32_t chunks = link_chunks(n, LINK_RADAR_CHUNK);
    if (det == NULL || det_t == NULL) {
        n_det = 0;
    }
    uint32_t det_chunks = link_chunks(n_det, LINK_DET_CHUNK);
    jsonw_t w;
    if (line_begin(&w)) {
        linkf_shot(&w, r, chunks, det_chunks);
        line_end(&w);
    }
    for (uint32_t k = 0; k < chunks; k++) {
        uint32_t first = k * LINK_RADAR_CHUNK;
        uint32_t cnt = (n - first < LINK_RADAR_CHUNK) ? n - first : LINK_RADAR_CHUNK;
        if (!line_begin(&w)) continue;
        /* 48 kHz: one sample is 125/6 us. The value is exact to 1 us for a window without missing blocks. */
        linkf_radar(&w, "radar", "id", r->id, k, chunks, r->radar_first_us + ((int64_t)first * 125) / 6,
                    q + first, i + first, cnt);
        line_end(&w);
    }
    for (uint32_t k = 0; k < det_chunks; k++) {
        uint32_t first = k * LINK_DET_CHUNK;
        uint32_t cnt = (n_det - first < LINK_DET_CHUNK) ? n_det - first : LINK_DET_CHUNK;
        if (!line_begin(&w)) continue;
        linkf_det(&w, "shot_det", "id", r->id, k, det_chunks, det_t[first], det + first, cnt);
        line_end(&w);
    }
    if (line_begin(&w)) {
        linkf_shot_end(&w, r->id, chunks, det_chunks);
        line_end(&w);
    }
}
