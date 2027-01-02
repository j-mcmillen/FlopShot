/*
 * FlopShot: the JSON objects of the link records. Pure code. See link_fmt.h and controller-link.md.
 */
#include "link_fmt.h"
#include "radar_dsp.h"
#include "cmdreq.h"
#include "cal_logic.h"
#include "shot_logic.h"

/* ---------------------------------------------------------------------------------------------------------- */
/* Worst-case line lengths (rule: every line has less than LINK_LINE_MAX characters).                          */
/* Each bound is the fixed text of the record (all keys, the longest constant strings) plus the longest value   */
/* of each variable field. test/run_host_tests.sh also builds each record with its worst values.               */

#define LIT(s)   (sizeof(s) - 1u)
#define I64      JSONW_I64_MAX_CHARS
#define U32      JSONW_U32_MAX_CHARS
#define FITS(n)  ((n) + LINK_LINE_FRAME < LINK_LINE_MAX)

/* dump: the fixed text, the numbers, the lists at their caps, the settings. */
#define DUMP_LINE_MAX \
    (LIT("{\"t\":\"dump\",\"dump\":,\"req\":,\"cmd_us\":,\"from_us\":,\"to_us\":,\"state\":\"lockout\"," \
         "\"radar\":{\"fs\":48000,\"first_us\":,\"n\":,\"missing\":,\"chunks\":}," \
         "\"det\":{\"block_us\":5000,\"first_us\":,\"n\":,\"chunks\":}," \
         "\"mic_us\":[],\"mic_blank_us\":[],\"ignored\":[],\"shots\":[],\"settings\":}") \
     + 2u * U32 + 3u * I64 + (I64 + 3u * U32) + (I64 + 2u * U32) \
     + DUMP_MIC_MAX * (I64 + 1u) /* 0.6.0: mic_us and mic_blank_us together (the ring of 64) */ \
     + DUMP_IGNORED_MAX * (LIT("{\"us\":,\"src\":\"radar\"}") + I64 + 1u) \
     + DUMP_SHOTS_MAX * (U32 + 1u) + SETTINGS_JSON_MAX)
_Static_assert(FITS(DUMP_LINE_MAX), "the dump record must fit in one line: reduce a list cap");
/* 0.5.0: dump_gated, 64 entries [time,"manual"] (the longest source). */
#define DUMP_GATED_LINE_MAX \
    (LIT("{\"t\":\"dump_gated\",\"gated\":[]}") + DUMP_GATED_MAX * (LIT("[,\"manual\"]") + I64 + 1u))
_Static_assert(FITS(DUMP_GATED_LINE_MAX), "the dump_gated record must fit in one line");

/*
 * ack: the longest command word escaped (2 characters each), and the larger of the text and the extra fields.
 * cmdline.c gives an empty text to every ack record with extra fields (get: settings and ranges; clock: now_us).
 */
#define ACK_EXTRA_MAX   (LIT(",\"settings\":,\"ranges\":") + SETTINGS_JSON_MAX + SETTINGS_RANGES_JSON_MAX)
#define ACK_LINE_MAX \
    (LIT("{\"t\":\"ack\",\"req\":,\"cmd\":\"\",\"ok\":false,\"text\":\"\"}") + U32 + 2u * CMDREQ_WORD_MAX \
     + (CMDREQ_TEXT_JSON_MAX > ACK_EXTRA_MAX ? CMDREQ_TEXT_JSON_MAX : ACK_EXTRA_MAX))
_Static_assert(FITS(ACK_LINE_MAX), "the ack record must fit in one line");

/* shot_det and dump_det. */
#define DET_LINE_MAX \
    (LIT("{\"t\":\"shot_det\",\"dump\":,\"seq\":,\"of\":,\"first_us\":,\"v\":[]}") + 3u * U32 + I64 \
     + LINK_DET_CHUNK * (JSONW_DET_MAX_CHARS + 1u))
_Static_assert(FITS(DET_LINE_MAX), "a detector record must fit in one line");

/* radar and dump_radar (version 1 record; 0.4.0 adds the dump form). */
#define RADAR_LINE_MAX \
    (LIT("{\"t\":\"dump_radar\",\"dump\":,\"seq\":,\"of\":,\"fs\":48000,\"first_us\":,\"n\":,\"fmt\":\"s24le_b64\"," \
         "\"q\":\"\",\"i\":\"\"}") + 4u * U32 + I64 + 2u * JSONW_S24_B64_LEN(LINK_RADAR_CHUNK))
