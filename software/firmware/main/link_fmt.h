/*
 * FlopShot: the JSON objects of the link records (controller-link.md, protocol version 3 since 0.5.0, protocol
 * version 4 since 0.6.0, protocol version 5 since 0.7.0, protocol version 6 since 0.8.0, protocol version 7 since
 * 0.9.0, protocol version 8 since 0.12.0, protocol version 9 since 0.13.0, protocol
 * version 10 since 0.14.0, protocol version 11 since 0.15.0).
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

#define LINK_PROTO          11  /* 0.15.0: section 16 */
#define LINK_LINE_MAX       5000   /* 0.12.0: 5000 (was 4000), for the club flashes in the shot record */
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

/* Sources of an ignored trigger (controller-link.md section 7.5) and of a gated trigger (0.5.0, section 8.5:
 * also "manual" for the command 'trig'). */
typedef enum { LINK_SRC_RADAR = 1, LINK_SRC_MIC = 2, LINK_SRC_MANUAL = 3 } link_src_t;
const char *link_src_name(uint32_t src);

/* 0.5.0 (section 8.5): the field 'gate' of a 'state' "ready" record: null, "closed" or "open". */
typedef enum { LINK_GATE_NULL = 0, LINK_GATE_CLOSED, LINK_GATE_OPEN } link_gate_t;
const char *link_gate_name(link_gate_t g);   /* NULL for LINK_GATE_NULL */

/* 0.5.0 (section 8.5): the counts of the 'watch' records, from the 'start' record. */
typedef struct {
    uint32_t frames;       /* watch frames triggered */
    uint32_t flashes;      /* watch flashes given */
    uint32_t no_shutter;   /* lit frames without a flash: the two shutters were not open within shutter_timeout_us */
    uint32_t late;         /* lit frames without a flash: R11 would move the flash more than 200 us (contract 7) */
    uint32_t gated;        /* triggers that the gate blocked */
} link_watch_counts_t;

/* The longest 'why' of a 'watch' "stop" record. */
#define LINK_WATCH_WHY_MAX  16u

/* Caps of the lists of the 'dump' record. The host test and a static assert in link_fmt.c check the line. */
#define DUMP_MIC_MAX        64     /* all events of the microphone ring */
#define DUMP_IGNORED_MAX    24     /* the newest ignored triggers of the window (the ring has 64); 0.8.0: 28, 0.6.1: 30 */
#define DUMP_SHOTS_MAX      24     /* the newest shots of the window */
/* 0.5.0 (section 8.5): the gated triggers of the window in the record 'dump_gated': at most 64 (the ring). */
#define DUMP_GATED_MAX      64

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
    int64_t mic_blank_us[DUMP_MIC_MAX];  /* 0.6.0: the blanked marks, oldest first */
    uint32_t n_mic_blank;
    int64_t ignored_us[DUMP_IGNORED_MAX];
    uint32_t ignored_src[DUMP_IGNORED_MAX];
    uint32_t n_ignored;
    uint32_t shots[DUMP_SHOTS_MAX];
    uint32_t n_shots;
    settings_t settings;
    int64_t gated_us[DUMP_GATED_MAX];    /* 0.5.0: oldest first */
    uint32_t gated_src[DUMP_GATED_MAX];  /* link_src_t */
    uint32_t n_gated;
} link_dump_info_t;

/*
 * 0.9.0 (section 12): the parts of app_main() whose start can fail, in the sequence of its console messages. The
 * hello field 'failed' has the names of the parts that did not start. A set of parts is a number with one bit for
 * each part.
 */
typedef enum {
    LINK_PART_ADC = 0,
    LINK_PART_STROBE,
    LINK_PART_LINK,
    LINK_PART_CAMERA,
    LINK_PART_MIC,
    LINK_PART_RADAR,
    LINK_PART_SEQUENCER,
    LINK_PART_DUMP,
    LINK_PART_COUNT
} link_part_t;
const char *link_part_name(link_part_t part);   /* NULL for a value that is not a part */
static inline uint32_t link_part_bit(link_part_t part, bool failed)
{
    return failed ? 1u << (unsigned)part : 0u;
}
/* The longest firmware version and the longest reset word of a 'hello' record. A longer text is cut. */
#define LINK_FW_MAX         32u
#define LINK_RESET_MAX      16u

