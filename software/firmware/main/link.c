/*
 * FlopShot: link records to the computer. See link.h and software/docs/controller-link.md.
 */
#include "link.h"
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "jsonw.h"
#include "radar.h"

/* One line: empty line before it ("\n"), '@', the object, "\n", the terminating zero. */
static char s_line[LINK_LINE_MAX + 4];
static SemaphoreHandle_t s_lock;
static StaticSemaphore_t s_lock_buf;
static volatile uint32_t s_dropped;   /* written only with s_lock held; read without it (statistics) */

_Static_assert(64 + 2 * JSONW_S24_B64_LEN(LINK_RADAR_CHUNK) + 200 < LINK_LINE_MAX,
               "a radar chunk with its header must fit in one line");

const char *shot_trigger_name(trig_source_t t)
{
    switch (t) {
    case TRIG_RADAR:  return "radar";
    case TRIG_MIC:    return "mic";
    case TRIG_MANUAL: return "manual";
    default:          return "none";
    }
}

esp_err_t link_init(void)
{
    if (s_lock != NULL) {
        return ESP_ERR_INVALID_STATE;
    }
    s_lock = xSemaphoreCreateMutexStatic(&s_lock_buf);
    return s_lock != NULL ? ESP_OK : ESP_FAIL;
}

uint32_t link_dropped(void)
{
    return s_dropped;
}

/* Takes the lock and starts a line in s_line. Returns false (line dropped) if the lock stays busy. */
static bool line_begin(jsonw_t *w)
{
    if (s_lock == NULL || xSemaphoreTake(s_lock, pdMS_TO_TICKS(LINK_LOCK_WAIT_MS)) != pdTRUE) {
        s_dropped++;   /* not exact without the lock; statistics only */
        return false;
    }
    jsonw_init(w, s_line, LINK_LINE_MAX);   /* LINK_LINE_MAX - 1 characters at most, with "\n@" and "\n" */
    jsonw_raw(w, "\n@");
    jsonw_begin_obj(w);
    return true;
}

/* Ends the object, writes the line with one write() call, releases the lock. */
static void line_end(jsonw_t *w)
{
    jsonw_end_obj(w);
    jsonw_raw(w, "\n");
    if (w->overflow) {
        s_dropped++;   /* never send a cut line */
    } else {
        fflush(stdout);   /* console text of this task first */
        size_t done = 0;
        while (done < w->len) {
            ssize_t n = write(STDOUT_FILENO, w->buf + done, w->len - done);
            if (n <= 0) {
                s_dropped++;   /* no host connected: the port refuses the data */
                break;
            }
            done += (size_t)n;
        }
    }
    xSemaphoreGive(s_lock);
}

void link_hello(const char *fw_version)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    jsonw_key(&w, "t");     jsonw_str(&w, "hello");
    jsonw_key(&w, "fw");    jsonw_str(&w, fw_version);
    jsonw_key(&w, "proto"); jsonw_u32(&w, LINK_PROTO);
    line_end(&w);
}

void link_state_ready(const char *mode, uint32_t seconds)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    jsonw_key(&w, "t");       jsonw_str(&w, "state");
    jsonw_key(&w, "state");   jsonw_str(&w, "ready");
    jsonw_key(&w, "mode");    jsonw_str(&w, mode);
    jsonw_key(&w, "seconds"); jsonw_u32(&w, seconds);
    line_end(&w);
}

void link_state_idle(const char *reason)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    jsonw_key(&w, "t");      jsonw_str(&w, "state");
    jsonw_key(&w, "state");  jsonw_str(&w, "idle");
    jsonw_key(&w, "reason"); jsonw_str(&w, reason);
    line_end(&w);
}

void link_fault(const char *text)
{
    jsonw_t w;
    if (!line_begin(&w)) return;
    jsonw_key(&w, "t");    jsonw_str(&w, "fault");
    jsonw_key(&w, "text"); jsonw_str(&w, text);   /* newlines in the text are escaped as \u000a */
    line_end(&w);
}

static void put_shutter(jsonw_t *w, const char *key, const shot_shutter_t *s)
{
    jsonw_key(w, key);
    jsonw_begin_obj(w);
    jsonw_key(w, "open_us");  jsonw_time(w, s->open_us);
    jsonw_key(w, "close_us"); jsonw_time(w, s->close_us);
    jsonw_key(w, "edges");    jsonw_u32(w, s->n_total);
    jsonw_key(w, "edge_us");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < s->n_kept; k++) jsonw_i64(w, s->edge[k].t_us);
    jsonw_end_arr(w);
    jsonw_key(w, "edge_level");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < s->n_kept; k++) jsonw_u32(w, s->edge[k].level);
    jsonw_end_arr(w);
    jsonw_end_obj(w);
}

