/*
 * FlopShot firmware: host unit tests of the pure code (no ESP-IDF). Run with run_host_tests.sh.
 * argv[1]: a file for the worst-case record lines (run_host_tests.sh checks them as JSON).
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "strobe_logic.h"
#include "jsonw.h"
#include "evring.h"
#include "cmdreq.h"
#include "link_fmt.h"
#include "settings.h"
#include "radar_dsp.h"
#include "radar_ring.h"

static int s_fail;
static int s_pass;
static FILE *s_lines;

#define CHECK(c) do { if (c) { s_pass++; } else { s_fail++; \
    printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
#define CHECK_STR(a, b) do { const char *a_ = (a), *b_ = (b); if (strcmp(a_, b_) == 0) { s_pass++; } else { \
    s_fail++; printf("FAIL %s:%d: \"%s\" != \"%s\"\n", __FILE__, __LINE__, a_, b_); } } while (0)

#define T_MIN_PLUS  (INT64_MIN + 1)   /* the longest time text: 20 characters */
static char s_buf[LINK_LINE_MAX + 64];

/* ---------------------------------------------------------------------------------------------------------- */
/* Arm extension (controller-link.md section 7.4)                                                              */

static void test_ready_decide(void)
{
    const char *why;
    /* IDLE */
    CHECK(strobe_ready_decide(true, STROBE_MODE_NONE, STROBE_READY_NORMAL, &why) == STROBE_READY_DO_ARM && !why);
    CHECK(strobe_ready_decide(true, STROBE_MODE_NONE, STROBE_READY_BENCH, &why) == STROBE_READY_DO_ARM && !why);
    CHECK(strobe_ready_decide(true, STROBE_MODE_NONE, STROBE_READY_AUTO, &why) == STROBE_READY_DO_REFUSE && why);
    /* the mode of an old session has no effect in IDLE */
    CHECK(strobe_ready_decide(true, STROBE_MODE_BENCH, STROBE_READY_NORMAL, &why) == STROBE_READY_DO_ARM);
    CHECK(strobe_ready_decide(true, STROBE_MODE_NORMAL, STROBE_READY_AUTO, &why) == STROBE_READY_DO_REFUSE);
    /* normal arm (READY, shot, lock-out) */
    CHECK(strobe_ready_decide(false, STROBE_MODE_NORMAL, STROBE_READY_NORMAL, &why) == STROBE_READY_DO_EXTEND);
    CHECK(strobe_ready_decide(false, STROBE_MODE_NORMAL, STROBE_READY_AUTO, &why) == STROBE_READY_DO_EXTEND);
    CHECK(strobe_ready_decide(false, STROBE_MODE_NORMAL, STROBE_READY_BENCH, &why) == STROBE_READY_DO_REFUSE &&
          strstr(why, "mode cannot change"));
    /* bench arm: every form refused */
    CHECK(strobe_ready_decide(false, STROBE_MODE_BENCH, STROBE_READY_NORMAL, &why) == STROBE_READY_DO_REFUSE &&
          strstr(why, "bench arm cannot be extended"));
    CHECK(strobe_ready_decide(false, STROBE_MODE_BENCH, STROBE_READY_AUTO, &why) == STROBE_READY_DO_REFUSE);
    CHECK(strobe_ready_decide(false, STROBE_MODE_BENCH, STROBE_READY_BENCH, &why) == STROBE_READY_DO_REFUSE &&
          strstr(why, "bench arm cannot be extended"));
    /* unknown session mode while not idle */
    CHECK(strobe_ready_decide(false, STROBE_MODE_NONE, STROBE_READY_NORMAL, &why) == STROBE_READY_DO_REFUSE);
}