_Static_assert(FITS(RADAR_LINE_MAX), "a radar chunk with its header must fit in one line");

/* dump_end, state, fault. */
#define DUMP_END_LINE_MAX \
    (LIT("{\"t\":\"dump_end\",\"dump\":,\"complete\":false,\"reason\":\"\",\"radar_chunks\":,\"det_chunks\":," \
         "\"send_ms\":}") + 4u * U32 + LINK_REASON_MAX)
_Static_assert(FITS(DUMP_END_LINE_MAX), "the dump_end record must fit in one line");
#define STATE_LINE_MAX (LIT("{\"t\":\"state\",\"state\":\"idle\",\"reason\":\"\",\"fault\":false}") + LINK_TEXT_MAX)
_Static_assert(FITS(STATE_LINE_MAX), "the state record must fit in one line");
/* 0.5.0: state ready with gate and watch; the mode is "normal" or "bench". */
#define STATE_READY_LINE_MAX \
    (LIT("{\"t\":\"state\",\"state\":\"ready\",\"mode\":\"normal\",\"seconds\":,\"gate\":\"closed\",\"watch\":false}") \
     + U32)
_Static_assert(FITS(STATE_READY_LINE_MAX), "the state ready record must fit in one line");
/* 0.5.0: the three watch records (section 8.5). */
#define WATCH_START_LINE_MAX \
    (LIT("{\"t\":\"watch\",\"ev\":\"start\",\"start_us\":,\"period_us\":,\"flash_div\":,\"width_us\":}") + I64 + 3u * U32)
#define WATCH_STOP_LINE_MAX \
    (LIT("{\"t\":\"watch\",\"ev\":\"stop\",\"frames\":,\"flashes\":,\"no_shutter\":,\"late\":,\"gated\":," \
         "\"why\":\"\"}") + 5u * U32 + LINK_WATCH_WHY_MAX)
_Static_assert(FITS(WATCH_START_LINE_MAX), "the watch start record must fit in one line");
_Static_assert(FITS(WATCH_STOP_LINE_MAX), "the watch stop and tick records must fit in one line");

/* shot: version 1 fields plus settings, camera_trigger_us, frame_flash_us, radar.det_chunks. */
#define SHUTTER_MAX \
    (LIT("\"shutter_a\":{\"open_us\":,\"close_us\":,\"edges\":,\"edge_us\":[],\"edge_level\":[]},") + 2u * I64 + U32 \
     + SHOT_EDGES_MAX * (I64 + 1u) + SHOT_EDGES_MAX * 2u)
#define SHOT_LINE_MAX \
    (LIT("{\"t\":\"shot\",\"id\":,\"trigger\":\"manual\",\"trigger_us\":,\"radar_us\":,\"mic_us\":,\"camera_us\":," \
         "\"flash_us\":[],\"flash_error\":\"\",\"flash\":{\"count\":,\"width_us\":,\"period_us\":,\"delay_us\":}," \
         "\"camera_sync\":\"strobe\",\"camera_delay_us\":,\"trigger_high_us\":,\"shutter_open_level\":," \
         "\"bank_mv\":,\"bank_t_us\":,\"flags\":{\"flashes_in_exposure\":false,\"shutter_timeout\":false," \
         "\"shutter_a_seen\":false,\"shutter_b_seen\":false,\"mic_seen\":false,\"aborted\":false," \
         "\"radar_ok\":false},\"ignored_triggers\":,\"radar\":{\"fs\":48000,\"first_us\":,\"n\":,\"missing\":," \
         "\"chunks\":,\"det_chunks\":},\"settings\":,\"camera_trigger_us\":[],\"frame_flash_us\":[[]]," \
         "\"gate\":\"closed\",\"mic_blank_us\":,\"mic_blanked\":,\"club_flash_us\":[],\"club_flash_error\":\"\"," \
         "\"ball_start\":\"predicted\",\"club_speed_mps\":,\"impact_pred_us\":,\"club_pass_us\":," \
         "\"mic_early_ignored\":,\"club_fast\":true}") \
     + U32 + I64 + U32 /* 0.6.0 */ + 4u * I64 + 2u * SHUTTER_MAX + STROBE_COUNT_MAX * (I64 + 1u) + LINK_REASON_MAX + 4u * U32 \
     + 3u * U32 + I64 + I64 + U32 + (I64 + 4u * U32) + SETTINGS_JSON_MAX + I64 + STROBE_COUNT_MAX * (I64 + 1u) \
     + STROBE_COUNT_MAX * (I64 + 1u) + LINK_REASON_MAX /* 0.12.0: the club flashes */ \
     + 2u * I64 /* 0.13.0: the club speed (less than I64) and the predicted time */ \
     + I64 + U32 /* 0.14.0: the pass time and the early edges */)