/* 0.9.0: reset is one word (main.c, reset_reason_word()), failed is a set of link_part_bit(). */
void linkf_hello(jsonw_t *w, const char *fw, int64_t now_us, uint32_t boot, uint32_t ring_s, const char *reset,
                 uint32_t failed);
/* 0.5.0: with the fields 'gate' and 'watch' (section 8.5). */
void linkf_state_ready(jsonw_t *w, const char *mode, uint32_t seconds, link_gate_t gate, bool watch);
void linkf_state_idle(jsonw_t *w, const char *reason, bool fault);
void linkf_fault(jsonw_t *w, const char *text);
/* The ack record without the extra fields; the caller can add fields before it closes the object. */
void linkf_ack(jsonw_t *w, uint32_t req, const char *cmd, bool ok, const char *text);
/* 0.5.0: the shot record has the field 'gate' (section 8.5). 0.6.0: mic_blank_us and mic_blanked (section 9). */
void linkf_shot(jsonw_t *w, const shot_record_t *r, uint32_t chunks, uint32_t det_chunks);
/* A 'radar' record (id_key "id") or a 'dump_radar' record (id_key "dump"). */
void linkf_radar(jsonw_t *w, const char *type, const char *id_key, uint32_t id, uint32_t seq, uint32_t of,
                 int64_t first_us, const int32_t *q, const int32_t *i, uint32_t n);
/* A 'shot_det' record (id_key "id") or a 'dump_det' record (id_key "dump"). n <= LINK_DET_CHUNK. */
void linkf_det(jsonw_t *w, const char *type, const char *id_key, uint32_t id, uint32_t seq, uint32_t of,
               int64_t first_us, const float *v, uint32_t n);
void linkf_shot_end(jsonw_t *w, uint32_t id, uint32_t chunks, uint32_t det_chunks);
/* The 'dump' record has no gated triggers; they are in the record 'dump_gated' (0.5.0, section 8.5). */
void linkf_dump(jsonw_t *w, const link_dump_info_t *d);
/*
 * 0.5.0, section 8.5: the record 'dump_gated' with the gated triggers of the dump window, oldest first:
 * [time_us, source]. At most DUMP_GATED_MAX (more are not written). n can be 0 (an empty list).
 */
void linkf_dump_gated(jsonw_t *w, const int64_t *us, const uint32_t *src, uint32_t n);
void linkf_dump_end(jsonw_t *w, uint32_t dump, bool complete, const char *reason, uint32_t radar_chunks,
                    uint32_t det_chunks, uint32_t send_ms);

/* 0.5.0, section 8.5: the 'watch' records. why: "ball present", "disarm", "stop", "fault" or "calibration" (0.8.0). */
void linkf_watch_start(jsonw_t *w, int64_t start_us, uint32_t period_us, uint32_t flash_div, uint32_t width_us);
void linkf_watch_tick(jsonw_t *w, const link_watch_counts_t *c);
void linkf_watch_stop(jsonw_t *w, const link_watch_counts_t *c, const char *why);

/*
 * 0.8.0, section 11.4: the records of the command 'calframes'.
 * 'cal' start: cal: the number of the command; frames: the frames that it asked for; start_us: the planned camera
 * trigger of frame 0; count, width_us, period_us: the flashes of each frame; used: the calibration sequences of the
 * last 60 s before this command.
 * 'cal' end: frames: the frames that the firmware triggered; flashes: the calibration flashes that it gave;
 * reason: NULL (null), or why the frames stopped.
 * 'calframe': frame (from 0) of 'of'. r has the values of this frame: t_camera_us, shutter, n_flash, flash_us,
 * flash_error, bank_mv, bank_t_us, flashes_in_exposure, shutter_timeout and set. In r->set, flash_count,
 * flash_width_us and flash_period_us are the three calibration settings; flash_delay_us and camera_sync are the
 * settings of the shot. The other fields of r are not used.
 */
void linkf_cal_start(jsonw_t *w, uint32_t cal, uint32_t frames, int64_t start_us, uint32_t count, uint32_t width_us,
                     uint32_t period_us, uint32_t used);
void linkf_cal_end(jsonw_t *w, uint32_t cal, uint32_t frames, uint32_t flashes, bool complete, const char *reason);
void linkf_calframe(jsonw_t *w, uint32_t cal, uint32_t frame, uint32_t of, const shot_record_t *r);