static void test_check_extend(void)
{
    const int64_t S = 1000000;
    int64_t start = 100 * S;
    /* user extension */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 300, start + 10 * S, start, 3600) == NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 600, start, start, 0) == NULL);   /* limit 0: user ok */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 601, start, start, 3600) != NULL); /* R5: 600 s max */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 0, start, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 601, start, start, 3600) != NULL);
    /* Automatic extension: never later than last user extension + auto_limit_s. */
    CHECK(strobe_extend_deadline_us(true, 300, start + 3500 * S, start, 3600) == start + 3800 * S);
    CHECK(strobe_extend_deadline_us(false, 300, start + 10 * S, start, 3600) == start + 310 * S);
    CHECK(strobe_extend_deadline_us(false, 300, start + 3500 * S, start, 3600) == start + 3600 * S);
    CHECK(strobe_extend_deadline_us(false, 600, start + 3600 * S, start, 3600) == start + 3600 * S);
    CHECK(strobe_extend_deadline_us(false, 300, start + 100 * S, start + 50 * S, 120) == start + 170 * S);
    /* never from a disarmed strobe, never in bench arm, never in an unknown mode */
    CHECK(strobe_check_extend(false, STROBE_MODE_NORMAL, true, 300, start, start, 3600) != NULL);
    CHECK(strobe_check_extend(false, STROBE_MODE_NORMAL, false, 300, start, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_BENCH, true, 300, start, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_BENCH, false, 300, start, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NONE, true, 300, start, start, 3600) != NULL);
    /* automatic extension: permitted while 1 s or more remains to auto_limit_s after the last user extension
     * (review F6: at the limit itself it would give 0 s) */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 3599 * S, start, 3600) == NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 3599 * S + 1, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 3600 * S, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 3600 * S + 1, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 9 * S, start, 10) == NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 10 * S, start, 10) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 11 * S, start, 10) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start, start, 1) == NULL);   /* 1 s left */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start + 1, start, 1) != NULL);
    /* the user extension has no such limit */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 300, start + 3600 * S, start, 3600) == NULL);
    /* every accepted automatic extension gives 1 s or more, and the 'seconds' value is never less than the
     * real arm time (rounded up) */
    for (int64_t now = start + 3590 * S; now <= start + 3601 * S; now += S / 4) {
        if (strobe_check_extend(true, STROBE_MODE_NORMAL, false, 30, now, start, 3600) == NULL) {
            int64_t left = strobe_extend_deadline_us(false, 30, now, start, 3600) - now;
            uint32_t g = strobe_granted_s(left);
            CHECK(left >= S && g >= 1 && (int64_t)g * S >= left && (int64_t)g * S - left < S);
        }
    }
    CHECK(strobe_granted_s(0) == 0);
    CHECK(strobe_granted_s(-5) == 0);
    CHECK(strobe_granted_s(1) == 1);
    CHECK(strobe_granted_s(S) == 1);
    CHECK(strobe_granted_s(S + 1) == 2);
    CHECK(strobe_granted_s(300 * S) == 300);
    CHECK(strobe_granted_s(600 * S) == 600);
    /* 0 disables the automatic extension; above 3600 s is refused */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start, start, 0) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start, start, 3601) != NULL);
    /* a time before the last user extension is refused (clock error) */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, false, 300, start - 1, start, 3600) != NULL);
    /* the version 1 checks are unchanged */
    CHECK(strobe_check_arm_time(600) == NULL && strobe_check_arm_time(601) != NULL);
    CHECK(strobe_check_sequence(3, 12, 1500) == NULL);
    CHECK(strobe_check_sequence(2, 12, 411) != NULL);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* JSON writer                                                                                                 */

static const char *one(void (*fn)(jsonw_t *, float), float v)
{
    static char b[64];
    jsonw_t w;
    jsonw_init(&w, b, sizeof(b));
    fn(&w, v);
    return b;
}