_Static_assert(FITS(SHOT_LINE_MAX), "the shot record must fit in one line");

/* 0.8.0 (section 11.4): cal start, cal end, calframe. */
#define CAL_START_LINE_MAX \
    (LIT("{\"t\":\"cal\",\"ev\":\"start\",\"cal\":,\"frames\":,\"start_us\":,\"period_us\":,\"flash\":{\"count\":," \
         "\"width_us\":,\"period_us\":},\"used\":,\"max\":,\"window_s\":}") + 9u * U32 + I64)
#define CAL_END_LINE_MAX \
    (LIT("{\"t\":\"cal\",\"ev\":\"end\",\"cal\":,\"frames\":,\"flashes\":,\"complete\":false,\"reason\":\"\"}") + 3u * U32 \
     + LINK_TEXT_MAX)
#define CALFRAME_LINE_MAX \
    (LIT("{\"t\":\"calframe\",\"cal\":,\"frame\":,\"of\":,\"camera_us\":,\"flash_us\":[],\"flash_error\":\"\"," \
         "\"flash\":{\"count\":,\"width_us\":,\"period_us\":,\"delay_us\":},\"camera_sync\":\"strobe\"," \
         "\"flags\":{\"flashes_in_exposure\":false,\"shutter_timeout\":false,\"shutter_a_seen\":false," \
         "\"shutter_b_seen\":false},\"bank_mv\":,\"bank_t_us\":}") \
     + 7u * U32 + 3u * I64 + 2u * SHUTTER_MAX + STROBE_COUNT_MAX * (I64 + 1u) + LINK_REASON_MAX)
_Static_assert(FITS(CAL_START_LINE_MAX), "the cal start record must fit in one line");
_Static_assert(FITS(CAL_END_LINE_MAX), "the cal end record must fit in one line");
_Static_assert(FITS(CALFRAME_LINE_MAX), "the calframe record must fit in one line");

/* 0.9.0 (section 12): hello with the reset word and the names of all parts. */
#define HELLO_LINE_MAX \
    (LIT("{\"t\":\"hello\",\"fw\":\"\",\"proto\":,\"now_us\":,\"boot\":,\"ring_s\":,\"reset\":\"\",\"failed\":[" \
         "\"adc\",\"strobe\",\"link\",\"camera\",\"mic\",\"radar\",\"sequencer\",\"dump\"]}") \
     + LINK_FW_MAX + LINK_RESET_MAX + 3u * U32 + I64)
_Static_assert(FITS(HELLO_LINE_MAX), "the hello record must fit in one line");

/* ---------------------------------------------------------------------------------------------------------- */

const char *link_src_name(uint32_t src)
{
    return src == LINK_SRC_RADAR ? "radar" : src == LINK_SRC_MIC ? "mic" : src == LINK_SRC_MANUAL ? "manual" : "none";
}

const char *link_gate_name(link_gate_t g)
{
    return g == LINK_GATE_CLOSED ? "closed" : g == LINK_GATE_OPEN ? "open" : NULL;
}

/* A string value, or null if text is NULL. */
static void str_or_null(jsonw_t *w, const char *text)
{
    if (text != NULL) jsonw_str(w, text); else jsonw_null(w);
}

const char *shot_ball_start_name(ball_start_t b)
{
    return b == BALL_START_MIC ? "mic" : b == BALL_START_PREDICTED ? "predicted" : NULL;
}

const char *shot_trigger_name(trig_source_t t)
{
    switch (t) {
    case TRIG_RADAR:  return "radar";
    case TRIG_MIC:    return "mic";
    case TRIG_MANUAL: return "manual";
    default:          return "none";
    }
}

const char *link_part_name(link_part_t part)
{
    switch (part) {
    case LINK_PART_ADC:       return "adc";
    case LINK_PART_STROBE:    return "strobe";
    case LINK_PART_LINK:      return "link";
    case LINK_PART_CAMERA:    return "camera";
    case LINK_PART_MIC:       return "mic";
    case LINK_PART_RADAR:     return "radar";
    case LINK_PART_SEQUENCER: return "sequencer";
    case LINK_PART_DUMP:      return "dump";
    default:                  return NULL;
    }
}

