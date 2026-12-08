/*
 * FlopShot: the JSON objects of the link records (controller-link.md, protocol version 2).
 * Pure code: no hardware access, no lock, no allocation. link.c sends the lines.
 * test/run_host_tests.sh builds each record with its worst values and checks that the line fits.
 *
 * Each function writes the fields of one record into an object that the caller opened with jsonw_begin_obj().
 * The caller closes the object. A line is "\r\n@" + object + "\r\n" and has less than LINK_LINE_MAX characters.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "jsonw.h"
#include "shot_record.h"
#include "settings.h"

#define LINK_PROTO          2
#define LINK_LINE_MAX       4000
/* Characters around the object: "\r\n@" before it, "\r\n" after it. */
#define LINK_LINE_FRAME     5
/* Radar samples per chunk: 4 characters per sample and channel, so 450 samples need 3600 characters. */
#define LINK_RADAR_CHUNK    450
/* Detector values per record (controller-link.md sections 7.6 and 7.7). */
#define LINK_DET_CHUNK      200
/* The text of a 'flash_error' or of a dump 'reason' is cut at this many JSON characters. */
#define LINK_REASON_MAX     200
/* The text of a 'state' reason and of a 'fault' text: at most this many JSON characters. */
#define LINK_TEXT_MAX       2000

/* Number of chunks for n values, per values in each chunk. */
static inline uint32_t link_chunks(uint32_t n, uint32_t per)
{
    return per == 0 ? 0 : (n + per - 1u) / per;
}

/*
 * Write policy of link.c (pure, so that the host test can check it).
 * link_write_limit_ms(): after a normal line that did not go out, the next normal line does not wait for space
 * (the computer probably does not read the port), until a line goes out.
 * link_stalled_after(): the 'stalled' state after a line. A normal line sets it if it did not go out and clears
 * it if it did. A dump line (bulk = true) only clears it: a slow dump line must not make the next record (often
 * the 'fault' or the 'state' idle record) skip its wait (review F1).
 */
static inline uint32_t link_write_limit_ms(bool stalled, uint32_t limit_ms)
{
    return stalled ? 0u : limit_ms;
}

static inline bool link_stalled_after(bool stalled, bool bulk, bool ok)
{
    if (ok) {
        return false;
    }
    return bulk ? stalled : true;
}

/* Sources of an ignored trigger (controller-link.md section 7.5). */
typedef enum { LINK_SRC_RADAR = 1, LINK_SRC_MIC = 2 } link_src_t;
const char *link_src_name(uint32_t src);

/* Caps of the lists of the 'dump' record. The host test and a static assert in link_fmt.c check the line. */
#define DUMP_MIC_MAX        64     /* all events of the microphone ring */
#define DUMP_IGNORED_MAX    32     /* the newest ignored triggers of the window (the ring has 64) */
#define DUMP_SHOTS_MAX      24     /* the newest shots of the window */

/* The content of one 'dump' record (controller-link.md section 7.6). */
typedef struct {
    uint32_t dump;              /* dump number */
    uint32_t req;               /* request number; 0: the command had none (null) */
    int64_t cmd_us;
    int64_t from_us;
    int64_t to_us;
    const char *state;          /* "idle", "ready", "shot", "lockout" */
    int64_t radar_first_us;     /* INT64_MIN: null */
    uint32_t radar_n;
    uint32_t radar_missing;
    uint32_t radar_chunks;
    int64_t det_first_us;       /* INT64_MIN: null */
    uint32_t det_n;
    uint32_t det_chunks;
    int64_t mic_us[DUMP_MIC_MAX];
    uint32_t n_mic;
    int64_t ignored_us[DUMP_IGNORED_MAX];
    uint32_t ignored_src[DUMP_IGNORED_MAX];
    uint32_t n_ignored;
    uint32_t shots[DUMP_SHOTS_MAX];
    uint32_t n_shots;
    settings_t settings;
} link_dump_info_t;

void linkf_hello(jsonw_t *w, const char *fw, int64_t now_us, uint32_t boot, uint32_t ring_s);
void linkf_state_ready(jsonw_t *w, const char *mode, uint32_t seconds);
void linkf_state_idle(jsonw_t *w, const char *reason, bool fault);
void linkf_fault(jsonw_t *w, const char *text);
/* The ack record without the extra fields; the caller can add fields before it closes the object. */
void linkf_ack(jsonw_t *w, uint32_t req, const char *cmd, bool ok, const char *text);
void linkf_shot(jsonw_t *w, const shot_record_t *r, uint32_t chunks, uint32_t det_chunks);
/* A 'radar' record (id_key "id") or a 'dump_radar' record (id_key "dump"). */
void linkf_radar(jsonw_t *w, const char *type, const char *id_key, uint32_t id, uint32_t seq, uint32_t of,
                 int64_t first_us, const int32_t *q, const int32_t *i, uint32_t n);
/* A 'shot_det' record (id_key "id") or a 'dump_det' record (id_key "dump"). n <= LINK_DET_CHUNK. */
void linkf_det(jsonw_t *w, const char *type, const char *id_key, uint32_t id, uint32_t seq, uint32_t of,
               int64_t first_us, const float *v, uint32_t n);
void linkf_shot_end(jsonw_t *w, uint32_t id, uint32_t chunks, uint32_t det_chunks);
void linkf_dump(jsonw_t *w, const link_dump_info_t *d);
void linkf_dump_end(jsonw_t *w, uint32_t dump, bool complete, const char *reason, uint32_t radar_chunks,
                    uint32_t det_chunks, uint32_t send_ms);