static void test_jsonw(void)
{
    CHECK(jsonw_det_centi(0.0f) == 0);
    CHECK(jsonw_det_centi(0.004f) == 0);
    CHECK(jsonw_det_centi(0.006f) == 1);
    CHECK(jsonw_det_centi(0.91f) == 91);
    CHECK(jsonw_det_centi(2213.5f) == 221350);
    CHECK(jsonw_det_centi(9999.99f) == 999999);
    CHECK(jsonw_det_centi(9999.996f) == 999999);
    CHECK(jsonw_det_centi(10000.0f) == 999999);
    CHECK(jsonw_det_centi(1e30f) == 999999);
    CHECK(jsonw_det_centi(INFINITY) == 999999);
    CHECK(jsonw_det_centi(NAN) == 0);
    CHECK(jsonw_det_centi(-5.0f) == 0);
    CHECK_STR(one(jsonw_det, 0.0f), "0.0");
    CHECK_STR(one(jsonw_det, 0.91f), "0.91");
    CHECK_STR(one(jsonw_det, 2213.5f), "2213.5");
    CHECK_STR(one(jsonw_det, 1.0f), "1.0");
    CHECK_STR(one(jsonw_det, 1.05f), "1.05");
    CHECK_STR(one(jsonw_det, 123456.0f), "9999.99");
    CHECK(strlen(one(jsonw_det, 123456.0f)) == JSONW_DET_MAX_CHARS);
    CHECK_STR(one(jsonw_fixed2, 6.0f), "6.0");
    CHECK_STR(one(jsonw_fixed2, 1.5f), "1.5");
    CHECK_STR(one(jsonw_fixed2, 1000.0f), "1000.0");
    CHECK_STR(one(jsonw_fixed2, 12.25f), "12.25");

    jsonw_t w;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_str_cap(&w, "ab\"cd", 4);   /* a, b, \" = 4 characters: the 'c' does not fit */
    CHECK_STR(s_buf, "\"ab\\\"\"");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_str_cap(&w, "x\ny", 6);     /* 'x' + \u000a = 7 > 6 */
    CHECK_STR(s_buf, "\"x\"");
    jsonw_init(&w, s_buf, 8);         /* overflow is reported, never a cut line */
    jsonw_str(&w, "0123456789");
    CHECK(w.overflow);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Event ring                                                                                                  */

static void test_evring(void)
{
    evring_t r;
    memset(&r, 0, sizeof(r));
    int64_t t[EVRING_N];
    uint32_t tag[EVRING_N];
    CHECK(evring_window(&r, 0, 1000, t, tag, EVRING_N) == 0);
    for (uint32_t k = 0; k < 10; k++) evring_push(&r, 100 * (int64_t)k, k);
    uint32_t n = evring_window(&r, 200, 600, t, tag, EVRING_N);   /* 200, 300, 400, 500 */
    CHECK(n == 4 && t[0] == 200 && t[3] == 500 && tag[0] == 2 && tag[3] == 5);
    n = evring_window(&r, 200, 600, t, tag, 2);                     /* cap: the newest two */
    CHECK(n == 2 && t[0] == 400 && t[1] == 500);
    CHECK(evring_window(&r, 0, 0, t, tag, EVRING_N) == 0);
    /* wrap: 200 events, the ring keeps the last 64 */
    memset(&r, 0, sizeof(r));
    for (uint32_t k = 0; k < 200; k++) evring_push(&r, (int64_t)k, k);
    n = evring_window(&r, INT64_MIN, INT64_MAX, t, tag, EVRING_N);
    CHECK(n == EVRING_N && t[0] == 136 && t[63] == 199 && tag[0] == 136);
    n = evring_window(&r, 0, 150, t, NULL, EVRING_N);
    CHECK(n == 14 && t[0] == 136 && t[13] == 149);
    n = evring_window(&r, INT64_MIN, INT64_MAX, t, tag, 0);
    CHECK(n == 0);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Requests and ack text (section 7.1)                                                                         */

static void test_cmdreq(void)
{
    uint32_t req;
    const char *cmd;
    CHECK(cmdreq_parse("set flash_count 4", &req, &cmd) == CMDREQ_PERSON && req == 0 && strcmp(cmd, "set flash_count 4") == 0);
    CHECK(cmdreq_parse("@17 set flash_count 4", &req, &cmd) == CMDREQ_OK && req == 17 &&
          strcmp(cmd, "set flash_count 4") == 0);
    CHECK(cmdreq_parse("@1   clock", &req, &cmd) == CMDREQ_OK && req == 1 && strcmp(cmd, "clock") == 0);
    CHECK(cmdreq_parse("@999999 get", &req, &cmd) == CMDREQ_OK && req == 999999);
    CHECK(cmdreq_parse("@5", &req, &cmd) == CMDREQ_OK && req == 5 && cmd[0] == '\0');
    CHECK(cmdreq_parse("@0 clock", &req, &cmd) == CMDREQ_BAD);
    CHECK(cmdreq_parse("@1000000 clock", &req, &cmd) == CMDREQ_BAD);
    CHECK(cmdreq_parse("@0000001 clock", &req, &cmd) == CMDREQ_BAD);
    CHECK(cmdreq_parse("@ clock", &req, &cmd) == CMDREQ_BAD);
    CHECK(cmdreq_parse("@12clock", &req, &cmd) == CMDREQ_BAD);
    CHECK(cmdreq_parse("@-1 clock", &req, &cmd) == CMDREQ_BAD);
    CHECK(cmdreq_parse("@{\"t\":1}", &req, &cmd) == CMDREQ_BAD);

    char word[CMDREQ_WORD_MAX + 1];
    cmdreq_first_word("  ready auto 300", word);
    CHECK_STR(word, "ready");
    cmdreq_first_word("", word);
    CHECK_STR(word, "");
    cmdreq_first_word("abcdefghijklmnopqrstuvwxyz0123456789", word);
    CHECK(strlen(word) == CMDREQ_WORD_MAX);
    cmdreq_first_word("a\x01\xff", word);
    CHECK_STR(word, "a??");

    static cmdreq_text_t t;
    cmdreq_text_reset(&t);
    const char *a = "flash_count         4  \r\nThe value applies from the next shot.\n\n";
    cmdreq_text_append(&t, a, strlen(a));
    CHECK_STR(cmdreq_text_finish(&t), "flash_count         4  \nThe value applies from the next shot.");
    cmdreq_text_reset(&t);
    t.off = true;
    cmdreq_text_append(&t, "abc", 3);
    CHECK_STR(cmdreq_text_finish(&t), "");
    /* exactly 1000 characters and a trailing line feed: not cut */
    static char big[6000];
    memset(big, 'x', 1000);
    big[1000] = '\n';
    cmdreq_text_reset(&t);
    cmdreq_text_append(&t, big, 1001);
    CHECK(strlen(cmdreq_text_finish(&t)) == 1000 && !t.cut);
    /* 1001 characters: cut to 997 + "..." */
    memset(big, 'y', 1001);
    cmdreq_text_reset(&t);
    cmdreq_text_append(&t, big, 1001);
    const char *r = cmdreq_text_finish(&t);
    CHECK(strlen(r) == CMDREQ_TEXT_MAX && t.cut && strcmp(r + 997, "...") == 0);
    /* line feeds count 6 JSON characters each: the JSON limit cuts first */
    for (int k = 0; k < 6000; k++) big[k] = (k % 2) ? '\n' : 'z';
    cmdreq_text_reset(&t);
    cmdreq_text_append(&t, big, 6000);
    r = cmdreq_text_finish(&t);
    size_t json = 0;
    for (const char *p = r; *p; p++) json += cmdreq_json_chars(*p);
    CHECK(t.cut && strlen(r) <= CMDREQ_TEXT_MAX && json <= CMDREQ_TEXT_JSON_MAX);
    CHECK(strcmp(r + strlen(r) - 3, "...") == 0);
    /* a line feed that does not fit and then a word: cut, not joined */
    memset(big, 'w', 1000);
    cmdreq_text_reset(&t);
    cmdreq_text_append(&t, big, 1000);
    cmdreq_text_append(&t, "\nmore", 5);
    r = cmdreq_text_finish(&t);
    CHECK(t.cut && strlen(r) == 1000 && strcmp(r + 997, "...") == 0);
    /* control bytes and non-ASCII */
    cmdreq_text_reset(&t);
    cmdreq_text_append(&t, "a\tb\x01" "c\xe9", 6);
    CHECK_STR(cmdreq_text_finish(&t), "a b?c?");
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Settings (sections 7.3, 7.4)                                                                                */

static void test_settings(void)
{
    settings_t s;
    settings_defaults(&s);
    CHECK(s.auto_limit_s == 3600);
    CHECK(settings_check(&s) == NULL);
    CHECK(settings_apply(&s, "auto_limit_s", "0") == NULL && s.auto_limit_s == 0);
    CHECK(settings_apply(&s, "auto_limit_s", "3600") == NULL && s.auto_limit_s == 3600);
    CHECK(settings_apply(&s, "auto_limit_s", "3601") != NULL && s.auto_limit_s == 3600);
    CHECK(settings_index("auto_limit_s") >= 0 && settings_index("nothing") < 0);
    /* The JSON of the defaults is the same text as the example session (controller-link.md 7.3, 7.7). */
    settings_defaults(&s);
    jsonw_t w;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    settings_json(&w, &s);
    CHECK_STR(s_buf, "{\"flash_count\":3,\"flash_width_us\":12,\"flash_period_us\":1500,\"flash_delay_us\":200,"
                     "\"camera_sync\":\"strobe\",\"camera_delay_us\":2000,\"shutter_timeout_us\":20000,"
                     "\"shutter_open_level\":0,\"trigger_high_us\":1000,\"radar_enable\":1,\"radar_threshold\":6.0,"
                     "\"radar_blocks\":3,\"mic_enable\":1,\"mic_wait_ms\":50,\"radar_pre_ms\":50,"
                     "\"radar_post_ms\":100,\"lockout_ms\":500,\"auto_limit_s\":3600}");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    settings_ranges_json(&w);
    CHECK(strstr(s_buf, "\"flash_count\":[1,16]") != NULL);
    CHECK(strstr(s_buf, "\"camera_sync\":[\"strobe\",\"delay\"]") != NULL);
    CHECK(strstr(s_buf, "\"radar_threshold\":[1.5,1000.0]") != NULL);
    CHECK(strstr(s_buf, "\"auto_limit_s\":[0,3600]") != NULL);
    CHECK(strlen(s_buf) <= SETTINGS_RANGES_JSON_MAX);
    printf("settings ranges JSON: %zu characters (limit %u)\n", strlen(s_buf), SETTINGS_RANGES_JSON_MAX);
    /* Worst case of the settings object: every number with 10 digits. */
    memset(&s, 0xff, sizeof(s));
    jsonw_init(&w, s_buf, sizeof(s_buf));
    settings_json(&w, &s);
    CHECK(!w.overflow && strlen(s_buf) <= SETTINGS_JSON_MAX);
    printf("settings JSON worst case: %zu characters (limit %u)\n", strlen(s_buf), SETTINGS_JSON_MAX);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Chunks and detector values                                                                                  */

static void test_chunks_det(void)
{
    CHECK(link_chunks(0, LINK_RADAR_CHUNK) == 0);
    CHECK(link_chunks(7200, LINK_RADAR_CHUNK) == 16);              /* the default shot window, 150 ms */
    CHECK(link_chunks(480000, LINK_RADAR_CHUNK) == 1067);          /* a dump of 10 s (section 7.6) */
    CHECK(link_chunks(1, LINK_RADAR_CHUNK) == 1);
    CHECK(link_chunks(30, LINK_DET_CHUNK) == 1);
    CHECK(link_chunks(200, LINK_DET_CHUNK) == 1);
    CHECK(link_chunks(201, LINK_DET_CHUNK) == 2);
    CHECK(link_chunks(2000, LINK_DET_CHUNK) == 10);

    radar_det_t d;
    radar_det_reset(&d);
    CHECK(radar_det_value(&d, 5.0f) == 0.0f);                       /* no floor yet */
    CHECK(!radar_det_step(&d, 2.0f, 6.0f, 1, false));               /* the first block sets the floor */
    CHECK(fabsf(radar_det_value(&d, 12.0f) - 6.0f) < 1e-6f);
    /* The value is the one the step compares: value > threshold gives an over-block. */
    float v = radar_det_value(&d, 12.1f);
    CHECK(v > 6.0f && radar_det_step(&d, 12.1f, 6.0f, 1, false));
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Radar ring readers (sections 7.5, 7.6, 7.7)                                                                 */

#define TR_BLOCKS  64u
#define TR_MARGIN  4u
static radar_block_t s_tr[TR_BLOCKS];
static unsigned s_tr_head;
static unsigned s_tr_jump_after;   /* after this many head reads, the head jumps by s_tr_jump */
static unsigned s_tr_jump;
static unsigned s_tr_reads;

static unsigned tr_head(void *ctx)
{
    s_tr_reads++;
    if (s_tr_jump != 0 && s_tr_reads > s_tr_jump_after) {
        s_tr_head += s_tr_jump;   /* the writer moved on during the read */
        s_tr_jump = 0;
    }
    return s_tr_head;
}

/* The writer: block h with the sample numbers n_first .. n_first + 239 as the Q values, -n as the I values. */
static void tr_write(unsigned h, uint64_t n_first, int64_t t0_us)
{
    radar_block_t *b = &s_tr[h % TR_BLOCKS];
    b->n_first = n_first;
    b->t_us = t0_us + radar_sample_offset_us(n_first);
    for (int k = 0; k < RADAR_BLOCK_FRAMES; k++) {
        b->q[k] = (int32_t)(n_first + (uint64_t)k);
        b->i[k] = -(int32_t)(n_first + (uint64_t)k);
    }
    b->det = (float)h;
}

static radar_ring_t tr_ring(void)
{
    radar_ring_t r = { .blocks = s_tr, .n_blocks = TR_BLOCKS, .margin = TR_MARGIN, .head = tr_head, .ctx = NULL };
    s_tr_reads = 0;
    return r;
}

/* Fills the ring with blocks 0 .. count - 1. skip: a block number that the writer lost (its samples missing). */
static void tr_fill(unsigned count, unsigned skip)
{
    memset(s_tr, 0, sizeof(s_tr));
    unsigned h = 0;
    for (unsigned k = 0; k < count; k++) {
        if (k == skip) continue;   /* lost DMA buffer: the sample count advances, no block is written */
        tr_write(h, (uint64_t)k * RADAR_BLOCK_FRAMES, 1000000);
        h++;
    }
    s_tr_head = h;
    s_tr_jump = 0;
}

static bool tr_samples_ok(const int32_t *q, const int32_t *i, uint32_t n, int64_t n_from, unsigned skip)
{
    for (uint32_t k = 0; k < n; k++) {
        int64_t sn = n_from + k;
        bool lost = (skip != UINT32_MAX) && sn >= (int64_t)skip * RADAR_BLOCK_FRAMES &&
                    sn < (int64_t)(skip + 1) * RADAR_BLOCK_FRAMES;
        int32_t eq = lost ? 0 : (int32_t)sn, ei = lost ? 0 : -(int32_t)sn;
        if (q[k] != eq || i[k] != ei) return false;
    }
    return true;
}

static void test_ring(void)
{
    static int32_t q[TR_BLOCKS * RADAR_BLOCK_FRAMES], i[TR_BLOCKS * RADAR_BLOCK_FRAMES];
    static float det[TR_BLOCKS];
    static int64_t det_t[TR_BLOCKS];
    uint32_t n, missing, det_n;
    int64_t first_us;
    const int64_t T0 = 1000000;

    /* 30 blocks (150 ms). Window: from sample 1000 for 2400 samples (50 ms). */
    tr_fill(30, UINT32_MAX);
    radar_ring_t r = tr_ring();
    int64_t from = T0 + radar_sample_offset_us(1000) + 1;   /* +1 us: inside sample 1000 */
    int64_t to = from + 50000;
    CHECK(rring_copy_window(&r, from, to, 100000, q, i, &n, &first_us, &missing, det, det_t, TR_BLOCKS, &det_n));
    CHECK(n == 2400 && missing == 0);
    CHECK(llabs(first_us - (T0 + radar_sample_offset_us(1000))) <= 1);   /* 125/6 us per sample: 1 us rounding */
    CHECK(tr_samples_ok(q, i, n, 1000, UINT32_MAX));
    /* fully inside: blocks starting at 1200 .. 3120 (ends 3360 <= 3400): blocks 5 .. 13 */
    CHECK(det_n == 9 && det[0] == 5.0f && det[8] == 13.0f && det_t[0] == T0 + radar_sample_offset_us(1200));

    /* a lost block (block 7): its 240 samples are missing and 0; one detector value less */
    tr_fill(30, 7);
    r = tr_ring();
    CHECK(rring_copy_window(&r, from, to, 100000, q, i, &n, &first_us, &missing, det, det_t, TR_BLOCKS, &det_n));
    CHECK(n == 2400 && missing == 240 && det_n == 8);
    CHECK(tr_samples_ok(q, i, n, 1000, 7));

    /* a window before the first sample: refused for a shot */
    tr_fill(30, UINT32_MAX);
    r = tr_ring();
    CHECK(!rring_copy_window(&r, T0 - 10000, T0 + 10000, 100000, q, i, &n, &first_us, &missing, det, det_t,
                             TR_BLOCKS, &det_n) && n == 0);
    /* the writer overwrote a copied block during the copy */
    r = tr_ring();
    s_tr_jump_after = 1;
    s_tr_jump = TR_BLOCKS;
    CHECK(!rring_copy_window(&r, from, to, 100000, q, i, &n, &first_us, &missing, det, det_t, TR_BLOCKS, &det_n));
    CHECK(n == 0 && det_n == 0);
    /* empty ring */
    tr_fill(0, UINT32_MAX);
    r = tr_ring();
    CHECK(!rring_copy_window(&r, from, to, 100000, q, i, &n, &first_us, &missing, det, det_t, TR_BLOCKS, &det_n));

    /* Span (dump): 60 blocks written, ring 64. The window covers blocks 10 .. 59 and more before them. */
    tr_fill(60, 20);
    r = tr_ring();
    radar_span_t sp;
    int64_t sfrom = T0 + radar_sample_offset_us(10 * RADAR_BLOCK_FRAMES);
    int64_t sto = T0 + radar_sample_offset_us(60 * RADAR_BLOCK_FRAMES);
    CHECK(rring_span_open(&r, sfrom, sto, 1000000, &sp, det, det_t, TR_BLOCKS, &det_n));
    CHECK(sp.n == 50 * RADAR_BLOCK_FRAMES && sp.missing == RADAR_BLOCK_FRAMES && det_n == 49);
    CHECK(sp.first_us == sfrom);
    /* read it in chunks of 450 samples */
    bool all = true;
    static int32_t cq[LINK_RADAR_CHUNK], ci[LINK_RADAR_CHUNK];
    for (uint32_t off = 0; off < sp.n; off += LINK_RADAR_CHUNK) {
        uint32_t cnt = (sp.n - off < LINK_RADAR_CHUNK) ? sp.n - off : LINK_RADAR_CHUNK;
        all = all && rring_span_read(&r, &sp, off, cnt, cq, ci) &&
              tr_samples_ok(cq, ci, cnt, 10 * RADAR_BLOCK_FRAMES + (int64_t)off, 20);
    }
    CHECK(all);
    /* a window that starts before the first sample: the span starts at sample 0 */
    r = tr_ring();
    CHECK(rring_span_open(&r, T0 - 100000, T0 + 50000, 1000000, &sp, NULL, NULL, 0, &det_n));
    CHECK(sp.n_from == 0 && sp.n == 2400 && sp.first_us == T0 && det_n == 0);
    /* the writer comes too near during the dump: the next read is refused */
    r = tr_ring();
    CHECK(rring_span_open(&r, sfrom, sto, 1000000, &sp, NULL, NULL, 0, &det_n));
    CHECK(rring_span_read(&r, &sp, 0, LINK_RADAR_CHUNK, cq, ci));
    s_tr_head += TR_BLOCKS - TR_MARGIN;   /* block 10 (the cursor) is now too old */
    CHECK(!rring_span_read(&r, &sp, LINK_RADAR_CHUNK, LINK_RADAR_CHUNK, cq, ci));
    /* overwritten during the read itself */
    tr_fill(60, UINT32_MAX);
    r = tr_ring();
    CHECK(rring_span_open(&r, sfrom, sto, 1000000, &sp, NULL, NULL, 0, &det_n));
    s_tr_reads = 0;
    s_tr_jump_after = 1;
    s_tr_jump = TR_BLOCKS;
    CHECK(!rring_span_read(&r, &sp, 0, LINK_RADAR_CHUNK, cq, ci));
    /* empty ring: an empty span */
    tr_fill(0, UINT32_MAX);
    r = tr_ring();
    CHECK(rring_span_open(&r, sfrom, sto, 1000000, &sp, det, det_t, TR_BLOCKS, &det_n) && sp.n == 0 &&
          sp.first_us == INT64_MIN);
    CHECK(rring_span_read(&r, &sp, 0, 10, cq, ci) && cq[0] == 0);
    /* sample arithmetic */
    CHECK(rring_us_to_samples_floor(125) == 6 && rring_us_to_samples_floor(-1) == -1 &&
          rring_us_to_samples_floor(10000000) == 480000);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Worst-case lines of every record                                                                            */

static size_t line_check(const char *name, void (*fill)(jsonw_t *, const void *), const void *arg)
{
    jsonw_t w;
    jsonw_init(&w, s_buf, LINK_LINE_MAX - LINK_LINE_FRAME + 1);   /* "\r\n@" + object + "\r\n" < 4000 */
    jsonw_begin_obj(&w);
    fill(&w, arg);
    jsonw_end_obj(&w);
    CHECK(!w.overflow);
    size_t len = strlen(s_buf) + LINK_LINE_FRAME;
    CHECK(len < LINK_LINE_MAX);
    printf("%-22s worst line %4zu characters with CR LF (limit: less than %d)\n", name, len, LINK_LINE_MAX);
    if (s_lines != NULL && !w.overflow) fprintf(s_lines, "@%s\n", s_buf);
    return len;
}

static char s_quotes[6000];

static void fill_hello(jsonw_t *w, const void *a)   { linkf_hello(w, "0.4.0", T_MIN_PLUS, UINT32_MAX, 16); }
static void fill_ready(jsonw_t *w, const void *a)   { linkf_state_ready(w, "normal", UINT32_MAX); }
static void fill_idle(jsonw_t *w, const void *a)    { linkf_state_idle(w, s_quotes, true); }
static void fill_fault(jsonw_t *w, const void *a)   { linkf_fault(w, s_quotes); }
static void fill_ack(jsonw_t *w, const void *a)
{
    static cmdreq_text_t t;
    cmdreq_text_reset(&t);
    cmdreq_text_append(&t, s_quotes, strlen(s_quotes));
    char word[CMDREQ_WORD_MAX + 1];
    cmdreq_first_word(s_quotes, word);
    linkf_ack(w, UINT32_MAX, word, false, cmdreq_text_finish(&t));
}
static void fill_ack_get(jsonw_t *w, const void *a)
{
    char word[CMDREQ_WORD_MAX + 1];
    cmdreq_first_word(s_quotes, word);
    linkf_ack(w, UINT32_MAX, word, true, "");
    settings_t s;
    memset(&s, 0xff, sizeof(s));
    jsonw_key(w, "settings");
    settings_json(w, &s);
    jsonw_key(w, "ranges");
    settings_ranges_json(w);
}
static void fill_shot(jsonw_t *w, const void *a) { linkf_shot(w, (const shot_record_t *)a, UINT32_MAX, UINT32_MAX); }
static void fill_radar(jsonw_t *w, const void *a)
{
    static int32_t q[LINK_RADAR_CHUNK];
    linkf_radar(w, "dump_radar", "dump", UINT32_MAX, UINT32_MAX, UINT32_MAX, T_MIN_PLUS, q, q, LINK_RADAR_CHUNK);
}
static void fill_det(jsonw_t *w, const void *a)
{
    static float v[LINK_DET_CHUNK];
    for (int k = 0; k < LINK_DET_CHUNK; k++) v[k] = 1e9f;
    linkf_det(w, "shot_det", "id", UINT32_MAX, UINT32_MAX, UINT32_MAX, T_MIN_PLUS, v, LINK_DET_CHUNK);
}
static void fill_dump_det(jsonw_t *w, const void *a)
{
    static float v[LINK_DET_CHUNK];
    for (int k = 0; k < LINK_DET_CHUNK; k++) v[k] = 1e9f;
    linkf_det(w, "dump_det", "dump", UINT32_MAX, UINT32_MAX, UINT32_MAX, T_MIN_PLUS, v, LINK_DET_CHUNK + 50);
}
static void fill_shot_end(jsonw_t *w, const void *a) { linkf_shot_end(w, UINT32_MAX, UINT32_MAX, UINT32_MAX); }
static void fill_dump(jsonw_t *w, const void *a) { linkf_dump(w, (const link_dump_info_t *)a); }
static void fill_dump_end(jsonw_t *w, const void *a)
{
    linkf_dump_end(w, UINT32_MAX, false, s_quotes, UINT32_MAX, UINT32_MAX, UINT32_MAX);
}

static void test_lines(void)
{
    for (size_t k = 0; k < sizeof(s_quotes) - 1; k++) s_quotes[k] = (k % 3 == 2) ? '\n' : '"';
    s_quotes[sizeof(s_quotes) - 1] = '\0';

    line_check("hello", fill_hello, NULL);
    line_check("state ready", fill_ready, NULL);
    line_check("state idle", fill_idle, NULL);
    line_check("fault", fill_fault, NULL);
    line_check("ack (text)", fill_ack, NULL);
    line_check("ack (get)", fill_ack_get, NULL);

    static shot_record_t r;
    memset(&r, 0, sizeof(r));
    r.id = UINT32_MAX;
    r.trigger = TRIG_MANUAL;
    r.t_trigger_us = r.t_radar_us = r.t_mic_us = r.t_camera_us = T_MIN_PLUS;
    for (int c = 0; c < 2; c++) {
        r.shutter[c].n_kept = SHOT_EDGES_MAX;
        r.shutter[c].n_total = UINT32_MAX;
        r.shutter[c].open_us = r.shutter[c].close_us = T_MIN_PLUS;
        for (unsigned k = 0; k < SHOT_EDGES_MAX; k++) {
            r.shutter[c].edge[k].t_us = T_MIN_PLUS;
            r.shutter[c].edge[k].level = 1;
        }
    }
    memset(&r.set, 0xff, sizeof(r.set));
    r.n_flash = STROBE_COUNT_MAX;
    for (unsigned k = 0; k < STROBE_COUNT_MAX; k++) r.flash_us[k] = T_MIN_PLUS;
    r.flash_error = s_quotes;
    r.bank_mv = 2147483647;
    r.bank_t_us = T_MIN_PLUS;
    r.ignored_triggers = UINT32_MAX;
    r.radar_ok = true;
    r.radar_first_us = T_MIN_PLUS;
    r.radar_n = r.radar_missing = UINT32_MAX;
    size_t shot_len = line_check("shot", fill_shot, &r);
    CHECK(shot_len > 3000);   /* the test really fills the record */
    line_check("radar / dump_radar", fill_radar, NULL);
    line_check("shot_det", fill_det, NULL);
    line_check("dump_det (n > 200)", fill_dump_det, NULL);
    line_check("shot_end", fill_shot_end, NULL);

    static link_dump_info_t d;
    memset(&d, 0, sizeof(d));
    d.dump = d.req = UINT32_MAX;
    d.cmd_us = d.from_us = d.to_us = d.radar_first_us = d.det_first_us = T_MIN_PLUS;
    d.state = "lockout";
    d.radar_n = d.radar_missing = d.radar_chunks = d.det_n = d.det_chunks = UINT32_MAX;
    d.n_mic = DUMP_MIC_MAX;
    d.n_ignored = DUMP_IGNORED_MAX;
    d.n_shots = DUMP_SHOTS_MAX;
    for (unsigned k = 0; k < DUMP_MIC_MAX; k++) d.mic_us[k] = T_MIN_PLUS;
    for (unsigned k = 0; k < DUMP_IGNORED_MAX; k++) { d.ignored_us[k] = T_MIN_PLUS; d.ignored_src[k] = LINK_SRC_RADAR; }
    for (unsigned k = 0; k < DUMP_SHOTS_MAX; k++) d.shots[k] = UINT32_MAX;
    memset(&d.settings, 0xff, sizeof(d.settings));
    line_check("dump", fill_dump, &d);
    line_check("dump_end", fill_dump_end, NULL);

    /* A realistic shot record (the example session) has the version 1 fields and the new fields. */
    memset(&r, 0, sizeof(r));
    settings_defaults(&r.set);
    r.id = 1;
    r.trigger = TRIG_RADAR;
    r.t_trigger_us = r.t_radar_us = 41203311;
    r.t_mic_us = 41209731;
    r.t_camera_us = 41203342;
    r.shutter[0].open_us = r.shutter[0].close_us = r.shutter[1].open_us = r.shutter[1].close_us = INT64_MIN;
    r.n_flash = 3;
    r.flash_us[0] = 41205431; r.flash_us[1] = 41206931; r.flash_us[2] = 41208431;
    r.bank_mv = -1;
    r.bank_t_us = INT64_MIN;
    r.radar_ok = true;
    r.radar_first_us = 41153311;
    r.radar_n = 7200;
    jsonw_t w;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_shot(&w, &r, 16, 1);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "\"radar\":{\"fs\":48000,\"first_us\":41153311,\"n\":7200,\"missing\":0,\"chunks\":16,"
                        "\"det_chunks\":1}") != NULL);
    CHECK(strstr(s_buf, "\"camera_trigger_us\":[41203342],\"frame_flash_us\":[[41205431,41206931,41208431]]}") != NULL);
    CHECK(strstr(s_buf, "\"settings\":{\"flash_count\":3,") != NULL);
    if (s_lines != NULL) fprintf(s_lines, "@%s\n", s_buf);
    /* No flash: frame_flash_us has one empty list. */
    r.n_flash = 0;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_shot(&w, &r, 16, 1);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "\"frame_flash_us\":[[]]") != NULL);
    /* A dump without a request number has req null; a window without data has null times. */
    memset(&d, 0, sizeof(d));
    d.dump = 1;
    d.state = "idle";
    d.radar_first_us = d.det_first_us = INT64_MIN;
    settings_defaults(&d.settings);
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_dump(&w, &d);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "\"req\":null") != NULL && strstr(s_buf, "\"first_us\":null") != NULL);
    if (s_lines != NULL) fprintf(s_lines, "@%s\n", s_buf);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Console escape sequences (review F7)                                                                        */

/* Feeds in through the filter and returns the bytes that the console keeps. */
static const char *esc_keep(const char *in, size_t n)
{
    static char out[64];
    cmdreq_esc_t e = { 0 };
    size_t k = 0;
    for (size_t i = 0; i < n && k + 1 < sizeof(out); i++) {
        if (!cmdreq_esc_skip(&e, in[i])) out[k++] = in[i];
    }
    out[k] = '\0';
    return out;
}
#define ESC_KEEP(s) esc_keep((s), sizeof(s) - 1)

static void test_esc(void)
{
    CHECK_STR(ESC_KEEP("status\r"), "status\r");
    CHECK_STR(ESC_KEEP("sta\x1b[Atus"), "status");            /* arrow up */
    CHECK_STR(ESC_KEEP("\x1b[A\x1b[B\x1b[C\x1b[Dready"), "ready"); /* all four arrows */
    CHECK_STR(ESC_KEEP("a\x1b[1;5Cb"), "ab");                  /* Ctrl+arrow: parameters */
    CHECK_STR(ESC_KEEP("a\x1b[3~b"), "ab");                    /* Delete key */
    CHECK_STR(ESC_KEEP("a\x1bOAb"), "ab");                     /* SS3 arrow (application mode) */
    CHECK_STR(ESC_KEEP("a\x1bxb"), "ab");                      /* Alt+x */
    CHECK_STR(ESC_KEEP("a\x1b\x1b[Ab"), "ab");                 /* ESC ESC [ A */
    CHECK_STR(ESC_KEEP("stop\x1b[\r"), "stop\r");             /* CR ends a cut sequence and stays */
    CHECK_STR(ESC_KEEP("a\x1b\r"), "a\r");
    CHECK_STR(ESC_KEEP("a\x1b[1\x03"), "a\x03");               /* Ctrl-C stays */
    CHECK_STR(ESC_KEEP("[A@1 clock"), "[A@1 clock");          /* no ESC: nothing skipped */
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Link write policy (review F1)                                                                               */

static void test_link_policy(void)
{
    /* A normal line waits for space only if the last line went out. */
    CHECK(link_write_limit_ms(false, 200) == 200);
    CHECK(link_write_limit_ms(true, 200) == 0);
    /* Normal lines: set on a dropped line, clear on a sent line. */
    CHECK(link_stalled_after(false, false, false) == true);
    CHECK(link_stalled_after(true, false, false) == true);
    CHECK(link_stalled_after(true, false, true) == false);
    CHECK(link_stalled_after(false, false, true) == false);
    /* Dump lines never set it: after a slow dump line (or dump_end) the next fault or state record still waits
     * LINK_WRITE_MS for space. A dump line that went out clears it (the computer reads again). */
    CHECK(link_stalled_after(false, true, false) == false);
    CHECK(link_stalled_after(true, true, false) == true);
    CHECK(link_stalled_after(true, true, true) == false);
    CHECK(link_stalled_after(false, true, true) == false);
    /* A stalled dump, then its stalled dump_end: the next normal record waits its full limit. */
    bool st = false;
    st = link_stalled_after(st, true, false);
    st = link_stalled_after(st, true, false);
    CHECK(link_write_limit_ms(st, 200) == 200);
}

int main(int argc, char **argv)
{
    s_lines = (argc > 1) ? fopen(argv[1], "w") : NULL;
    test_ready_decide();
    test_check_extend();
    test_jsonw();
    test_evring();
    test_cmdreq();
    test_settings();
    test_chunks_det();
    test_ring();
    test_lines();
    test_link_policy();
    test_esc();
    if (s_lines != NULL) fclose(s_lines);
    printf("%d checks passed, %d failed\n", s_pass, s_fail);
    return s_fail == 0 ? 0 : 1;
}