void linkf_hello(jsonw_t *w, const char *fw, int64_t now_us, uint32_t boot, uint32_t ring_s, const char *reset,
                 uint32_t failed)
{
    jsonw_key(w, "t");      jsonw_str(w, "hello");
    jsonw_key(w, "fw");     jsonw_str_cap(w, fw, LINK_FW_MAX);
    jsonw_key(w, "proto");  jsonw_u32(w, LINK_PROTO);
    jsonw_key(w, "now_us"); jsonw_i64(w, now_us);
    jsonw_key(w, "boot");   jsonw_u32(w, boot);
    jsonw_key(w, "ring_s"); jsonw_u32(w, ring_s);
    jsonw_key(w, "reset");  jsonw_str_cap(w, reset, LINK_RESET_MAX);   /* 0.9.0, section 12 */
    jsonw_key(w, "failed");
    jsonw_begin_arr(w);
    for (unsigned p = 0; p < LINK_PART_COUNT; p++) {
        if (failed & link_part_bit((link_part_t)p, true)) jsonw_str(w, link_part_name((link_part_t)p));
    }
    jsonw_end_arr(w);
}

void linkf_state_ready(jsonw_t *w, const char *mode, uint32_t seconds, link_gate_t gate, bool watch)
{
    jsonw_key(w, "t");       jsonw_str(w, "state");
    jsonw_key(w, "state");   jsonw_str(w, "ready");
    jsonw_key(w, "mode");    jsonw_str_cap(w, mode, LIT("normal"));
    jsonw_key(w, "seconds"); jsonw_u32(w, seconds);
    jsonw_key(w, "gate");    str_or_null(w, link_gate_name(gate));   /* 0.5.0, section 8.5 */
    jsonw_key(w, "watch");   jsonw_bool(w, watch);
}

void linkf_state_idle(jsonw_t *w, const char *reason, bool fault)
{
    jsonw_key(w, "t");      jsonw_str(w, "state");
    jsonw_key(w, "state");  jsonw_str(w, "idle");
    jsonw_key(w, "reason"); jsonw_str_cap(w, reason, LINK_TEXT_MAX);
    jsonw_key(w, "fault");  jsonw_bool(w, fault);
}

void linkf_fault(jsonw_t *w, const char *text)
{
    jsonw_key(w, "t");    jsonw_str(w, "fault");
    jsonw_key(w, "text"); jsonw_str_cap(w, text, LINK_TEXT_MAX);   /* newlines are escaped as \u000a */
}

void linkf_ack(jsonw_t *w, uint32_t req, const char *cmd, bool ok, const char *text)
{
    jsonw_key(w, "t");    jsonw_str(w, "ack");
    jsonw_key(w, "req");  jsonw_u32(w, req);
    jsonw_key(w, "cmd");  jsonw_str_cap(w, cmd, 2u * CMDREQ_WORD_MAX);
    jsonw_key(w, "ok");   jsonw_bool(w, ok);
    jsonw_key(w, "text"); jsonw_str_cap(w, text, CMDREQ_TEXT_JSON_MAX);
}

static void put_shutter(jsonw_t *w, const char *key, const shot_shutter_t *s)
{
    jsonw_key(w, key);
    jsonw_begin_obj(w);
    jsonw_key(w, "open_us");  jsonw_time(w, s->open_us);
    jsonw_key(w, "close_us"); jsonw_time(w, s->close_us);
    jsonw_key(w, "edges");    jsonw_u32(w, s->n_total);
    uint32_t kept = s->n_kept < SHOT_EDGES_MAX ? s->n_kept : SHOT_EDGES_MAX;
    jsonw_key(w, "edge_us");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < kept; k++) jsonw_i64(w, s->edge[k].t_us);
    jsonw_end_arr(w);
    jsonw_key(w, "edge_level");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < kept; k++) jsonw_u32(w, s->edge[k].level ? 1u : 0u);
    jsonw_end_arr(w);
    jsonw_end_obj(w);
}

static void put_times(jsonw_t *w, const int64_t *us, uint32_t count)
{
    uint32_t n = count < STROBE_COUNT_MAX ? count : STROBE_COUNT_MAX;
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < n; k++) jsonw_i64(w, us[k]);
    jsonw_end_arr(w);
}

static void put_flash_list(jsonw_t *w, const shot_record_t *r)
{
    put_times(w, r->flash_us, r->n_flash);
}

/* 0.12.0, section 13.3: null with camera_sync delay. */
static void put_in_exposure(jsonw_t *w, const shot_record_t *r)
{
    jsonw_key(w, "flashes_in_exposure");
    if (shot_exposure_known(r)) jsonw_bool(w, r->flashes_in_exposure); else jsonw_null(w);
}