static void put_shot(jsonw_t *w, const shot_record_t *r, uint32_t chunks)
{
    jsonw_key(w, "t");          jsonw_str(w, "shot");
    jsonw_key(w, "id");         jsonw_u32(w, r->id);
    jsonw_key(w, "trigger");    jsonw_str(w, shot_trigger_name(r->trigger));
    jsonw_key(w, "trigger_us"); jsonw_time(w, r->t_trigger_us);
    jsonw_key(w, "radar_us");   jsonw_time(w, r->t_radar_us);
    jsonw_key(w, "mic_us");     jsonw_time(w, r->t_mic_us);
    jsonw_key(w, "camera_us");  jsonw_time(w, r->t_camera_us);
    put_shutter(w, "shutter_a", &r->shutter[0]);
    put_shutter(w, "shutter_b", &r->shutter[1]);
    jsonw_key(w, "flash_us");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < r->n_flash; k++) jsonw_i64(w, r->flash_us[k]);
    jsonw_end_arr(w);
    jsonw_key(w, "flash_error");
    if (r->flash_error != NULL) jsonw_str(w, r->flash_error); else jsonw_null(w);
    jsonw_key(w, "flash");
    jsonw_begin_obj(w);
    jsonw_key(w, "count");     jsonw_u32(w, r->set.flash_count);
    jsonw_key(w, "width_us");  jsonw_u32(w, r->set.flash_width_us);
    jsonw_key(w, "period_us"); jsonw_u32(w, r->set.flash_period_us);
    jsonw_key(w, "delay_us");  jsonw_u32(w, r->set.flash_delay_us);
    jsonw_end_obj(w);
    jsonw_key(w, "camera_sync");        jsonw_str(w, r->set.camera_sync == CAMERA_SYNC_DELAY ? "delay" : "strobe");
    jsonw_key(w, "camera_delay_us");    jsonw_u32(w, r->set.camera_delay_us);
    jsonw_key(w, "trigger_high_us");    jsonw_u32(w, r->set.trigger_high_us);
    jsonw_key(w, "shutter_open_level"); jsonw_u32(w, r->set.shutter_open_level);
    jsonw_key(w, "bank_mv");
    if (r->bank_mv >= 0) jsonw_i64(w, r->bank_mv); else jsonw_null(w);
    jsonw_key(w, "bank_t_us");          jsonw_time(w, r->bank_t_us);
    jsonw_key(w, "flags");
    jsonw_begin_obj(w);
    jsonw_key(w, "flashes_in_exposure"); jsonw_bool(w, r->flashes_in_exposure);
    jsonw_key(w, "shutter_timeout");     jsonw_bool(w, r->shutter_timeout);
    jsonw_key(w, "shutter_a_seen");      jsonw_bool(w, r->shutter[0].open_us != INT64_MIN);
    jsonw_key(w, "shutter_b_seen");      jsonw_bool(w, r->shutter[1].open_us != INT64_MIN);
    jsonw_key(w, "mic_seen");            jsonw_bool(w, r->mic_seen);
    jsonw_key(w, "aborted");             jsonw_bool(w, r->aborted);
    jsonw_key(w, "radar_ok");            jsonw_bool(w, r->radar_ok);
    jsonw_end_obj(w);
    jsonw_key(w, "ignored_triggers"); jsonw_u32(w, r->ignored_triggers);
    jsonw_key(w, "radar");
    jsonw_begin_obj(w);
    jsonw_key(w, "fs");       jsonw_u32(w, RADAR_FS_HZ);
    jsonw_key(w, "first_us"); jsonw_time(w, r->radar_ok ? r->radar_first_us : INT64_MIN);
    jsonw_key(w, "n");        jsonw_u32(w, r->radar_n);
    jsonw_key(w, "missing");  jsonw_u32(w, r->radar_missing);
    jsonw_key(w, "chunks");   jsonw_u32(w, chunks);
    jsonw_end_obj(w);
}

void link_shot(const shot_record_t *r, const int32_t *q, const int32_t *i)
{
    uint32_t n = (r->radar_ok && q != NULL && i != NULL) ? r->radar_n : 0;
    uint32_t chunks = (n + LINK_RADAR_CHUNK - 1) / LINK_RADAR_CHUNK;
    jsonw_t w;
    if (line_begin(&w)) {
        put_shot(&w, r, chunks);
        line_end(&w);
    }
    for (uint32_t k = 0; k < chunks; k++) {
        uint32_t first = k * LINK_RADAR_CHUNK;
        uint32_t cnt = (n - first < LINK_RADAR_CHUNK) ? n - first : LINK_RADAR_CHUNK;
        if (!line_begin(&w)) continue;
        jsonw_key(&w, "t");        jsonw_str(&w, "radar");
        jsonw_key(&w, "id");       jsonw_u32(&w, r->id);
        jsonw_key(&w, "seq");      jsonw_u32(&w, k);
        jsonw_key(&w, "of");       jsonw_u32(&w, chunks);
        jsonw_key(&w, "fs");       jsonw_u32(&w, RADAR_FS_HZ);
        /* 48 kHz: one sample is 125/6 us. The value is exact to 1 us for a window without missing blocks. */
        jsonw_key(&w, "first_us"); jsonw_i64(&w, r->radar_first_us + ((int64_t)first * 125) / 6);
        jsonw_key(&w, "n");        jsonw_u32(&w, cnt);
        jsonw_key(&w, "fmt");      jsonw_str(&w, "s24le_b64");
        jsonw_key(&w, "q");        jsonw_s24_b64(&w, q + first, cnt);
        jsonw_key(&w, "i");        jsonw_s24_b64(&w, i + first, cnt);
        line_end(&w);
    }
    if (line_begin(&w)) {
        jsonw_key(&w, "t");      jsonw_str(&w, "shot_end");
        jsonw_key(&w, "id");     jsonw_u32(&w, r->id);
        jsonw_key(&w, "chunks"); jsonw_u32(&w, chunks);
        line_end(&w);
    }
}