void linkf_shot(jsonw_t *w, const shot_record_t *r, uint32_t chunks, uint32_t det_chunks)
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
    put_flash_list(w, r);
    jsonw_key(w, "flash_error");
    if (r->flash_error != NULL) jsonw_str_cap(w, r->flash_error, LINK_REASON_MAX); else jsonw_null(w);
    jsonw_key(w, "flash");
    jsonw_begin_obj(w);
    jsonw_key(w, "count");     jsonw_u32(w, shot_ball_count(r));       /* 0.13.0: also from the club speed */
    jsonw_key(w, "width_us");  jsonw_u32(w, r->set.flash_width_us);
    jsonw_key(w, "period_us"); jsonw_u32(w, shot_ball_period_us(r));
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
    put_in_exposure(w, r);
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
    jsonw_key(w, "fs");         jsonw_u32(w, RADAR_FS_HZ);
    jsonw_key(w, "first_us");   jsonw_time(w, r->radar_ok ? r->radar_first_us : INT64_MIN);
    jsonw_key(w, "n");          jsonw_u32(w, r->radar_n);
    jsonw_key(w, "missing");    jsonw_u32(w, r->radar_missing);
    jsonw_key(w, "chunks");     jsonw_u32(w, chunks);
    jsonw_key(w, "det_chunks"); jsonw_u32(w, det_chunks);   /* 0.4.0, section 7.7 */
    jsonw_end_obj(w);
    /* 0.4.0, section 7.7: the settings of this shot, and the camera triggers with the flashes of each. This
     * firmware gives one camera trigger for each shot (the settings for more frames are issue #42). */
    jsonw_key(w, "settings");
    settings_json(w, &r->set);
    jsonw_key(w, "camera_trigger_us");
    jsonw_begin_arr(w);
    if (r->t_camera_us != INT64_MIN) jsonw_i64(w, r->t_camera_us);
    jsonw_end_arr(w);
    jsonw_key(w, "frame_flash_us");
    jsonw_begin_arr(w);
    if (r->t_camera_us != INT64_MIN) put_flash_list(w, r);
    jsonw_end_arr(w);
    /* 0.5.0, section 8.5: "open" if the ball gate was open for this shot; null with ball_gate 0 or bench arm. */
    jsonw_key(w, "gate");
    str_or_null(w, r->gate_open ? "open" : NULL);
    /* 0.6.0 (protocol 4, section 9): the first blanked microphone edge while the shot listened for the microphone,
     * and the number of blanked edges. A value of mic_us after mic_blank_us is possibly late. */
    jsonw_key(w, "mic_blank_us"); jsonw_time(w, r->t_mic_blank_us);
    jsonw_key(w, "mic_blanked");  jsonw_u32(w, r->mic_blanked);
    /* 0.12.0 (protocol 8, section 13.2): the club flashes. flash_us and frame_flash_us have the ball flashes only. */
    jsonw_key(w, "club_flash_us");
    put_times(w, r->club_flash_us, r->n_club);
    jsonw_key(w, "club_flash_error");
    if (r->club_flash_error != NULL) jsonw_str_cap(w, r->club_flash_error, LINK_REASON_MAX); else jsonw_null(w);
    const char *start = shot_ball_start_name(r->ball_start);
    jsonw_key(w, "ball_start");
    if (start != NULL) jsonw_str(w, start); else jsonw_null(w);
    /* 0.13.0 (protocol 9, section 14.2): the club speed from the radar and the predicted time of the impact. */
    jsonw_key(w, "club_speed_mps");
    if (r->club_speed_mps > 0.0f) jsonw_fixed2(w, r->club_speed_mps); else jsonw_null(w);
    jsonw_key(w, "impact_pred_us"); jsonw_time(w, r->impact_pred_us);
    /* 0.14.0 (protocol 10, section 15.3): only in a shot with club_auto 2. With no value, the field is absent. The count is
     * present, also with the value 0, if the curve gave a predicted impact: without one, there is no window. */
    if (r->curve && r->club_pass_us != INT64_MIN) {
        jsonw_key(w, "club_pass_us"); jsonw_i64(w, r->club_pass_us);
    }
    if (r->curve && r->impact_pred_us != INT64_MIN) {
        jsonw_key(w, "mic_early_ignored"); jsonw_u32(w, r->mic_early);
    }
    /* 0.16.0 (section 17.3): only with the value true: the swing is possibly faster than the table of the curve. */
    if (r->curve && r->club_pass_us != INT64_MIN && r->club_fast) {
        jsonw_key(w, "club_fast"); jsonw_bool(w, true);
    }
}

void linkf_radar(jsonw_t *w, const char *type, const char *id_key, uint32_t id, uint32_t seq, uint32_t of,
                 int64_t first_us, const int32_t *q, const int32_t *i, uint32_t n)
{
    jsonw_key(w, "t");        jsonw_str(w, type);
    jsonw_key(w, id_key);     jsonw_u32(w, id);
    jsonw_key(w, "seq");      jsonw_u32(w, seq);
    jsonw_key(w, "of");       jsonw_u32(w, of);
    jsonw_key(w, "fs");       jsonw_u32(w, RADAR_FS_HZ);
    jsonw_key(w, "first_us"); jsonw_i64(w, first_us);
    jsonw_key(w, "n");        jsonw_u32(w, n);
    jsonw_key(w, "fmt");      jsonw_str(w, "s24le_b64");
    jsonw_key(w, "q");        jsonw_s24_b64(w, q, n);
    jsonw_key(w, "i");        jsonw_s24_b64(w, i, n);
}

void linkf_det(jsonw_t *w, const char *type, const char *id_key, uint32_t id, uint32_t seq, uint32_t of,
               int64_t first_us, const float *v, uint32_t n)
{
    if (n > LINK_DET_CHUNK) {
        n = LINK_DET_CHUNK;
    }
    jsonw_key(w, "t");        jsonw_str(w, type);
    jsonw_key(w, id_key);     jsonw_u32(w, id);
    jsonw_key(w, "seq");      jsonw_u32(w, seq);
    jsonw_key(w, "of");       jsonw_u32(w, of);
    jsonw_key(w, "first_us"); jsonw_i64(w, first_us);
    jsonw_key(w, "v");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < n; k++) jsonw_det(w, v[k]);
    jsonw_end_arr(w);
}

void linkf_shot_end(jsonw_t *w, uint32_t id, uint32_t chunks, uint32_t det_chunks)
{
    jsonw_key(w, "t");          jsonw_str(w, "shot_end");
    jsonw_key(w, "id");         jsonw_u32(w, id);
    jsonw_key(w, "chunks");     jsonw_u32(w, chunks);
    jsonw_key(w, "det_chunks"); jsonw_u32(w, det_chunks);
}

void linkf_dump(jsonw_t *w, const link_dump_info_t *d)
{
    jsonw_key(w, "t");       jsonw_str(w, "dump");
    jsonw_key(w, "dump");    jsonw_u32(w, d->dump);
    jsonw_key(w, "req");
    if (d->req != 0) jsonw_u32(w, d->req); else jsonw_null(w);
    jsonw_key(w, "cmd_us");  jsonw_i64(w, d->cmd_us);
    jsonw_key(w, "from_us"); jsonw_i64(w, d->from_us);
    jsonw_key(w, "to_us");   jsonw_i64(w, d->to_us);
    jsonw_key(w, "state");   jsonw_str_cap(w, d->state, LIT("lockout"));
    jsonw_key(w, "radar");
    jsonw_begin_obj(w);
    jsonw_key(w, "fs");       jsonw_u32(w, RADAR_FS_HZ);
    jsonw_key(w, "first_us"); jsonw_time(w, d->radar_first_us);
    jsonw_key(w, "n");        jsonw_u32(w, d->radar_n);
    jsonw_key(w, "missing");  jsonw_u32(w, d->radar_missing);
    jsonw_key(w, "chunks");   jsonw_u32(w, d->radar_chunks);
    jsonw_end_obj(w);
    jsonw_key(w, "det");
    jsonw_begin_obj(w);
    jsonw_key(w, "block_us"); jsonw_u32(w, RADAR_BLOCK_US);
    jsonw_key(w, "first_us"); jsonw_time(w, d->det_first_us);
    jsonw_key(w, "n");        jsonw_u32(w, d->det_n);
    jsonw_key(w, "chunks");   jsonw_u32(w, d->det_chunks);
    jsonw_end_obj(w);
    jsonw_key(w, "mic_us");
    jsonw_begin_arr(w);
    uint32_t nm = d->n_mic < DUMP_MIC_MAX ? d->n_mic : DUMP_MIC_MAX;
    for (uint32_t k = 0; k < nm; k++) jsonw_i64(w, d->mic_us[k]);
    jsonw_end_arr(w);
    /* 0.6.0 (protocol 4, section 9): the blanked marks. The two lists come from one ring of 64, so together they
     * have at most DUMP_MIC_MAX entries; the cap keeps the line bound also for wrong input (the newest are kept). */
    jsonw_key(w, "mic_blank_us");
    jsonw_begin_arr(w);
    uint32_t cap = DUMP_MIC_MAX - nm;
    uint32_t nb = d->n_mic_blank < DUMP_MIC_MAX ? d->n_mic_blank : DUMP_MIC_MAX;
    for (uint32_t k = nb > cap ? nb - cap : 0; k < nb; k++) jsonw_i64(w, d->mic_blank_us[k]);
    jsonw_end_arr(w);
    jsonw_key(w, "ignored");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < d->n_ignored && k < DUMP_IGNORED_MAX; k++) {
        jsonw_begin_obj(w);
        jsonw_key(w, "us");  jsonw_i64(w, d->ignored_us[k]);
        jsonw_key(w, "src"); jsonw_str(w, d->ignored_src[k] == LINK_SRC_MIC ? "mic" : "radar");
        jsonw_end_obj(w);
    }
    jsonw_end_arr(w);
    jsonw_key(w, "shots");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < d->n_shots && k < DUMP_SHOTS_MAX; k++) jsonw_u32(w, d->shots[k]);
    jsonw_end_arr(w);
    jsonw_key(w, "settings");
    settings_json(w, &d->settings);
}

void linkf_dump_gated(jsonw_t *w, const int64_t *us, const uint32_t *src, uint32_t n)
{
    if (n > DUMP_GATED_MAX) {
        n = DUMP_GATED_MAX;
    }
    jsonw_key(w, "t"); jsonw_str(w, "dump_gated");
    jsonw_key(w, "gated");
    jsonw_begin_arr(w);
    for (uint32_t k = 0; k < n; k++) {
        jsonw_begin_arr(w);
        jsonw_i64(w, us[k]);
        jsonw_str(w, link_src_name(src[k]));
        jsonw_end_arr(w);
    }
    jsonw_end_arr(w);
}

void linkf_dump_end(jsonw_t *w, uint32_t dump, bool complete, const char *reason, uint32_t radar_chunks,
                    uint32_t det_chunks, uint32_t send_ms)
{
    jsonw_key(w, "t");            jsonw_str(w, "dump_end");
    jsonw_key(w, "dump");         jsonw_u32(w, dump);
    jsonw_key(w, "complete");     jsonw_bool(w, complete);
    jsonw_key(w, "reason");
    if (reason != NULL) jsonw_str_cap(w, reason, LINK_REASON_MAX); else jsonw_null(w);
    jsonw_key(w, "radar_chunks"); jsonw_u32(w, radar_chunks);
    jsonw_key(w, "det_chunks");   jsonw_u32(w, det_chunks);
    jsonw_key(w, "send_ms");      jsonw_u32(w, send_ms);
}

void linkf_watch_start(jsonw_t *w, int64_t start_us, uint32_t period_us, uint32_t flash_div, uint32_t width_us)
{
    jsonw_key(w, "t");         jsonw_str(w, "watch");
    jsonw_key(w, "ev");        jsonw_str(w, "start");
    jsonw_key(w, "start_us");  jsonw_i64(w, start_us);
    jsonw_key(w, "period_us"); jsonw_u32(w, period_us);
    jsonw_key(w, "flash_div"); jsonw_u32(w, flash_div);
    jsonw_key(w, "width_us");  jsonw_u32(w, width_us);
}

static void watch_counts(jsonw_t *w, const link_watch_counts_t *c)
{
    jsonw_key(w, "frames");     jsonw_u32(w, c->frames);
    jsonw_key(w, "flashes");    jsonw_u32(w, c->flashes);
    jsonw_key(w, "no_shutter"); jsonw_u32(w, c->no_shutter);
    jsonw_key(w, "late");       jsonw_u32(w, c->late);   /* contract section 7 */
    jsonw_key(w, "gated");      jsonw_u32(w, c->gated);
}

void linkf_watch_tick(jsonw_t *w, const link_watch_counts_t *c)
{
    jsonw_key(w, "t");  jsonw_str(w, "watch");
    jsonw_key(w, "ev"); jsonw_str(w, "tick");
    watch_counts(w, c);
}

void linkf_watch_stop(jsonw_t *w, const link_watch_counts_t *c, const char *why)
{
    jsonw_key(w, "t");   jsonw_str(w, "watch");
    jsonw_key(w, "ev");  jsonw_str(w, "stop");
    watch_counts(w, c);
    jsonw_key(w, "why"); jsonw_str_cap(w, why, LINK_WATCH_WHY_MAX);
}

/* The object "flash" of the 'cal' start record (the 'calframe' record has one more field). */
static void put_cal_flash(jsonw_t *w, uint32_t count, uint32_t width_us, uint32_t period_us)
{
    jsonw_key(w, "count");     jsonw_u32(w, count);
    jsonw_key(w, "width_us");  jsonw_u32(w, width_us);
    jsonw_key(w, "period_us"); jsonw_u32(w, period_us);
}

void linkf_cal_start(jsonw_t *w, uint32_t cal, uint32_t frames, int64_t start_us, uint32_t count, uint32_t width_us,
                     uint32_t period_us, uint32_t used)
{
    jsonw_key(w, "t");         jsonw_str(w, "cal");
    jsonw_key(w, "ev");        jsonw_str(w, "start");
    jsonw_key(w, "cal");       jsonw_u32(w, cal);
    jsonw_key(w, "frames");    jsonw_u32(w, frames);
    jsonw_key(w, "start_us");  jsonw_i64(w, start_us);
    jsonw_key(w, "period_us"); jsonw_u32(w, CAL_FRAME_PERIOD_US);
    jsonw_key(w, "flash");
    jsonw_begin_obj(w);
    put_cal_flash(w, count, width_us, period_us);
    jsonw_end_obj(w);
    jsonw_key(w, "used");      jsonw_u32(w, used);
    jsonw_key(w, "max");       jsonw_u32(w, STROBE_CAL_WINDOW_MAX);
    jsonw_key(w, "window_s");  jsonw_u32(w, STROBE_CAL_WINDOW_US / 1000000);
}

void linkf_cal_end(jsonw_t *w, uint32_t cal, uint32_t frames, uint32_t flashes, bool complete, const char *reason)
{
    jsonw_key(w, "t");        jsonw_str(w, "cal");
    jsonw_key(w, "ev");       jsonw_str(w, "end");
    jsonw_key(w, "cal");      jsonw_u32(w, cal);
    jsonw_key(w, "frames");   jsonw_u32(w, frames);
    jsonw_key(w, "flashes");  jsonw_u32(w, flashes);
    jsonw_key(w, "complete"); jsonw_bool(w, complete);
    jsonw_key(w, "reason");
    /* The reason can be the message of a fault, as in the 'state' idle record: the same limit. */
    if (reason != NULL) jsonw_str_cap(w, reason, LINK_TEXT_MAX); else jsonw_null(w);
}

void linkf_calframe(jsonw_t *w, uint32_t cal, uint32_t frame, uint32_t of, const shot_record_t *r)
{
    jsonw_key(w, "t");         jsonw_str(w, "calframe");
    jsonw_key(w, "cal");       jsonw_u32(w, cal);
    jsonw_key(w, "frame");     jsonw_u32(w, frame);
    jsonw_key(w, "of");        jsonw_u32(w, of);
    jsonw_key(w, "camera_us"); jsonw_time(w, r->t_camera_us);
    put_shutter(w, "shutter_a", &r->shutter[0]);
    put_shutter(w, "shutter_b", &r->shutter[1]);
    jsonw_key(w, "flash_us");
    put_flash_list(w, r);
    jsonw_key(w, "flash_error");
    if (r->flash_error != NULL) jsonw_str_cap(w, r->flash_error, LINK_REASON_MAX); else jsonw_null(w);
    jsonw_key(w, "flash");
    jsonw_begin_obj(w);
    put_cal_flash(w, r->set.flash_count, r->set.flash_width_us, r->set.flash_period_us);
    jsonw_key(w, "delay_us");  jsonw_u32(w, r->set.flash_delay_us);
    jsonw_end_obj(w);
    jsonw_key(w, "camera_sync"); jsonw_str(w, r->set.camera_sync == CAMERA_SYNC_DELAY ? "delay" : "strobe");
    jsonw_key(w, "flags");
    jsonw_begin_obj(w);
    put_in_exposure(w, r);
    jsonw_key(w, "shutter_timeout");     jsonw_bool(w, r->shutter_timeout);
    jsonw_key(w, "shutter_a_seen");      jsonw_bool(w, r->shutter[0].open_us != INT64_MIN);
    jsonw_key(w, "shutter_b_seen");      jsonw_bool(w, r->shutter[1].open_us != INT64_MIN);
    jsonw_end_obj(w);
    jsonw_key(w, "bank_mv");
    if (r->bank_mv >= 0) jsonw_i64(w, r->bank_mv); else jsonw_null(w);
    jsonw_key(w, "bank_t_us"); jsonw_time(w, r->bank_t_us);
}
