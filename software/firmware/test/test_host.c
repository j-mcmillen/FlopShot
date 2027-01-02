/*
 * FlopShot firmware: host unit tests of the pure code (no ESP-IDF). Run with run_host_tests.sh.
 * argv[1]: a file for the record lines (run_host_tests.sh checks them as JSON).
 * argv[2]: "lines": run only the tests that write record lines (the contract test of the app, issue #429).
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
#include "radar_detector.h"
#include "radar_det_v1.h"
#include "radar_run.h"
#define RCT_ATTR
#include "radar_curve_table.h"
#include "watch_logic.h"
#include "blank_logic.h"
#include "cal_logic.h"
#include "shot_logic.h"
#include "club_logic.h"
#include "radar_speed.h"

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

/* 0.7.0 (issue #50): the arguments of 'ready' (cmd_ready() in shot.c reads them only with this function). */
#define READY_ARGS_MAX  5   /* the command word, 3 arguments and the NULL at the end */

static int ready_args(const char *const *args, char **argv)
{
    int argc = 1;
    argv[0] = "ready";
    while (argc < READY_ARGS_MAX - 1 && args[argc - 1] != NULL) {
        argv[argc] = (char *)args[argc - 1];
        argc++;
    }
    argv[argc] = NULL;
    return argc;
}

static void test_ready_parse(void)
{
    static const char MANY[] = "Too many arguments. Use: ready [seconds], ready bench [seconds], ready auto [seconds] "
                               "or ready extend [seconds].";
    static const char TIME[] = "The arm time must be a whole number of seconds from 1 to 600.";
    static const struct {
        const char *args[3];
        const char *why;            /* NULL: accepted */
        strobe_ready_kind_t kind;   /* only for an accepted line */
        uint32_t seconds;
    } lines[] = {
        /* ready [seconds] */
        { { NULL }, NULL, STROBE_READY_NORMAL, 30 },
        { { "1" }, NULL, STROBE_READY_NORMAL, 1 },
        { { "30" }, NULL, STROBE_READY_NORMAL, 30 },
        { { "030" }, NULL, STROBE_READY_NORMAL, 30 },
        { { "600" }, NULL, STROBE_READY_NORMAL, 600 },
        { { "0" }, TIME, 0, 0 },
        { { "601" }, TIME, 0, 0 },
        { { "-1" }, TIME, 0, 0 },
        { { "5.0" }, TIME, 0, 0 },
        { { "0000000005" }, TIME, 0, 0 },   /* more than 9 characters */
        { { "4294967297" }, TIME, 0, 0 },   /* 2^32 + 1 */
        { { "" }, TIME, 0, 0 },
        { { "30", "x" }, MANY, 0, 0 },
        { { "5", "extend" }, MANY, 0, 0 },
        /* ready bench [seconds] */
        { { "bench" }, NULL, STROBE_READY_BENCH, 30 },
        { { "bench", "60" }, NULL, STROBE_READY_BENCH, 60 },
        { { "bench", "0" }, TIME, 0, 0 },
        { { "bench", "601" }, TIME, 0, 0 },
        { { "bench", "extend" }, TIME, 0, 0 },
        { { "bench", "5", "x" }, MANY, 0, 0 },
        /* ready auto [seconds] */
        { { "auto" }, NULL, STROBE_READY_AUTO, 30 },
        { { "auto", "300" }, NULL, STROBE_READY_AUTO, 300 },
        { { "auto", "0" }, TIME, 0, 0 },
        { { "auto", "601" }, TIME, 0, 0 },
        { { "auto", "5", "x" }, MANY, 0, 0 },
        /* ready extend [seconds] */
        { { "extend" }, NULL, STROBE_READY_EXTEND, 30 },
        { { "extend", "1" }, NULL, STROBE_READY_EXTEND, 1 },
        { { "extend", "60" }, NULL, STROBE_READY_EXTEND, 60 },
        { { "extend", "600" }, NULL, STROBE_READY_EXTEND, 600 },
        { { "extend", "0" }, TIME, 0, 0 },
        { { "extend", "601" }, TIME, 0, 0 },
        { { "extend", "-1" }, TIME, 0, 0 },
        { { "extend", "5.0" }, TIME, 0, 0 },
        { { "extend", "x" }, TIME, 0, 0 },
        { { "extend", "" }, TIME, 0, 0 },
        { { "extend", "extend" }, TIME, 0, 0 },
        { { "extend", "30", "x" }, MANY, 0, 0 },
        { { "extend", "bench", "5" }, MANY, 0, 0 },
        /* a word that is not exactly a form is an arm time that is not a number: it never arms */
        { { "EXTEND" }, TIME, 0, 0 },
        { { "EXTEND", "5" }, MANY, 0, 0 },
        { { "exten" }, TIME, 0, 0 },
        { { "extends", "5" }, MANY, 0, 0 },
        { { "extend 30" }, TIME, 0, 0 },    /* one argument in quotes */
        { { "", "extend" }, MANY, 0, 0 },
    };
    char *argv[READY_ARGS_MAX];
    for (size_t i = 0; i < sizeof(lines) / sizeof(lines[0]); i++) {
        strobe_ready_kind_t kind = (strobe_ready_kind_t)77;
        uint32_t seconds = 12345;
        const char *why = strobe_ready_parse(ready_args(lines[i].args, argv), argv, &kind, &seconds);
        CHECK_STR(why ? why : "(NULL)", lines[i].why ? lines[i].why : "(NULL)");
        CHECK(kind != (strobe_ready_kind_t)77);   /* always written */
        CHECK(seconds >= STROBE_ARM_MIN_S && seconds <= STROBE_ARM_MAX_S);
        if (lines[i].why == NULL) {
            CHECK(kind == lines[i].kind);
            CHECK(seconds == lines[i].seconds);
        }
    }

    /* The chain from the text to the decision: a line that starts with 'ready extend' never arms. All lines of
     * 'extend' and 0 to 2 more words, in each state. */
    static const char *const words[] = { NULL, "", "0", "1", "30", "600", "601", "x", "bench", "auto", "extend" };
    const int n = sizeof(words) / sizeof(words[0]);
    const strobe_mode_t modes[4] = { STROBE_MODE_NONE, STROBE_MODE_NORMAL, STROBE_MODE_BENCH, (strobe_mode_t)77 };
    int accepted = 0;
    for (int a = 0; a < n; a++) {
        for (int b = 0; b < n; b++) {
            const char *const args[3] = { "extend", words[a], words[b] };
            strobe_ready_kind_t kind = STROBE_READY_NORMAL;
            uint32_t seconds = 0;
            if (strobe_ready_parse(ready_args(args, argv), argv, &kind, &seconds) != NULL) continue;
            accepted++;
            CHECK(kind == STROBE_READY_EXTEND);
            for (int m = 0; m < 4; m++) {
                const char *why = NULL;
                CHECK(strobe_ready_decide(true, modes[m], kind, &why) == STROBE_READY_DO_REFUSE && why != NULL);
                CHECK(strobe_ready_decide(false, modes[m], kind, &why) != STROBE_READY_DO_ARM);
            }
        }
    }
    /* 'ready extend' (11 times: the words after a NULL are not in the line), and with 1, 30 and 600 */
    CHECK(accepted == n + 3);
}

/* 0.7.0 (issue #50, controller-link.md section 10): 'ready extend' is a user extension only. It never arms. */
static void test_ready_extend(void)
{
    static const char BENCH[] = "A bench arm cannot be extended.";
    static const char UNKNOWN[] = "The arm mode of the session is not known.";
    static const char NO_START[] = "An extend-only command cannot start an arm. Use 'ready [seconds]'.";
    static const char AUTO_START[] = "An automatic extension cannot start an arm. Use 'ready [seconds]'.";
    static const char MODE[] = "The arm mode cannot change. Type 'stop' first.";
    /* the last mode is not a value of strobe_mode_t */
    const strobe_mode_t modes[4] = { STROBE_MODE_NONE, STROBE_MODE_NORMAL, STROBE_MODE_BENCH, (strobe_mode_t)77 };
    const char *why;

    /* The values of the old forms do not change: the new value is the last one. */
    CHECK(STROBE_READY_NORMAL == 0 && STROBE_READY_BENCH == 1 && STROBE_READY_AUTO == 2 && STROBE_READY_EXTEND == 3);

    /* EXTEND, all combinations: the result and the exact text, never DO_ARM. */
    static const char *const run_why[4] = { UNKNOWN, NULL, BENCH, UNKNOWN };
    for (int m = 0; m < 4; m++) {
        why = "not set";
        strobe_ready_action_t act = strobe_ready_decide(true, modes[m], STROBE_READY_EXTEND, &why);
        CHECK(act != STROBE_READY_DO_ARM);
        CHECK(act == STROBE_READY_DO_REFUSE);
        CHECK_STR(why ? why : "(NULL)", NO_START);
        why = "not set";
        act = strobe_ready_decide(false, modes[m], STROBE_READY_EXTEND, &why);
        CHECK(act != STROBE_READY_DO_ARM);
        CHECK(act == (run_why[m] == NULL ? STROBE_READY_DO_EXTEND : STROBE_READY_DO_REFUSE));
        CHECK_STR(why ? why : "(NULL)", run_why[m] ? run_why[m] : "(NULL)");
    }

    /* The old forms, all combinations: the results and the texts of firmware 0.6.1. */
    static const struct {
        strobe_ready_kind_t kind;
        strobe_ready_action_t idle;   /* IDLE: the mode has no effect */
        const char *idle_why;
        strobe_ready_action_t normal; /* a normal arm runs */
        const char *normal_why;
    } old[3] = {
        { STROBE_READY_NORMAL, STROBE_READY_DO_ARM, NULL, STROBE_READY_DO_EXTEND, NULL },
        { STROBE_READY_BENCH, STROBE_READY_DO_ARM, NULL, STROBE_READY_DO_REFUSE, MODE },
        { STROBE_READY_AUTO, STROBE_READY_DO_REFUSE, AUTO_START, STROBE_READY_DO_EXTEND, NULL },
    };
    for (int k = 0; k < 3; k++) {
        for (int m = 0; m < 4; m++) {
            why = "not set";
            CHECK(strobe_ready_decide(true, modes[m], old[k].kind, &why) == old[k].idle);
            CHECK_STR(why ? why : "(NULL)", old[k].idle_why ? old[k].idle_why : "(NULL)");
            bool normal = modes[m] == STROBE_MODE_NORMAL;
            const char *want = normal ? old[k].normal_why : modes[m] == STROBE_MODE_BENCH ? BENCH : UNKNOWN;
            why = "not set";
            CHECK(strobe_ready_decide(false, modes[m], old[k].kind, &why) ==
                  (normal ? old[k].normal : STROBE_READY_DO_REFUSE));
            CHECK_STR(why ? why : "(NULL)", want ? want : "(NULL)");
        }
    }

    /* A value that is not in the enum: refused in every state, with a reason. */
    const int bad[4] = { -1, 4, 5, 255 };
    for (int k = 0; k < 4; k++) {
        for (int m = 0; m < 4; m++) {
            for (int idle = 0; idle < 2; idle++) {
                why = NULL;
                CHECK(strobe_ready_decide(idle != 0, modes[m], (strobe_ready_kind_t)bad[k], &why) ==
                      STROBE_READY_DO_REFUSE && why != NULL);
            }
        }
    }

    /* After a fault or at the end of the arm time the sequencer is not IDLE for a short time: the decision is
     * DO_EXTEND, and the check of the strobe module refuses the user extension. */
    const int64_t S = 1000000, start = 5 * S;
    why = strobe_check_extend(false, STROBE_MODE_NORMAL, true, 300, start + S, start, 3600);
    CHECK_STR(why ? why : "(NULL)", "The strobe is not armed.");
    why = strobe_check_extend(false, STROBE_MODE_NONE, true, 300, start + S, start, 3600);
    CHECK_STR(why ? why : "(NULL)", "The strobe is not armed.");
    /* The limits of a user extension stay: 1 s to 600 s. */
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 600, start + S, start, 3600) == NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 601, start + S, start, 3600) != NULL);
    CHECK(strobe_check_extend(true, STROBE_MODE_NORMAL, true, 0, start + S, start, 3600) != NULL);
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

/* The defaults of firmware 0.14.0 (0.15.0 changed five of them, issue #625). The tests of the functions of the versions
 * before start from them. */
static void old_defaults(settings_t *s)
{
    settings_defaults(s);
    s->mic_wait_ms = 50;
    s->radar_min_hz = 1500;
    s->club_auto = 0;
    s->impact_margin_us = 0;
    s->club_flash_count = 0;
}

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
    /* 0.6.0: mic_blank_after_us, 0 to 20000, at any time. 0.6.1: default 0 (0.6.0: 1500, the value of 0.5.0). */
    CHECK(s.mic_blank_after_us == 0);
    /* 0.6.1: mic_blank, default 0 (the microphone is not blanked), 0 or 1, at any time. */
    CHECK(s.mic_blank == 0);
    CHECK(settings_apply(&s, "mic_blank", "1") == NULL && s.mic_blank == 1);
    CHECK(settings_apply(&s, "mic_blank", "2") != NULL && s.mic_blank == 1);
    CHECK(settings_apply(&s, "mic_blank", "0") == NULL && s.mic_blank == 0);
    CHECK(settings_check_when("mic_blank", false, true, false) == NULL);   /* not a watch setting */
    CHECK(settings_index("mic_blank") == settings_index("mic_blank_after_us") + 1);
    CHECK(settings_apply(&s, "mic_blank_after_us", "0") == NULL && s.mic_blank_after_us == 0);
    CHECK(settings_apply(&s, "mic_blank_after_us", "20000") == NULL && s.mic_blank_after_us == 20000);
    CHECK(settings_apply(&s, "mic_blank_after_us", "20001") != NULL && s.mic_blank_after_us == 20000);
    CHECK(settings_apply(&s, "mic_blank_after_us", "-1") != NULL && s.mic_blank_after_us == 20000);
    CHECK(settings_check_when("mic_blank_after_us", false, true, false) == NULL);   /* not a watch setting */
    char line[200];
    CHECK(settings_line(&s, (size_t)settings_index("mic_blank_after_us"), line, sizeof(line)) &&
          strstr(line, "(0 to 20000)") != NULL);
    /* The JSON of the defaults. The example session (controller-link.md 7.3, 7.7) has the settings of 0.6.0:
     * 3 flashes, 1500 us apart, mic_blank_after_us 1500 and no mic_blank. */
    settings_defaults(&s);
    CHECK(s.club_flash_count == 4);              /* 0.15.0; the text below has the value 0 of 0.12.0 */
    s.club_flash_count = 0;
    jsonw_t w;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    settings_json(&w, &s);
    CHECK_STR(s_buf, "{\"flash_count\":8,\"flash_width_us\":12,\"flash_period_us\":1750,\"flash_delay_us\":200,"
                     "\"camera_sync\":\"strobe\",\"camera_delay_us\":2000,\"shutter_timeout_us\":20000,"
                     "\"shutter_open_level\":0,\"trigger_high_us\":1000,\"radar_enable\":1,\"radar_threshold\":6.0,"
                     "\"radar_blocks\":3,\"mic_enable\":1,\"mic_wait_ms\":200,\"radar_pre_ms\":50,"
                     "\"radar_post_ms\":100,\"lockout_ms\":500,\"auto_limit_s\":3600,\"watch_hz\":0,"
                     "\"watch_flash_div\":0,\"watch_flash_width_us\":12,\"ball_gate\":0,\"ball_hold_s\":120,"
                     "\"mic_blank_after_us\":0,\"mic_blank\":0,\"cal_flash_count\":8,\"cal_flash_width_us\":40,"
                     "\"cal_flash_period_us\":1500,\"radar_detector\":1,\"radar_min_hz\":1050,"
                     "\"radar_max_hz\":10000,\"radar_dir_ratio\":2.0,\"radar_direction\":-1,\"radar_track_hz\":0,"
                     "\"club_flash_count\":0,\"club_flash_period_us\":5000,\"club_delay_us\":30000,"
                     "\"ball_predict_us\":62000,\"club_auto\":2,\"impact_margin_us\":5000,\"impact_offset_mm\":50,\"mic_early_us\":7000}");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    settings_ranges_json(&w);
    CHECK(strstr(s_buf, "\"flash_count\":[1,16]") != NULL);
    CHECK(strstr(s_buf, "\"camera_sync\":[\"strobe\",\"delay\"]") != NULL);
    CHECK(strstr(s_buf, "\"radar_threshold\":[1.5,1000.0]") != NULL);
    CHECK(strstr(s_buf, "\"auto_limit_s\":[0,3600]") != NULL);
    CHECK(strstr(s_buf, "\"watch_hz\":[0,20],\"watch_flash_div\":[0,20],\"watch_flash_width_us\":[1,40],"
                        "\"ball_gate\":[0,1],\"ball_hold_s\":[10,600]") != NULL);
    CHECK(strstr(s_buf, "\"ball_hold_s\":[10,600],\"mic_blank_after_us\":[0,20000],\"mic_blank\":[0,1],"
                        "\"cal_flash_count\":[1,16],\"cal_flash_width_us\":[1,40],\"cal_flash_period_us\":[401,100000],") != NULL);   /* 0.8.0 */
    CHECK(strstr(s_buf, "\"radar_detector\":[0,1],\"radar_min_hz\":[200,5000],\"radar_max_hz\":[1000,23800],"
                        "\"radar_dir_ratio\":[0.0,100.0],\"radar_direction\":[-1,1],\"radar_track_hz\":[0,10000],"
                        "\"club_flash_count\":[0,16],\"club_flash_period_us\":[421,100000],\"club_delay_us\":[0,200000],"
                        "\"ball_predict_us\":[0,500000],\"club_auto\":[0,2],"
                        "\"impact_margin_us\":[0,50000],\"impact_offset_mm\":[-300,400],"
                        "\"mic_early_us\":[0,50000]}") != NULL);   /* 0.14.0 */
    /* The ranges of radar_pre_ms and radar_post_ms are RADAR_PRE_MS_MAX and RADAR_POST_MS_MAX (radar.h asserts
     * them against the window buffer). */
    char range[64];
    snprintf(range, sizeof(range), "\"radar_pre_ms\":[0,%u],\"radar_post_ms\":[0,%u]", RADAR_PRE_MS_MAX,
             RADAR_POST_MS_MAX);
    CHECK(strstr(s_buf, range) != NULL);
    CHECK(strlen(s_buf) <= SETTINGS_RANGES_JSON_MAX);
    printf("settings ranges JSON: %zu characters (limit %u)\n", strlen(s_buf), SETTINGS_RANGES_JSON_MAX);
    settings_defaults(&s);
    snprintf(range, sizeof(range), "%u", RADAR_PRE_MS_MAX);
    CHECK(settings_apply(&s, "radar_pre_ms", range) == NULL && s.radar_pre_ms == RADAR_PRE_MS_MAX);
    snprintf(range, sizeof(range), "%u", RADAR_PRE_MS_MAX + 1);
    CHECK(settings_apply(&s, "radar_pre_ms", range) != NULL && s.radar_pre_ms == RADAR_PRE_MS_MAX);
    snprintf(range, sizeof(range), "%u", RADAR_POST_MS_MAX);
    CHECK(settings_apply(&s, "radar_post_ms", range) == NULL && s.radar_post_ms == RADAR_POST_MS_MAX);
    snprintf(range, sizeof(range), "%u", RADAR_POST_MS_MAX + 1);
    CHECK(settings_apply(&s, "radar_post_ms", range) != NULL && s.radar_post_ms == RADAR_POST_MS_MAX);
    /* Worst case of the settings object: every number with 10 digits. */
    memset(&s, 0xff, sizeof(s));
    jsonw_init(&w, s_buf, sizeof(s_buf));
    settings_json(&w, &s);
    CHECK(!w.overflow && strlen(s_buf) <= SETTINGS_JSON_MAX);
    printf("settings JSON worst case: %zu characters (limit %u)\n", strlen(s_buf), SETTINGS_JSON_MAX);
}

/* The number parser of the settings and of the console arguments (main.c, shot.c, dump.c use it). */
static void test_parse_u32(void)
{
    uint32_t v = 77;
    CHECK(settings_parse_u32("0", 0, 10, &v) && v == 0);
    CHECK(settings_parse_u32("10", 0, 10, &v) && v == 10);
    CHECK(settings_parse_u32("007", 0, 10, &v) && v == 7);                 /* leading zeros are digits */
    CHECK(settings_parse_u32("999999999", 0, UINT32_MAX, &v) && v == 999999999u);   /* 9 digits */
    CHECK(settings_parse_u32("000000001", 1, 1, &v) && v == 1);
    v = 77;
    CHECK(!settings_parse_u32("0000000001", 0, UINT32_MAX, &v) && v == 77);   /* 10 characters */
    CHECK(!settings_parse_u32("4294967295", 0, UINT32_MAX, &v) && v == 77);
    CHECK(!settings_parse_u32("11", 0, 10, &v) && v == 77);                 /* above max */
    CHECK(!settings_parse_u32("0", 1, 10, &v) && v == 77);                  /* below min */
    CHECK(!settings_parse_u32("", 0, 10, &v) && v == 77);
    CHECK(!settings_parse_u32(NULL, 0, 10, &v) && v == 77);
    CHECK(!settings_parse_u32("+1", 0, 10, &v) && !settings_parse_u32("-1", 0, 10, &v));
    CHECK(!settings_parse_u32(" 1", 0, 10, &v) && !settings_parse_u32("1 ", 0, 10, &v));
    CHECK(!settings_parse_u32("1.0", 0, 10, &v) && !settings_parse_u32("0x1", 0, 10, &v));
    CHECK(!settings_parse_u32("1e1", 0, 100, &v) && v == 77);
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
    jsonw_init(&w, s_buf, LINK_LINE_MAX - LINK_LINE_FRAME + 1);   /* "\r\n@" + object + "\r\n" < LINK_LINE_MAX */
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

static void fill_hello(jsonw_t *w, const void *a)   
{
    /* 0.9.0: a version that is too long is cut; all parts failed; the longest reset word */
    linkf_hello(w, "0.9.0-a-version-that-is-longer-than-32-characters", T_MIN_PLUS, UINT32_MAX, UINT32_MAX,
                "deep_sleep", UINT32_MAX);
}
static void fill_ready(jsonw_t *w, const void *a)   { linkf_state_ready(w, "normal", UINT32_MAX, LINK_GATE_CLOSED, false); }
static void fill_watch_start(jsonw_t *w, const void *a)
{
    linkf_watch_start(w, T_MIN_PLUS, UINT32_MAX, UINT32_MAX, UINT32_MAX);
}
static const link_watch_counts_t WC_MAX = { UINT32_MAX, UINT32_MAX, UINT32_MAX, UINT32_MAX, UINT32_MAX };
static void fill_watch_tick(jsonw_t *w, const void *a) { linkf_watch_tick(w, &WC_MAX); }
static void fill_watch_stop(jsonw_t *w, const void *a) { linkf_watch_stop(w, &WC_MAX, "ball present, and more text"); }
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
static void fill_dump_gated(jsonw_t *w, const void *a)
{
    static int64_t us[DUMP_GATED_MAX + 5];
    static uint32_t src[DUMP_GATED_MAX + 5];
    for (unsigned k = 0; k < DUMP_GATED_MAX + 5; k++) { us[k] = T_MIN_PLUS; src[k] = LINK_SRC_MANUAL; }
    linkf_dump_gated(w, us, src, DUMP_GATED_MAX + 5);   /* more than 64: only 64 are written */
}
static void fill_dump_end(jsonw_t *w, const void *a)
{
    linkf_dump_end(w, UINT32_MAX, false, s_quotes, UINT32_MAX, UINT32_MAX, UINT32_MAX);
}

/* 0.8.0: the records of 'calframes' */
static void fill_cal_start(jsonw_t *w, const void *a)
{
    linkf_cal_start(w, UINT32_MAX, UINT32_MAX, T_MIN_PLUS, UINT32_MAX, UINT32_MAX, UINT32_MAX, UINT32_MAX);
}
static void fill_cal_end(jsonw_t *w, const void *a) { linkf_cal_end(w, UINT32_MAX, UINT32_MAX, UINT32_MAX, false, s_quotes); }
static void fill_calframe(jsonw_t *w, const void *a)
{
    linkf_calframe(w, UINT32_MAX, UINT32_MAX, UINT32_MAX, (const shot_record_t *)a);
}

static void test_lines(void)
{
    for (size_t k = 0; k < sizeof(s_quotes) - 1; k++) s_quotes[k] = (k % 3 == 2) ? '\n' : '"';
    s_quotes[sizeof(s_quotes) - 1] = '\0';

    line_check("hello", fill_hello, NULL);
    line_check("state ready", fill_ready, NULL);
    line_check("watch start", fill_watch_start, NULL);
    line_check("watch tick", fill_watch_tick, NULL);
    line_check("watch stop", fill_watch_stop, NULL);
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
    r.gate_open = true;
    r.t_mic_blank_us = T_MIN_PLUS;   /* 0.6.0 */
    r.mic_blanked = UINT32_MAX;
    r.n_club = STROBE_COUNT_MAX;     /* 0.12.0 */
    for (unsigned k = 0; k < STROBE_COUNT_MAX; k++) r.club_flash_us[k] = T_MIN_PLUS;
    r.club_flash_error = s_quotes;
    r.ball_start = BALL_START_PREDICTED;
    r.club_speed_mps = 1e9f;         /* 0.13.0: jsonw_fixed2() cuts it */
    r.impact_pred_us = T_MIN_PLUS;
    r.curve = true;                  /* 0.14.0 */
    r.club_pass_us = T_MIN_PLUS;
    r.mic_early = UINT32_MAX;
    r.club_fast = true;              /* 0.16.0 */
    r.auto_count = r.auto_period_us = UINT32_MAX;
    size_t shot_len = line_check("shot", fill_shot, &r);
    CHECK(shot_len > 3500);   /* the test really fills the record */
    size_t cal_len = line_check("calframe", fill_calframe, &r);   /* 0.8.0 */
    CHECK(cal_len > 1800);
    line_check("cal start", fill_cal_start, NULL);
    line_check("cal end", fill_cal_end, NULL);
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
    for (unsigned k = 0; k < DUMP_MIC_MAX; k++) d.mic_us[k] = d.mic_blank_us[k] = T_MIN_PLUS;
    d.n_mic_blank = DUMP_MIC_MAX;   /* 0.6.0: wrong input (more than the ring); the formatter keeps the bound */
    for (unsigned k = 0; k < DUMP_IGNORED_MAX; k++) { d.ignored_us[k] = T_MIN_PLUS; d.ignored_src[k] = LINK_SRC_RADAR; }
    for (unsigned k = 0; k < DUMP_SHOTS_MAX; k++) d.shots[k] = UINT32_MAX;
    memset(&d.settings, 0xff, sizeof(d.settings));
    line_check("dump", fill_dump, &d);
    d.n_mic = 0;   /* 0.6.0: only blanked marks */
    line_check("dump (64 blanked marks)", fill_dump, &d);
    d.n_mic = DUMP_MIC_MAX / 2;
    d.n_mic_blank = DUMP_MIC_MAX / 2;
    line_check("dump (32 events, 32 marks)", fill_dump, &d);
    line_check("dump_gated", fill_dump_gated, NULL);
    line_check("dump_end", fill_dump_end, NULL);

    /* A realistic shot record (the example session) has the version 1 fields and the new fields. */
    memset(&r, 0, sizeof(r));
    settings_defaults(&r.set);
    r.set.flash_count = 3;          /* the example session has the pattern of 3 flashes, 1500 us apart */
    r.set.flash_period_us = 1500;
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
    r.t_mic_blank_us = INT64_MIN;   /* 0.6.0: no blanked edge */
    r.impact_pred_us = INT64_MIN;   /* 0.13.0: no predicted impact */
    jsonw_t w;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_shot(&w, &r, 16, 1);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "\"radar\":{\"fs\":48000,\"first_us\":41153311,\"n\":7200,\"missing\":0,\"chunks\":16,"
                        "\"det_chunks\":1}") != NULL);
    CHECK(strstr(s_buf, "\"camera_trigger_us\":[41203342],\"frame_flash_us\":[[41205431,41206931,41208431]],"
                        "\"gate\":null,\"mic_blank_us\":null,\"mic_blanked\":0,"
                        "\"club_flash_us\":[],\"club_flash_error\":null,\"ball_start\":null,"
                        "\"club_speed_mps\":null,\"impact_pred_us\":null}") != NULL);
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
    CHECK(strstr(s_buf, "gated") == NULL);   /* 0.5.0: the gated triggers are in 'dump_gated' */
    CHECK(strstr(s_buf, "\"mic_us\":[],\"mic_blank_us\":[],\"ignored\":[]") != NULL);   /* 0.6.0 */
    /* 0.6.0: the two lists; together at most DUMP_MIC_MAX (the newest marks are kept). */
    d.n_mic = 2; d.mic_us[0] = 10; d.mic_us[1] = 30;
    d.n_mic_blank = 2; d.mic_blank_us[0] = 5; d.mic_blank_us[1] = 20;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_dump(&w, &d);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "\"mic_us\":[10,30],\"mic_blank_us\":[5,20],") != NULL);
    d.n_mic = DUMP_MIC_MAX - 1;
    for (unsigned k = 0; k < DUMP_MIC_MAX; k++) d.mic_us[k] = 1000 + k;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_dump(&w, &d);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "1062],\"mic_blank_us\":[20],") != NULL);
    shot_record_t rb = r;   /* a radar shot with blanked edges */
    rb.n_flash = 3;
    rb.t_mic_blank_us = 41209011;
    rb.mic_blanked = 7;
    rb.n_club = 2;                  /* 0.12.0 */
    rb.club_flash_us[0] = 41205000; rb.club_flash_us[1] = 41205500;
    rb.ball_start = BALL_START_PREDICTED;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_shot(&w, &rb, 16, 1);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "\"gate\":null,\"mic_blank_us\":41209011,\"mic_blanked\":7,"
                        "\"club_flash_us\":[41205000,41205500],\"club_flash_error\":null,"
                        "\"ball_start\":\"predicted\",\"club_speed_mps\":null,\"impact_pred_us\":null}") != NULL);
    /* 0.13.0: 'flash' has the ball flashes that the club speed selected, 'settings' has the settings. */
    CHECK(strstr(s_buf, "\"flash\":{\"count\":3,\"width_us\":12,\"period_us\":1500,") != NULL);
    shot_record_t ra = rb;
    ra.club_speed_mps = 12.75f;
    ra.impact_pred_us = 41263333;
    ra.auto_count = 7;
    ra.auto_period_us = 4400;
    jsonw_t wa;
    static char auto_buf[LINK_LINE_MAX];
    jsonw_init(&wa, auto_buf, sizeof(auto_buf));
    jsonw_begin_obj(&wa);
    linkf_shot(&wa, &ra, 16, 1);
    jsonw_end_obj(&wa);
    CHECK(strstr(auto_buf, "\"flash\":{\"count\":7,\"width_us\":12,\"period_us\":4400,") != NULL);
    CHECK(strstr(auto_buf, "\"settings\":{\"flash_count\":3,\"flash_width_us\":12,\"flash_period_us\":1500,") != NULL);
    CHECK(strstr(auto_buf, "\"club_speed_mps\":12.75,\"impact_pred_us\":41263333}") != NULL);
    /* 0.14.0: the two fields only with club_auto 2 (curve), each one only with its value. */
    CHECK(strstr(auto_buf, "club_pass_us") == NULL && strstr(auto_buf, "mic_early_ignored") == NULL);
    CHECK(strstr(auto_buf, "club_fast") == NULL);
    const struct { int64_t pass, pred; uint32_t early; const char *end; } fields[] = {
        { 41259000, 41263333, 0, "\"impact_pred_us\":41263333,\"club_pass_us\":41259000,\"mic_early_ignored\":0}" },
        { 41259000, 41263333, 3, "\"impact_pred_us\":41263333,\"club_pass_us\":41259000,\"mic_early_ignored\":3}" },
        { 41259000, INT64_MIN, 0, "\"impact_pred_us\":null,\"club_pass_us\":41259000}" },   /* shot.c does not make it */
        { INT64_MIN, INT64_MIN, 0, "\"impact_pred_us\":null}" },
    };
    ra.curve = true;
    for (size_t k = 0; k < sizeof(fields) / sizeof(fields[0]); k++) {
        ra.club_pass_us = fields[k].pass;
        ra.impact_pred_us = fields[k].pred;
        ra.mic_early = fields[k].early;
        jsonw_init(&wa, auto_buf, sizeof(auto_buf));
        jsonw_begin_obj(&wa);
        linkf_shot(&wa, &ra, 16, 1);
        jsonw_end_obj(&wa);
        CHECK(strstr(auto_buf, fields[k].end) != NULL);
    }
    /* 0.16.0: the mark of a swing at the end of the table. Only with the value true, and only with an estimate. */
    for (int k = 0; k < 2; k++) {
        ra.club_fast = true;
        ra.club_pass_us = k == 0 ? 41259000 : INT64_MIN;
        ra.impact_pred_us = k == 0 ? 41263333 : INT64_MIN;
        jsonw_init(&wa, auto_buf, sizeof(auto_buf));
        jsonw_begin_obj(&wa);
        linkf_shot(&wa, &ra, 16, 1);
        jsonw_end_obj(&wa);
        CHECK((strstr(auto_buf, ",\"mic_early_ignored\":0,\"club_fast\":true}") != NULL) == (k == 0));
        CHECK((strstr(auto_buf, "club_fast") != NULL) == (k == 0));
    }
    /* 0.12.0: the club flashes are not in flash_us and frame_flash_us. */
    CHECK(strstr(s_buf, "\"frame_flash_us\":[[41205431,41206931,41208431]]") != NULL);
    if (s_lines != NULL) fprintf(s_lines, "@%s\n", s_buf);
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

/* ---------------------------------------------------------------------------------------------------------- */
/* 0.5.0: R11 watch flash decision (controller-link.md section 8.2)                                            */

static void test_watch_flash(void)
{
    const int64_t S = 1000000;
    int64_t now = 50 * S;
    /* permitted: armed, normal arm, no sequence, width 1..40, gaps respected */
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, false, 0, false, 0) == NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 1, now, false, 0, false, 0) == NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 40, now, false, 0, false, 0) == NULL);
    /* width */
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 0, now, false, 0, false, 0) != NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 41, now, false, 0, false, 0) != NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 1000, now, false, 0, false, 0) != NULL);
    /* normal arm only: never bench, never disarmed (IDLE), never an unknown mode */
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_BENCH, false, 12, now, false, 0, false, 0) != NULL);
    CHECK(strobe_check_watch_flash(false, STROBE_MODE_NORMAL, false, 12, now, false, 0, false, 0) != NULL);
    CHECK(strobe_check_watch_flash(false, STROBE_MODE_NONE, false, 12, now, false, 0, false, 0) != NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NONE, false, 12, now, false, 0, false, 0) != NULL);
    /* no sequence running */
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, true, 12, now, false, 0, false, 0) != NULL);
    /* R11: 100 ms start to start */
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, false, 0, true, now - 100000) == NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, false, 0, true, now - 99999) != NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, false, 0, true, now - 50000) != NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, false, 0, true, now + 1) != NULL);
    /* R3: 400 us from the end of any flash (a shot flash, a test flash or a watch flash) */
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, true, now - 400, false, 0) == NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, true, now - 399, false, 0) != NULL);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, true, now + 5, false, 0) != NULL);
    /* both rules together: the 100 ms rule refuses also when the 400 us gap is correct */
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 12, now, true, now - 1000, true, now - 1012) != NULL);
    /* A sequence of watch flashes at the limit (10 per second) is permitted; 11 per second is not. */
    int64_t last = now;
    bool all_ok = true;
    for (int k = 1; k <= 50; k++) {
        int64_t t = now + (int64_t)k * 100000;
        all_ok = all_ok && strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 40, t, true, last + 40, true,
                                                    last) == NULL;
        last = t;
    }
    CHECK(all_ok);
    CHECK(strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, 40, last + 90909, true, last + 40, true, last)
          != NULL);
    /* the shot flash checks do not change (R1 to R10) */
    CHECK(strobe_check_sequence(16, 40, 31250) == NULL && strobe_check_sequence(17, 12, 1500) != NULL);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* 0.8.0 (issue #132): R14, the decision for the calibration flashes (controller-link.md section 11.2)         */

#define STR0(s) ((s) != NULL ? (s) : "(NULL)")

/* An armed normal arm with no pulse before, the default pattern, and the start times c[0..n-1]. */
static const char *cal_ask(int64_t now, const int64_t *c, uint32_t n)
{
    return strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 8, 40, 1500, now, false, 0, c, n);
}

static void test_cal_flash(void)
{
    static const char ARMED[] = "The strobe is not armed.";
    static const char MODE[] = "A calibration frame is permitted only in a normal arm.";
    static const char RUNS[] = "A flash sequence is in progress.";
    static const char GAP[] = "Less than 400 us passed since the end of the last flash.";
    static const char PERIOD[] = "Less than 250 ms passed since the start of the last calibration frame.";
    static const char WINDOW[] = "16 calibration frames were given in the last 60 s. Wait, then try again.";
    const int64_t S = 1000000, now = 500 * S;
    const strobe_mode_t modes[4] = { STROBE_MODE_NONE, STROBE_MODE_NORMAL, STROBE_MODE_BENCH, (strobe_mode_t)77 };

    CHECK(STROBE_CAL_PERIOD_MIN_US == 250000u && STROBE_CAL_WINDOW_US == 60000000 && STROBE_CAL_WINDOW_MAX == 16u);
    CHECK(STROBE_WIDTH_MAX_US == 40u && STROBE_COUNT_MAX == 16u && STROBE_GAP_MIN_US == 400u);   /* no new limit */
    /* Permitted: the default pattern and the limits of the settings, also with cal_start_us NULL and cal_n 0. */
    CHECK(cal_ask(now, NULL, 0) == NULL);
    CHECK(strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 16, 40, 440, now, false, 0, NULL, 0) == NULL);
    CHECK(strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 1, 1, 401, now, false, 0, NULL, 0) == NULL);

    /* The first checks, all combinations: only (armed, NORMAL, no sequence) goes on. The reason is the first
     * condition that is not correct. The other values are all wrong or all correct: they never change that. */
    int64_t bad[1] = { now };
    for (int bad_rest = 0; bad_rest < 2; bad_rest++) {
        for (int armed = 0; armed < 2; armed++) {
            for (int m = 0; m < 4; m++) {
                for (int run = 0; run < 2; run++) {
                    const char *why = strobe_check_cal_flash(armed != 0, modes[m], run != 0, bad_rest ? 17 : 8, 40, 1500,
                                                             now, bad_rest != 0, now, bad, bad_rest ? 1 : 0);
                    const char *want = !armed ? ARMED : modes[m] != STROBE_MODE_NORMAL ? MODE : run ? RUNS
                                     : bad_rest ? "The count must be from 1 to 16." : NULL;
                    CHECK_STR(STR0(why), STR0(want));
                }
            }
        }
    }

    /* R2, R3, R4: each sequence that strobe_check_sequence() refuses is refused, with its text; no other is. */
    static const uint32_t counts[] = { 0, 1, 2, 8, 16, 17, UINT32_MAX };
    static const uint32_t widths[] = { 0, 1, 12, 40, 41, 1000, UINT32_MAX };
    int refused = 0, differ = 0;
    for (unsigned a = 0; a < sizeof(counts) / sizeof(counts[0]); a++) {
        for (unsigned b = 0; b < sizeof(widths) / sizeof(widths[0]); b++) {
            uint32_t w = widths[b];
            const uint32_t periods[] = { 0, w + 399, w + 400, 440, 1500, 33333, 100000, 100001, UINT32_MAX };
            for (unsigned c = 0; c < sizeof(periods) / sizeof(periods[0]); c++) {
                const char *seq = strobe_check_sequence(counts[a], w, periods[c]);
                const char *why = strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, counts[a], w, periods[c], now,
                                                         false, 0, NULL, 0);
                if (strcmp(STR0(seq), STR0(why)) != 0) differ++;
                if (why != NULL) refused++;
            }
        }
    }
    CHECK(differ == 0 && refused > 0);
    CHECK_STR(STR0(strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 17, 40, 1500, now, false, 0, NULL, 0)),
              "The count must be from 1 to 16.");
    CHECK_STR(STR0(strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 8, 41, 1500, now, false, 0, NULL, 0)),
              "The width must be from 1 us to 40 us.");
    CHECK_STR(STR0(strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 8, 40, 439, now, false, 0, NULL, 0)),
              "The period must be at least the width plus 400 us.");

    /* R3 to the last flash of any kind. */
    const int64_t gaps[4] = { 400, 399, 0, -5 };
    for (int k = 0; k < 4; k++) {
        const char *why = strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 8, 40, 1500, now, true, now - gaps[k],
                                                 NULL, 0);
        CHECK_STR(STR0(why), k == 0 ? "(NULL)" : GAP);
    }

    /* R14 (a): 250 ms from the start of the last sequence. A time that goes back is refused. The newest is LAST. */
    int64_t c[STROBE_CAL_WINDOW_MAX];
    c[0] = now - 250000;
    CHECK(cal_ask(now, c, 1) == NULL);
    const int64_t near_us[4] = { 249999, 0, -1, -100 * S };
    for (int k = 0; k < 4; k++) {
        c[0] = now - near_us[k];
        CHECK_STR(STR0(cal_ask(now, c, 1)), PERIOD);
    }
    c[0] = now - 10 * S;
    c[1] = now - 249999;
    CHECK_STR(STR0(cal_ask(now, c, 2)), PERIOD);
    /* R3 comes before R14 (a), and R14 (a) before R14 (b). */
    for (unsigned k = 0; k < STROBE_CAL_WINDOW_MAX; k++) c[k] = now - 1000 - (int64_t)(15 - k) * 250000;
    CHECK_STR(STR0(strobe_check_cal_flash(true, STROBE_MODE_NORMAL, false, 8, 40, 1500, now, true, now - 1, c, 16)), GAP);
    CHECK_STR(STR0(cal_ask(now, c, 16)), PERIOD);

    /* R14 (b): 16 starts in the last 60 s refuse number 17; it is permitted when the oldest is 60 s old. */
    const int64_t first = 1000 * S;
    for (unsigned k = 0; k < STROBE_CAL_WINDOW_MAX; k++) c[k] = first + (int64_t)k * 250000;
    CHECK(cal_ask(c[14] + 250000, c, 15) == NULL);                 /* number 16 */
    CHECK_STR(STR0(cal_ask(c[15] + 250000, c, 16)), WINDOW);       /* number 17 */
    CHECK_STR(STR0(cal_ask(first + 60 * S - 1, c, 16)), WINDOW);
    CHECK(cal_ask(first + 60 * S, c, 16) == NULL);
    CHECK(strobe_cal_in_window(NULL, 0, now) == 0);
    CHECK(strobe_cal_in_window(c, 16, c[15]) == 16 && strobe_cal_in_window(c, 16, first + 60 * S - 1) == 16);
    CHECK(strobe_cal_in_window(c, 16, first + 60 * S) == 15);
    CHECK(strobe_cal_in_window(c, 16, c[15] + 60 * S - 1) == 1 && strobe_cal_in_window(c, 16, c[15] + 60 * S) == 0);
    CHECK(strobe_cal_in_window(c, 16, first - 5) == 16);           /* a time that goes back gives no budget */
}

/* The console text of each refusal of 'calframes', and the sequence of the checks (section 11.3). */
static void test_cal_request(void)
{
    static const char NUMBER[] = "The number of calibration frames must be a whole number from 1 to 8.";
    static const char IDLE[] = "The sequencer is IDLE. A calibration frame is only in a normal arm.";
    static const char BENCH[] = "A bench arm has no calibration frames.";
    static const char UNKNOWN[] = "The arm mode of the session is not known.";
    static const char OFF[] = "The ball gate is off (ball_gate 0). A calibration frame needs the closed ball gate.";
    static const char OPEN[] = "The ball gate is open. A calibration frame needs the closed ball gate.";
    static const char SHOT[] = "A shot or the lock-out is in progress.";
    static const char NOT_READY[] = "The sequencer was not in READY with the closed ball gate.";
    static const char RUNNING[] = "Calibration frames are in progress.";
    static const char NONE_LEFT[] = "No more calibration frames are permitted in this 60 s (16 in each 60 s).";
    const strobe_mode_t modes[4] = { STROBE_MODE_NONE, STROBE_MODE_NORMAL, STROBE_MODE_BENCH, (strobe_mode_t)77 };
    const watch_gate_t gates[3] = { WATCH_GATE_NONE, WATCH_GATE_CLOSED, WATCH_GATE_OPEN };
    static const uint32_t frames[] = { 0, 1, 3, 8, 9, UINT32_MAX };
    static const uint32_t used[] = { 0, 8, 9, 13, 14, 15, 16, 17, UINT32_MAX };

    CHECK(CAL_FRAMES_MAX == 8u && CAL_FRAME_PERIOD_US == 255000u && CAL_FRAME_LATE_MAX_US == 62500u);
    CHECK(cal_check_request(false, true, STROBE_MODE_NORMAL, 1, WATCH_GATE_CLOSED, false, 8, 0) == NULL);
    CHECK_STR(STR0(cal_check_request(false, true, STROBE_MODE_NORMAL, 1, WATCH_GATE_CLOSED, false, 8, 13)),
              "Only 3 more calibration frames are permitted in this 60 s (16 in each 60 s).");

    /* All combinations: the exact text of the first condition that is not correct. Accepted only if all are correct:
     * thus never in IDLE, in a bench arm, during a shot, with the gate open or with no gate. */
    int accepted = 0, wrong = 0, bad_accept = 0, n = 0;
    char left_text[120];
    for (int i = 0; i < 2 * 2 * 4 * 2 * 3 * 2; i++) {
        bool idle = i & 1, ready = i & 2, run = i & 4;
        uint32_t bg = (i & 8) ? 1 : 0;
        strobe_mode_t mode = modes[(i / 16) % 4];
        watch_gate_t gate = gates[i / 64];
        for (unsigned f = 0; f < sizeof(frames) / sizeof(frames[0]); f++) {
            for (unsigned u = 0; u < sizeof(used) / sizeof(used[0]); u++) {
                uint32_t left = used[u] < 16 ? 16 - used[u] : 0;
                snprintf(left_text, sizeof(left_text),
                         "Only %u more calibration frames are permitted in this 60 s (16 in each 60 s).", (unsigned)left);
                const char *want = (frames[f] < 1 || frames[f] > 8) ? NUMBER : idle ? IDLE
                                 : mode == STROBE_MODE_BENCH ? BENCH : mode != STROBE_MODE_NORMAL ? UNKNOWN
                                 : bg != 1 ? OFF : gate == WATCH_GATE_OPEN ? OPEN : !ready ? SHOT
                                 : gate != WATCH_GATE_CLOSED ? NOT_READY : run ? RUNNING
                                 : left == 0 ? NONE_LEFT : frames[f] > left ? left_text : NULL;
                const char *why = cal_check_request(idle, ready, mode, bg, gate, run, frames[f], used[u]);
                if (strcmp(STR0(why), STR0(want)) != 0) wrong++;
                if (why == NULL) {
                    accepted++;
                    if (idle || !ready || mode != STROBE_MODE_NORMAL || bg != 1 || gate != WATCH_GATE_CLOSED || run ||
                        frames[f] + used[u] > STROBE_CAL_WINDOW_MAX) bad_accept++;
                }
                n++;
            }
        }
    }
    CHECK(n == 192 * 54 && wrong == 0 && bad_accept == 0);
    CHECK(accepted == 12);   /* 1 frame: 6 values of 'used' (0 to 15); 3 frames: 4 (0 to 13); 8 frames: 2 (0 and 8) */

    /* The start of a command: now + 5 ms, or 255 ms after the camera trigger of the last calibration frame. */
    CHECK(cal_start_us(5000, false, 0, false, 0, 0) == 5000);
    CHECK(cal_start_us(5000, false, 1000000, false, 0, 0) == 5000);                /* no earlier frame: the time is not used */
    CHECK(cal_start_us(1005000, true, 1000000, false, 0, 0) == 1255000);           /* directly after the last frame */
    CHECK(cal_start_us(1254999, true, 1000000, false, 0, 0) == 1255000 && cal_start_us(1255000, true, 1000000, false, 0, 0) == 1255000);
    CHECK(cal_start_us(1255001, true, 1000000, false, 0, 0) == 1255001 && cal_start_us(9000000, true, 1000000, false, 0, 0) == 9000000);
    /* The due time on time: the schedule. The last trigger is exactly one period before, or there is none. */
    CHECK(cal_frame_due_us(7000000, 0, false, 0) == 7000000);
    CHECK(cal_frame_due_us(7000000, 7, false, INT64_MAX) == 7000000 + 7 * 255000);
    CHECK(cal_frame_due_us(7000000, 7, true, 7000000 + 6 * 255000) == 7000000 + 7 * 255000);
    /* Frame 1 is 60 ms late: frame 2 moves by the same time. An early last trigger never gives an early frame. */
    CHECK(cal_frame_due_us(7000000, 2, true, 7255000 + 60000) == 7510000 + 60000);
    CHECK(cal_frame_due_us(7000000, 2, true, 7255001) == 7510001 && cal_frame_due_us(7000000, 2, true, 7254999) == 7510000);
    CHECK(cal_frame_due_us(7000000, 2, true, 7000000) == 7510000);
    /* Frame 0 of a second command after a late last frame of the first: also a full period. */
    CHECK(cal_frame_due_us(cal_start_us(9010000, true, 9000000, false, 0, 0), 0, true, 9000000) == 9255000);
    /* The limit of a late frame is measured from the due time, not from the schedule. */
    CHECK(!cal_frame_too_late(1, 7000000, 7062500) && cal_frame_too_late(1, 7000000, 7062501));
    CHECK(!cal_frame_too_late(7, 7000000, 6999000) && cal_frame_too_late(7, 7000000, 7062501));
    int64_t due = cal_frame_due_us(7000000, 2, true, 7255000 + 60000);
    CHECK(!cal_frame_too_late(2, due, 7510000 + 60000 + 62500) && cal_frame_too_late(2, due, 7510000 + 60000 + 62501));
    /* Frame 0 is never too late: a slow link at the start record (up to 800 ms) does not end the command. */
    CHECK(!cal_frame_too_late(0, 7000000, 7062501) && !cal_frame_too_late(0, 7000000, 7800000));
    CHECK(!cal_frame_too_late(0, 7000000, 6999000));
    /* The frame after a frame 0 that is 800 ms late: on time, 255 ms after it. */
    CHECK(cal_frame_due_us(7000000, 1, true, 7800000) == 8055000 && !cal_frame_too_late(1, 8055000, 8055000));
}

/*
 * The camera triggers around a command are one watch period apart or more: from the last watch frame to frame 0, and
 * from the last calibration frame to the first watch frame.
 */
static void test_cal_near_watch(void)
{
    const uint32_t P = 52631;   /* watch_hz 19 */
    const int64_t S = 1000000;
    /* Frame 0: the last watch trigger at 1 s. */
    CHECK(cal_start_us(S + 20000, false, 0, true, S, P) == S + P);
    CHECK(cal_start_us(S + P - 1, false, 0, true, S, P) == S + P && cal_start_us(S + P, false, 0, true, S, P) == S + P);
    CHECK(cal_start_us(S + P + 1, false, 0, true, S, P) == S + P + 1);
    CHECK(cal_start_us(S + 20000, false, 0, false, S, P) == S + 20000);   /* no watch frame: the time is not used */
    CHECK(cal_start_us(S + 20000, false, 0, true, S, 0) == S + 20000);
    /* The latest of the three times: watch_hz 1 is later than the 255 ms, watch_hz 19 is not. */
    CHECK(cal_start_us(S + 20000, true, S - 60000, true, S, P) == S - 60000 + 255000);
    CHECK(cal_start_us(S + 20000, true, S - 60000, true, S, 1000000) == 2 * S);
    CHECK(cal_start_us(9 * S, true, S - 60000, true, S, 1000000) == 9 * S);
    /* The first watch frame: the last calibration trigger at 1 s. */
    CHECK(cal_watch_start_us(S + 20000, true, S, P) == S + P && cal_watch_start_us(S + P - 1, true, S, P) == S + P);
    CHECK(cal_watch_start_us(S + P, true, S, P) == S + P && cal_watch_start_us(S + P + 1, true, S, P) == S + P + 1);
    /* No change of the watch frames if no calibration frame came, or a period or more before. */
    int wrong = 0, near = 0;
    for (int64_t t = 0; t < 3 * S; t += 997) {
        if (cal_watch_start_us(t, false, S, P) != t || cal_watch_start_us(t + S + P, true, S, P) != t + S + P) wrong++;
        if (cal_watch_start_us(t, true, S, P) < S + (int64_t)P || cal_watch_start_us(t, true, S, P) < t) near++;
        if (cal_start_us(t, false, 0, true, S, P) < S + (int64_t)P || cal_start_us(t, false, 0, true, S, P) < t) near++;
    }
    CHECK(wrong == 0 && near == 0);
}

/* The start of a sequence: 251 ms or more after the start of the last one, with a wait of 5 ms or less. */
static void test_cal_flash_plan(void)
{
    int64_t at = -1;
    CHECK(CAL_FLASH_WAIT_MAX_US == 5000u && CAL_FLASH_MARGIN_US == 1000u);
    CHECK_STR(CAL_TEXT_TOO_NEAR, "The calibration flashes would start less than 250 ms after the last calibration frame.");
    /* No wait: no earlier sequence (the time is not used), or 251 ms or more after it. */
    CHECK(cal_flash_plan(1000, false, 1000, &at) && at == 1000);
    CHECK(cal_flash_plan(1251000, true, 1000000, &at) && at == 1251000);
    CHECK(cal_flash_plan(9000000, true, 1000000, &at) && at == 9000000);
    /* A short wait: to 251 ms after the last start, 5000 us at most. */
    CHECK(cal_flash_plan(1250999, true, 1000000, &at) && at == 1251000);
    CHECK(cal_flash_plan(1250000, true, 1000000, &at) && at == 1251000);
    CHECK(cal_flash_plan(1246000, true, 1000000, &at) && at == 1251000);
    /* No flash. Also for a time that goes back. */
    CHECK(!cal_flash_plan(1245999, true, 1000000, &at));
    CHECK(!cal_flash_plan(1000000, true, 1000000, &at) && !cal_flash_plan(5, true, 1000000, &at));
    /* Each start that the plan gives passes R14 (a) with the same time of the last start, and moves 5000 us or less. */
    int bad = 0, no = 0, moved = 0;
    int64_t last = 1000000;
    for (int64_t nominal = 1200000; nominal < 1300000; nominal += 7) {
        if (!cal_flash_plan(nominal, true, last, &at)) { no++; continue; }
        if (cal_ask(at, &last, 1) != NULL || at < nominal || at - nominal > 5000) bad++;
        if (at != nominal) moved++;
    }
    CHECK(bad == 0 && no > 6000 && moved > 700);
}

/*
 * A model of the frames: commands of 8 frames, the next command directly after the last frame (the strobe module
 * refuses a full budget, so the model waits for it, as the console does). Each camera trigger is 0 to 'late' us after
 * its due time. The shutters open 0 to 'shutter' us after the trigger. The first flash is flash_delay_us (200 us) after
 * that, as cal_flash_plan() permits; the start estimate is 0 to 200 us late.
 * OLD: the schedule before this change, start + k x 255000 us, and no cal_flash_plan(). AT_LIMIT: the same with
 * 250000 us.
 */
typedef enum { CAL_M_NEW, CAL_M_OLD, CAL_M_AT_LIMIT } cal_m_t;
typedef struct {
    int refused;    /* refusals of the strobe module (R14) */
    int none;       /* frames with no flash from cal_flash_plan() */
    int moved;      /* sequences that cal_flash_plan() moved */
    int near;       /* two real sequence starts less than 250 ms apart */
    int cam_near;   /* two camera triggers less than 255 ms apart */
    int early;      /* camera triggers before the planned time */
    int off_plan;   /* frames that the limit of a late frame refuses, if it is measured from the planned time */
    int ended;      /* frames that the limit of a late frame refuses (measured from the due time) */
} cal_m_out_t;

static cal_m_out_t cal_schedule_model(cal_m_t m, int commands, uint32_t late, uint32_t shutter)
{
    cal_m_out_t o = { 0 };
    uint32_t rnd = 132;
#define CAL_RND(n) (rnd = rnd * 1103515245u + 12345u, (int64_t)((rnd >> 8) % ((n) + 1u)))
    int64_t est[STROBE_CAL_WINDOW_MAX], now = 1000000, last_cam = 0, last_real = 0;
    uint32_t n = 0;
    bool have = false, have_flash = false;
    for (int c = 0; c < commands; c++) {
        while (strobe_cal_in_window(est, n, now) + CAL_FRAMES_MAX > STROBE_CAL_WINDOW_MAX) now += 1000;
        int64_t start = cal_start_us(now + 5000, have, last_cam, false, 0, 0);
        for (uint32_t k = 0; k < CAL_FRAMES_MAX; k++) {
            int64_t planned = start + (int64_t)k * (m == CAL_M_AT_LIMIT ? STROBE_CAL_PERIOD_MIN_US : CAL_FRAME_PERIOD_US);
            int64_t due = m == CAL_M_NEW ? cal_frame_due_us(start, k, have, last_cam) : planned;
            int64_t cam = due + CAL_RND(late);
            if (cam < planned) o.early++;
            if (cal_frame_too_late(k, planned, cam)) o.off_plan++;
            if (cal_frame_too_late(k, due, cam)) o.ended++;
            if (have && cam - last_cam < (int64_t)CAL_FRAME_PERIOD_US) o.cam_near++;
            have = true;
            last_cam = cam;
            now = cam + 13000;
            int64_t nominal = cam + CAL_RND(shutter) + 200, ask = nominal;
            if (m == CAL_M_NEW && !cal_flash_plan(nominal, have_flash, n > 0 ? est[n - 1] : 0, &ask)) { o.none++; continue; }
            if (ask != nominal) o.moved++;
            if (cal_ask(ask, est, n) != NULL) { o.refused++; continue; }
            if (have_flash && ask - last_real < (int64_t)STROBE_CAL_PERIOD_MIN_US) o.near++;
            have_flash = true;
            last_real = ask;
            if (n == STROBE_CAL_WINDOW_MAX) {
                memmove(&est[0], &est[1], sizeof(est) - sizeof(est[0]));
                n--;
            }
            est[n++] = ask + CAL_RND(200);
            now = ask + 13000;
        }
    }
#undef CAL_RND
    return o;
}

static void test_cal_schedule(void)
{
    /* Frames 0 to 60 ms late, shutters 2000 us after the trigger +/- 2000 us: every frame gets its flashes. */
    cal_m_out_t a = cal_schedule_model(CAL_M_NEW, 200, 60000, 4000);
    CHECK(a.refused == 0 && a.none == 0 && a.near == 0 && a.cam_near == 0 && a.early == 0 && a.ended == 0);
    CHECK(a.off_plan > 100);   /* measured from the schedule, the limit of a late frame would end the frames */
    /* Frames on time: only the shutters vary. */
    cal_m_out_t b = cal_schedule_model(CAL_M_NEW, 200, 0, 4000);
    CHECK(b.refused == 0 && b.none == 0 && b.near == 0 && b.cam_near == 0 && b.off_plan == 0);
    /* Shutters that vary by 20 ms: some frames get no flash, but the strobe module never refuses one. */
    cal_m_out_t c = cal_schedule_model(CAL_M_NEW, 200, 5000, 20000);
    CHECK(c.refused == 0 && c.near == 0 && c.cam_near == 0 && c.none > 50 && c.moved > 50);
    /* The model finds the fault of the old schedule, and of triggers exactly 250 ms apart. */
    cal_m_out_t d = cal_schedule_model(CAL_M_OLD, 200, 60000, 4000);
    cal_m_out_t e = cal_schedule_model(CAL_M_AT_LIMIT, 200, 0, 4000);
    CHECK(d.refused > 100 && e.refused > 100);
    printf("calibration schedule, 200 commands of 8 frames: frames 0 to 60 ms late: %d refused, %d without flash; "
           "shutters 0 to 20 ms: %d refused, %d without flash, %d moved; the fixed schedule: %d refused; "
           "250000 us: %d refused\n", a.refused, a.none, c.refused, c.none, c.moved, d.refused, e.refused);
}

/* The model of strobe_cal_flash() with the pure function: a request each 1 ms for 'seconds'. c: from the decision to
 * the real start; L: the lateness of the start estimate. Every 7 s the strobe disarms for 20 ms and arms again (as
 * 'stop' and 'ready'): the start times stay. Returns the number of sequences; checks R14 with the REAL starts. */
static int cal_model(int seconds, int64_t c, int64_t L)
{
    static int64_t real[4000];
    int n_real = 0, not_armed = 0;
    int64_t est[STROBE_CAL_WINDOW_MAX];
    uint32_t n = 0;
    int64_t last_end = 0;
    for (int64_t now = 1000000; now < 1000000 + (int64_t)seconds * 1000000; now += 1000) {
        bool armed = now % 7000000 >= 20000;
        if (strobe_check_cal_flash(armed, STROBE_MODE_NORMAL, false, 8, 40, 1500, now, n_real > 0, last_end, est, n) != NULL) {
            continue;
        }
        if (!armed) not_armed++;
        if (n_real < 4000) real[n_real++] = now + c;
        if (n == STROBE_CAL_WINDOW_MAX) {
            memmove(&est[0], &est[1], sizeof(est) - sizeof(est[0]));
            n--;
        }
        est[n++] = now + c + L;
        last_end = now + c + 7 * 1500 + 40 + L;
    }
    int near = 0, many = 0;
    for (int k = 1; k < n_real; k++) {
        if (real[k] - real[k - 1] < 250000) near++;
        if (k >= 16 && real[k] - real[k - 16] < 60000000) many++;   /* 17 starts in less than 60 s */
    }
    CHECK(near == 0 && many == 0 && not_armed == 0);
    return n_real;
}

static void test_cal_model(void)
{
    int a = cal_model(600, 0, 0);
    int b = cal_model(600, 30, 5);
    int d = cal_model(600, 700, 200);
    CHECK(a == 160 && b > 144 && b <= 160 && d > 144 && d <= 160);
    printf("calibration model, a request each 1 ms for 600 s: %d, %d and %d sequences (R14: 160 at most)\n", a, b, d);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* 0.5.0: ball gate R12, watch frames R13 (sections 8.3, 8.4)                                                  */

static void test_gate(void)
{
    const int64_t S = 1000000;
    watch_gate_state_t g;
    memset(&g, 0, sizeof(g));
    /* the start of the session */
    watch_gate_start(&g, STROBE_MODE_NORMAL, 1);
    CHECK(g.gate == WATCH_GATE_CLOSED);
    watch_gate_start(&g, STROBE_MODE_NORMAL, 0);
    CHECK(g.gate == WATCH_GATE_NONE);
    watch_gate_start(&g, STROBE_MODE_BENCH, 1);   /* bench arm has no gate */
    CHECK(g.gate == WATCH_GATE_NONE);
    watch_gate_start(&g, STROBE_MODE_BENCH, 0);
    CHECK(g.gate == WATCH_GATE_NONE);

    /* no gate (bench, ball_gate 0): every trigger starts a shot, nothing is gated (0.4.0 behaviour) */
    g.gated = 0;
    CHECK(watch_trigger(&g, 10 * S) == WATCH_TRIG_SHOT && g.gated == 0);
    watch_gate_open(&g, 10 * S, 120);   /* never opens without a gate */
    CHECK(g.gate == WATCH_GATE_NONE);

    /* a trigger with the gate closed is gated and counted */
    watch_gate_start(&g, STROBE_MODE_NORMAL, 1);
    CHECK(watch_trigger(&g, 11 * S) == WATCH_TRIG_GATED && g.gated == 1);
    CHECK(watch_trigger(&g, 12 * S) == WATCH_TRIG_GATED && g.gated == 2);
    /* the gate opens only from CLOSED, for ball_hold_s */
    watch_gate_open(&g, 20 * S, 120);
    CHECK(g.gate == WATCH_GATE_OPEN && g.open_us == 20 * S && g.until_us == 140 * S);
    /* a trigger from before the gate opened (the task saw it late) is gated */
    CHECK(watch_trigger(&g, 20 * S - 1) == WATCH_TRIG_GATED && g.gated == 3);
    CHECK(g.gate == WATCH_GATE_OPEN);
    /* a trigger while open starts a shot (the sequencer then closes the gate: start of a shot) */
    CHECK(watch_trigger(&g, 20 * S) == WATCH_TRIG_SHOT && g.gated == 3);
    CHECK(watch_trigger(&g, 140 * S - 1) == WATCH_TRIG_SHOT);
    CHECK(watch_trigger(&g, 140 * S) == WATCH_TRIG_GATED && g.gated == 4);   /* ball_hold_s passed */
    /* the start of a shot closes the gate */
    CHECK(watch_gate_close(&g) && g.gate == WATCH_GATE_CLOSED);
    CHECK(watch_trigger(&g, 30 * S) == WATCH_TRIG_GATED && g.gated == 5);
    CHECK(!watch_gate_close(&g) && g.gate == WATCH_GATE_CLOSED);   /* already closed: ok, no change */
    /* 'ball absent' closes it */
    watch_gate_open(&g, 40 * S, 120);
    CHECK(watch_gate_close(&g) && g.gate == WATCH_GATE_CLOSED);
    /* ball_hold_s closes it */
    watch_gate_open(&g, 50 * S, 10);
    CHECK(!watch_gate_hold_over(&g, 60 * S - 1) && watch_gate_hold_over(&g, 60 * S));
    CHECK(watch_gate_close(&g) && !watch_gate_hold_over(&g, 70 * S));
    /* 'ball present' while open: the hold does not start again (the caller does not call open) */
    watch_gate_open(&g, 80 * S, 120);
    watch_gate_open(&g, 90 * S, 120);   /* not from CLOSED: no change */
    CHECK(g.open_us == 80 * S && g.until_us == 200 * S);
    /* stop, disarm, a fault, the end of the arm, a restart: the session ends, no gate */
    watch_gate_end(&g);
    CHECK(g.gate == WATCH_GATE_NONE && !watch_gate_hold_over(&g, 300 * S));
    CHECK(watch_gate_name(WATCH_GATE_NONE) == NULL);
    CHECK_STR(watch_gate_name(WATCH_GATE_CLOSED), "closed");
    CHECK_STR(watch_gate_name(WATCH_GATE_OPEN), "open");

    /* R13: watch frames only in a normal arm, READY, ball_gate 1, gate closed, watch_hz > 0 */
    CHECK(watch_frames_run(STROBE_MODE_NORMAL, true, 1, WATCH_GATE_CLOSED, 20));
    CHECK(!watch_frames_run(STROBE_MODE_BENCH, true, 1, WATCH_GATE_CLOSED, 20));   /* bench: no watch frames */
    CHECK(!watch_frames_run(STROBE_MODE_BENCH, true, 1, WATCH_GATE_NONE, 20));
    CHECK(!watch_frames_run(STROBE_MODE_NONE, true, 1, WATCH_GATE_CLOSED, 20));    /* IDLE */
    CHECK(!watch_frames_run(STROBE_MODE_NORMAL, false, 1, WATCH_GATE_CLOSED, 20)); /* shot, lock-out */
    CHECK(!watch_frames_run(STROBE_MODE_NORMAL, true, 0, WATCH_GATE_CLOSED, 20));
    CHECK(!watch_frames_run(STROBE_MODE_NORMAL, true, 1, WATCH_GATE_OPEN, 20));    /* stop before the gate opens */
    CHECK(!watch_frames_run(STROBE_MODE_NORMAL, true, 1, WATCH_GATE_NONE, 20));
    CHECK(!watch_frames_run(STROBE_MODE_NORMAL, true, 1, WATCH_GATE_CLOSED, 0));

    /* 'ball present' */
    const char *why;
    CHECK(watch_ball_present(false, true, STROBE_MODE_NORMAL, 1, WATCH_GATE_CLOSED, &why) == WATCH_BALL_OPEN && !why);
    CHECK(watch_ball_present(false, true, STROBE_MODE_NORMAL, 1, WATCH_GATE_OPEN, &why) == WATCH_BALL_ALREADY && !why);
    CHECK(watch_ball_present(true, false, STROBE_MODE_NONE, 1, WATCH_GATE_NONE, &why) == WATCH_BALL_REFUSE &&
          strstr(why, "IDLE"));
    CHECK(watch_ball_present(false, true, STROBE_MODE_BENCH, 1, WATCH_GATE_NONE, &why) == WATCH_BALL_REFUSE &&
          strstr(why, "bench"));
    CHECK(watch_ball_present(false, true, STROBE_MODE_NORMAL, 0, WATCH_GATE_NONE, &why) == WATCH_BALL_REFUSE &&
          strstr(why, "ball_gate 0"));
    CHECK(watch_ball_present(false, false, STROBE_MODE_NORMAL, 1, WATCH_GATE_CLOSED, &why) == WATCH_BALL_REFUSE &&
          strstr(why, "lock-out"));
    CHECK(watch_ball_present(false, true, STROBE_MODE_NORMAL, 1, WATCH_GATE_NONE, &why) == WATCH_BALL_REFUSE);

    /* recheck R1: the radar hold-off after a gated trigger applies only while the gate is closed */
    CHECK(watch_radar_rearm_us(WATCH_GATE_CLOSED, 5 * S, 250000) == 5 * S + 250000);
    CHECK(watch_radar_rearm_us(WATCH_GATE_OPEN, 5 * S, 250000) == 5 * S);    /* a trigger from before the opening */
    CHECK(watch_radar_rearm_us(WATCH_GATE_NONE, 5 * S, 250000) == 5 * S);
}

static void test_schedule(void)
{
    CHECK(watch_period_us(0) == 0 && watch_period_us(20) == 50000 && watch_period_us(3) == 333333 &&
          watch_period_us(1) == 1000000 && watch_period_us(7) == 142857);
    const int64_t T0 = 7000000;
    const uint32_t P = 50000;
    CHECK(watch_frame_due_us(T0, P, 0) == T0 && watch_frame_due_us(T0, P, 57) == T0 + 57 * 50000);
    /* on time: the next index */
    CHECK(watch_next_index(T0, P, -1, T0 - 5000) == 0);
    CHECK(watch_next_index(T0, P, 0, T0 + 1000) == 1);
    /* late by a quarter period or less: not skipped (the frame comes late) */
    CHECK(watch_next_index(T0, P, 0, T0 + 50000 + 12500) == 1);
    /* late by more than a quarter period: skipped, no catch-up, the index counts by the schedule */
    CHECK(watch_next_index(T0, P, 0, T0 + 50000 + 12501) == 2);
    CHECK(watch_next_index(T0, P, 0, T0 + 1000000) == 20);   /* frame 20 is due now */
    CHECK(watch_next_index(T0, P, 0, T0 + 1012500) == 20);   /* 12.5 ms late: not skipped */
    CHECK(watch_next_index(T0, P, 0, T0 + 1012501) == 21);
    CHECK(!watch_frame_too_late(T0, P, T0 + 12500) && watch_frame_too_late(T0, P, T0 + 12501));
    CHECK(!watch_frame_too_late(T0, P, T0 - 100));
    /* the same constant in both functions; an odd period: period / 4 rounded down (52631 / 4 = 13157) */
    CHECK(!watch_frame_too_late(T0, 52631, T0 + 13157) && watch_frame_too_late(T0, 52631, T0 + 13158));
    CHECK(watch_next_index(T0, 52631, 0, T0 + 52631 + 13157) == 1 && watch_next_index(T0, 52631, 0, T0 + 52631 + 13158) == 2);
    CHECK(watch_next_index(T0, P, 30, T0 + 100000) == 31);  /* never back */
    /* the due time of the result is never late by more than one period */
    bool ok = true;
    for (int64_t now = T0 - 100000; now < T0 + 3000000; now += 7919) {
        for (int64_t after = -1; after < 70; after += 7) {
            int64_t i = watch_next_index(T0, P, after, now);
            int64_t due = watch_frame_due_us(T0, P, i);
            /* not late by more than P / 4, and the frame before it (if skipped) was late by more than P / 4;
             * then round((trigger - start) / period) is i with a margin of P / 4 for the app */
            ok = ok && i > after && (now - due <= (int64_t)(P / 4)) &&
                 (i == after + 1 || now - (due - P) > (int64_t)(P / 4));
        }
    }
    CHECK(ok);
    /* lit frames: 0, N, 2N ... */
    CHECK(watch_frame_lit(0, 2) && !watch_frame_lit(1, 2) && watch_frame_lit(2, 2) && watch_frame_lit(40, 2));
    CHECK(!watch_frame_lit(0, 0) && !watch_frame_lit(5, 0));
    CHECK(watch_frame_lit(9, 3) && !watch_frame_lit(10, 3) && watch_frame_lit(7, 1));
    /* R11 by the schedule: every permitted pair gives lit frames 100 ms or more apart */
    bool sched_ok = true;
    for (uint32_t hz = 1; hz <= WATCH_HZ_MAX; hz++) {
        for (uint32_t div = 1; div <= WATCH_DIV_MAX; div++) {
            if (watch_check_rate(hz, div) == NULL) {
                sched_ok = sched_ok && (uint64_t)div * watch_period_us(hz) >= WATCH_LIT_SPACING_MIN_US &&
                           (uint64_t)div * watch_period_us(hz) > STROBE_WATCH_PERIOD_MIN_US;
            }
        }
    }
    CHECK(sched_ok);
    /* the flash waits for 100 ms + margin after the last watch flash (jitter of the shutter signals) */
    /* the flash plan: never more than 200 us late; else no flash (counted as 'late') */
    int64_t at = 0;
    CHECK(watch_flash_plan(1000, false, 0, &at) && at == 1000);
    CHECK(watch_flash_plan(250000, true, 100000, &at) && at == 250000);          /* 150 ms after: as planned */
    CHECK(watch_flash_plan(200050, true, 100000, &at) && at == 200050);          /* exactly 100 ms + margin */
    CHECK(watch_flash_plan(200000, true, 100000, &at) && at == 200050);          /* moved 50 us */
    CHECK(watch_flash_plan(199850, true, 100000, &at) && at == 200050);          /* moved 200 us */
    CHECK(!watch_flash_plan(199849, true, 100000, &at));                        /* 201 us: no flash */
    CHECK(!watch_flash_plan(150000, true, 100000, &at));
}

static void test_watch_settings(void)
{
    settings_t s;
    settings_defaults(&s);
    /* defaults: the feature is off, as 0.4.0 */
    CHECK(s.watch_hz == 0 && s.watch_flash_div == 0 && s.watch_flash_width_us == 12 && s.ball_gate == 0 &&
          s.ball_hold_s == 120);
    watch_gate_state_t g;
    memset(&g, 0, sizeof(g));
    watch_gate_start(&g, STROBE_MODE_NORMAL, s.ball_gate);
    CHECK(g.gate == WATCH_GATE_NONE && watch_trigger(&g, 1) == WATCH_TRIG_SHOT && g.gated == 0);
    CHECK(!watch_frames_run(STROBE_MODE_NORMAL, true, s.ball_gate, g.gate, s.watch_hz));
    /* ranges */
    CHECK(settings_apply(&s, "watch_hz", "21") != NULL && s.watch_hz == 0);
    CHECK(settings_apply(&s, "watch_flash_div", "21") != NULL);
    CHECK(settings_apply(&s, "watch_flash_width_us", "0") != NULL && settings_apply(&s, "watch_flash_width_us", "41") != NULL);
    CHECK(settings_apply(&s, "ball_gate", "2") != NULL);
    CHECK(settings_apply(&s, "ball_hold_s", "9") != NULL && settings_apply(&s, "ball_hold_s", "601") != NULL);
    CHECK(settings_apply(&s, "ball_hold_s", "10") == NULL && settings_apply(&s, "ball_hold_s", "600") == NULL);
    CHECK(settings_apply(&s, "watch_flash_width_us", "40") == NULL && s.watch_flash_width_us == 40);
    /* the rate rule, checked with the current value of the other setting */
    settings_defaults(&s);
    CHECK(settings_apply(&s, "watch_hz", "20") == NULL && s.watch_hz == 20);          /* div 0: no flashes */
    CHECK(settings_apply(&s, "watch_flash_div", "1") != NULL && s.watch_flash_div == 0); /* 20 per second */
    CHECK(settings_apply(&s, "watch_flash_div", "2") != NULL && s.watch_flash_div == 0); /* exactly 10/s: refused */
    CHECK(settings_apply(&s, "watch_flash_div", "3") == NULL && s.watch_flash_div == 3); /* 6.7 per second */
    CHECK(settings_apply(&s, "watch_hz", "0") == NULL && settings_apply(&s, "watch_flash_div", "2") == NULL);
    CHECK(settings_apply(&s, "watch_hz", "20") != NULL && s.watch_hz == 0);
    CHECK(settings_apply(&s, "watch_hz", "19") == NULL && s.watch_hz == 19);           /* 9.5/s: 105262 us */
    CHECK(settings_apply(&s, "watch_hz", "0") == NULL);
    CHECK(settings_apply(&s, "watch_flash_div", "1") == NULL);
    CHECK(settings_apply(&s, "watch_hz", "10") != NULL && s.watch_hz == 0);            /* 100000 us: refused */
    CHECK(settings_apply(&s, "watch_hz", "9") == NULL);                                /* 111111 us */
    CHECK(watch_check_rate(20, 2) != NULL && watch_check_rate(10, 1) != NULL && watch_check_rate(19, 2) == NULL);
    CHECK(watch_check_rate(9, 1) == NULL && watch_check_rate(20, 3) == NULL);
    /* the app sequence (contract section 3) */
    settings_defaults(&s);
    CHECK(settings_apply(&s, "watch_flash_div", "2") == NULL && settings_apply(&s, "watch_hz", "19") == NULL &&
          settings_apply(&s, "watch_flash_width_us", "12") == NULL && settings_apply(&s, "ball_gate", "1") == NULL &&
          settings_apply(&s, "ball_hold_s", "120") == NULL);
    const char *rate = watch_check_rate(20, 1);
    CHECK(rate != NULL && strstr(rate, "Lower the rate first"));
    CHECK(watch_check_rate(20, 0) == NULL && watch_check_rate(0, 1) == NULL);
    /* only in IDLE with the strobe disarmed */
    CHECK(settings_check_when("watch_hz", true, false, false) == NULL);
    CHECK_STR(settings_check_when("watch_hz", false, true, false), "change the watch settings while the strobe is disarmed.");
    CHECK(settings_check_when("ball_gate", false, false, false) != NULL);   /* READY, shot, lock-out */
    CHECK(settings_check_when("ball_hold_s", true, true, false) != NULL);   /* IDLE, but 'arm' */
    CHECK(settings_check_when("watch_flash_div", false, true, false) != NULL);
    CHECK(settings_check_when("watch_flash_width_us", false, true, false) != NULL);
    CHECK(settings_check_when("flash_count", false, true, false) == NULL);   /* the other settings: as 0.4.0 */
    CHECK(settings_check_when("auto_limit_s", false, true, false) == NULL);
    /* 'ball present' wait: trigger_high_us + shutter_timeout_us + the time to the flash + width + margin */
    settings_defaults(&s);
    CHECK(watch_ball_wait_ms(&s) == (1000 + 20000 + 200 + 12 + 999) / 1000 + WATCH_BALL_MARGIN_MS);
    s.camera_sync = CAMERA_SYNC_DELAY;
    CHECK(watch_ball_wait_ms(&s) == (1000 + 20000 + 2000 + 12 + 999) / 1000 + WATCH_BALL_MARGIN_MS);
}

/* 0.8.0: the three calibration settings (section 11.1). */
static void test_cal_settings(void)
{
    settings_t s;
    settings_defaults(&s);
    CHECK(s.cal_flash_count == 8 && s.cal_flash_width_us == 40 && s.cal_flash_period_us == 1500);
    CHECK(settings_check(&s) == NULL);
    /* after the last setting of 0.7.0, in this sequence, at the end of the list */
    int first = settings_index("mic_blank") + 1;
    CHECK(settings_index("cal_flash_count") == first && settings_index("cal_flash_width_us") == first + 1 &&
          settings_index("cal_flash_period_us") == first + 2 && settings_count() >= (size_t)first + 3);
    /* the ranges */
    CHECK(settings_apply(&s, "cal_flash_count", "0") != NULL && settings_apply(&s, "cal_flash_count", "17") != NULL);
    CHECK(settings_apply(&s, "cal_flash_width_us", "0") != NULL && settings_apply(&s, "cal_flash_width_us", "41") != NULL);
    CHECK(settings_apply(&s, "cal_flash_period_us", "400") != NULL &&
          settings_apply(&s, "cal_flash_period_us", "100001") != NULL);
    CHECK(s.cal_flash_count == 8 && s.cal_flash_width_us == 40 && s.cal_flash_period_us == 1500);
    CHECK(settings_apply(&s, "cal_flash_count", "16") == NULL && s.cal_flash_count == 16);
    CHECK(settings_apply(&s, "cal_flash_period_us", "440") == NULL && s.cal_flash_period_us == 440);
    CHECK(settings_apply(&s, "cal_flash_width_us", "1") == NULL && settings_apply(&s, "cal_flash_period_us", "401") == NULL);
    /* the three values together, as the flash settings of a shot: the text of strobe_check_sequence() */
    settings_defaults(&s);
    CHECK_STR(STR0(settings_apply(&s, "cal_flash_period_us", "439")), "The period must be at least the width plus 400 us.");
    CHECK_STR(STR0(settings_apply(&s, "cal_flash_period_us", "71423")),
              "The sequence is longer than 500 ms: (count - 1) x period + width must be 500000 us or less.");
    CHECK(settings_apply(&s, "cal_flash_period_us", "71422") == NULL);   /* 7 x 71422 + 40 = 499994 */
    /* the settings of a shot and of a calibration frame do not change each other */
    settings_defaults(&s);
    CHECK(settings_apply(&s, "flash_count", "3") == NULL && s.cal_flash_count == 8);
    CHECK(settings_apply(&s, "cal_flash_width_us", "20") == NULL && s.flash_width_us == 12 && s.watch_flash_width_us == 12);
    /* at any time: not a watch setting */
    CHECK(settings_check_when("cal_flash_count", false, true, false) == NULL &&
          settings_check_when("cal_flash_width_us", false, true, false) == NULL &&
          settings_check_when("cal_flash_period_us", false, true, false) == NULL);
}

/* 0.11.0 (issue #413, controller-link.md section 12.4): the settings of the radar detector. */
static void test_radar_settings(void)
{
    static const char *const names[] = { "radar_detector", "radar_min_hz", "radar_max_hz", "radar_dir_ratio",
                                         "radar_direction", "radar_track_hz" };
    settings_t s;
    settings_defaults(&s);
    CHECK(s.radar_detector == 1 && s.radar_min_hz == 1050 && s.radar_max_hz == 10000 && s.radar_dir_ratio == 2.0f &&
          s.radar_direction == -1 && s.radar_track_hz == 0);
    CHECK(settings_check(&s) == NULL);
    int first = settings_index("cal_flash_period_us") + 1;
    for (int k = 0; k < 6; k++) {
        CHECK(settings_index(names[k]) == first + k && settings_is_radar_detector(names[k]));
        /* only in IDLE with the strobe disarmed */
        CHECK(settings_check_when(names[k], true, false, false) == NULL);
        CHECK_STR(STR0(settings_check_when(names[k], false, false, false)), RADAR_SETTING_REFUSAL);
        CHECK_STR(STR0(settings_check_when(names[k], true, true, false)), RADAR_SETTING_REFUSAL);
        CHECK_STR(STR0(settings_check_when(names[k], false, true, false)), RADAR_SETTING_REFUSAL);
    }
    CHECK(settings_check_when("radar_threshold", false, true, false) == NULL && settings_check_when("radar_blocks", false, true, false) == NULL);
    CHECK(settings_check_when(NULL, false, true, false) == NULL && !settings_is_radar_detector("radar_enable"));
    CHECK_STR(STR0(settings_check_when("watch_hz", false, true, false)), WATCH_SETTING_REFUSAL);
    /* the ranges */
    const struct { const char *name, *low, *high, *under, *over; } range[] = {
        { "radar_detector", "0", "1", "-1", "2" },          { "radar_min_hz", "200", "5000", "199", "5001" },
        { "radar_max_hz", "1000", "23800", "999", "23801" }, { "radar_dir_ratio", "0", "100", "-1", "100.1" },
        { "radar_direction", "-1", "1", "-2", "2" },         { "radar_track_hz", "0", "10000", "-1", "10001" },
    };
    for (size_t k = 0; k < sizeof(range) / sizeof(range[0]); k++) {
        old_defaults(&s);
        if (strcmp(range[k].name, "radar_max_hz") == 0) s.radar_min_hz = 200;   /* the band rule permits 1000 Hz */
        const settings_t before = s;
        CHECK(settings_apply(&s, range[k].name, range[k].under) != NULL);
        CHECK(settings_apply(&s, range[k].name, range[k].over) != NULL);
        CHECK(memcmp(&s, &before, sizeof(s)) == 0);
        CHECK(settings_apply(&s, range[k].name, range[k].low) == NULL);
        CHECK(settings_apply(&s, range[k].name, range[k].high) == NULL);
    }
    /* the signed value: text, value, JSON, table line */
    old_defaults(&s);
    char v[24], line[200];
    CHECK(settings_apply(&s, "radar_direction", "1") == NULL && s.radar_direction == 1);
    CHECK(settings_apply(&s, "radar_direction", "0") == NULL && s.radar_direction == 0);
    CHECK(settings_apply(&s, "radar_direction", "-1") == NULL && s.radar_direction == -1);
    CHECK(settings_format(&s, "radar_direction", v, sizeof(v)));
    CHECK_STR(v, "-1");
    CHECK(settings_line(&s, (size_t)settings_index("radar_direction"), line, sizeof(line)));
    CHECK(strstr(line, "radar_direction      -1 ") == line && strstr(line, "(-1 to 1)") != NULL);
    static const char *const bad[] = { "", "-", "--1", "+1", " 1", "1 ", "-x", "1.0", "-1.0", "2147483649", "-4294967295" };
    int32_t out = 7;
    for (size_t k = 0; k < sizeof(bad) / sizeof(bad[0]); k++) {
        CHECK(!settings_parse_i32(bad[k], -1, 1, &out) && out == 7);
    }
    CHECK(!settings_parse_i32(NULL, -1, 1, &out) && out == 7);
    CHECK(settings_parse_i32("-0", -1, 1, &out) && out == 0);
    CHECK(settings_parse_i32("-999999999", INT32_MIN, INT32_MAX, &out) && out == -999999999);
    s.radar_direction = -2;
    CHECK(settings_check(&s) != NULL);
    s.radar_direction = 2;
    CHECK(settings_check(&s) != NULL);
    /* the band: 200 Hz or more */
    old_defaults(&s);
    CHECK(settings_apply(&s, "radar_max_hz", "1700") == NULL && s.radar_max_hz == 1700);
    CHECK_STR(STR0(settings_apply(&s, "radar_max_hz", "1699")), "radar_max_hz must be radar_min_hz plus 200 Hz or more.");
    CHECK_STR(STR0(settings_apply(&s, "radar_min_hz", "1501")), "radar_max_hz must be radar_min_hz plus 200 Hz or more.");
    CHECK(s.radar_max_hz == 1700 && s.radar_min_hz == 1500);
}

/* The exact text of the new records (the report and controller-link.md section 8 use these). */
static void test_records_exact(void)
{
    jsonw_t w;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_watch_start(&w, 123456789, 52631, 2, 12);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"watch\",\"ev\":\"start\",\"start_us\":123456789,\"period_us\":52631,\"flash_div\":2,"
                     "\"width_us\":12}");
    link_watch_counts_t c = { .frames = 19, .flashes = 10, .no_shutter = 0, .late = 0, .gated = 0 };
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_watch_tick(&w, &c);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"watch\",\"ev\":\"tick\",\"frames\":19,\"flashes\":10,\"no_shutter\":0,\"late\":0,"
                     "\"gated\":0}");
    link_watch_counts_t c2 = { .frames = 57, .flashes = 29, .no_shutter = 0, .late = 0, .gated = 1 };
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_watch_stop(&w, &c2, "ball present");
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"watch\",\"ev\":\"stop\",\"frames\":57,\"flashes\":29,\"no_shutter\":0,\"late\":0,"
                     "\"gated\":1,\"why\":\"ball present\"}");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_state_ready(&w, "normal", 300, LINK_GATE_CLOSED, true);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"state\",\"state\":\"ready\",\"mode\":\"normal\",\"seconds\":300,\"gate\":\"closed\","
                     "\"watch\":true}");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_state_ready(&w, "bench", 60, LINK_GATE_NULL, false);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"state\",\"state\":\"ready\",\"mode\":\"bench\",\"seconds\":60,\"gate\":null,"
                     "\"watch\":false}");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_hello(&w, "0.9.0", 5000000, 7, 16, "power_on", 0);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"hello\",\"fw\":\"0.9.0\",\"proto\":11,\"now_us\":5000000,\"boot\":7,\"ring_s\":16,"
                     "\"reset\":\"power_on\",\"failed\":[]}");
    /* 0.9.0, section 12: the health. All parts failed, the longest reset word. */
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_hello(&w, "0.9.0", 5000000, UINT32_MAX, 16, "deep_sleep", UINT32_MAX);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"hello\",\"fw\":\"0.9.0\",\"proto\":11,\"now_us\":5000000,\"boot\":4294967295,"
                     "\"ring_s\":16,\"reset\":\"deep_sleep\",\"failed\":[\"adc\",\"strobe\",\"link\",\"camera\","
                     "\"mic\",\"radar\",\"sequencer\",\"dump\"]}");
    /* The set that app_main() makes: only the parts that did not start, always in the same sequence. */
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_hello(&w, "0.9.0", 1, 2, 16, "brownout",
                link_part_bit(LINK_PART_RADAR, true) | link_part_bit(LINK_PART_DUMP, false)
                    | link_part_bit(LINK_PART_MIC, true));
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"hello\",\"fw\":\"0.9.0\",\"proto\":11,\"now_us\":1,\"boot\":2,\"ring_s\":16,"
                     "\"reset\":\"brownout\",\"failed\":[\"mic\",\"radar\"]}");
    CHECK(link_part_name(LINK_PART_COUNT) == NULL);
    /* A version that is too long is cut at LINK_FW_MAX (32) characters. */
    CHECK(LINK_FW_MAX == 32);
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_hello(&w, "0.9.0-a-version-that-is-longer-than-32-characters", 1, 2, 16, "power_on", 0);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"hello\",\"fw\":\"0.9.0-a-version-that-is-longer-t\",\"proto\":11,\"now_us\":1,"
                     "\"boot\":2,\"ring_s\":16,\"reset\":\"power_on\",\"failed\":[]}");
    /* 0.8.0: the records of 'calframes' (section 11.4) */
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_cal_start(&w, 1, 8, 123456789, 8, 40, 1500, 0);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"cal\",\"ev\":\"start\",\"cal\":1,\"frames\":8,\"start_us\":123456789,\"period_us\":255000,"
                     "\"flash\":{\"count\":8,\"width_us\":40,\"period_us\":1500},\"used\":0,\"max\":16,\"window_s\":60}");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_cal_end(&w, 1, 8, 64, true, NULL);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"cal\",\"ev\":\"end\",\"cal\":1,\"frames\":8,\"flashes\":64,\"complete\":true,\"reason\":null}");
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_cal_end(&w, 2, 0, 0, false, CAL_TEXT_NOT_READY);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"cal\",\"ev\":\"end\",\"cal\":2,\"frames\":0,\"flashes\":0,\"complete\":false,"
                     "\"reason\":\"The sequencer was not in READY with the closed ball gate.\"}");
    static shot_record_t cr;
    memset(&cr, 0, sizeof(cr));
    settings_defaults(&cr.set);
    cr.set.flash_count = 2;
    cr.set.flash_width_us = 40;
    cr.set.flash_period_us = 1500;
    cr.t_camera_us = 123456790;
    for (int k = 0; k < 2; k++) {
        cr.shutter[k].open_us = 123458790;
        cr.shutter[k].close_us = 123471290;
        cr.shutter[k].n_total = 2;
    }
    cr.n_flash = 2;
    cr.flash_us[0] = 123459000;
    cr.flash_us[1] = 123460500;
    cr.bank_mv = 14480;
    cr.bank_t_us = 123400000;
    cr.flashes_in_exposure = shot_flashes_in_exposure(&cr);
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_calframe(&w, 1, 0, 8, &cr);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"calframe\",\"cal\":1,\"frame\":0,\"of\":8,\"camera_us\":123456790,"
                     "\"shutter_a\":{\"open_us\":123458790,\"close_us\":123471290,\"edges\":2,\"edge_us\":[],\"edge_level\":[]},"
                     "\"shutter_b\":{\"open_us\":123458790,\"close_us\":123471290,\"edges\":2,\"edge_us\":[],\"edge_level\":[]},"
                     "\"flash_us\":[123459000,123460500],\"flash_error\":null,"
                     "\"flash\":{\"count\":2,\"width_us\":40,\"period_us\":1500,\"delay_us\":200},\"camera_sync\":\"strobe\","
                     "\"flags\":{\"flashes_in_exposure\":true,\"shutter_timeout\":false,\"shutter_a_seen\":true,"
                     "\"shutter_b_seen\":true},\"bank_mv\":14480,\"bank_t_us\":123400000}");
    if (s_lines != NULL) fprintf(s_lines, "@%s\n", s_buf);
    cr.n_flash = 0;   /* no flash, no shutter, no bank value */
    cr.flash_error = "The strobe is not armed.";
    cr.shutter[0].open_us = cr.shutter[0].close_us = INT64_MIN;
    cr.bank_mv = -1;
    cr.bank_t_us = INT64_MIN;
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_calframe(&w, 1, 7, 8, &cr);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "\"flash_us\":[],\"flash_error\":\"The strobe is not armed.\",\"flash\":") != NULL &&
          strstr(s_buf, "\"shutter_a_seen\":false,\"shutter_b_seen\":true},\"bank_mv\":null,\"bank_t_us\":null}") != NULL);
    CHECK_STR(link_src_name(LINK_SRC_MANUAL), "manual");
    /* the record dump_gated: [time, source], oldest first; also an empty list */
    int64_t gus[3] = { 41000000, 41500000, 42000000 };
    uint32_t gsrc[3] = { LINK_SRC_RADAR, LINK_SRC_MIC, LINK_SRC_MANUAL };
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_dump_gated(&w, gus, gsrc, 3);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"dump_gated\",\"gated\":[[41000000,\"radar\"],[41500000,\"mic\"],[42000000,\"manual\"]]}");
    if (s_lines != NULL) fprintf(s_lines, "@%s\n", s_buf);
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_dump_gated(&w, gus, gsrc, 0);
    jsonw_end_obj(&w);
    CHECK_STR(s_buf, "{\"t\":\"dump_gated\",\"gated\":[]}");
    /* 64 entries at most */
    static int64_t many[100];
    static uint32_t msrc[100];
    for (int k = 0; k < 100; k++) { many[k] = k; msrc[k] = LINK_SRC_MIC; }
    jsonw_init(&w, s_buf, sizeof(s_buf));
    jsonw_begin_obj(&w);
    linkf_dump_gated(&w, many, msrc, 100);
    jsonw_end_obj(&w);
    CHECK(strstr(s_buf, "[63,\"mic\"]]}") != NULL && strstr(s_buf, "[64,") == NULL);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Review B1: a long model of the watch flash timing of watch_frame() with the pure functions (as the reviewers'  */
/* sim_drift). c: time from the planned time to the real start of the pulse; L: lateness of the start estimate.  */

typedef struct { int lit, flashes, late, refused, outside; int64_t max_move; } sim_t;

static sim_t sim_watch(uint32_t hz, uint32_t div, int64_t c, int64_t L, int64_t exposure, int64_t seconds)
{
    sim_t r = { 0, 0, 0, 0, 0, 0 };
    uint32_t period = watch_period_us(hz);
    const uint32_t width = 40;
    int64_t start = 1000000, last_idx = -1, now = start - 5000;
    bool have = false, any_w = false;
    int64_t last_seq = 0, last_w = 0;
    uint32_t rnd = 12345;
    while (now < start + seconds * 1000000) {
        int64_t idx = watch_next_index(start, period, last_idx, now);
        int64_t due = watch_frame_due_us(start, period, idx);
        if (now < due) now = due;
        last_idx = idx;
        if (watch_frame_too_late(due, period, now)) continue;
        int64_t t_cam = now;
        rnd = rnd * 1103515245u + 12345u;
        int64_t open = t_cam + 100 + (int64_t)((rnd >> 16) % 7) - 3;   /* shutter jitter +/- 3 us */
        int64_t close = open + exposure;
        if (watch_frame_lit(idx, div)) {
            r.lit++;
            int64_t nominal = open + 200, at = 0;
            if (!watch_flash_plan(nominal, have, last_seq, &at)) {
                r.late++;
            } else {
                if (now < at) now = at;
                if (strobe_check_watch_flash(true, STROBE_MODE_NORMAL, false, width, now, false, 0, any_w, last_w) != NULL) {
                    r.refused++;
                } else {
                    int64_t actual = now + c;
                    int64_t est = actual + L;           /* the estimate of strobe.c is late, never early */
                    any_w = have = true;
                    last_w = last_seq = est;
                    r.flashes++;
                    if (actual - nominal > r.max_move) r.max_move = actual - nominal;
                    if (actual < open || actual + width > close) r.outside++;
                    now = actual + width + 1;
                }
            }
        }
        int64_t end = t_cam + 1000 > close ? t_cam + 1000 : close;
        if (now < end) now = end;
        now += 20;   /* loop overhead */
    }
    return r;
}

static void test_drift(void)
{
    /* the app values (contract section 7): 19 Hz, every 2nd frame, 10 minutes: no drift, no late, no refusal */
    sim_t a = sim_watch(19, 2, 30, 5, 1000, 600);
    CHECK(a.lit > 5600 && a.flashes == a.lit && a.late == 0 && a.refused == 0 && a.outside == 0 && a.max_move <= 30);
    printf("drift model 19/2, 600 s: %d lit, %d flashes, %d late, %d refused, %d outside, largest move %lld us\n",
           a.lit, a.flashes, a.late, a.refused, a.outside, (long long)a.max_move);
    /* slower interrupt: also no late */
    sim_t b = sim_watch(19, 2, 100, 50, 1000, 120);
    CHECK(b.late == 0 && b.refused == 0 && b.outside == 0);
    /* a forced spacing of exactly 100 ms (20/2, refused by the settings): flashes move at most 200 us (plus c), some
     * frames are 'late' with no flash, and no flash is outside its own exposure; the strobe never refuses */
    CHECK(watch_check_rate(20, 2) != NULL);
    sim_t f = sim_watch(20, 2, 30, 5, 1000, 120);
    CHECK(f.late > 0 && f.flashes > 0 && f.refused == 0 && f.outside == 0 && f.max_move <= 200 + 30);
    printf("drift model 20/2 (forced), 120 s: %d lit, %d flashes, %d late, %d refused, %d outside, largest move %lld us\n",
           f.lit, f.flashes, f.late, f.refused, f.outside, (long long)f.max_move);
}

/* Review M4: the gated triggers of a dump in time order */
static void test_sort(void)
{
    int64_t t[6] = { 41500000, 41480000, 41600000, 41597000, 41000000, 41600000 };
    uint32_t g[6] = { LINK_SRC_MANUAL, LINK_SRC_MIC, LINK_SRC_RADAR, LINK_SRC_MIC, LINK_SRC_RADAR, LINK_SRC_MIC };
    evring_sort(t, g, 6);
    CHECK(t[0] == 41000000 && g[0] == LINK_SRC_RADAR && t[1] == 41480000 && g[1] == LINK_SRC_MIC &&
          t[2] == 41500000 && g[2] == LINK_SRC_MANUAL && t[3] == 41597000 && t[4] == 41600000 &&
          g[4] == LINK_SRC_RADAR && g[5] == LINK_SRC_MIC);   /* stable for equal times */
    evring_sort(t, NULL, 0);
    /* 64 entries in reverse order */
    int64_t r[64];
    uint32_t rg[64];
    for (int k = 0; k < 64; k++) { r[k] = 1000 - k; rg[k] = (uint32_t)k; }
    evring_sort(r, rg, 64);
    bool ok = true;
    for (int k = 1; k < 64; k++) ok = ok && r[k - 1] < r[k];
    CHECK(ok && rg[0] == 63 && rg[63] == 0);
}

/* 0.5.0: 'stop' and 'disarm' during a wait of the console (section 8.4) */
static void test_urgent(void)
{
#define URG(s) cmdreq_urgent((s), sizeof(s) - 1)
    CHECK(URG("stop") == CMDREQ_URGENT_STOP);
    CHECK(URG("  stop  ") == CMDREQ_URGENT_STOP);
    CHECK(URG("stop now") == CMDREQ_URGENT_STOP);       /* 'stop' ignores its arguments */
    CHECK(URG("@12 stop") == CMDREQ_URGENT_STOP);
    CHECK(URG("@999999 disarm") == CMDREQ_URGENT_DISARM);
    CHECK(URG("disarm") == CMDREQ_URGENT_DISARM);
    CHECK(URG("sto\x7fop") == CMDREQ_URGENT_STOP);      /* backspace */
    CHECK(URG("\x1b[Astop") == CMDREQ_URGENT_STOP);     /* arrow key skipped */
    CHECK(URG("xx\x03stop") == CMDREQ_URGENT_STOP);     /* Ctrl-C clears */
    CHECK(URG("stopx") == CMDREQ_URGENT_NONE);
    CHECK(URG("ball present") == CMDREQ_URGENT_NONE);
    CHECK(URG("@0 stop") == CMDREQ_URGENT_NONE);        /* not a correct request: no ack, the line reader refuses */
    CHECK(URG("") == CMDREQ_URGENT_NONE);
    char longline[200];
    memset(longline, ' ', sizeof(longline));
    memcpy(longline, "stop", 4);
    CHECK(cmdreq_urgent(longline, sizeof(longline)) == CMDREQ_URGENT_NONE);   /* > 127: the reader refuses it */
    /* review F4: an overlong line, then Ctrl-C, then 'stop': the line reader runs 'stop', so it is urgent */
    char cl[200];
    memset(cl, 'x', 150);
    memcpy(cl + 150, "\x03stop", 5);
    CHECK(cmdreq_urgent(cl, 155) == CMDREQ_URGENT_STOP);
    /* the other direction: 'stop' + escape sequences + 'ping' is the command 'stopping' for the reader: not urgent */
    char es[200];
    size_t n = 0;
    memcpy(es, "stop", 4); n = 4;
    for (int k = 0; k < 40; k++) { memcpy(es + n, "\x1b[A", 3); n += 3; }
    memcpy(es + n, "ping", 4); n += 4;
    CHECK(cmdreq_urgent(es, n) == CMDREQ_URGENT_NONE);
    /* too long, then backspaces: still too long for the reader (it ignores backspace then) */
    char bs[140];
    memset(bs, 'y', 130);
    memset(bs + 130, 0x7f, 10);
    CHECK(cmdreq_urgent(bs, 140) == CMDREQ_URGENT_NONE);
    /* The limit of the line: 127 characters that start with 'stop' are a line (urgent); 128 are too long (NONE). */
    char edge[128];
    memset(edge, 'x', sizeof(edge));
    memcpy(edge, "stop ", 5);
    CHECK(cmdreq_urgent(edge, 127) == CMDREQ_URGENT_STOP);
    CHECK(cmdreq_urgent(edge, 128) == CMDREQ_URGENT_NONE);
#undef URG
}

/* ---------------------------------------------------------------------------------------------------------- */
/* The line reader of the console (cmdreq_reader_feed(), used by cmdline.c)                                     */

/*
 * Feeds n bytes to r as cmdline.c does and writes what the console sends into wire (ECHO: the byte; ERASE: "\b \b";
 * CANCEL: "^C\n" and the prompt "> "). Each complete line goes into lines as "[<line>]" with the marks
 * "L" (too long) and "Q" (no echo, a request) after it; then cmdreq_reader_next(), as line_done(). Returns the
 * number of lines.
 */
static char s_wire[2048];
static char s_rlines[2048];
static int reader_run(cmdreq_reader_t *r, const char *in, size_t n)
{
    int count = 0;
    s_wire[0] = '\0';
    s_rlines[0] = '\0';
    for (size_t k = 0; k < n; k++) {
        char c = in[k];
        size_t w = strlen(s_wire);
        switch (cmdreq_reader_feed(r, c)) {
        case CMDREQ_READ_ECHO:   s_wire[w] = c; s_wire[w + 1] = '\0'; break;
        case CMDREQ_READ_ERASE:  strcat(s_wire, "\b \b"); break;
        case CMDREQ_READ_CANCEL: strcat(s_wire, "^C\n> "); break;
        case CMDREQ_READ_LINE: {
            CHECK(strlen(r->line) == r->len);   /* NUL-terminated at the line end */
            size_t m = strlen(s_rlines);
            snprintf(s_rlines + m, sizeof(s_rlines) - m, "[%s]%s%s", r->line, r->too_long ? "L" : "",
                     r->echo ? "" : "Q");
            cmdreq_reader_next(r);
            count++;
            break;
        }
        default: break;
        }
    }
    return count;
}
#define RUN(r, s) reader_run((r), (s), sizeof(s) - 1)

static void test_reader(void)
{
    cmdreq_reader_t r;
    cmdreq_reader_init(&r);
    CHECK(r.len == 0 && !r.too_long && r.echo && !r.prev_cr);
    /* Line ends: CR, LF, CR LF (one end). LF CR, CR CR and LF LF are two ends. */
    CHECK(RUN(&r, "status\r") == 1); CHECK_STR(s_rlines, "[status]"); CHECK_STR(s_wire, "status");
    CHECK(RUN(&r, "\n") == 0);                              /* the LF of CR LF, in the next read */
    CHECK(RUN(&r, "a\nb\r\nc\r") == 3); CHECK_STR(s_rlines, "[a][b][c]");
    CHECK(RUN(&r, "\n\r") == 1);                            /* LF after CR ignored; then CR: one empty line */
    CHECK(RUN(&r, "\r\r") == 2);                            /* the CR LF rule needs LF: CR CR are two lines */
    CHECK(RUN(&r, "\n\n") == 1);                            /* after CR: the first LF is ignored */
    CHECK(RUN(&r, "\n\n") == 2); CHECK_STR(s_rlines, "[][]");
    CHECK(RUN(&r, "x\r") == 1);
    CHECK(RUN(&r, "\x1b[A\ny\n") == 2); CHECK_STR(s_rlines, "[][y]");   /* a skipped byte ends the CR LF rule */
    /* Backspace (0x08 and 0x7F): removes one character, echo "\b \b"; no effect on an empty line. */
    cmdreq_reader_init(&r);
    CHECK(RUN(&r, "abx\bc\n") == 1); CHECK_STR(s_rlines, "[abc]"); CHECK_STR(s_wire, "abx\b \bc");
    CHECK(RUN(&r, "abx\x7f" "c\n") == 1); CHECK_STR(s_rlines, "[abc]"); CHECK_STR(s_wire, "abx\b \bc");
    CHECK(RUN(&r, "\b\x7f" "a\n") == 1); CHECK_STR(s_rlines, "[a]"); CHECK_STR(s_wire, "a");
    /* Ctrl-C: the line is forgotten, "^C\n" and the prompt. */
    CHECK(RUN(&r, "abc\x03" "d\n") == 1); CHECK_STR(s_rlines, "[d]"); CHECK_STR(s_wire, "abc^C\n> d");
    CHECK(RUN(&r, "\x03\n") == 1); CHECK_STR(s_rlines, "[]"); CHECK_STR(s_wire, "^C\n> ");
    /* Other control bytes, tab and bytes above 0x7E: ignored, no echo. */
    CHECK(RUN(&r, "a\x01\t\x1f\x80\xff" "b\n") == 1); CHECK_STR(s_rlines, "[ab]"); CHECK_STR(s_wire, "ab");
    /* Escape sequences: skipped (review F7). */
    CHECK(RUN(&r, "sta\x1b[Dtus\x1b[1;5C\n") == 1); CHECK_STR(s_rlines, "[status]"); CHECK_STR(s_wire, "status");
    CHECK(RUN(&r, "stop\x1b[\r") == 1); CHECK_STR(s_rlines, "[stop]");   /* CR ends a cut sequence */
    /* A request ('@' first): no echo, also no echo of backspace; the line ends with echo again. */
    CHECK(RUN(&r, "@12 stopx\b\r\n") == 1); CHECK_STR(s_rlines, "[@12 stop]Q"); CHECK_STR(s_wire, "");
    CHECK(r.echo);
    CHECK(RUN(&r, "a\b@1 x\n") == 1); CHECK_STR(s_rlines, "[@1 x]Q"); CHECK_STR(s_wire, "a\b \b");
    CHECK(RUN(&r, "x@1\n") == 1); CHECK_STR(s_rlines, "[x@1]"); CHECK_STR(s_wire, "x@1");   /* '@' later: echo */
    CHECK(RUN(&r, "@5 a\x03" "b\n") == 1); CHECK_STR(s_rlines, "[b]"); CHECK_STR(s_wire, "^C\n> b");
    /* The limit: 127 characters are a line; 128 make it too long (the first 127 are kept, not echoed further). */
    static char big[300];
    memset(big, 'k', 127);
    big[127] = '\n';
    CHECK(reader_run(&r, big, 128) == 1 && strlen(s_rlines) == 129 && strlen(s_wire) == 127);
    memset(big, 'm', 128);
    big[128] = '\b';                                       /* backspace in a line that is too long: no effect */
    big[129] = '\n';
    CHECK(reader_run(&r, big, 130) == 1 && strlen(s_rlines) == 130 && s_rlines[128] == ']' &&
          s_rlines[129] == 'L' && strlen(s_wire) == 127);
    memset(big, 'n', 200);
    memcpy(big + 200, "\x03ok\n", 4);                      /* Ctrl-C clears a line that is too long */
    CHECK(reader_run(&r, big, 204) == 1); CHECK_STR(s_rlines, "[ok]");
    memset(big, '@', 1);
    memset(big + 1, 'q', 199);
    big[200] = '\r';                                       /* a request that is too long: no echo at all */
    CHECK(reader_run(&r, big, 201) == 1 && s_rlines[129] == 'L' && s_rlines[130] == 'Q' && s_wire[0] == '\0');
    /*
     * Issue #340 (not corrected here, it belongs to another task): the CURRENT behaviour. The reader edits these
     * lines into 'ready' and 'flash' commands. A guard on the computer that looks only at the first word lets them
     * pass. If #340 changes the firmware, change these checks with it.
     */
    CHECK(RUN(&r, "stop\b\b\b\b\bready 30\n") == 1); CHECK_STR(s_rlines, "[ready 30]");
    CHECK(RUN(&r, "stop\x7f\x7f\x7f\x7f\x7fready 30\n") == 1); CHECK_STR(s_rlines, "[ready 30]");
    CHECK(RUN(&r, "get \x03ready\n") == 1); CHECK_STR(s_rlines, "[ready]");
    CHECK(RUN(&r, "dump \x03" "flash\n") == 1); CHECK_STR(s_rlines, "[flash]");
    CHECK(RUN(&r, "@3 stop\b\b\b\bready\n") == 1); CHECK_STR(s_rlines, "[@3 ready]Q");
    /* cmdreq_reader_next() keeps the CR LF state: a line end by CR, then LF in the next read, is one end. */
    CHECK(RUN(&r, "a\r") == 1 && r.prev_cr);
    CHECK(RUN(&r, "\nb\n") == 1); CHECK_STR(s_rlines, "[b]");
    /* The limit bytes of the printable range: 0x20 and 0x7E are kept and echoed; 0x1F is ignored; 0x7F is a
     * backspace (it removes the character before it and is not kept). */
    cmdreq_reader_init(&r);
    CHECK(RUN(&r, "a\x20~\x1f" "b\n") == 1); CHECK_STR(s_rlines, "[a ~b]"); CHECK_STR(s_wire, "a ~b");
    CHECK(RUN(&r, "\x20\n") == 1); CHECK_STR(s_rlines, "[ ]"); CHECK_STR(s_wire, " ");
    CHECK(RUN(&r, "~\x7f~\n") == 1); CHECK_STR(s_rlines, "[~]"); CHECK_STR(s_wire, "~\b \b~");
    /* cmdreq_reader_next() keeps the escape state: the rest of a sequence after it is skipped. In the console, CR and
     * LF end a sequence, so the state is NONE at each line end; this checks the contract of cmdreq_reader_next(). */
    cmdreq_reader_init(&r);
    CHECK(RUN(&r, "\x1b[\r") == 1 && r.esc.state == CMDREQ_ESC_NONE);   /* CR ends the cut sequence */
    cmdreq_reader_init(&r);
    CHECK(RUN(&r, "\x1b[1;") == 0 && r.esc.state == CMDREQ_ESC_SEQ);
    cmdreq_reader_next(&r);
    CHECK(r.esc.state == CMDREQ_ESC_SEQ);
    CHECK(RUN(&r, "5Cx\n") == 1); CHECK_STR(s_rlines, "[x]"); CHECK_STR(s_wire, "x");
}
#undef RUN

/* The scan for 'stop' and 'disarm' while a command waits (cmdreq_scan_byte(), used by cmd_wait() in cmdline.c). */
static cmdreq_urgent_t scan_run(cmdreq_scan_t *s, const char *in, size_t n, int *found)
{
    cmdreq_urgent_t last = CMDREQ_URGENT_NONE;
    *found = 0;
    for (size_t k = 0; k < n; k++) {
        cmdreq_urgent_t u = cmdreq_scan_byte(s, in[k]);
        if (u != CMDREQ_URGENT_NONE) {
            CHECK(in[k] == '\r' || in[k] == '\n');   /* only at a line end */
            last = u;
            (*found)++;
        }
    }
    return last;
}
#define SCAN(s, str, f) scan_run((s), (str), sizeof(str) - 1, (f))

static void test_urgent_scan(void)
{
    cmdreq_scan_t s;
    int f;
    cmdreq_scan_reset(&s);
    CHECK(SCAN(&s, "stop", &f) == CMDREQ_URGENT_NONE && f == 0);     /* no line end yet */
    CHECK(SCAN(&s, "\r\n", &f) == CMDREQ_URGENT_STOP && f == 1);     /* CR: stop; LF: an empty line */
    CHECK(SCAN(&s, "get\r\n@7 disarm\n", &f) == CMDREQ_URGENT_DISARM && f == 1);
    CHECK(SCAN(&s, "stop\ndisarm\r", &f) == CMDREQ_URGENT_DISARM && f == 2);
    CHECK(SCAN(&s, "sto\x03stop\n", &f) == CMDREQ_URGENT_STOP && f == 1);   /* Ctrl-C forgets 'sto' */
    CHECK(SCAN(&s, "stop\x03\n", &f) == CMDREQ_URGENT_NONE && f == 0);      /* Ctrl-C forgets 'stop' */
    CHECK(SCAN(&s, "stopp\b\n", &f) == CMDREQ_URGENT_STOP && f == 1);       /* backspace, as the reader */
    CHECK(SCAN(&s, "ready 30\n", &f) == CMDREQ_URGENT_NONE && f == 0);
    /* More than CMDREQ_SCAN_MAX bytes in one line: the rest is not kept, and the line is too long: NONE. */
    static char big[CMDREQ_SCAN_MAX + 20];
    memcpy(big, "stop", 4);
    memset(big + 4, ' ', sizeof(big) - 5);
    big[sizeof(big) - 1] = '\n';
    CHECK(scan_run(&s, big, sizeof(big), &f) == CMDREQ_URGENT_NONE && f == 0);
    CHECK(SCAN(&s, "disarm\n", &f) == CMDREQ_URGENT_DISARM && f == 1);
    cmdreq_scan_reset(&s);
    CHECK(SCAN(&s, "\n", &f) == CMDREQ_URGENT_NONE && f == 0);
}
#undef SCAN

/* ---------------------------------------------------------------------------------------------------------- */
/* 0.6.0, issue #162: per-flash blank of the microphone (blank_logic.h)                                        */

/* Reference: the intervals one by one (a loop over k), as the documents give them. */
static bool blank_ref(const blank_mic_t *b, int64_t t)
{
    if (b->from_us == INT64_MAX) return t <= b->tail_us;
    if (t <= b->tail_us) return true;
    if (t < b->from_us) return false;
    if (!b->plan) return b->until_us == INT64_MAX || t <= b->until_us + (int64_t)b->after_us;
    for (uint32_t k = 0; k < b->count; k++) {
        int64_t a = b->lo_us + (int64_t)k * b->period_us - BLANK_GUARD_US;
        int64_t e = b->hi_us + (int64_t)k * b->period_us + b->width_us + b->after_us;
        if (t >= a && t <= e) return true;
    }
    return false;
}

/* A window with a plan: begin at t0, anchor at a. */
static blank_mic_t blank_seq(int64_t t0, int64_t a, uint32_t after, uint32_t n, uint32_t w, uint32_t p)
{
    blank_mic_t b;
    blank_mic_init(&b);
    blank_mic_begin(&b, t0, after);
    CHECK(blank_mic_check(&b, t0) == BLANK_MIC_WHOLE);     /* the call runs, no plan yet: whole form */
    CHECK(blank_mic_check(&b, a + 5) == BLANK_MIC_WHOLE);
    CHECK(blank_mic_plan(&b, a, n, w, p));
    return b;
}

/* Every interval k: one before its start, the start, the middle, the end, one after its end. hi = a + slack. */
static void blank_check_intervals(const blank_mic_t *b, int64_t a, int64_t hi, uint32_t after, uint32_t n,
                                  uint32_t w, uint32_t p, bool merged)
{
    for (uint32_t k = 0; k < n; k++) {
        int64_t st = a + (int64_t)k * p - BLANK_GUARD_US;
        int64_t en = hi + (int64_t)k * p + w + after;
        if (k == 0 || !merged) CHECK(blank_mic_check(b, st - 1) == BLANK_MIC_NO);   /* before, or the gap */
        if (!merged) {
            CHECK(blank_mic_check(b, st) == k);
            CHECK(blank_mic_check(b, st + (en - st) / 2) == k);   /* no overflow near 2^62 */
            CHECK(blank_mic_check(b, en) == k);
            CHECK(blank_mic_check(b, en + 1) == BLANK_MIC_NO);   /* the gap, or after the last interval */
        } else {
            CHECK(blank_mic_check(b, st) != BLANK_MIC_NO);
            CHECK(blank_mic_check(b, en) != BLANK_MIC_NO);
        }
    }
    int64_t last_end = hi + (int64_t)(n - 1u) * p + w + after;
    CHECK(blank_mic_check(b, last_end) == n - 1u);
    CHECK(blank_mic_check(b, last_end + 1) == BLANK_MIC_NO);
    CHECK(blank_mic_end_us(b) == last_end);
}

/* Every microsecond from before the window to after it: the O(1) decision agrees with the reference. */
static int blank_sweep(const blank_mic_t *b, int64_t from, int64_t to)
{
    int bad = 0;
    for (int64_t t = from; t <= to; t++) {
        uint32_t key = blank_mic_check(b, t);
        if ((key != BLANK_MIC_NO) != blank_ref(b, t)) bad++;
    }
    return bad;
}

static void test_blank_mic(void)
{
    const int64_t T0 = 50000000, A = T0 + 700;   /* blank_begin(), then the anchor 700 us later (the mutex) */
    const uint32_t W = 12;

    /* No window since start-up. */
    blank_mic_t b;
    blank_mic_init(&b);
    CHECK(blank_mic_check(&b, 0) == BLANK_MIC_NO && blank_mic_check(&b, INT64_MAX) == BLANK_MIC_NO);
    CHECK(blank_mic_end_us(&b) == INT64_MIN);
    CHECK(!blank_mic_plan(&b, A, 1, W, 1500));                    /* no window: no plan */
    CHECK(!blank_mic_finish(&b, true, A, A + W, A + 100));

    /* Single flash, default 1500 us: [A - 20, A + 200 + 12 + 1500]. As 0.5.0 after the flash. */
    b = blank_seq(T0, A, 1500, 1, W, 1500);
    CHECK(blank_mic_check(&b, T0) == BLANK_MIC_NO);              /* before the anchor: a flash cannot occur */
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 1500, 1, W, 1500, false);
    CHECK(!blank_mic_finish(&b, true, A + 30, A + 30 + W, A + 90));   /* real start 30 us after the anchor */
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 1500, 1, W, 1500, false);
    CHECK(blank_sweep(&b, T0 - 100, A + 3000) == 0);
    CHECK(!blank_mic_plan(&b, A + 5000, 1, W, 1500));            /* the window is closed */

    /* 7 flashes, 2000 us apart (the camera study), default 1500 us: gaps of 266 us between the intervals. */
    b = blank_seq(T0, A, 1500, 7, W, 2000);
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 1500, 7, W, 2000, false);
    CHECK(blank_mic_check(&b, A + 1713) == BLANK_MIC_NO && blank_mic_check(&b, A + 1979) == BLANK_MIC_NO);
    CHECK(blank_mic_check(&b, A + 1980) == 1);
    CHECK(blank_sweep(&b, T0 - 10, A + 16000) == 0);
    CHECK(!blank_mic_plan(&b, A, 7, W, 2000));                   /* one plan per window */
    CHECK(!blank_mic_finish(&b, true, A + 10, A + 12010, A + 12100));
    CHECK(blank_mic_check(&b, A + 12100) == 6);                  /* after the call: the last interval */
    CHECK(blank_mic_check(&b, A + 13713) == BLANK_MIC_NO);
    /* The same with mic_blank_after_us 300: an impact 5.8 ms after the first flash is in a gap. */
    b = blank_seq(T0, A, 300, 7, W, 2000);
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 300, 7, W, 2000, false);
    CHECK(blank_mic_check(&b, A + 5800) == BLANK_MIC_NO);
    CHECK(blank_mic_check(&b, A + 4512) == 2 && blank_mic_check(&b, A + 4513) == BLANK_MIC_NO);
    CHECK(blank_sweep(&b, T0 - 10, A + 15000) == 0);

    /* 8 flashes, 1500 us apart: with the default the intervals overlap, so the whole sequence is blanked. */
    b = blank_seq(T0, A, 1500, 8, W, 1500);
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 1500, 8, W, 1500, true);
    int gaps = 0;
    for (int64_t t = A - BLANK_GUARD_US; t <= A + BLANK_SLACK_US + 7 * 1500 + W + 1500; t++) {
        if (blank_mic_check(&b, t) == BLANK_MIC_NO) gaps++;
    }
    CHECK(gaps == 0);
    CHECK(blank_sweep(&b, T0 - 10, A + 15000) == 0);
    /* 8 flashes, 1500 us apart, mic_blank_after_us 300: open gaps of 967 us. */
    b = blank_seq(T0, A, 300, 8, W, 1500);
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 300, 8, W, 1500, false);
    CHECK(blank_sweep(&b, T0 - 10, A + 13000) == 0);

    /* mic_blank_after_us 0: only the flash, the guard and the slack. */
    b = blank_seq(T0, A, 0, 7, W, 2000);
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 0, 7, W, 2000, false);
    CHECK(blank_mic_check(&b, A + 212) == 0 && blank_mic_check(&b, A + 213) == BLANK_MIC_NO);
    CHECK(blank_sweep(&b, T0 - 10, A + 13000) == 0);
    /* A value larger than the gap: the intervals merge (whole sequence blanked); the maximum and above it. */
    b = blank_seq(T0, A, 5000, 7, W, 2000);
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 5000, 7, W, 2000, true);
    CHECK(blank_sweep(&b, T0 - 10, A + 20000) == 0);
    b = blank_seq(T0, A, 30000, 3, W, 1500);                       /* above the maximum: 20000 */
    CHECK(b.after_us == BLANK_MIC_AFTER_MAX_US);
    CHECK(blank_mic_end_us(&b) == A + BLANK_SLACK_US + 3000 + W + 20000);

    /* A late real start within the slack: hi_us does not change, no count. Beyond the slack: hi_us moves, count. */
    b = blank_seq(T0, A, 1500, 7, W, 2000);
    CHECK(!blank_mic_finish(&b, true, A + BLANK_SLACK_US, A + BLANK_SLACK_US + 12012, A + 12500));
    CHECK(b.hi_us == A + BLANK_SLACK_US);
    blank_check_intervals(&b, A, A + BLANK_SLACK_US, 1500, 7, W, 2000, false);
    b = blank_seq(T0, A, 300, 7, W, 2000);
    CHECK(blank_mic_finish(&b, true, A + 350, A + 350 + 12012, A + 12500));
    CHECK(b.hi_us == A + 350);
    blank_check_intervals(&b, A, A + 350, 300, 7, W, 2000, false);
    CHECK(blank_sweep(&b, T0 - 10, A + 15000) == 0);
    /* Every real start from the anchor to the anchor + slack is fully inside its interval (flash and after_us). */
    b = blank_seq(T0, A, 300, 8, W, 1500);
    for (int64_t real = A; real <= A + BLANK_SLACK_US; real += 10) {
        for (uint32_t k = 0; k < 8; k++) {
            int64_t fs = real + (int64_t)k * 1500;
            CHECK(blank_mic_check(&b, fs) == k && blank_mic_check(&b, fs + W + 300) == k);
        }
    }

    /* The sequence is refused (no flash, no plan): blanked from blank_begin() to now + after, as 0.5.0. */
    blank_mic_init(&b);
    blank_mic_begin(&b, T0, 1500);
    CHECK(!blank_mic_finish(&b, true, T0 - 100000, T0 - 99000, T0 + 40));   /* the last sequence is older */
    CHECK(blank_mic_check(&b, T0 + 40 + 1500) == BLANK_MIC_WHOLE);
    CHECK(blank_mic_check(&b, T0 + 40 + 1501) == BLANK_MIC_NO);
    CHECK(blank_mic_check(&b, T0 - 1) == BLANK_MIC_NO);
    blank_mic_begin(&b, T0 + 1000000, 1500);
    CHECK(!blank_mic_finish(&b, false, 0, 0, T0 + 1000040));                  /* no transmission since start-up */
    CHECK(blank_mic_end_us(&b) == T0 + 1000040 + 1500);
    /* The plan is set, but the transmission failed: the whole call is blanked (conservative). */
    b = blank_seq(T0, A, 300, 7, W, 2000);
    CHECK(!blank_mic_finish(&b, true, T0 - 100000, T0 - 99000, A + 300));
    CHECK(!b.plan && blank_mic_check(&b, T0) == BLANK_MIC_WHOLE && blank_mic_check(&b, A + 600) == BLANK_MIC_WHOLE);
    CHECK(blank_mic_check(&b, A + 601) == BLANK_MIC_NO);
    /* Parameters that the strobe module refuses: no plan. */
    blank_mic_init(&b);
    blank_mic_begin(&b, T0, 1500);
    CHECK(!blank_mic_plan(&b, A, 0, W, 2000));
    CHECK(!blank_mic_plan(&b, A, 17, W, 2000));
    CHECK(!blank_mic_plan(&b, A, 2, W, 100));
    CHECK(!b.plan && blank_mic_check(&b, A + 100000) == BLANK_MIC_WHOLE);   /* still open, whole form */

    /* Whole form (watch flash, hold test, flash test): from blank_begin() to the end of the flash + after. */
    blank_mic_init(&b);
    blank_mic_begin(&b, T0, 1500);
    CHECK(!blank_mic_finish(&b, true, T0 + 40, T0 + 52, T0 + 80));
    CHECK(blank_mic_check(&b, T0) == BLANK_MIC_WHOLE && blank_mic_check(&b, T0 + 52 + 1500) == BLANK_MIC_WHOLE);
    CHECK(blank_mic_check(&b, T0 + 52 + 1501) == BLANK_MIC_NO);

    /* Tail: a new window starts before the blank of the last window ends. The end stays blanked. */
    b = blank_seq(T0, A, 1500, 3, W, 2000);
    CHECK(!blank_mic_finish(&b, true, A + 20, A + 4032, A + 4100));
    int64_t end1 = blank_mic_end_us(&b);
    CHECK(end1 == A + BLANK_SLACK_US + 4000 + W + 1500);
    blank_mic_begin(&b, end1 - 900, 0);                            /* for example a watch flash */
    CHECK(!blank_mic_finish(&b, true, end1 - 850, end1 - 838, end1 - 800));
    CHECK(blank_mic_check(&b, end1 - 500) == BLANK_MIC_TAIL && blank_mic_check(&b, end1) == BLANK_MIC_TAIL);
    CHECK(blank_mic_check(&b, end1 + 1) == BLANK_MIC_NO);
    CHECK(blank_mic_check(&b, end1 - 838) == BLANK_MIC_WHOLE);
    blank_mic_begin(&b, end1 + 10, 1500);                          /* after the tail: no tail */
    CHECK(b.tail_us == INT64_MIN);

    /* Large timer values (2^62 us): the arithmetic is int64, the division 32-bit. */
    const int64_t BIG = (int64_t)1 << 62;
    b = blank_seq(BIG, BIG + 700, 300, 16, 40, 31000);             /* 15 x 31000 + 40 <= 500000 */
    blank_check_intervals(&b, BIG + 700, BIG + 700 + BLANK_SLACK_US, 300, 16, 40, 31000, false);
    CHECK(blank_sweep(&b, BIG - 10, BIG + 700 + 15 * 31000 + 2000) == 0);
    b = blank_seq(BIG, BIG + 700, 1500, 8, W, 1500);
    CHECK(blank_mic_finish(&b, true, BIG + 700 + 400, BIG + 700 + 400 + 10512, BIG + 20000));
    CHECK(blank_sweep(&b, BIG - 10, BIG + 20000) == 0);
    CHECK(blank_mic_check(&b, INT64_MAX) == BLANK_MIC_NO);

    /* Random windows against the reference. */
    uint32_t rnd = 2026;
    int bad = 0;
    for (int i = 0; i < 300; i++) {
        rnd = rnd * 1103515245u + 12345u;
        uint32_t n = 1 + (rnd >> 8) % 16;
        rnd = rnd * 1103515245u + 12345u;
        uint32_t w = 1 + (rnd >> 8) % 40;
        rnd = rnd * 1103515245u + 12345u;
        uint32_t p = w + 400 + (rnd >> 8) % 3000;
        rnd = rnd * 1103515245u + 12345u;
        uint32_t after = (rnd >> 8) % 6000;
        rnd = rnd * 1103515245u + 12345u;
        int64_t late = (int64_t)((rnd >> 8) % 600);
        blank_mic_init(&b);
        blank_mic_begin(&b, T0, after);
        if (!blank_mic_plan(&b, A, n, w, p)) { bad++; continue; }
        bad += blank_sweep(&b, A - 50, A + (int64_t)n * p + after + 300);
        (void)blank_mic_finish(&b, true, A + late, A + late + (int64_t)(n - 1) * p + w, A + late + (int64_t)n * p);
        bad += blank_sweep(&b, A - 50, A + late + (int64_t)n * p + after + 300);
    }
    CHECK(bad == 0);
}

static void test_evring_split(void)
{
    int64_t t[6] = { 1, 2, 3, 4, 5, 6 };
    uint32_t tag[6] = { 0, 1, 0, 1, 1, 0 };
    int64_t a[6], bl[6];
    uint32_t nb = 99;
    uint32_t na = evring_split(t, tag, 6, a, 6, bl, 6, &nb);
    CHECK(na == 3 && nb == 3 && a[0] == 1 && a[1] == 3 && a[2] == 6 && bl[0] == 2 && bl[1] == 4 && bl[2] == 5);
    na = evring_split(t, tag, 6, a, 2, bl, 1, &nb);   /* caps: the newest of each kind */
    CHECK(na == 2 && nb == 1 && a[0] == 3 && a[1] == 6 && bl[0] == 5);
    na = evring_split(t, tag, 0, a, 6, bl, 6, &nb);
    CHECK(na == 0 && nb == 0);
    /* A burst of blanked edges: the ring gets one mark for each interval only (mic.c), so the events stay. */
    evring_t r;
    memset(&r, 0, sizeof(r));
    for (uint32_t k = 0; k < 10; k++) evring_push(&r, 100 + k, 0);
    for (uint32_t k = 0; k < 18; k++) evring_push(&r, 200 + k, 1);   /* 16 intervals, whole form, tail */
    static int64_t ta[EVRING_N];
    static uint32_t ga[EVRING_N];
    uint32_t n = evring_window(&r, INT64_MIN, INT64_MAX, ta, ga, EVRING_N);
    na = evring_split(ta, ga, n, a, 6, bl, 6, &nb);
    CHECK(n == 28 && na == 6 && nb == 6 && a[5] == 109 && bl[5] == 217);
}

/* 0.6.1: blank_mic_end_call(). blank.c calls it at each blank_end_after_strobe(); blank_begin() calls
 * blank_mic_begin() only with mic_blank 1. No host test compiles blank.c (it needs ESP-IDF), so the rule is tested
 * here with the pure functions: two overlapping flash calls A and B, each with mic_blank 0 or 1. */
static void test_blank_mic_overlap(void)
{
    const int64_t T0 = 70000000;
    const uint32_t W = 12;
    blank_mic_t b;

    /* No window since start-up: nothing to finish. */
    blank_mic_init(&b);
    CHECK(!blank_mic_open(&b));
    CHECK(!blank_mic_end_call(&b, true, T0, T0 + W, T0 + 50));
    CHECK(!blank_mic_open(&b) && blank_mic_end_us(&b) == INT64_MIN);

    /* A begins at T0, B at T0 + 100. mic_blank of (A, B): (1, 0), (0, 1), (1, 1). The end of a call does not know
     * its call, so the order of the two ends is the same for the pure logic: the first end, then the second. */
    for (int order = 0; order < 3; order++) {
        bool a_on = order != 1, b_on = order != 0;
        blank_mic_init(&b);
        if (a_on) blank_mic_begin(&b, T0, 300);
        if (b_on) blank_mic_begin(&b, T0 + 100, 300);
        CHECK(blank_mic_open(&b));
        CHECK(blank_mic_check(&b, T0 + 5000) == BLANK_MIC_WHOLE);          /* open end */
        /* The first end finishes the window (also if its call had mic_blank 0: the open end has no other end). */
        CHECK(!blank_mic_end_call(&b, true, T0 + 1000, T0 + 1000 + W, T0 + 1100));
        CHECK(!blank_mic_open(&b));
        int64_t end1 = blank_mic_end_us(&b);
        CHECK(end1 == T0 + 1000 + W + 300);
        CHECK(blank_mic_check(&b, end1) == BLANK_MIC_WHOLE && blank_mic_check(&b, end1 + 1) == BLANK_MIC_NO);
        /* The second end (a later flash) does not change the finished window. */
        CHECK(!blank_mic_end_call(&b, true, T0 + 3000, T0 + 3000 + W, T0 + 3100));
        CHECK(blank_mic_end_us(&b) == end1);
        CHECK(blank_mic_check(&b, T0 + 3000 + W) == BLANK_MIC_NO);
    }

    /* (0, 0) after a finished per-flash window with a late start: the late start counts once (the open end), the
     * two ends with mic_blank 0 do not change the window and do not count. */
    const int64_t A = T0 + 700;
    b = blank_seq(T0, A, 300, 8, W, 1750);
    CHECK(blank_mic_end_call(&b, true, A + 350, A + 350 + 7 * 1750 + W, T0 + 15000));
    CHECK(!blank_mic_open(&b) && b.plan && b.hi_us == A + 350);
    blank_mic_t done = b;
    int64_t end2 = blank_mic_end_us(&b);
    CHECK(end2 == A + 350 + 7 * 1750 + W + 300);
    CHECK(!blank_mic_end_call(&b, true, T0 + 40900, T0 + 40900 + 7 * 1750 + W, T0 + 55000));   /* 0.6.0: count */
    CHECK(!blank_mic_end_call(&b, false, 0, 0, T0 + 56000));
    CHECK(b.plan && b.hi_us == done.hi_us && b.until_us == done.until_us && blank_mic_end_us(&b) == end2);
    CHECK(blank_mic_check(&b, T0 + 40900) == BLANK_MIC_NO);

    /* A per-flash window with an open end and a start in the slack: the end gives the result of blank_mic_finish(). */
    b = blank_seq(T0, A, 0, 8, W, 1750);
    CHECK(!blank_mic_end_call(&b, true, A + 30, A + 30 + 7 * 1750 + W, T0 + 15000));
    CHECK(!blank_mic_open(&b) && b.hi_us == A + BLANK_SLACK_US);
    CHECK(blank_mic_end_us(&b) == A + BLANK_SLACK_US + 7 * 1750 + W);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* The detector list and detector v1 (radar_detector.h, radar_det_v1.h)                                         */

#define V1_QUIET   300      /* blocks of noise before a tone: the floor is stable */
#define V1_SIGMA   900.0f   /* counts: noise of each channel */

typedef struct {
    radar_det_state_t state;
    radar_det_params_t p;
    radar_det_result_t r;
    uint32_t rnd;
    uint32_t frame;         /* the phase of the tones is continuous */
    uint32_t detections;
} v1_run_t;

static v1_run_t s_v1;

static float v1_noise(uint32_t *x)
{
    /* the sum of 12 uniform values: near to a Gaussian with sigma 1 */
    float sum = -6.0f;
    for (int k = 0; k < 12; k++) {
        *x = *x * 1664525u + 1013904223u;
        sum += (float)(*x >> 8) / 16777216.0f;
    }
    return sum;
}

static void v1_start(v1_run_t *t)
{
    memset(&t->state, 0xA5, sizeof(t->state));
    radar_detector_v1.reset(&t->state);
    radar_detector_defaults(&radar_detector_v1, &t->p);
    t->p.extra[V1_MIN_HZ] = 1500.0f;   /* the tones and the recorded values of these tests are for this value */
    t->rnd = 1;
    t->frame = 0;
    t->detections = 0;
}

/* One block: noise, a DC value and two tones (amplitude in counts; the sign of hz is the direction). */
static bool v1_block(v1_run_t *t, float hz1, float amp1, float hz2, float amp2, bool blanked)
{
    int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
    for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
        double n = (double)t->frame++ / RADAR_FS_HZ * 2.0 * M_PI;
        q[k] = (int32_t)lrint(15000.0 + V1_SIGMA * v1_noise(&t->rnd) + amp1 * cos(n * hz1) + amp2 * cos(n * hz2));
        i[k] = (int32_t)lrint(-9000.0 + V1_SIGMA * v1_noise(&t->rnd) + amp1 * sin(n * hz1) + amp2 * sin(n * hz2));
    }
    radar_detector_v1.step(&t->state, q, i, RADAR_BLOCK_FRAMES, &t->p, blanked, &t->r);
    t->detections += t->r.detected ? 1 : 0;
    return t->r.detected;
}

/* Noise until the floor is stable. */
static void v1_quiet(v1_run_t *t)
{
    v1_start(t);
    for (int k = 0; k < V1_QUIET; k++) {
        v1_block(t, 0, 0, 0, 0, false);
    }
}

/* The number of detections in n blocks with the two tones. */
static uint32_t v1_count(v1_run_t *t, int n, float hz1, float amp1, float hz2, float amp2)
{
    uint32_t before = t->detections;
    for (int k = 0; k < n; k++) {
        v1_block(t, hz1, amp1, hz2, amp2, false);
    }
    return t->detections - before;
}

/* The first detection of a detector after a reset, counted from 1: noise, with a strong tone from block 'from'. */
static uint32_t first_detection(const radar_detector_t *d, uint32_t blocks, uint32_t from)
{
    static radar_det_state_t st;
    radar_det_params_t p;
    radar_det_result_t r;
    uint32_t rnd = 5;
    memset(&st, 0xA5, sizeof(st));
    d->reset(&st);
    radar_detector_defaults(d, &p);
    p.blocks = blocks;
    for (uint32_t b = 1; b <= 100; b++) {
        int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
        const double amp = b >= from ? 60000.0 : 0.0;
        for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
            const double a = 2.0 * M_PI * 4000.0 * (double)k / RADAR_FS_HZ;
            q[k] = (int32_t)lrint(V1_SIGMA * v1_noise(&rnd) + amp * cos(a));
            i[k] = (int32_t)lrint(V1_SIGMA * v1_noise(&rnd) + amp * sin(a));
        }
        d->step(&st, q, i, RADAR_BLOCK_FRAMES, &p, false, &r);
        if (r.detected) {
            return b;
        }
    }
    return UINT32_MAX;
}

/* Rule 8 of radar_detector.h, for each detector: the first possible detection is at warmup_blocks + blocks. */
static void test_detector_warmup(void)
{
    CHECK(radar_detector_v0.warmup_blocks == 1);
    CHECK(radar_detector_v1.warmup_blocks == 20);
    for (size_t k = 0; k < radar_detector_count(); k++) {
        const radar_detector_t *d = radar_detector_get(k);
        for (uint32_t blocks = 1; blocks <= 4; blocks++) {
            const uint32_t first = d->warmup_blocks + blocks;
            CHECK(first_detection(d, blocks, d->warmup_blocks + 1) == first);
            for (uint32_t from = 1; from <= d->warmup_blocks; from++) {
                CHECK(first_detection(d, blocks, from) >= first);
            }
        }
    }
}

/* v0 behind the interface against the direct sequence of radar.c, on random blocks. */
static void test_v0_adapter(void)
{
    static radar_det_state_t st;
    const radar_detector_t *v0 = &radar_detector_v0;
    const radar_det_t *d = (const radar_det_t *)(const void *)&st;
    radar_det_t ref;
    radar_det_params_t p;
    uint32_t rnd = 11, detections = 0, blanks = 0, bad = 0;
    float most = 0.0f;
    memset(&st, 0xA5, sizeof(st));
    v0->reset(&st);
    radar_det_reset(&ref);
    radar_detector_defaults(v0, &p);
    CHECK(p.threshold == 6.0f && p.blocks == 3);
    for (int b = 0; b < 4000; b++) {
        if (b % 1000 == 999) {
            v0->reset(&st);
            radar_det_reset(&ref);
        }
        if (b % 500 == 0) {              /* the parameters can change between two blocks */
            p.threshold = b % 1000 == 0 ? 6.0f : 2.5f;
            p.blocks = 1 + (uint32_t)(b / 500) % 3;
        }
        /* Groups of 8 blocks with one level. The top bits of the generator are the random ones. */
        static float level;
        if (b % 8 == 0) {
            rnd = rnd * 1664525u + 1013904223u;
            level = (rnd >> 30) == 0 ? 20000.0f : 900.0f;
        }
        rnd = rnd * 1664525u + 1013904223u;
        const bool blanked = (rnd >> 28) == 0;
        int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
        for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
            q[k] = (int32_t)lrintf(15000.0f + level * v1_noise(&rnd));
            i[k] = (int32_t)lrintf(-9000.0f + 0.5f * level * v1_noise(&rnd));
        }
        radar_block_stats_t bs;
        radar_block_stats(q, i, RADAR_BLOCK_FRAMES, &bs);
        const float value = radar_det_value(&ref, bs.power);
        const bool det = radar_det_step(&ref, bs.power, p.threshold, p.blocks, blanked);
        radar_det_result_t r = { true, NAN, NAN, NAN };
        v0->step(&st, q, i, RADAR_BLOCK_FRAMES, &p, blanked, &r);
        if (r.detected != det || r.value != (blanked ? 0.0f : value) || r.freq_hz != 0.0f || r.aux != 0.0f ||
            d->floor != ref.floor || d->run != ref.run) {
            bad++;
        }
        detections += det ? 1 : 0;
        blanks += blanked ? 1 : 0;
        most = fmaxf(most, value);
    }
    CHECK(bad == 0);
    CHECK(detections > 50 && blanks > 100 && most > 100.0f);   /* the data examines each part */
}

static void test_detector_list(void)
{
    CHECK(radar_detector_count() == 2);
    CHECK(radar_detector_get(0) == &radar_detector_v0);      /* v0 stays the first entry */
    CHECK(radar_detector_get(1) == &radar_detector_v1);
    CHECK(radar_detector_get(2) == NULL);
    CHECK(radar_detector_find("v0") == &radar_detector_v0);
    CHECK(radar_detector_find("v1") == &radar_detector_v1);
    CHECK(radar_detector_find("v9") == NULL);
    for (size_t k = 0; k < radar_detector_count(); k++) {
        const radar_detector_t *d = radar_detector_get(k);
        CHECK(d->state_size <= RADAR_DET_STATE_MAX && d->n_extra <= RADAR_DET_EXTRA && d->aux_name != NULL);
        for (size_t e = 0; e < d->n_extra; e++) {
            CHECK(d->extra[e].min <= d->extra[e].def && d->extra[e].def <= d->extra[e].max);
        }
    }
    radar_det_params_t p;
    radar_detector_defaults(&radar_detector_v1, &p);
    CHECK(p.threshold == 6.0f && p.blocks == 3);
    CHECK(p.extra[V1_MIN_HZ] == 1050.0f && p.extra[V1_MAX_HZ] == 10000.0f && p.extra[V1_DIR_RATIO] == 2.0f);
    CHECK(p.extra[V1_DIRECTION] == 1.0f && p.extra[V1_TRACK_HZ] == 0.0f && p.extra[5] == 0.0f);
    CHECK(strcmp(radar_detector_v1.extra[V1_TRACK_HZ].name, "track_hz") == 0);
}

/* The FFT against a direct DFT in double precision. */
static void test_v1_fft(void)
{
    static radar_det_state_t st;
    memset(&st, 0xA5, sizeof(st));
    radar_detector_v1.reset(&st);
    float re[V1_FFT_N], im[V1_FFT_N], xr[V1_FFT_N], xi[V1_FFT_N];
    uint32_t rnd = 7;
    for (size_t k = 0; k < V1_FFT_N; k++) {
        re[k] = xr[k] = v1_noise(&rnd);
        im[k] = xi[k] = v1_noise(&rnd);
    }
    radar_v1_fft(&st, re, im);
    double worst = 0.0;
    for (size_t k = 0; k < V1_FFT_N; k++) {
        double sr = 0.0, si = 0.0;
        for (size_t n = 0; n < V1_FFT_N; n++) {
            double a = -2.0 * M_PI * (double)((k * n) % V1_FFT_N) / V1_FFT_N;
            sr += xr[n] * cos(a) - xi[n] * sin(a);
            si += xr[n] * sin(a) + xi[n] * cos(a);
        }
        worst = fmax(worst, hypot(re[k] - sr, im[k] - si));
    }
    CHECK(worst < 1e-4);      /* the values are approximately 20 */
}

static void test_v1_tones(void)
{
    v1_run_t *t = &s_v1;
    /* Noise only: 12 000 blocks (60 s) give no over-block, and the value stays near 1. */
    v1_start(t);
    float most = 0.0f;
    bool warm = true;
    for (int k = 0; k < 12000; k++) {
        v1_block(t, 0, 0, 0, 0, false);
        warm = warm && (k < V1_WARMUP ? t->r.value == 0.0f : t->r.value > 0.0f);
        most = fmaxf(most, t->r.value);
    }
    CHECK(warm && t->detections == 0 && most < 3.0f);

    /* An approaching tone in the band: a detection after exactly 'blocks' blocks, then the count starts again. */
    for (uint32_t blocks = 1; blocks <= 5; blocks++) {
        v1_quiet(t);
        t->p.blocks = blocks;
        for (uint32_t k = 1; k <= 3 * blocks; k++) {
            CHECK(v1_block(t, 4000.0f, 5000.0f, 0, 0, false) == (k % blocks == 0));
            CHECK(t->r.value > 6.0f && t->r.aux > 10.0f);
        }
    }
    /* freq_hz is accurate to one bin, with its sign. */
    v1_quiet(t);
    for (float hz = 1600.0f; hz < 9900.0f; hz += 333.0f) {
        t->p.extra[V1_DIRECTION] = 1.0f;
        v1_block(t, hz, 5000.0f, 0, 0, false);
        CHECK(fabsf(t->r.freq_hz - hz) <= V1_BIN_HZ);
        t->p.extra[V1_DIRECTION] = -1.0f;
        v1_block(t, -hz, 5000.0f, 0, 0, false);
        CHECK(fabsf(t->r.freq_hz + hz) <= V1_BIN_HZ);
    }
    /* A receding tone: none with direction +1, a detection with -1 and with 0. */
    const float sign[] = { 1.0f, -1.0f, 0.0f };
    for (int k = 0; k < 3; k++) {
        v1_quiet(t);
        t->p.extra[V1_DIRECTION] = sign[k];
        CHECK(v1_count(t, 3, -4000.0f, 5000.0f, 0, 0) == (k == 0 ? 0 : 1));
        CHECK(k == 0 || t->r.freq_hz < 0.0f);
        v1_quiet(t);
        t->p.extra[V1_DIRECTION] = sign[k];
        CHECK(v1_count(t, 3, 4000.0f, 5000.0f, 0, 0) == (k == 1 ? 0 : 1));
    }
    /* The image of a strong receding tone, 18 dB below it (1.5 dB and 10 degrees between I and Q): over the
     * threshold, but no detection. With no direction comparison (dir_ratio 0) it is one. */
    v1_quiet(t);
    CHECK(v1_count(t, 20, -4000.0f, 80000.0f, 4000.0f, 10000.0f) == 0);
    CHECK(t->r.value > 6.0f && t->r.aux < -10.0f);
    t->p.extra[V1_DIR_RATIO] = 0.0f;
    CHECK(v1_count(t, 3, -4000.0f, 80000.0f, 4000.0f, 10000.0f) == 1);
    /* The image of a strong approaching tone does not stop its detection. */
    v1_quiet(t);
    CHECK(v1_count(t, 3, 4000.0f, 80000.0f, -4000.0f, 10000.0f) == 1);
    /* A strong slow tone below min_hz: none. With a weaker fast tone: the detection comes. */
    v1_quiet(t);
    CHECK(v1_count(t, 100, 800.0f, 100000.0f, 0, 0) == 0);
    CHECK(v1_count(t, 3, 800.0f, 100000.0f, 5000.0f, 5000.0f) == 1);
    CHECK(fabsf(t->r.freq_hz - 5000.0f) <= V1_BIN_HZ);
    /* A tone above max_hz: none. */
    v1_quiet(t);
    CHECK(v1_count(t, 20, 12000.0f, 5000.0f, 0, 0) == 0);
}

static void test_v1_blank_reset(void)
{
    v1_run_t *t = &s_v1;
    /* A blanked block gives no detection and starts the count again. */
    v1_quiet(t);
    CHECK(v1_count(t, 2, 4000.0f, 5000.0f, 0, 0) == 0);
    CHECK(!v1_block(t, 4000.0f, 5000.0f, 0, 0, true));
    CHECK(t->r.value == 0.0f && t->r.freq_hz == 0.0f && t->r.aux == 0.0f);
    CHECK(v1_count(t, 2, 4000.0f, 5000.0f, 0, 0) == 0);
    CHECK(v1_count(t, 1, 4000.0f, 5000.0f, 0, 0) == 1);
    /* A block that is not over also starts the count again: a tone in each second block gives no detection. */
    v1_quiet(t);
    for (int k = 0; k < 30; k++) {
        const bool on = k % 2 == 0;
        v1_block(t, 4000.0f, on ? 5000.0f : 0.0f, 0, 0, false);
        CHECK(on == (t->r.value > 6.0f));
    }
    CHECK(t->detections == 0);
    /* The warm-up is 20 blocks (a number here, not V1_WARMUP), and a blanked block is not one of them. */
    v1_start(t);
    for (int k = 0; k < 25; k++) {
        v1_block(t, 0, 0, 0, 0, k >= 10 && k < 15);
        CHECK(t->r.value == 0.0f);
    }
    v1_block(t, 0, 0, 0, 0, false);
    CHECK(t->r.value > 0.0f);
    /* It does not change the floor: the next value is the same with and without 50 strong blanked blocks. */
    v1_quiet(t);
    static v1_run_t u;
    u = *t;
    uint32_t rnd = t->rnd;
    v1_count(&u, 1, 0, 0, 0, 0);
    for (int k = 0; k < 50; k++) {
        v1_block(t, 4000.0f, 500000.0f, 0, 0, true);
    }
    t->rnd = rnd;
    v1_count(t, 1, 0, 0, 0, 0);
    CHECK(t->r.value == u.r.value && t->r.value > 0.0f);
    /* reset() gives the same results again. v1_start fills the state with a pattern before it. */
    float first[60];
    v1_start(t);
    for (int k = 0; k < 60; k++) {
        v1_block(t, 4000.0f, k > 40 ? 5000.0f : 0.0f, 0, 0, false);
        first[k] = t->r.value;
    }
    uint32_t det = t->detections;
    v1_start(t);
    bool same = true;
    for (int k = 0; k < 60; k++) {
        v1_block(t, 4000.0f, k > 40 ? 5000.0f : 0.0f, 0, 0, false);
        same = same && first[k] == t->r.value;
    }
    CHECK(same && det > 0 && t->detections == det);
    /* A silent input (all zeros) gives finite values and no detection. */
    v1_start(t);
    static const int32_t zero[RADAR_BLOCK_FRAMES];
    for (int k = 0; k < 100; k++) {
        radar_detector_v1.step(&t->state, zero, zero, RADAR_BLOCK_FRAMES, &t->p, false, &t->r);
        CHECK(!t->r.detected && t->r.value == 0.0f && isfinite(t->r.aux));
    }
    /* Another n (only in a test) stays in the memory of the state. */
    radar_detector_v1.step(&t->state, zero, zero, 0, &t->p, false, &t->r);
    CHECK(!t->r.detected);
}

/* The values and the frequency of one block with n frames, on a copy of the state. */
static radar_det_result_t v1_try(const v1_run_t *t, const int32_t *q, const int32_t *i, size_t n)
{
    static radar_det_state_t copy;
    radar_det_result_t r;
    copy = t->state;
    radar_detector_v1.step(&copy, q, i, n, &t->p, false, &r);
    return r;
}

/* Another n than 240 (only in a test): more frames are not used; the frames that are missing are zeros. */
static void test_v1_block_length(void)
{
    v1_run_t *t = &s_v1;
    static int32_t q[1000], i[1000];
    uint32_t rnd = 3;
    v1_quiet(t);
    for (size_t k = 0; k < 1000; k++) {
        q[k] = (int32_t)lrintf(3000.0f * v1_noise(&rnd));
        i[k] = (int32_t)lrintf(3000.0f * v1_noise(&rnd));
    }
    const radar_det_result_t full = v1_try(t, q, i, RADAR_BLOCK_FRAMES);
    const size_t more[] = { 241, 250, 256, 257, 300, 1000 };
    for (size_t k = 0; k < sizeof(more) / sizeof(more[0]); k++) {
        const radar_det_result_t r = v1_try(t, q, i, more[k]);
        CHECK(r.value == full.value && r.freq_hz == full.freq_hz && r.aux == full.aux);
    }
    /* 100 frames with the mean 0 (each value has its negative) and zeros: the same with n = 100 and n = 240. */
    for (size_t k = 0; k < 50; k++) {
        q[99 - k] = -q[k];
        i[99 - k] = -i[k];
    }
    memset(&q[100], 0, sizeof(q) - 100 * sizeof(q[0]));
    memset(&i[100], 0, sizeof(i) - 100 * sizeof(i[0]));
    const radar_det_result_t a = v1_try(t, q, i, 100), b = v1_try(t, q, i, RADAR_BLOCK_FRAMES);
    CHECK(a.value == b.value && a.freq_hz == b.freq_hz && a.aux == b.aux && a.value > 1.0f);
    /* The DC value of a short block is the mean of its n frames. */
    for (size_t k = 0; k < 100; k++) {
        q[k] += 100000;
        i[k] -= 50000;
    }
    const radar_det_result_t c = v1_try(t, q, i, 100);
    CHECK(fabsf(c.value - a.value) < 1e-3f * a.value);
}

/* The scale of the power: the sum of P[k] of noise is its mean power. A silent warm-up makes each F[k] the limit
 * of the floor, thus value x (number of bins) x limit is the sum of P in the band. */
static void test_v1_power_scale(void)
{
    v1_run_t *t = &s_v1;
    static int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
    v1_start(t);
    for (int k = 0; k < 20; k++) {
        radar_detector_v1.step(&t->state, q, i, RADAR_BLOCK_FRAMES, &t->p, false, &t->r);
    }
    t->p.extra[V1_MIN_HZ] = 0.0f;                     /* the bins 1 to 127 of each side */
    t->p.extra[V1_MAX_HZ] = 24000.0f;
    const double limit = (double)RADAR_FLOOR_MIN / V1_FFT_N;
    double sum_p = 0.0, power = 0.0;
    for (int b = 0; b < 400; b++) {
        for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
            q[k] = (int32_t)lrintf(3000.0f * v1_noise(&t->rnd));
            i[k] = (int32_t)lrintf(3000.0f * v1_noise(&t->rnd));
        }
        t->p.extra[V1_DIRECTION] = 1.0f;
        sum_p += v1_try(t, q, i, RADAR_BLOCK_FRAMES).value * 127.0 * limit;
        t->p.extra[V1_DIRECTION] = -1.0f;
        sum_p += v1_try(t, q, i, RADAR_BLOCK_FRAMES).value * 127.0 * limit;
        radar_block_stats_t bs;
        radar_block_stats(q, i, RADAR_BLOCK_FRAMES, &bs);
        power += bs.power;
    }
    /* The bins 0 and 128 are not in the sum: 1 % less. */
    CHECK(fabs(sum_p / power - 254.0 / 256.0) < 0.03);
}

/* One block with a tone in the middle of bin k, on a copy of the state: the frequency of the result as a bin. */
static float v1_bin_of_tone(const v1_run_t *t, int k)
{
    int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
    for (int n = 0; n < RADAR_BLOCK_FRAMES; n++) {
        const double a = 2.0 * M_PI * (double)(k * n) / V1_FFT_N;
        q[n] = (int32_t)lrint(50000.0 * cos(a));
        i[n] = (int32_t)lrint(50000.0 * sin(a));
    }
    return v1_try(t, q, i, RADAR_BLOCK_FRAMES).freq_hz / V1_BIN_HZ;
}

/* The band has exactly the bins with a centre from min_hz to max_hz. */
static void test_v1_band_limits(void)
{
    v1_run_t *t = &s_v1;
    v1_quiet(t);
    /* The limits in Hz are lo and hi bins plus the two small values; first and last are the bins of the band. */
    const struct { float lo, add_lo, hi, add_hi; int first, last; } band[] = {
        { 20, 0.0f, 20, 0.0f, 20, 20 },      { 19, 1.0f, 21, -1.0f, 20, 20 }, { 20, 0.0f, 21, 0.0f, 20, 21 },
        { 19, 1.0f, 23, -1.0f, 20, 22 },     { 2, 0.0f, 3, 0.0f, 2, 3 },      { 126, 0.0f, 127, 0.0f, 126, 127 },
        { 0, 0.0f, 2, 0.0f, 1, 2 },          { 125, 0.0f, 200, 0.0f, 125, 127 },
    };
    for (size_t b = 0; b < sizeof(band) / sizeof(band[0]); b++) {
        t->p.extra[V1_MIN_HZ] = band[b].lo * V1_BIN_HZ + band[b].add_lo;
        t->p.extra[V1_MAX_HZ] = band[b].hi * V1_BIN_HZ + band[b].add_hi;
        const int first = band[b].first, last = band[b].last;
        for (int sign = -1; sign <= 1; sign += 2) {
            t->p.extra[V1_DIRECTION] = (float)sign;
            /* A tone out of the band gives the nearest bin of the band; a tone in the band gives its bin. */
            for (int k = first; k <= last; k++) {
                CHECK(v1_bin_of_tone(t, sign * k) == (float)(sign * k));
            }
            CHECK(first == 1 || v1_bin_of_tone(t, sign * (first - 1)) == (float)(sign * first));
            CHECK(v1_bin_of_tone(t, sign * (last + 1)) == (float)(sign * last));
        }
    }
    /* No bin centre between the limits: no value. */
    t->p.extra[V1_MIN_HZ] = 20 * V1_BIN_HZ + 1.0f;
    t->p.extra[V1_MAX_HZ] = 21 * V1_BIN_HZ - 1.0f;
    CHECK(v1_bin_of_tone(t, 20) == 0.0f);
}

/* dir_ratio compares the powers of the two sides, not their values. direction selects the side. */
static void test_v1_direction(void)
{
    v1_run_t *t = &s_v1;
    /* The power ratios 1.5 and 2.7 on the two sides of the default 2.0. */
    v1_quiet(t);
    CHECK(v1_count(t, 6, 4000.0f, 20000.0f * sqrtf(1.5f), -4000.0f, 20000.0f) == 0);
    CHECK(t->r.value > 6.0f && fabsf(t->r.aux - 10.0f * log10f(1.5f)) < 0.5f);
    v1_quiet(t);
    CHECK(v1_count(t, 3, 4000.0f, 20000.0f * sqrtf(2.7f), -4000.0f, 20000.0f) == 1);
    CHECK(fabsf(t->r.aux - 10.0f * log10f(2.7f)) < 0.5f);
    /* A constant receding tone is in the floor of its side: the value of that side is approximately 1. The ratio of
     * the powers still counts. */
    for (int more = 0; more < 2; more++) {
        v1_start(t);
        for (int k = 0; k < V1_QUIET; k++) {
            v1_block(t, 0, 0, -4000.0f, 20000.0f, false);
        }
        CHECK(t->detections == 0);
        CHECK(v1_count(t, 3, 4000.0f, more ? 40000.0f : 14000.0f, -4000.0f, 20000.0f) == (more ? 1 : 0));
        CHECK(t->r.value > 6.0f);
    }
    /* direction: -0.5 or less: negative; 0.5 or more: positive; between them: the side with the larger value, and
     * dir_ratio has no effect. */
    const struct { float direction; bool positive, negative; } rule[] = {
        { 1.0f, true, false },  { 0.6f, true, false },   { 0.5f, true, false },   { 0.4f, true, true },
        { 0.0f, true, true },   { -0.4f, true, true },   { -0.5f, false, true },  { -0.6f, false, true },
        { -1.0f, false, true },
    };
    for (size_t k = 0; k < sizeof(rule) / sizeof(rule[0]); k++) {
        v1_quiet(t);
        t->p.extra[V1_DIRECTION] = rule[k].direction;
        CHECK(v1_count(t, 3, 4000.0f, 5000.0f, 0, 0) == (rule[k].positive ? 1 : 0));
        v1_quiet(t);
        t->p.extra[V1_DIRECTION] = rule[k].direction;
        CHECK(v1_count(t, 3, -4000.0f, 5000.0f, 0, 0) == (rule[k].negative ? 1 : 0));
    }
    v1_quiet(t);
    t->p.extra[V1_DIRECTION] = 0.0f;
    t->p.extra[V1_DIR_RATIO] = 100.0f;
    CHECK(v1_count(t, 3, 4000.0f, 5000.0f, -4000.0f, 5000.0f) == 1);
    CHECK(fabsf(t->r.aux) < 3.0f);
}

static void test_v1_params(void)
{
    v1_run_t *t = &s_v1;
    /* The track rule: a peak that jumps by 2000 Hz gives a detection only with the rule off. */
    for (int on = 0; on < 2; on++) {
        v1_quiet(t);
        t->p.extra[V1_TRACK_HZ] = on ? 500.0f : 0.0f;
        for (int k = 0; k < 10; k++) {
            v1_block(t, k % 2 ? 3000.0f : 5000.0f, 5000.0f, 0, 0, false);
        }
        CHECK(t->detections == (on ? 0 : 3));
    }
    /* After a jump, the block is number 1 of the new count. Two blocks at one frequency come before the jump: the
     * count is not 0 at the jump. */
    v1_quiet(t);
    t->p.extra[V1_TRACK_HZ] = 500.0f;
    CHECK(v1_count(t, 2, 5000.0f, 5000.0f, 0, 0) == 0);
    CHECK(v1_count(t, 2, 7000.0f, 5000.0f, 0, 0) == 0);
    CHECK(v1_count(t, 1, 7000.0f, 5000.0f, 0, 0) == 1);
    /* The comparison is with the block before, not with the first block: 3 steps of 375 Hz (2 bins). */
    v1_quiet(t);
    t->p.extra[V1_TRACK_HZ] = 500.0f;
    t->p.blocks = 4;
    for (int k = 0; k < 4; k++) {
        CHECK(v1_block(t, 3000.0f + 375.0f * (float)k, 20000.0f, 0, 0, false) == (k == 3));
        CHECK(t->r.freq_hz == 3000.0f + 375.0f * (float)k);
    }
    /* A change of the parameters between two blocks has an effect in the next block. */
    v1_quiet(t);
    CHECK(v1_count(t, 2, 3000.0f, 5000.0f, 0, 0) == 0);
    t->p.extra[V1_MIN_HZ] = 4000.0f;
    CHECK(v1_count(t, 5, 3000.0f, 5000.0f, 0, 0) == 0);
    t->p.extra[V1_MIN_HZ] = 2000.0f;
    CHECK(v1_count(t, 3, 3000.0f, 5000.0f, 0, 0) == 1);
    /* Bad parameters: no detection. */
    const struct { int index; float value; } bad[] = {
        { V1_MIN_HZ, 11000.0f }, { V1_MIN_HZ, NAN }, { V1_MIN_HZ, INFINITY }, { V1_MIN_HZ, 1e30f },
        { V1_MAX_HZ, 0.0f }, { V1_MAX_HZ, -1e30f }, { V1_MAX_HZ, NAN }, { V1_DIR_RATIO, NAN },
        { V1_DIRECTION, NAN },
    };
    for (size_t k = 0; k < sizeof(bad) / sizeof(bad[0]); k++) {
        v1_quiet(t);
        t->p.extra[bad[k].index] = bad[k].value;
        CHECK(v1_count(t, 10, 4000.0f, 5000.0f, 0, 0) == 0);
    }
    v1_quiet(t);
    t->p.blocks = 0;                                  /* as v0 */
    CHECK(v1_count(t, 10, 4000.0f, 5000.0f, 0, 0) == 0);
    v1_quiet(t);
    t->p.threshold = NAN;
    CHECK(v1_count(t, 10, 4000.0f, 5000.0f, 0, 0) == 0);
    /* Limits outside the spectrum are the limits of the spectrum. */
    v1_quiet(t);
    t->p.extra[V1_MIN_HZ] = -1e30f;
    t->p.extra[V1_MAX_HZ] = 1e30f;
    CHECK(v1_count(t, 3, 4000.0f, 9000.0f, 0, 0) == 1);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* 0.11.0: the detector of the reader task (radar_run.h)                                                       */

static radar_run_t s_run;

/* One block of noise and a tone through the runner. */
static radar_det_result_t run_block(v1_run_t *t, const radar_run_cfg_t *c, float hz, float amp, bool blanked)
{
    int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
    for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
        const double a = 2.0 * M_PI * (double)hz * (double)t->frame++ / RADAR_FS_HZ;
        q[k] = (int32_t)lrint(V1_SIGMA * v1_noise(&t->rnd) + amp * cos(a));
        i[k] = (int32_t)lrint(V1_SIGMA * v1_noise(&t->rnd) + amp * sin(a));
    }
    radar_det_result_t r = { true, NAN, NAN, NAN };
    radar_run_prepare(&s_run, c);
    radar_run_step(&s_run, q, i, RADAR_BLOCK_FRAMES, blanked, &r);
    return r;
}

/* Noise, then n blocks with a tone: the number of detections in the tone. */
static uint32_t run_tone(const radar_run_cfg_t *c, float hz, float amp, int n)
{
    v1_run_t *t = &s_v1;
    t->rnd = 9;
    t->frame = 0;
    radar_run_reset(&s_run);
    uint32_t detections = 0;
    for (int k = 0; k < V1_QUIET; k++) {
        CHECK(!run_block(t, c, 0.0f, 0.0f, false).detected);
    }
    for (int k = 0; k < n; k++) {
        detections += run_block(t, c, hz, amp, false).detected ? 1u : 0u;
    }
    return detections;
}

/* The runner gives the same results as a direct call of each detector: the same random blocks (noise, sometimes a tone
 * of a club that comes nearer or moves away), some of them blanked. A reset and a new threshold come between blocks. */
static void test_radar_run_direct(void)
{
    static radar_det_state_t direct;
    for (uint32_t d = 0; d < 2; d++) {
        const radar_detector_t *det = radar_detector_get(d);
        settings_t s;
        radar_run_cfg_t c;
        radar_det_params_t p;
        settings_defaults(&s);
        s.radar_detector = d;
        radar_run_config(&s, &c);
        radar_detector_defaults(det, &p);
        if (d == 1) p.extra[V1_DIRECTION] = -1.0f;   /* the one default of the firmware that is different */
        memset(&s_run, 0xA5, sizeof(s_run));
        memset(&direct, 0x5A, sizeof(direct));
        radar_run_reset(&s_run);
        det->reset(&direct);
        uint32_t rnd = 21, frame = 0, bad = 0, detections = 0, blanks = 0, values = 0, tones = 0;
        float hz = 0.0f, amp = 0.0f;
        for (int b = 0; b < 3000; b++) {
            if (b == 1500) {
                radar_run_reset(&s_run);
                det->reset(&direct);
            }
            if (b % 500 == 0) {
                c.p.threshold = p.threshold = b % 1000 == 0 ? 6.0f : 3.0f;
                c.p.blocks = p.blocks = 1 + (uint32_t)(b / 500) % 3;
            }
            if (b % 8 == 0) {   /* groups of 8 blocks; the top bits of the generator are the random ones */
                rnd = rnd * 1664525u + 1013904223u;
                amp = (rnd >> 30) == 0 ? 5000.0f : 0.0f;
                hz = ((rnd >> 29) & 1u) != 0 ? -4000.0f : 4000.0f;
            }
            rnd = rnd * 1664525u + 1013904223u;
            const bool blanked = (rnd >> 28) == 0;
            int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
            for (size_t k = 0; k < RADAR_BLOCK_FRAMES; k++) {
                const double a = 2.0 * M_PI * (double)hz * (double)frame++ / RADAR_FS_HZ;
                q[k] = (int32_t)lrint(15000.0 + V1_SIGMA * v1_noise(&rnd) + amp * cos(a));
                i[k] = (int32_t)lrint(-9000.0 + V1_SIGMA * v1_noise(&rnd) + amp * sin(a));
            }
            radar_det_result_t r = { true, NAN, NAN, NAN }, e = { false, NAN, NAN, NAN };
            radar_run_prepare(&s_run, &c);
            radar_run_step(&s_run, q, i, RADAR_BLOCK_FRAMES, blanked, &r);
            det->step(&direct, q, i, RADAR_BLOCK_FRAMES, &p, blanked, &e);
            if (r.detected != e.detected || r.value != e.value || r.freq_hz != e.freq_hz || r.aux != e.aux) {
                bad++;   /* also if a field is not set (NAN) */
            }
            detections += e.detected ? 1u : 0u;
            blanks += blanked ? 1u : 0u;
            values += e.value > 0.0f ? 1u : 0u;
            tones += e.freq_hz != 0.0f && e.aux != 0.0f ? 1u : 0u;
        }
        CHECK(s_run.det == det && bad == 0);
        CHECK(detections > 20 && blanks > 100 && values > 2000);   /* the data examines each part */
        CHECK(d == 0 ? tones == 0 : tones > 1000);
    }
}

static void test_radar_run(void)
{
    settings_t s;
    radar_run_cfg_t c, c2;
    settings_defaults(&s);
    radar_run_config(&s, &c);
    CHECK(c.detector == 1 && c.p.threshold == 6.0f && c.p.blocks == 3);
    CHECK(c.p.extra[V1_MIN_HZ] == 1050.0f && c.p.extra[V1_MAX_HZ] == 10000.0f && c.p.extra[V1_DIR_RATIO] == 2.0f &&
          c.p.extra[V1_DIRECTION] == -1.0f && c.p.extra[V1_TRACK_HZ] == 0.0f && c.p.extra[5] == 0.0f);
    /* the settings and the descriptor of v1 have the same ranges, and the same defaults but for the direction */
    static const char *const names[] = { "radar_min_hz", "radar_max_hz", "radar_dir_ratio", "radar_direction",
                                         "radar_track_hz" };
    radar_det_params_t def;
    radar_detector_defaults(&radar_detector_v1, &def);
    CHECK(sizeof(names) / sizeof(names[0]) == radar_detector_v1.n_extra);
    for (size_t k = 0; k < radar_detector_v1.n_extra; k++) {
        const radar_det_extra_t *e = &radar_detector_v1.extra[k];
        char text[32];
        CHECK(strcmp(names[k] + strlen("radar_"), e->name) == 0);
        CHECK(k == V1_DIRECTION || c.p.extra[k] == def.extra[k]);
        settings_t r = s;
        if (k == V1_MAX_HZ) r.radar_min_hz = 200;
        snprintf(text, sizeof(text), "%d", (int)e->min);
        CHECK(settings_apply(&r, names[k], text) == NULL);
        snprintf(text, sizeof(text), "%d", (int)e->min - 1);
        CHECK(settings_apply(&r, names[k], text) != NULL);
        snprintf(text, sizeof(text), "%d", (int)e->max);
        CHECK(settings_apply(&r, names[k], text) == NULL);
        snprintf(text, sizeof(text), "%d", (int)e->max + 1);
        CHECK(settings_apply(&r, names[k], text) != NULL);
    }

    /* The defaults of the firmware: a club that comes nearer has a negative frequency. v0 detects the two directions
     * and a slow movement. */
    CHECK(run_tone(&c, -4000.0f, 5000.0f, 3) == 1 && s_run.det == &radar_detector_v1);
    CHECK(run_tone(&c, 4000.0f, 5000.0f, 9) == 0);
    s.radar_detector = 0;
    radar_run_config(&s, &c2);
    CHECK(c2.detector == 0 && c2.p.extra[V1_MIN_HZ] == 0.0f && c2.p.extra[V1_DIRECTION] == 0.0f);
    CHECK(run_tone(&c2, 4000.0f, 5000.0f, 3) == 1 && s_run.det == &radar_detector_v0);
    CHECK(run_tone(&c2, 300.0f, 5000.0f, 3) == 1);
    CHECK(run_tone(&c, 300.0f, 5000.0f, 9) == 0);

    /* prepare: it starts the detector one time after a reset, and at a change of the detector or of an extra
     * parameter; not at a change of the threshold or of the block count. */
    radar_run_reset(&s_run);
    CHECK(radar_run_prepare(&s_run, &c) && !radar_run_prepare(&s_run, &c));
    c.p.threshold = 9.0f;
    c.p.blocks = 5;
    CHECK(!radar_run_prepare(&s_run, &c) && s_run.cfg.p.threshold == 9.0f && s_run.cfg.p.blocks == 5);
    for (size_t k = 0; k < V1_N_EXTRA; k++) {
        c.p.extra[k] += 1.0f;
        CHECK(radar_run_prepare(&s_run, &c) && !radar_run_prepare(&s_run, &c));
    }
    CHECK(radar_run_prepare(&s_run, &c2) && s_run.det == &radar_detector_v0 && !radar_run_prepare(&s_run, &c2));
    CHECK(radar_run_prepare(&s_run, &c) && s_run.det == &radar_detector_v1);
    c.detector = 99;   /* not in the list: v0 */
    CHECK(radar_run_prepare(&s_run, &c) && s_run.det == &radar_detector_v0 && !radar_run_prepare(&s_run, &c));

    /* A change of a parameter starts the warm-up again: no detection in the first V1_WARMUP blocks, also with a tone
     * that gave one before. A change of the block count applies in the middle of a run. */
    old_defaults(&s);
    radar_run_config(&s, &c);
    CHECK(run_tone(&c, -4000.0f, 5000.0f, 3) == 1);
    c.p.blocks = 1;
    CHECK(run_block(&s_v1, &c, -4000.0f, 5000.0f, false).detected);
    s.radar_max_hz = 9000;
    radar_run_config(&s, &c);
    c.p.blocks = 1;
    for (int k = 0; k < V1_WARMUP; k++) {
        const radar_det_result_t r = run_block(&s_v1, &c, -4000.0f, 5000.0f, false);
        CHECK(!r.detected && r.value == 0.0f);
    }
    CHECK(run_block(&s_v1, &c, -4000.0f, 5000.0f, false).value > 0.0f);

    /* A blanked block: value 0 and no detection, for the two detectors. */
    for (uint32_t d = 0; d < 2; d++) {
        old_defaults(&s);
        s.radar_detector = d;
        radar_run_config(&s, &c);
        CHECK(run_tone(&c, -4000.0f, 5000.0f, 2) == 0);
        const radar_det_result_t r = run_block(&s_v1, &c, -4000.0f, 5000.0f, true);
        CHECK(!r.detected && r.value == 0.0f);
        CHECK(!run_block(&s_v1, &c, -4000.0f, 5000.0f, false).detected);   /* the count started again */
    }

    /* The power spectrum of the last block (radar_v1_power): the peak is at the bin of the tone; a blanked block
     * keeps it; a start of the detector clears it. */
    CHECK(s_run.det == &radar_detector_v1);
    for (int blanked = 0; blanked < 2; blanked++) {
        run_block(&s_v1, &c, blanked ? 9000.0f : -4500.0f, 50000.0f, blanked != 0);
        const float *p = radar_v1_power(&s_run.state);
        size_t best = 0;
        for (size_t k = 1; k < V1_FFT_N; k++) {
            if (p[k] > p[best]) best = k;
        }
        CHECK(best == V1_FFT_N - 24);   /* -4500 Hz / 187.5 Hz */
    }
    radar_run_reset(&s_run);
    radar_run_prepare(&s_run, &c);
    for (size_t k = 0; k < V1_FFT_N; k++) {
        CHECK(radar_v1_power(&s_run.state)[k] == 0.0f);
    }

    /* The time of the steps. */
    radar_step_time_t t = { 0 };
    CHECK(radar_step_time_mean(&t) == 0);
    radar_step_time_add(&t, 300);
    radar_step_time_add(&t, 401);
    CHECK(t.steps == 2 && t.max_us == 401 && radar_step_time_mean(&t) == 351);
    radar_step_time_add(&t, -5);
    CHECK(t.steps == 3 && t.max_us == 401 && t.sum_us == 701);
    radar_step_time_add(&t, INT64_MAX);
    CHECK(t.max_us == UINT32_MAX && t.sum_us == 701ull + UINT32_MAX);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* 0.14.0: the curve fit (radar_curve.h) and its hookup (radar_run.h), issue #546                             */

enum { CURVE_BLOCKS = 60, CURVE_DET = 20 };
static struct {
    int32_t q[CURVE_BLOCKS * RADAR_BLOCK_FRAMES], i[CURVE_BLOCKS * RADAR_BLOCK_FRAMES];
    radar_curve_est_t est[CURVE_BLOCKS];     /* of each block after the detection */
    int n_est;                               /* the valid ones */
    int last;                                /* the block of the last one */
} s_sw;
static radar_curve_t s_curve;

static uint32_t s_curve_rng;
static float curve_noise(void)               /* -1 to 1 */
{
    s_curve_rng = s_curve_rng * 1664525u + 1013904223u;
    return (float)(s_curve_rng >> 16) / 32768.0f - 1.0f;
}

/*
 * A synthetic swing: one tone for each of the 72 bands, with the level that the model (radar_curve_table.h) has at that
 * time. A row of the model is the spectrum of a window of 10 ms that ends at its time, thus the levels are those of the row 5 ms
 * later (6 ms: each level is complete at the end of its millisecond). mps: a reference speed of the table, a whole number; pass_ms: after the detection (the end of block CURVE_DET). sign -1:
 * approaching is a negative frequency. mps 0: noise only. It is a test of the calculation (time, sides, speed), not of
 * the model: only recorded swings can test the model (radar_curve_replay.py).
 */
static int curve_row(int mps)
{
    for (int v = 0; v < RCT_N_SPEED; v++) {
        if (rct_speed[v] == (float)mps) return v;
    }
    CHECK(mps == 0);
    return 0;
}

static void curve_swing(int mps, float pass_ms, float sign, float noise)
{
    enum { N_BAND = RCT_N_POS + RCT_N_NEG, HOP = 48 };
    static double phase[N_BAND];
    static float level[N_BAND], to[N_BAND];
    s_curve_rng = 546;
    for (int b = 0; b < N_BAND; b++) phase[b] = 3.14 * (double)curve_noise();
    for (int k = 0; k < CURVE_BLOCKS * RADAR_BLOCK_FRAMES; k++) {
        if (k % HOP == 0) {                 /* the levels of the next millisecond */
            const int v = curve_row(mps);
            float x = ((pass_ms - ((float)k / 48.0f + 6.0f - (float)(CURVE_DET + 1) * 5.0f)) * rct_scale[v] - RCT_TAU_MIN) / RCT_TAU_STEP;
            x = x < 0.0f ? 0.0f : x > (float)(RCT_N_TAU - 1) ? (float)(RCT_N_TAU - 1) : x;
            for (int b = 0; b < N_BAND; b++) {
                float sum = 0.0f;
                for (int r = 0; r < RCT_RANK; r++) sum += rct_basis[b][r] * rct_row[v][(int)(x + 0.5f)][r];
                level[b] = k == 0 ? 0.0f : to[b];
                to[b] = mps > 0 ? 20000.0f * powf(10.0f, 0.5f * sum) : 0.0f;
            }
        }
        float re = 0.0f, im = 0.0f;
        const float w = (float)(k % HOP) / (float)HOP;
        for (int b = 0; b < N_BAND && mps > 0; b++) {
            const float v = b < RCT_N_POS ? RCT_BAND_MIN + RCT_BAND_STEP * (float)b
                                          : -RCT_BAND_MIN - RCT_BAND_STEP * (float)(b - RCT_N_POS);
            phase[b] += 2.0 * 3.14159265358979 * (double)(sign * v * 161.0f / 48000.0f);
            const float a = level[b] + (to[b] - level[b]) * w;
            re += a * cosf((float)fmod(phase[b], 6.283185307179586));
            im += a * sinf((float)fmod(phase[b], 6.283185307179586));
        }
        s_sw.q[k] = (int32_t)(re + noise * curve_noise()) + 30000;      /* with an offset */
        s_sw.i[k] = (int32_t)(im + noise * curve_noise()) - 20000;
    }
}

/* flash_us: from sample 0. lost_at: this block and lost - 1 blocks after it do not come. */
static void curve_run(float direction, const int32_t *flash_us, size_t n_flash, int lost_at, int lost)
{
    memset(&s_curve, 0xA5, sizeof(s_curve));
    radar_curve_init(&s_curve);
    s_sw.n_est = 0;
    s_sw.last = -1;
    for (int b = 0; b < CURVE_BLOCKS; b++) {
        s_sw.est[b] = (radar_curve_est_t){ 0 };
        if (lost > 0 && b >= lost_at && b < lost_at + lost) {
            continue;
        }
        if (lost > 0 && b == lost_at + lost) {
            radar_curve_lost(&s_curve, (uint32_t)lost);
        }
        int32_t near[RC_FLASHES_MAX];
        size_t n = 0;
        for (size_t k = 0; k < n_flash; k++) {
            const int32_t t = flash_us[k] - b * 5000;
            if (t >= -5000 && t < 5000 && n < RC_FLASHES_MAX) near[n++] = t;
        }
        const bool on = radar_curve_running(&s_curve);
        const bool r = radar_curve_block(&s_curve, &s_sw.q[b * RADAR_BLOCK_FRAMES], &s_sw.i[b * RADAR_BLOCK_FRAMES],
                                         direction, near, n, &s_sw.est[b]);
        CHECK(r == s_sw.est[b].valid && (on || !r));
        if (r) {
            CHECK(isfinite(s_sw.est[b].pass_ms) && isfinite(s_sw.est[b].speed_mps) && isfinite(s_sw.est[b].score));
            CHECK(s_sw.est[b].steps == 2u * (uint32_t)(b - CURVE_DET));
            s_sw.n_est++;
            s_sw.last = b;
        }
        if (b == CURVE_DET) radar_curve_start(&s_curve);
    }
}

/* The first estimate with the pass 'notice' ms or less after the end of its block; NULL: none. */
static const radar_curve_est_t *curve_at(float notice)
{
    for (int b = CURVE_DET + 1; b < CURVE_BLOCKS; b++) {
        if (s_sw.est[b].valid && s_sw.est[b].pass_ms - (float)(b - CURVE_DET) * 5.0f <= notice) return &s_sw.est[b];
    }
    return NULL;
}

/* The pass and the speed of the synthetic swing are found at 16 ms and at 8 ms of notice. */
static bool curve_near(int mps, float pass_ms, float limit_ms, const char *name)
{
    const radar_curve_est_t *a = curve_at(16.0f), *b = curve_at(8.0f);
    const bool ok = a != NULL && b != NULL && fabsf(a->pass_ms - pass_ms) < limit_ms && fabsf(b->pass_ms - pass_ms) < limit_ms &&
                    fabsf(a->speed_mps - RC_SPEED_RATIO * (float)mps) < 1.2f;
    printf("curve, %s, %d m/s, pass %.1f ms: at 16 ms %+.1f ms, at 8 ms %+.1f ms, speed %.1f (%.1f), score %.2f\n", name, mps,
           (double)pass_ms, a ? (double)(a->pass_ms - pass_ms) : NAN, b ? (double)(b->pass_ms - pass_ms) : NAN,
           a ? (double)a->speed_mps : NAN, (double)(RC_SPEED_RATIO * (float)mps), a ? (double)a->score : NAN);
    return ok;
}

/* The time scale of each reference speed: (speed / 12 m/s) ^ 1.25 (radar_curve.h, step 6), from 16 m/s in proportion to the
 * speed (0.16.0). The synthetic swings use the
 * table itself, so they do not find a wrong value. x^1.25 = x * sqrt(sqrt(x)). */
static void test_curve_scale(void)
{
    CHECK(sizeof(rct_scale) / sizeof(rct_scale[0]) == RC_N_SPEED);
    for (int v = 0; v < RC_N_SPEED; v++) {
        const double mps = (double)rct_speed[v], slow = mps < 16.0 ? mps : 16.0, x = slow / 12.0;
        CHECK(fabs((double)rct_scale[v] / (x * sqrt(sqrt(x)) * mps / slow) - 1.0) < 1e-4);
        CHECK(v == 0 || rct_speed[v] > rct_speed[v - 1]);
    }
}

/* 0.16.0: the pass times that each reference speed has, and the limits of best(). The test writes the costs: all are the
 * same, but one is the smallest. The input has no signal, so the block only calls forget() and best(). */
static void test_curve_limits(void)
{
    static const int32_t zero[RADAR_BLOCK_FRAMES];
    for (int v = 0; v < RC_N_SPEED; v++) {
        const float mps = rct_speed[v];
        int first = -1, last = -1;
        for (int t = 0; t < RC_N_T0; t++) {
            const float pass = 9.0f + 2.0f * (float)t;
            /* More than 300 mm in the scale of the radar. Up to 16 m/s 25 ms or more, above it 99 ms or less. */
            if (mps * pass > 300.01f && (mps < 16.5f ? pass >= 25.0f : pass <= 99.0f)) {
                first = first < 0 ? t : first;
                last = t;
            }
        }
        CHECK(first >= 0 && last > first + 2);
        const struct { int t; bool valid; } low[] = {
            { first, false }, { first + 1, true }, { last - 1, true }, { last, false },
        };
        for (size_t k = 0; k < 4; k++) {
            radar_curve_est_t e;
            radar_curve_init(&s_curve);
            radar_curve_start(&s_curve);
            s_curve.steps = 10;
            s_curve.cost_none = 1.0f;
            for (int a = 0; a < RC_N_SPEED; a++) {
                for (int t = 0; t < RC_N_T0; t++) s_curve.cost[a][t] = 1.0f;
            }
            /* A pass time that this speed does not have never wins. */
            for (int t = 0; t < RC_N_T0; t++) {
                if (t < first || t > last) s_curve.cost[v][t] = 0.01f;
            }
            s_curve.cost[v][low[k].t] = 0.1f;
            CHECK(radar_curve_block(&s_curve, zero, zero, -1.0f, NULL, 0, &e) == low[k].valid);
            CHECK(fabsf(e.score - 0.9f) < 1e-4f);
            CHECK(!low[k].valid || fabsf(e.speed_mps - RC_SPEED_RATIO * mps) < 1e-4f);
            /* The neighbours of the smallest cost are equal, but for the pass time beside a limit. */
            CHECK(!low[k].valid || fabsf(e.pass_ms - (9.0f + 2.0f * (float)low[k].t)) < 1e-3f);
        }
    }
}

static void test_curve_swings(void)
{
    static const struct { int mps; float pass_ms; } swing[] = { { 5, 140 }, { 6, 120 }, { 8, 101 }, { 10, 79.7f }, { 12, 65 }, { 14, 53.3f }, { 17, 42 }, { 23, 31 } };
    for (size_t k = 0; k < sizeof(swing) / sizeof(swing[0]); k++) {
        curve_swing(swing[k].mps, swing[k].pass_ms, -1.0f, 1000.0f);
        curve_run(-1.0f, NULL, 0, 0, 0);
        CHECK(curve_near(swing[k].mps, swing[k].pass_ms, 2.0f, "synthetic"));
        /* the first estimate 10 ms after the detection, one for each block, and the end 10 ms after the pass */
        CHECK(!s_sw.est[CURVE_DET + 1].valid && s_sw.est[CURVE_DET + 2].valid);
        /* 5 m/s: the score and the pass time are near their limits (RC_MIN_SCORE, 159 ms), some blocks give no estimate */
        CHECK(swing[k].mps == 5 ? s_sw.n_est >= 20 : s_sw.n_est == s_sw.last - CURVE_DET - 1);
        const float end = (float)(s_sw.last - CURVE_DET) * 5.0f - s_sw.est[s_sw.last].pass_ms;
        CHECK(end < RC_AFTER_PASS_MS + 5.0f && !radar_curve_running(&s_curve));
        CHECK(end >= (swing[k].mps == 5 ? 0.0f : RC_AFTER_PASS_MS));   /* 5 m/s: the score is too low at 10 ms, the end is RC_END_MS */
        /* the wrong side, the two sides, not a number: no estimate */
        const radar_curve_est_t before = *curve_at(16.0f);
        static const float none[] = { 0.0f, 0.4f, NAN };
        for (size_t d = 0; d < 3; d++) {
            curve_run(none[d], NULL, 0, 0, 0);
            CHECK(s_sw.n_est == 0);
        }
        curve_run(1.0f, NULL, 0, 0, 0);
        CHECK(curve_at(16.0f) == NULL || curve_at(16.0f)->score < before.score - 0.1f);
        /* the other sign of the direction with the mirrored signal: the same result */
        for (int n = 0; n < CURVE_BLOCKS * RADAR_BLOCK_FRAMES; n++) s_sw.i[n] = -s_sw.i[n];
        curve_run(1.0f, NULL, 0, 0, 0);
        CHECK(memcmp(&before, curve_at(16.0f), sizeof(before)) == 0);
    }
    /* A weak signal and a large one (near the full scale) give the same pass. */
    curve_swing(12, 65.0f, -1.0f, 1000.0f);
    int32_t top = 0;
    for (int n = 0; n < CURVE_BLOCKS * RADAR_BLOCK_FRAMES; n++) {
        const int32_t a = abs(s_sw.q[n]);
        top = a > top ? a : top;
    }
    for (int n = 0; n < CURVE_BLOCKS * RADAR_BLOCK_FRAMES; n++) {
        s_sw.q[n] = (int32_t)((float)s_sw.q[n] * (8000000.0f / (float)top) * 0.7f);
        s_sw.i[n] = (int32_t)((float)s_sw.i[n] * (8000000.0f / (float)top) * 0.7f);
    }
    curve_run(-1.0f, NULL, 0, 0, 0);
    CHECK(curve_near(12, 65.0f, 4.0f, "full scale"));
}

/* Flashes: a pulse of 40 us and its tail of 0.1 ms on the two channels, much larger than the signal. */
static void curve_add_flash(int32_t start_us)
{
    const int a = (int)((int64_t)start_us * 48 / 1000);
    for (int n = a; n < a + 7 && n < CURVE_BLOCKS * RADAR_BLOCK_FRAMES; n++) {
        s_sw.q[n] += 6000000;
        s_sw.i[n] -= 5000000;
    }
}

static void test_curve_flashes(void)
{
    /* club flashes each 3.5 ms, then ball flashes each 1.75 ms, also at the start and at the end of a block; a pair with
     * 0.44 ms between the starts (one line for the two) */
    int32_t t[40];
    size_t n = 0;
    const int32_t det = (CURVE_DET + 1) * 5000;
    for (int k = 0; k < 6; k++) t[n++] = det + 20000 + 3500 * k;
    t[n++] = det + 39960;                   /* 40 us before the end of a block */
    t[n++] = det + 45000;                   /* at the start of a block */
    t[n++] = det + 45440;
    for (int k = 0; k < 8; k++) t[n++] = det + 50000 + 1750 * k;
    curve_swing(12, 65.0f, -1.0f, 1000.0f);
    curve_run(-1.0f, NULL, 0, 0, 0);
    const radar_curve_est_t clean = *curve_at(16.0f);
    for (size_t k = 0; k < n; k++) curve_add_flash(t[k]);
    curve_run(-1.0f, t, n, 0, 0);
    CHECK(curve_near(12, 65.0f, 4.0f, "flashes, repaired"));
    CHECK(fabsf(curve_at(16.0f)->pass_ms - clean.pass_ms) < 2.0f);
    curve_run(-1.0f, NULL, 0, 0, 0);
    printf("curve, the same flashes with no repair: score %.2f, repaired %.2f\n",
           curve_at(16.0f) ? (double)curve_at(16.0f)->score : 0.0, (double)clean.score);
    /* Flash times out of the range, or too many of them: no write out of the buffer. */
    static const int32_t odd[] = { INT32_MIN, -5000, -1, 0, 4999, 5000, INT32_MAX };
    int32_t many[RC_FLASHES_MAX + 40];
    for (size_t k = 0; k < RC_FLASHES_MAX + 40; k++) many[k] = -5000 + (int32_t)k * 100;
    radar_curve_est_t e;
    radar_curve_start(&s_curve);
    for (int k = 0; k < 36; k++) {
        radar_curve_block(&s_curve, s_sw.q, s_sw.i, -1.0f, k % 2 ? odd : many, k % 2 ? 7 : RC_FLASHES_MAX + 40, &e);
        CHECK(isfinite(e.pass_ms) && isfinite(e.speed_mps) && isfinite(e.score));
    }
    CHECK(!radar_curve_running(&s_curve));  /* the end at RC_END_MS */
}

static void test_curve_lost(void)
{
    curve_swing(12, 65.0f, -1.0f, 1000.0f);
    curve_run(-1.0f, NULL, 0, 0, 0);
    /* One or two lost blocks: before the detection, and after it. The time continues (curve_run() checks the steps). */
    static const int at[] = { CURVE_DET - 6, CURVE_DET + 1, CURVE_DET + 3, CURVE_DET + 6 };
    for (size_t k = 0; k < sizeof(at) / sizeof(at[0]); k++) {
        for (int n = 1; n <= 2; n++) {
            char name[40];
            snprintf(name, sizeof(name), "%d lost at %+d", n, at[k] - CURVE_DET);
            curve_run(-1.0f, NULL, 0, at[k], n);
            CHECK(curve_near(12, 65.0f, 6.0f, name));
        }
    }
    /* No slices at the detection: the comparison starts with no history and gives no estimate from old data. */
    curve_run(-1.0f, NULL, 0, CURVE_DET - 1, 1);
    CHECK(curve_at(8.0f) != NULL);
    /* Many lost blocks end the comparison. */
    curve_run(-1.0f, NULL, 0, CURVE_DET + 5, 1);
    radar_curve_start(&s_curve);
    radar_curve_lost(&s_curve, 29);
    CHECK(radar_curve_running(&s_curve));
    radar_curve_lost(&s_curve, UINT32_MAX);
    CHECK(!radar_curve_running(&s_curve));
    radar_curve_start(&s_curve);
    radar_curve_stop(&s_curve);
    CHECK(!radar_curve_running(&s_curve));
}

static void test_curve_no_signal(void)
{
    int valid = 0;
    float top = -1.0f;
    /* no signal at all, a constant, full scale of one sign */
    static const int32_t level[] = { 0, 12345, 8388607, -8388608 };
    for (size_t k = 0; k < 4; k++) {
        for (int n = 0; n < CURVE_BLOCKS * RADAR_BLOCK_FRAMES; n++) s_sw.q[n] = s_sw.i[n] = level[k];
        curve_run(-1.0f, NULL, 0, 0, 0);
        CHECK(s_sw.n_est == 0);
    }
    for (int k = 0; k < 40; k++) {
        curve_swing(0, 60.0f, -1.0f, 2000.0f);
        for (int n = 0; n < k * 7; n++) (void)curve_noise();
        for (int n = 0; n < CURVE_BLOCKS * RADAR_BLOCK_FRAMES; n++) {
            s_sw.q[n] = (int32_t)(2000.0f * curve_noise());
            s_sw.i[n] = (int32_t)(2000.0f * curve_noise());
        }
        curve_run(-1.0f, NULL, 0, 0, 0);
        valid += s_sw.n_est;
        for (int b = 0; b < CURVE_BLOCKS; b++) top = s_sw.est[b].score > top ? s_sw.est[b].score : top;
    }
    printf("curve, noise only, 40 runs: %d estimates, largest score %.2f\n", valid, (double)top);
    CHECK(valid == 0);
}

static void test_curve_hookup(void)
{
    static radar_predict_t p;
    settings_t s;
    radar_run_cfg_t c;
    radar_curve_est_t e;
    memset(&p, 0xA5, sizeof(p));
    radar_predict_init(&p);
    old_defaults(&s);
    for (uint32_t a = 0; a <= 2; a++) {
        s.club_auto = a;
        s.radar_detector = 1;
        radar_run_config(&s, &c);
        CHECK(c.speed == (a == 1) && c.curve == (a == 2));
        s.radar_detector = 0;
        radar_run_config(&s, &c);
        CHECK(!c.speed && !c.curve);
    }
    s.radar_detector = 1;
    curve_swing(12, 65.0f, -1.0f, 1000.0f);
    curve_run(-1.0f, NULL, 0, 0, 0);
    const radar_curve_est_t want = *curve_at(16.0f);
    /* mode 0: as curve_run(). 1: club_auto 1, no work. 2: a start of the detector in the comparison ends it. 3: club_auto
     * changes to 2 only after the detection: no comparison. */
    for (int mode = 0; mode < 4; mode++) {
        int n = 0;
        bool same = false;
        p.fed = false;
        for (int b = 0; b < CURVE_BLOCKS; b++) {
            s.club_auto = mode == 1 || (mode == 3 && b <= CURVE_DET) ? 1 : 2;
            radar_run_config(&s, &c);
            const bool r = radar_predict_block(&p, &c, mode == 2 && b == CURVE_DET + 5, 0, &s_sw.q[b * RADAR_BLOCK_FRAMES],
                                               &s_sw.i[b * RADAR_BLOCK_FRAMES], NULL, 0, &e);
            CHECK(r == e.valid);
            n += r;
            same = same || (r && memcmp(&e, &want, sizeof(e)) == 0);
            if (b == CURVE_DET) radar_predict_start(&p, &c);
        }
        CHECK(mode == 0 ? n == s_sw.n_est && same : mode == 2 ? n == 3 : n == 0);
    }
}

static void test_blank_log(void)
{
    static blank_log_t l;
    int32_t out[40];
    CHECK(blank_log_find(&l, INT64_MIN, INT64_MAX, 0, out, 40) == 0);
    const int64_t t0 = 5000000000LL;
    blank_log_add(&l, t0 + 7000, 3, 1750);          /* 7000, 8750, 10500 */
    blank_log_add(&l, t0 + 1000, 1, 0);             /* an older flash that came later into the log */
    blank_log_add(&l, t0 + 9000, 2, 500);           /* 9000, 9500 */
    CHECK(blank_log_find(&l, t0, t0 + 10500, t0 + 5000, out, 40) == 5);
    CHECK(out[0] == -4000 && out[1] == 2000 && out[2] == 3750 && out[3] == 4000 && out[4] == 4500);
    CHECK(blank_log_find(&l, t0 + 1001, t0 + 10501, t0, out, 40) == 5 && out[4] == 10500);
    CHECK(blank_log_find(&l, t0, t0 + 10500, t0, out, 2) == 2 && out[0] == 1000 && out[1] == 7000);   /* the first ones */
    CHECK(blank_log_find(&l, t0, t0 + 10500, t0, out, 0) == 0);
    CHECK(blank_log_find(&l, t0 - 100, t0, t0, out, 40) == 0);
    for (int k = 0; k < 3 * BLANK_LOG_N; k++) blank_log_add(&l, t0 + 100000 + k * 100, 1, 0);
    CHECK(blank_log_find(&l, t0, t0 + 900000, t0, out, 40) == BLANK_LOG_N && out[0] == 100000 + 2 * BLANK_LOG_N * 100);
    blank_log_add(&l, t0 + 900000, 1000, 1);        /* the count has a limit */
    CHECK(blank_log_find(&l, t0 + 900000, t0 + 901000, t0, out, 40) == STROBE_COUNT_MAX);
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Issue #429: lines with usual values for the contract test of the app                                        */
/* (software/host/tests/test_firmware_contract.py). That test has the expected values: change the two together. */

#define PUT_LINE(fields) do { \
    jsonw_t w; \
    jsonw_init(&w, s_buf, sizeof(s_buf)); \
    jsonw_begin_obj(&w); \
    fields; \
    jsonw_end_obj(&w); \
    CHECK(!w.overflow); \
    if (s_lines != NULL) fprintf(s_lines, "@%s\n", s_buf); \
} while (0)

static void contract_ack(uint32_t req, const char *cmd, bool ok, const char *answer)
{
    static cmdreq_text_t t;
    cmdreq_text_reset(&t);
    cmdreq_text_append(&t, answer, strlen(answer));
    PUT_LINE(linkf_ack(&w, req, cmd, ok, cmdreq_text_finish(&t)));
}

static void test_contract_lines(void)
{
    static const int32_t q[6] = { 0, 1, -1, 8388607, -8388608, 123456 };
    static const int32_t i[6] = { -123456, 5, 4, 3, 2, 1 };
    static const float v[3] = { 0.0f, 0.5f, 1234.56f };
    PUT_LINE(linkf_radar(&w, "radar", "id", 7, 1, 3, 41153311, q, i, 6));
    PUT_LINE(linkf_radar(&w, "dump_radar", "dump", 2, 0, 1067, 31000000, q, i, 6));
    PUT_LINE(linkf_det(&w, "shot_det", "id", 7, 0, 1, 41153000, v, 3));
    PUT_LINE(linkf_det(&w, "dump_det", "dump", 2, 9, 11, 31005000, v, 3));
    PUT_LINE(linkf_shot_end(&w, 7, 16, 1));
    PUT_LINE(linkf_state_ready(&w, "normal", 300, LINK_GATE_CLOSED, true));
    PUT_LINE(linkf_state_ready(&w, "normal", 120, LINK_GATE_OPEN, false));
    PUT_LINE(linkf_state_ready(&w, "bench", 60, LINK_GATE_NULL, false));
    PUT_LINE(linkf_state_idle(&w, "The command 'stop' was given.", false));
    PUT_LINE(linkf_fault(&w, "FAULT: \"a\\b\"\nThe second line."));
    link_watch_counts_t c = { .frames = 57, .flashes = 29, .no_shutter = 3, .late = 2, .gated = 1 };
    PUT_LINE(linkf_watch_start(&w, 123456789, 52631, 2, 12));
    PUT_LINE(linkf_watch_tick(&w, &c));
    PUT_LINE(linkf_watch_stop(&w, &c, "ball present"));
    PUT_LINE(linkf_cal_start(&w, 1, 8, 123456789, 8, 40, 1500, 4));
    PUT_LINE(linkf_cal_end(&w, 1, 8, 64, true, NULL));
    PUT_LINE(linkf_cal_end(&w, 2, 0, 0, false, CAL_TEXT_NOT_READY));

    static shot_record_t r;   /* a calibration frame with no flash, no shutter signal and no bank value */
    memset(&r, 0, sizeof(r));
    settings_defaults(&r.set);
    r.t_camera_us = 123456790;
    r.shutter[0].open_us = r.shutter[0].close_us = r.shutter[1].open_us = r.shutter[1].close_us = INT64_MIN;
    r.flash_error = "The strobe is not armed.";
    r.bank_mv = -1;
    r.bank_t_us = INT64_MIN;
    PUT_LINE(linkf_calframe(&w, 1, 7, 8, &r));
    r.id = 8;                 /* a shot of 'trig' with no radar detection, no microphone and no radar data */
    r.trigger = TRIG_MANUAL;
    r.t_trigger_us = 123456700;
    r.t_radar_us = r.t_mic_us = r.t_mic_blank_us = r.radar_first_us = r.impact_pred_us = INT64_MIN;
    PUT_LINE(linkf_shot(&w, &r, 0, 0));

    /* A shot with a different value in each field: a field that gets the value of another field is found. */
    memset(&r, 0, sizeof(r));
    settings_defaults(&r.set);
    r.set.flash_count = 3;
    r.set.flash_width_us = 11;
    r.set.flash_period_us = 1234;
    r.set.flash_delay_us = 210;
    r.set.camera_sync = CAMERA_SYNC_DELAY;
    r.set.camera_delay_us = 345;
    r.set.trigger_high_us = 678;
    r.set.shutter_open_level = 1 - r.set.shutter_open_level;
    r.id = 9;
    r.trigger = TRIG_MIC;
    r.t_trigger_us = 50000100;
    r.t_radar_us = 50000200;
    r.t_mic_us = 50000300;
    r.t_camera_us = 50000400;
    r.shutter[0].open_us = 50002001;
    r.shutter[0].close_us = 50009001;
    r.shutter[0].n_total = 5;
    r.shutter[0].n_kept = 2;
    r.shutter[0].edge[0] = (shot_edge_t){ .t_us = 50002001, .level = 0 };
    r.shutter[0].edge[1] = (shot_edge_t){ .t_us = 50009001, .level = 1 };
    r.shutter[1].open_us = 50002002;
    r.shutter[1].close_us = 50009002;
    r.shutter[1].n_total = 7;
    r.shutter[1].n_kept = 1;
    r.shutter[1].edge[0] = (shot_edge_t){ .t_us = 50002002, .level = 1 };
    r.n_flash = 2;
    r.flash_us[0] = 50003000;
    r.flash_us[1] = 50004234;
    r.flash_error = "The strobe monitor found a fault.";
    r.bank_mv = 14480;
    r.bank_t_us = 49999000;
    r.flashes_in_exposure = true;      /* 0.12.0: camera_sync delay, so the record has null. The other flags have two
                                        * values only: shutter_timeout and aborted stay false */
    r.mic_seen = true;
    r.ignored_triggers = 12;
    r.gate_open = true;
    r.t_mic_blank_us = 50000250;
    r.mic_blanked = 13;
    r.n_club = 2;                      /* 0.12.0: not possible with a start from the microphone; a value for each field */
    r.club_flash_us[0] = 49990000;
    r.club_flash_us[1] = 49995000;
    r.club_flash_error = "The strobe is disarmed.";
    r.ball_start = BALL_START_MIC;
    r.club_speed_mps = 12.5f;          /* 0.13.0; 'flash' has the settings: auto_count is 0 */
    r.impact_pred_us = 50000350;
    r.curve = true;                    /* 0.14.0 */
    r.club_pass_us = 49996000;
    r.mic_early = 2;
    r.radar_ok = true;
    r.radar_first_us = 49950000;
    r.radar_n = 7200;
    r.radar_missing = 48;
    PUT_LINE(linkf_shot(&w, &r, 16, 1));

    static link_dump_info_t d;
    memset(&d, 0, sizeof(d));
    d.dump = 2;
    d.req = 41;
    d.cmd_us = d.to_us = 41000000;
    d.from_us = 31000000;
    d.state = "ready";
    d.radar_first_us = 31000000;
    d.radar_n = 480000;
    d.radar_missing = 480;
    d.radar_chunks = 1067;
    d.det_first_us = 31005000;
    d.det_n = 1999;
    d.det_chunks = 10;
    d.n_mic = 2; d.mic_us[0] = 32000000; d.mic_us[1] = 33000000;
    d.n_mic_blank = 1; d.mic_blank_us[0] = 32500000;
    d.n_ignored = 2;
    d.ignored_us[0] = 34000000; d.ignored_src[0] = LINK_SRC_RADAR;
    d.ignored_us[1] = 35000000; d.ignored_src[1] = LINK_SRC_MIC;
    d.n_shots = 2; d.shots[0] = 6; d.shots[1] = 7;
    settings_defaults(&d.settings);
    PUT_LINE(linkf_dump(&w, &d));
    d.req = 0;                                       /* no request number, no radar data */
    d.radar_first_us = d.det_first_us = INT64_MIN;
    PUT_LINE(linkf_dump(&w, &d));
    PUT_LINE(linkf_dump_end(&w, 2, true, NULL, 1067, 10, 12034));
    PUT_LINE(linkf_dump_end(&w, 3, false, "The strobe monitor found a fault.", 12, 0, 140));

    /* The acks. main.c and settings.c add the fields of 'clock' and 'get' in the same way: the pytest file compares
     * the names of the fields with clock_fields() and get_ack_fields(). */
    PUT_LINE(linkf_ack(&w, 17, "clock", true, ""); jsonw_key(&w, "now_us"); jsonw_i64(&w, 41203311));
    settings_t s;
    settings_defaults(&s);
    PUT_LINE(linkf_ack(&w, 18, "get", true, ""); jsonw_key(&w, "settings"); settings_json(&w, &s);
             jsonw_key(&w, "ranges"); settings_ranges_json(&w));
    contract_ack(19, "nonsense", false, "Refused: \"a\\b\"\tc\r\nThe second line. \n\n");
    /* The line of the table for each setting with its default: the first line of the answer to 'set'. */
    for (size_t k = 0; k < settings_count(); k++) {
        char line[200];
        CHECK(settings_line(&s, k, line, sizeof(line)));
        contract_ack(100 + (uint32_t)k, "set", true, line);
    }
}

/* ---- 0.10.0, issue #506: rule R15, 32 flashes of strobe_flash() in each 500 ms ---- */

static const char SHOT_BUDGET[] = "More than 32 shot flashes in 500 ms are not permitted. Wait, then try again.";

static void test_shot_budget(void)
{
    const int64_t MS = 1000, now = 5000000;
    int64_t t[STROBE_SHOT_WINDOW_MAX];
    uint32_t n = 0;

    CHECK(STROBE_SHOT_WINDOW_US == 500000 && STROBE_SHOT_WINDOW_MAX == 32u);
    CHECK(STROBE_COUNT_MAX == 16u && STROBE_SEQUENCE_MAX_US == 500000u);   /* R4 does not change */

    /* No flash before: each accepted sequence is permitted, also with a NULL list. */
    CHECK(strobe_check_shot_flash(1, 1000, now, NULL, 0) == NULL);
    CHECK(strobe_check_shot_flash(16, 440, now, NULL, 0) == NULL);
    CHECK(strobe_check_shot_flash(16, 33333, now, NULL, 0) == NULL);

    /* 16 + 16 = 32 is permitted. The first sequence is at 'now', the second immediately after it. */
    n = strobe_shot_record(t, 0, 16, 1000, now);
    CHECK(n == 16 && t[0] == now && t[15] == now + 15 * MS);
    CHECK(strobe_check_shot_flash(16, 1000, now + 16 * MS, t, n) == NULL);
    n = strobe_shot_record(t, n, 16, 1000, now + 16 * MS);
    CHECK(n == 32 && t[31] == now + 31 * MS);
    /* Flash 33 is refused until flash 1 is 500 ms old: the window edge. */
    CHECK_STR(STR0(strobe_check_shot_flash(1, 1000, now + 32 * MS, t, n)), SHOT_BUDGET);
    CHECK_STR(STR0(strobe_check_shot_flash(1, 1000, now + 500 * MS - 1, t, n)), SHOT_BUDGET);
    CHECK(strobe_check_shot_flash(1, 1000, now + 500 * MS, t, n) == NULL);
    CHECK(strobe_shot_in_window(t, n, now + 500 * MS - 1) == 32 && strobe_shot_in_window(t, n, now + 500 * MS) == 31);
    CHECK(strobe_shot_in_window(t, n, now + 531 * MS - 1) == 1 && strobe_shot_in_window(t, n, now + 531 * MS) == 0);
    CHECK(strobe_shot_in_window(NULL, 0, now) == 0);

    /* 17 before: 15 more are permitted (32), 16 more are refused as a whole (33). */
    n = strobe_shot_record(t, 0, 16, 1000, now);
    n = strobe_shot_record(t, n, 1, 1000, now + 16 * MS);
    CHECK(n == 17);
    CHECK(strobe_check_shot_flash(15, 1000, now + 20 * MS, t, n) == NULL);
    CHECK_STR(STR0(strobe_check_shot_flash(16, 1000, now + 20 * MS, t, n)), SHOT_BUDGET);

    /* The window moves with the flashes of the sequence. 32 before, 1 ms apart. The first flash at +500 ms has the room
     * of one flash. With 1 ms from flash to flash, one old flash leaves for each new flash: permitted. With 999 us, the
     * second flash comes 1 us too early: refused. */
    n = strobe_shot_record(t, 0, 16, 1000, now);
    n = strobe_shot_record(t, n, 16, 1000, now + 16 * MS);
    CHECK(strobe_check_shot_flash(16, 1000, now + 500 * MS, t, n) == NULL);
    CHECK_STR(STR0(strobe_check_shot_flash(16, 999, now + 500 * MS, t, n)), SHOT_BUDGET);
    CHECK_STR(STR0(strobe_check_shot_flash(16, 1000, now + 500 * MS - 1, t, n)), SHOT_BUDGET);

    /* The decision must examine each flash of the sequence, not only the last one. 32 before, 1 ms apart. The first
     * flash at +499 ms is flash 33 of its interval, but at the last flash (+529 ms) only 2 old flashes are in the
     * interval: 18. A decision that examines only the last flash permits this sequence. */
    CHECK(strobe_shot_in_window(t, n, now + 499 * MS) + 1 == 33);
    CHECK(strobe_shot_in_window(t, n, now + 529 * MS) + 16 == 18);
    CHECK_STR(STR0(strobe_check_shot_flash(16, 2000, now + 499 * MS, t, n)), SHOT_BUDGET);
    /* The same for a flash in the middle: 1 flash at 0, then 31 flashes from +10 ms to +40 ms. A sequence at +500 ms,
     * 5 ms apart: 32 at the first flash, 33 at the second one, 16 at the last one. */
    n = strobe_shot_record(t, 0, 1, 1000, now);
    n = strobe_shot_record(t, n, 16, 1000, now + 10 * MS);
    n = strobe_shot_record(t, n, 15, 1000, now + 26 * MS);
    CHECK(n == 32 && t[1] == now + 10 * MS && t[31] == now + 40 * MS);
    CHECK(strobe_shot_in_window(t, n, now + 500 * MS) + 1 == 32);
    CHECK(strobe_shot_in_window(t, n, now + 505 * MS) + 2 == 33);
    CHECK(strobe_shot_in_window(t, n, now + 575 * MS) + 16 == 16);
    CHECK_STR(STR0(strobe_check_shot_flash(16, 5000, now + 500 * MS, t, n)), SHOT_BUDGET);

    /* A time that goes back never gives a new budget. */
    CHECK_STR(STR0(strobe_check_shot_flash(1, 1000, now - 1, t, n)), SHOT_BUDGET);
    CHECK_STR(STR0(strobe_check_shot_flash(1, 1000, 0, t, n)), SHOT_BUDGET);
    CHECK_STR(STR0(strobe_check_shot_flash(1, 1000, -(int64_t)1000000 * 1000000, t, n)), SHOT_BUDGET);
    CHECK(strobe_shot_in_window(t, n, 0) == 32);

    /* A count that strobe_check_sequence() does not accept: refused above 32, no endless loop. */
    CHECK_STR(STR0(strobe_check_shot_flash(33, 1000, now, NULL, 0)), SHOT_BUDGET);
    CHECK_STR(STR0(strobe_check_shot_flash(UINT32_MAX, UINT32_MAX, now, NULL, 0)), SHOT_BUDGET);

    /* The list keeps the newest 32 times, the newest last. */
    n = 0;
    for (int k = 0; k < 5; k++) n = strobe_shot_record(t, n, 10, 100, now + k * 1000);
    CHECK(n == 32 && t[0] == now + 1000 + 8 * 100 && t[31] == now + 4000 + 9 * 100);
}

/* A model of strobe_flash() with random sequences, asked too early again and again. The real start is 0 to 30 us after
 * the decision, and the recorded start is 0 to 200 us after the real one. A slow reference counts the real flashes in
 * each interval of 500 ms. */
static void test_shot_budget_model(void)
{
    enum { MODEL_MAX = 20000 };
    static int64_t real[MODEL_MAX];
    int64_t t[STROBE_SHOT_WINDOW_MAX], now = 1000000;
    uint32_t n = 0, rnd = 12345, worst = 0;
    int total = 0, refused = 0, wrong = 0;
    while (total + 16 <= MODEL_MAX) {
        rnd = rnd * 1103515245u + 12345u;
        uint32_t count = 1 + (rnd >> 16) % 16, period = 440 + (rnd >> 8) % 6000, late = (rnd >> 20) % 31;
        const char *why = strobe_check_shot_flash(count, period, now, t, n);
        /* The reference: the sequence breaks R15 with the recorded times, or it does not. */
        bool breaks = false;
        for (uint32_t k = 0; k < count; k++) {
            uint32_t in = k + 1;
            for (uint32_t j = 0; j < n; j++) in += t[j] > now + (int64_t)k * period - 500000;
            breaks = breaks || in > 32;
        }
        if (breaks != (why != NULL)) wrong++;
        if (why != NULL) {
            refused++;
            now += 1000 + (rnd >> 4) % 3000;
            continue;
        }
        for (uint32_t k = 0; k < count; k++) real[total++] = now + late + (int64_t)k * period;
        n = strobe_shot_record(t, n, count, period, now + late + (rnd >> 12) % 201);
        now += (int64_t)(count - 1) * period + 40 + 400 + 300;
    }
    for (int k = 0, first = 0; k < total; k++) {
        while (real[k] - real[first] >= 500000) first++;
        if ((uint32_t)(k - first + 1) > worst) worst = (uint32_t)(k - first + 1);
    }
    CHECK(wrong == 0);
    CHECK(refused > 100);
    CHECK(worst == 32);   /* the limit is used, and never passed */
}

/* ---------------------------------------------------------------------------------------------------------- */
/* The club flashes (club_logic.c, controller-link.md section 13, issue #504)                                  */

static void test_club_settings(void)
{
    static const char *const names[] = { "club_flash_count", "club_flash_period_us", "club_delay_us",
                                         "ball_predict_us", "club_auto", "impact_margin_us",
                                         "impact_offset_mm", "mic_early_us" };
    settings_t s;
    /* 0.15.0 (issue #625): 4 club flashes. The complete default set passes the checks, also with each flash width, and
     * gives no warning. One shot has 12 flashes: R15 permits 32 in 500 ms. */
    settings_defaults(&s);
    CHECK(s.club_flash_count == 4 && settings_check(&s) == NULL && club_wait_warning(&s) == NULL);
    CHECK(s.club_flash_count + s.flash_count <= STROBE_SHOT_WINDOW_MAX);
    for (uint32_t w = STROBE_WIDTH_MIN_US; w <= STROBE_WIDTH_MAX_US; w++) {
        s.flash_width_us = w;
        CHECK(settings_check(&s) == NULL && club_wait_warning(&s) == NULL);
    }
    settings_defaults(&s);
    s.club_flash_count = 0;                      /* the other defaults, with no club flash */
    CHECK(s.club_flash_count == 0 && s.club_flash_period_us == 5000 && s.club_delay_us == 30000 &&
          s.ball_predict_us == 62000 && s.club_auto == 2 && s.impact_margin_us == 5000 &&
          s.impact_offset_mm == 50 && s.mic_early_us == 7000);
    /* 0.15.0: the defaults agree with each other. The longest wait contains the latest impact and the margin, and
     * the prediction can start the ball flashes. */
    CHECK(club_wait_warning(&s) == NULL && club_applies(&s, TRIG_RADAR) && !club_applies(&s, TRIG_MIC));
    s.mic_wait_ms = 178;                         /* 160 + 50 / 3.68 + 5 = 178.6 ms */
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_CURVE_WAIT);
    settings_defaults(&s);
    CHECK(settings_check(&s) == NULL);
    for (int k = 0; k < 8; k++) {
        CHECK(settings_index(names[k]) == settings_index("radar_track_hz") + 1 + k && settings_is_club(names[k]));
        CHECK(settings_check_when(names[k], true, false, false) == NULL);
        if (strcmp(names[k], "impact_offset_mm") == 0) continue;
        CHECK_STR(STR0(settings_check_when(names[k], false, false, false)), CLUB_SETTING_REFUSAL);
        CHECK_STR(STR0(settings_check_when(names[k], true, true, false)), CLUB_SETTING_REFUSAL);
        CHECK_STR(STR0(settings_check_when(names[k], false, true, true)), CLUB_SETTING_REFUSAL);
    }
    /* 0.15.0 (issue #625): impact_offset_mm changes in each state without a shot, also while the strobe is armed. */
    for (int k = 0; k < 4; k++) {
        CHECK(settings_check_when("impact_offset_mm", k & 1, k & 2, false) == NULL);
        CHECK_STR(STR0(settings_check_when("impact_offset_mm", k & 1, k & 2, true)), OFFSET_SETTING_REFUSAL);
    }
    CHECK(settings_check_when("flash_count", false, true, true) == NULL);      /* the others: as before */
    CHECK_STR(STR0(settings_check_when("watch_hz", false, true, true)), WATCH_SETTING_REFUSAL);
    CHECK_STR(STR0(settings_check_when("radar_min_hz", false, true, true)), RADAR_SETTING_REFUSAL);
    CHECK(!settings_is_club(NULL) && !settings_is_club("flash_count") && !settings_is_club("cal_flash_count"));
    CHECK(settings_check_when("flash_count", false, true, false) == NULL);
    const struct { const char *name, *low, *high, *over; } range[] = {
        { "club_flash_count", "0", "16", "17" }, { "club_flash_period_us", "432", "100000", "100001" },
        { "club_delay_us", "0", "200000", "200001" }, { "ball_predict_us", "0", "500000", "500001" },
        { "club_auto", "0", "2", "3" }, { "impact_margin_us", "0", "50000", "50001" },
        { "impact_offset_mm", "-300", "400", "401" }, { "mic_early_us", "0", "50000", "50001" },
    };
    for (size_t k = 0; k < sizeof(range) / sizeof(range[0]); k++) {
        old_defaults(&s);
        const settings_t before = s;
        CHECK(settings_apply(&s, range[k].name, range[k].over) != NULL);
        CHECK(settings_apply(&s, range[k].name, strcmp(range[k].name, "impact_offset_mm") == 0 ? "-301" : "-1") != NULL);
        CHECK(memcmp(&s, &before, sizeof(s)) == 0);
        CHECK(settings_apply(&s, range[k].name, range[k].low) == NULL);
        CHECK(settings_apply(&s, range[k].name, range[k].high) == NULL);
    }
    /* R3 and the margin, with the width of the ball flashes: from the two sides, also with club_flash_count 0. */
    old_defaults(&s);
    CHECK_STR(STR0(settings_apply(&s, "club_flash_period_us", "431")),
              "club_flash_period_us must be flash_width_us plus 420 us or more.");
    CHECK(s.club_flash_period_us == 5000);
    CHECK(settings_apply(&s, "club_flash_period_us", "432") == NULL);
    CHECK(settings_apply(&s, "flash_width_us", "13") != NULL && s.flash_width_us == 12);
    /* R4: 500 ms for the whole pattern. */
    old_defaults(&s);
    CHECK(settings_apply(&s, "club_flash_count", "16") == NULL);
    CHECK(settings_apply(&s, "club_flash_period_us", "33332") == NULL);
    CHECK(settings_apply(&s, "club_flash_period_us", "33334") != NULL);
}

static void test_club_plan(void)
{
    const int64_t T = 1000000;   /* the radar detection */
    settings_t s;
    old_defaults(&s);
    CHECK(!club_applies(&s, TRIG_RADAR));   /* the default: off */
    s.club_flash_count = 3;
    CHECK(club_applies(&s, TRIG_RADAR) && !club_applies(&s, TRIG_MIC) && !club_applies(&s, TRIG_MANUAL) &&
          !club_applies(&s, TRIG_NONE));

    club_plan_t p;
    int64_t until = 0;
    club_begin(&p, &s, T, T + 40);
    CHECK(p.first_us == T + 30000 && p.deadline_us == T + 50000);
    CHECK(club_next(&p, T + 40, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 30000);
    CHECK(club_next(&p, T + 29999, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 30000);
    CHECK(club_next(&p, T + 30000, false, false, INT64_MIN, &until) == CLUB_FLASH);
    club_flash_given(&p, T + 30030);        /* the start is late: the schedule does not move */
    CHECK(club_next(&p, T + 30060, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 35000);
    CHECK(club_next(&p, T + 35000, false, false, INT64_MIN, &until) == CLUB_FLASH);
    club_flash_given(&p, T + 35030);
    CHECK(club_next(&p, T + 40000, false, false, INT64_MIN, &until) == CLUB_FLASH);
    club_flash_given(&p, T + 40030);
    /* all flashes given: the edge can still come, until mic_wait_ms */
    CHECK(club_next(&p, T + 45000, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 50001);
    CHECK(club_next(&p, T + 50000, false, false, INT64_MIN, &until) == CLUB_WAIT);
    CHECK(club_next(&p, T + 50001, false, false, INT64_MIN, &until) == CLUB_END);
    CHECK_STR(club_end_text(&p), CLUB_TEXT_NO_EDGE);
    /* an edge at the limit counts, also if the task sees it later; an edge after the limit does not */
    CHECK(club_next(&p, T + 50100, false, true, T + 50000, &until) == CLUB_BALL);
    CHECK(club_next(&p, T + 50100, false, true, T + 50001, &until) == CLUB_END);
    /* 'stop' has priority over the edge */
    CHECK(club_next(&p, T + 45000, true, true, T + 44000, &until) == CLUB_STOP);

    /* The edge stops the club flashes: also if a club flash is due. */
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, T + 100, false, true, T + 90, &until) == CLUB_BALL);
    CHECK(club_ball_us(&p, T + 100) == T + 100);   /* no club flash before: immediately */
    club_flash_given(&p, T + 30010);
    CHECK(club_next(&p, T + 35000, false, true, T + 34990, &until) == CLUB_BALL);
    CHECK(club_ball_us(&p, T + 35000) == T + 35000);
    /* R3: the edge came immediately after a club flash of 12 us. */
    CHECK(club_ball_us(&p, T + 30030) == T + 30010 + 12 + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);

    /* R3 also between two club flashes, if the first of them is late. */
    s.club_flash_period_us = 412;
    club_begin(&p, &s, T, T + 40);
    club_flash_given(&p, T + 30300);
    CHECK(club_next(&p, T + 30500, false, false, INT64_MIN, &until) == CLUB_WAIT &&
          until == T + 30300 + 12 + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);

    /* A refusal: no more club flashes, but the edge still starts the ball flashes. */
    club_flash_refused(&p);
    CHECK(club_next(&p, T + 40000, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 50001);
    CHECK(club_next(&p, T + 40000, false, true, T + 39990, &until) == CLUB_BALL);

    /* mic_enable 0: the club flashes, then the end with no wait. An edge does not count. */
    s.club_flash_period_us = 5000;
    s.club_flash_count = 1;
    s.mic_enable = 0;
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, T + 30000, false, true, T + 100, &until) == CLUB_FLASH);
    club_flash_given(&p, T + 30010);
    CHECK(club_next(&p, T + 30040, false, false, INT64_MIN, &until) == CLUB_END);
    CHECK_STR(club_end_text(&p), CLUB_TEXT_MIC_OFF);

    /* No club flash after mic_wait_ms. */
    s.mic_enable = 1;
    s.mic_wait_ms = 20;
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, T + 40, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 20001);
    CHECK(club_next(&p, T + 20001, false, false, INT64_MIN, &until) == CLUB_END);
    s.club_delay_us = 0;
    club_begin(&p, &s, T, T + 25000);
    CHECK(club_next(&p, T + 25000, false, false, INT64_MIN, &until) == CLUB_END);

    /* camera_sync strobe: no flash before the shutters are open. */
    s.mic_wait_ms = 50;
    club_begin(&p, &s, T, T + 8000);
    CHECK(p.first_us == T + 8000);
    CHECK(club_ball_us(&p, T + 5000) == T + 8000);
}

/* The predicted ball flashes (ball_predict_us): the decision of the owner of 27 December 2026. */
static void test_club_predict(void)
{
    const int64_t T = 1000000;
    const int64_t P = T + 62000;
    settings_t s;
    old_defaults(&s);
    s.club_flash_count = 16;
    CHECK(!club_predicts(&s));      /* the default mic_wait_ms (50) is before the predicted time */
    s.mic_wait_ms = 61;
    CHECK(!club_predicts(&s));
    s.mic_wait_ms = 62;
    CHECK(club_predicts(&s));       /* the same time: not later */
    s.ball_predict_us = 62001;
    CHECK(!club_predicts(&s));
    s.mic_wait_ms = 150;
    s.ball_predict_us = 0;
    CHECK(!club_predicts(&s));
    s.ball_predict_us = 62000;
    CHECK(club_predicts(&s));

    /* The club flashes until the predicted time, then the ball flashes at this time. */
    club_plan_t p;
    int64_t until = 0;
    club_begin(&p, &s, T, T + 40);
    for (int k = 0; k < 7; k++) {   /* 30 ms to 60 ms */
        CHECK(club_next(&p, T + 30000 + 5000 * k, false, false, INT64_MIN, &until) == CLUB_FLASH);
        club_flash_given(&p, T + 30000 + 5000 * k);
    }
    CHECK(club_next(&p, T + 60100, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P);
    CHECK(club_next(&p, P - 1, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P);
    CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_PREDICTED);
    CHECK(club_ball_us(&p, P) == P);
    /* The edge 1 us before, at and 1 us after the predicted time, also if the task sees it later. */
    CHECK(club_next(&p, P - 1, false, true, P - 1, &until) == CLUB_BALL);
    CHECK(club_next(&p, P, false, true, P - 1, &until) == CLUB_BALL);
    CHECK(club_next(&p, P, false, true, P, &until) == CLUB_BALL);
    CHECK(club_next(&p, P + 30, false, true, P, &until) == CLUB_BALL);
    CHECK(club_next(&p, P + 30, false, true, P + 1, &until) == CLUB_PREDICTED);
    CHECK(club_next(&p, P, true, false, INT64_MIN, &until) == CLUB_STOP);   /* 'stop' has priority */
    CHECK(club_next(&p, T + 200000, false, false, INT64_MIN, &until) == CLUB_PREDICTED);   /* a late task */

    /* R3: a club flash 10 us before the predicted time moves the ball flashes. */
    s.club_delay_us = 61990;
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, P - 10, false, false, INT64_MIN, &until) == CLUB_FLASH);
    club_flash_given(&p, P - 10);
    CHECK(club_next(&p, P + 3, false, false, INT64_MIN, &until) == CLUB_PREDICTED);
    CHECK(club_ball_us(&p, P + 3) == P - 10 + 12 + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);
    /* A club flash at the predicted time does not come. */
    s.club_delay_us = 62000;
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, T + 40, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P);
    CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_PREDICTED);

    /* The predicted time is before the first club flash: no club flash. */
    s.club_delay_us = 30000;
    s.ball_predict_us = 1000;
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, T + 40, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 1000);
    CHECK(club_next(&p, T + 1000, false, false, INT64_MIN, &until) == CLUB_PREDICTED);
    CHECK(club_ball_us(&p, T + 1000) == T + 1000);
    /* camera_sync strobe: the shutters open after the predicted time. No flash comes before that. */
    club_begin(&p, &s, T, T + 8000);
    CHECK(club_next(&p, T + 2000, false, false, INT64_MIN, &until) == CLUB_PREDICTED);
    CHECK(club_ball_us(&p, T + 2000) == T + 8000);

    /* A refused club flash: the predicted ball flashes still start. */
    s.ball_predict_us = 62000;
    club_begin(&p, &s, T, T + 40);
    club_flash_refused(&p);
    CHECK(club_next(&p, T + 30000, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P);
    CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_PREDICTED);

    /* mic_enable 0: no edge counts, and the predicted ball flashes start. */
    s.mic_enable = 0;
    s.club_flash_count = 1;
    club_begin(&p, &s, T, T + 40);
    club_flash_given(&p, T + 30000);
    CHECK(club_next(&p, T + 30040, false, true, T + 30030, &until) == CLUB_WAIT && until == P);
    CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_PREDICTED);

    /* 0, or later than mic_wait_ms: as with no predicted time. */
    s.mic_enable = 1;
    for (int k = 0; k < 2; k++) {
        s.ball_predict_us = k == 0 ? 0 : 150001;
        club_begin(&p, &s, T, T + 40);
        club_flash_given(&p, T + 30000);
        CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 150001);
        CHECK(club_next(&p, T + 150000, false, true, T + 150000, &until) == CLUB_BALL);
        CHECK(club_next(&p, T + 150001, false, false, INT64_MIN, &until) == CLUB_END);
        CHECK_STR(club_end_text(&p), CLUB_TEXT_NO_EDGE);
    }

    CHECK(shot_ball_start_name(BALL_START_NONE) == NULL);
    CHECK_STR(shot_ball_start_name(BALL_START_MIC), "mic");
    CHECK_STR(shot_ball_start_name(BALL_START_PREDICTED), "predicted");
}

/* The warning of 'set club_flash_count' and 'set mic_wait_ms'. */
static void test_club_warning(void)
{
    settings_t s;
    old_defaults(&s);
    CHECK(club_wait_warning(&s) == NULL);        /* no club flashes */
    s.club_flash_count = 4;                      /* 30 ms + 3 x 5 ms + 12 us: before 50 ms */
    CHECK(club_wait_warning(&s) == NULL);
    s.mic_wait_ms = 45;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_SHORT_WAIT);
    s.club_flash_count = 16;                     /* the end: 105012 us */
    s.mic_wait_ms = 50;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_SHORT_WAIT);
    s.mic_wait_ms = 61;
    CHECK(club_wait_warning(&s) != NULL);
    s.mic_wait_ms = 62;                          /* the predicted ball flashes come before the end of the wait */
    CHECK(club_wait_warning(&s) == NULL);
    s.ball_predict_us = 0;
    s.mic_wait_ms = 105;
    CHECK(club_wait_warning(&s) != NULL);
    s.mic_wait_ms = 106;
    CHECK(club_wait_warning(&s) == NULL);
}

/* The whole shot with a simple model of the sequencer: the club flashes, the edge or the predicted time, the ball
 * flashes. The model of the strobe module refuses with the rules R3 and R15 of strobe_logic.c. predict_ms 0: off. */
static void club_model(int predict_ms)
{
    settings_t s;
    old_defaults(&s);
    s.club_flash_count = 16;
    s.flash_count = 16;
    s.mic_wait_ms = 150;
    s.ball_predict_us = (uint32_t)predict_ms * 1000;
    s.lockout_ms = 500;
    const int last_ms = predict_ms > 0 ? predict_ms : 150;   /* the last edge that counts */
    int64_t starts[STROBE_SHOT_WINDOW_MAX];
    uint32_t n_starts = 0;
    int64_t t_radar = 1000000;
    for (int edge_ms = 0; edge_ms <= 160; edge_ms++) {
        club_plan_t p;
        club_begin(&p, &s, t_radar, t_radar + 60);
        const int64_t edge_us = t_radar + (int64_t)edge_ms * 1000;
        int64_t now = t_radar + 60, last_end = INT64_MIN / 2, until = 0;
        uint32_t given = 0;
        club_act_t act;
        for (;;) {
            act = club_next(&p, now, false, now >= edge_us, edge_us, &until);
            if (act == CLUB_WAIT) {
                CHECK(until > now);
                now = (now < edge_us && edge_us < until) ? edge_us : until;
                continue;
            }
            if (act != CLUB_FLASH) break;
            CHECK(now - last_end >= STROBE_GAP_MIN_US);
            CHECK(now < edge_us);
            CHECK(strobe_check_shot_flash(1, s.flash_period_us, now, starts, n_starts) == NULL);
            n_starts = strobe_shot_record(starts, n_starts, 1, s.flash_period_us, now + 5);
            club_flash_given(&p, now + 5);
            last_end = now + 5 + s.flash_width_us + 1;
            given++;
            now = last_end + 10;
        }
        /* 30 ms, then one flash each 5 ms, the last of the 16 at 105 ms */
        const int end_ms = (predict_ms > 0 && predict_ms < edge_ms) ? predict_ms : edge_ms;
        const int want = end_ms <= 30 ? 0 : (end_ms - 30 + 4) / 5;
        CHECK(given == (uint32_t)(want > 16 ? 16 : want));
        CHECK(act == (edge_ms <= last_ms ? CLUB_BALL : predict_ms > 0 ? CLUB_PREDICTED : CLUB_END));
        if (act == CLUB_PREDICTED) CHECK(now == t_radar + (int64_t)s.ball_predict_us);
        if (act == CLUB_BALL || act == CLUB_PREDICTED) {
            const int64_t ball = club_ball_us(&p, now);
            CHECK(ball - last_end >= STROBE_GAP_MIN_US && ball - now <= STROBE_GAP_MIN_US + 50);
            CHECK(strobe_check_shot_flash(16, s.flash_period_us, ball, starts, n_starts) == NULL);   /* R15: 16 + 16 */
            n_starts = strobe_shot_record(starts, n_starts, 16, s.flash_period_us, ball);
            now = ball + 15 * (int64_t)s.flash_period_us;
        }
        t_radar = now + (int64_t)s.lockout_ms * 1000 + 1000;   /* the next shot: immediately after the lock-out */
    }
}

static void test_club_model(void)
{
    club_model(0);
    club_model(62);
    club_model(20);    /* before the first club flash */
    club_model(110);   /* after the 16 club flashes: 16 + 16 flashes with no edge */
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Club speed, time to the impact and flash periods (issue #286): radar_speed.c                                */

typedef struct {
    float power[6][V1_FFT_N], floor[6][V1_FFT_N];
} speed_in_t;
static speed_in_t s_speed;

static uint32_t speed_random(uint32_t *x)
{
    *x = *x * 1664525u + 1013904223u;
    return *x >> 16;
}

/* Each block: noise with a mean of 1e-6 in each bin (the floor), and a peak of 3 bins at 'bin' (with its sign). */
static void speed_input(float peak, int bin, uint32_t seed)
{
    for (int b = 0; b < 6; b++) {
        for (int k = 0; k < V1_FFT_N; k++) {
            s_speed.floor[b][k] = 1e-6f;
            s_speed.power[b][k] = seed == 0 ? 1e-6f : (float)speed_random(&seed) * (2e-6f / 65535.0f);
        }
        for (int d = -1; d <= 1; d++) {
            s_speed.power[b][(bin + d + V1_FFT_N) % V1_FFT_N] += d == 0 ? peak : 0.5f * peak;
        }
    }
}

/* Gives n blocks. The bits of 'blanked' are the blanked blocks. Return: the first block (from 1) with true, or 0. */
static int speed_run(radar_speed_t *s, const radar_speed_params_t *p, int n, uint32_t blanked)
{
    int done = 0;
    radar_speed_start(s);
    for (int b = 0; b < n; b++) {
        if (radar_speed_block(s, p, s_speed.power[b], s_speed.floor[b], (blanked >> b & 1u) != 0) && done == 0) {
            done = b + 1;
        }
    }
    return done;
}

static void test_speed_value(void)
{
    radar_speed_params_t p;
    radar_speed_t s;
    float v, bin = V1_BIN_HZ / RADAR_SPEED_HZ_PER_MPS;
    radar_speed_defaults(&p);
    CHECK(p.direction == -1.0f && p.min_mps == 4.0f && p.max_mps == 60.0f && p.from_us == 10000 &&
          p.to_us == 30000);
    /* A peak on each bin that has its 3 bins in the band (4 to 51): the exact speed. */
    for (int k = 5; k <= 50; k++) {
        speed_input(1e-3f, -k, 0);
        CHECK(speed_run(&s, &p, 6, 0) == 6);
        CHECK(s.used == 4 && radar_speed_get(&s, &p, &v) && fabsf(v - (float)k * bin) < 0.01f);
        /* The other direction sees only the floor. */
        p.direction = 1.0f;
        speed_run(&s, &p, 6, 0);
        CHECK(!radar_speed_get(&s, &p, &v) && v == 0.0f);
        speed_input(1e-3f, k, 0);
        speed_run(&s, &p, 6, 0);
        CHECK(radar_speed_get(&s, &p, &v) && fabsf(v - (float)k * bin) < 0.01f);
        p.direction = -1.0f;
    }
    /* Peaks outside the band: no value. Static objects (0 Hz) and slow movement, and more than 60 m/s. */
    const int out[] = { 0, -2, -53, -127, 128 };
    for (size_t k = 0; k < sizeof(out) / sizeof(out[0]); k++) {
        speed_input(1e-3f, out[k], 0);
        speed_run(&s, &p, 6, 0);
        CHECK(!radar_speed_get(&s, &p, &v) && v == 0.0f);
    }
    /* A weak signal over noise: approximately 5 x the floor. The mean with no floor is much too high. */
    double sum = 0.0, raw = 0.0, worst = 0.0;
    for (uint32_t seed = 1; seed <= 200; seed++) {
        speed_input(1e-4f, -9, seed * 7919u);
        speed_run(&s, &p, 6, 0);
        CHECK(radar_speed_get(&s, &p, &v));
        sum += v;
        worst = fmax(worst, fabs(v - 9.0 * bin));
        memset(s_speed.floor, 0, sizeof(s_speed.floor));
        speed_run(&s, &p, 6, 0);
        CHECK(radar_speed_get(&s, &p, &v));
        raw += v;
    }
    printf("club speed, weak signal at %.2f m/s: mean %.2f (largest error %.2f), with no floor %.2f\n",
           9.0 * bin, sum / 200, worst, raw / 200);
    CHECK(fabs(sum / 200 - 9.0 * bin) < 0.2 && worst < 1.5 && raw / 200 > 9.0 * bin + 3.0);
}

static void test_speed_no_value(void)
{
    radar_speed_params_t p;
    radar_speed_t s;
    float v = 5.0f;
    radar_speed_defaults(&p);
    speed_input(1e-3f, -10, 0);
    /* No block, and a window that is not complete. */
    radar_speed_start(&s);
    CHECK(!radar_speed_get(&s, &p, &v) && v == 0.0f);
    for (int n = 1; n < 6; n++) {
        CHECK(speed_run(&s, &p, n, 0) == 0 && !radar_speed_get(&s, &p, &v));
    }
    CHECK(speed_run(&s, &p, 6, 0) == 6 && radar_speed_get(&s, &p, &v));
    /* More blocks after the window change nothing. */
    const radar_speed_t before = s;
    CHECK(radar_speed_block(&s, &p, s_speed.power[0], s_speed.floor[0], false));
    CHECK(s.blocks == before.blocks && s.used == before.used && s.power == before.power);
    /* The blocks before the window do not count. */
    for (int k = 0; k < V1_FFT_N; k++) {
        s_speed.power[0][k] = s_speed.power[1][k] = 1.0f;
    }
    speed_run(&s, &p, 6, 0);
    CHECK(radar_speed_get(&s, &p, &v) && fabsf(v - 10.0f * V1_BIN_HZ / RADAR_SPEED_HZ_PER_MPS) < 0.01f);
    /* Blanked blocks take time but do not count: 2 blocks are sufficient, 1 is not. */
    CHECK(speed_run(&s, &p, 6, 0x0C) == 6 && s.used == 2 && radar_speed_get(&s, &p, &v));
    CHECK(speed_run(&s, &p, 6, 0x1C) == 6 && s.used == 1 && !radar_speed_get(&s, &p, &v));
    CHECK(speed_run(&s, &p, 6, 0x3F) == 6 && s.used == 0 && !radar_speed_get(&s, &p, &v));
    radar_speed_start(&s);
    for (int b = 0; b < 6; b++) {
        radar_speed_block(&s, &p, NULL, NULL, false);
    }
    CHECK(s.used == 0 && !radar_speed_get(&s, &p, &v));
    /* Noise only, all zeros, and a value that is not a number. */
    speed_input(0.0f, -10, 77);
    speed_run(&s, &p, 6, 0);
    CHECK(!radar_speed_get(&s, &p, &v));
    memset(&s_speed, 0, sizeof(s_speed));
    speed_run(&s, &p, 6, 0);
    CHECK(!radar_speed_get(&s, &p, &v));
    s_speed.power[3][V1_FFT_N - 10] = NAN;
    speed_run(&s, &p, 6, 0);
    CHECK(!radar_speed_get(&s, &p, &v) && v == 0.0f);
    /* No direction, a band with no bins, a window with no block. */
    speed_input(1e-3f, -10, 0);
    p.direction = 0.0f;
    speed_run(&s, &p, 6, 0);
    CHECK(!radar_speed_get(&s, &p, &v));
    radar_speed_defaults(&p);
    p.min_mps = 60.0f;
    p.max_mps = 4.0f;
    speed_run(&s, &p, 6, 0);
    CHECK(!radar_speed_get(&s, &p, &v));
    radar_speed_defaults(&p);
    p.to_us = 4999;
    CHECK(speed_run(&s, &p, 6, 0) == 1 && !radar_speed_get(&s, &p, &v));
    /* The window edges are not at a block edge: only a complete block counts. */
    radar_speed_defaults(&p);
    p.from_us = 10001;
    p.to_us = 29999;
    CHECK(speed_run(&s, &p, 6, 0) == 5 && s.used == 2 && radar_speed_get(&s, &p, &v));
}

/* The spectrum of a tone in each block, as detector v1 makes it (Hann window, 240 frames and 16 zeros), on a floor of
 * 1e-6 in each bin. The power of the tone is 1e-2: 40 dB more than one bin of the floor. */
static void speed_tone(float mps)
{
    static radar_det_state_t st;
    const double w = -2.0 * M_PI * (double)mps * RADAR_SPEED_HZ_PER_MPS / RADAR_FS_HZ;
    radar_detector_v1.reset(&st);
    for (int b = 0; b < 6; b++) {
        float *re = s_speed.power[b], im[V1_FFT_N] = { 0 };
        double mean_re = 0.0, mean_im = 0.0, sum = 0.0;
        for (int n = 0; n < RADAR_BLOCK_FRAMES; n++) {
            mean_re += cos(w * (b * RADAR_BLOCK_FRAMES + n)) / RADAR_BLOCK_FRAMES;
            mean_im += sin(w * (b * RADAR_BLOCK_FRAMES + n)) / RADAR_BLOCK_FRAMES;
        }
        memset(re, 0, sizeof(s_speed.power[b]));
        for (int n = 0; n < RADAR_BLOCK_FRAMES; n++) {
            const double hann = 0.5 - 0.5 * cos(2.0 * M_PI * (n + 0.5) / RADAR_BLOCK_FRAMES);
            re[n] = (float)(0.1 * hann * (cos(w * (b * RADAR_BLOCK_FRAMES + n)) - mean_re));
            im[n] = (float)(0.1 * hann * (sin(w * (b * RADAR_BLOCK_FRAMES + n)) - mean_im));
            sum += hann * hann;
        }
        radar_v1_fft(&st, re, im);
        for (int k = 0; k < V1_FFT_N; k++) {
            re[k] = (re[k] * re[k] + im[k] * im[k]) / (float)(V1_FFT_N * sum) + 1e-6f;
            s_speed.floor[b][k] = 1e-6f;
        }
    }
}

static void test_speed_band_edge(void)
{
    radar_speed_params_t p, wide;
    radar_speed_t s;
    float v;
    radar_speed_defaults(&p);
    /* A tone in the band: the correct speed. */
    for (float mps = 6.0f; mps <= 58.0f; mps += 0.5f) {
        speed_tone(mps);
        speed_run(&s, &p, 6, 0);
        CHECK(radar_speed_get(&s, &p, &v) && fabsf(v - mps) < 0.05f);
    }
    /* A strong tone outside the band: its power in the first or the last bin of the band gives no value. */
    for (float mps = 0.0f; mps <= 4.0f; mps += 0.25f) {
        speed_tone(mps);
        speed_run(&s, &p, 6, 0);
        CHECK(!radar_speed_get(&s, &p, &v) && v == 0.0f);
    }
    for (float mps = 60.0f; mps <= 80.0f; mps += 0.5f) {
        speed_tone(mps);
        speed_run(&s, &p, 6, 0);
        CHECK(!radar_speed_get(&s, &p, &v) && v == 0.0f);
    }
    /* These tones have sufficient power in the band: only the rule of the first and the last bin stops them. */
    const float out[] = { 3.0f, 61.0f };
    for (size_t k = 0; k < 2; k++) {
        speed_tone(out[k]);
        speed_run(&s, &p, 6, 0);
        CHECK(s.used == 4 && s.power > p.min_ratio * s.floor);
        CHECK(!radar_speed_get(&s, &p, &v));
    }
    /* The rule uses the bins of the band in the parameters: with a wider band, 3.0 m/s is a value. */
    wide = p;
    wide.min_mps = 1.0f;
    speed_tone(3.0f);
    speed_run(&s, &wide, 6, 0);
    CHECK(radar_speed_get(&s, &wide, &v) && fabsf(v - 3.0f) < 0.05f);
}

/* Detector v1 detects again each 15 ms in one swing. Only the first detection can start the measurement. */
static void test_speed_repeated_detections(void)
{
    radar_speed_params_t p;
    radar_speed_t first, each;
    v1_run_t *t = &s_v1;
    float v;
    int n_det = 0, first_det = 0, first_done = 0, each_done = 0;
    radar_speed_defaults(&p);
    speed_input(1e-3f, -11, 0);     /* the spectrum of a club at 12.8 m/s, the same for each block */
    v1_quiet(t);
    t->p.extra[V1_DIRECTION] = -1.0f;
    t->p.threshold = 6.0f;
    t->p.blocks = 3;
    radar_speed_start(&first);
    radar_speed_start(&each);
    /* 14 blocks (70 ms) with the club, then noise. Block b ends b x 5 ms after the start of the club signal. */
    for (int b = 1; b <= 30; b++) {
        const bool detected = v1_block(t, -11.0f * V1_BIN_HZ, b <= 14 ? 60000.0f : 0.0f, 0, 0, false);
        const bool measures = n_det > 0;
        n_det += detected ? 1 : 0;
        if (measures && first_done == 0 &&
            radar_speed_block(&first, &p, s_speed.power[0], s_speed.floor[0], false)) {
            first_done = b;
        }
        if (detected) {
            first_det = first_det == 0 ? b : first_det;
            radar_speed_start(&each);        /* the wrong caller: a new start at each detection */
        } else if (measures && each_done == 0 &&
                   radar_speed_block(&each, &p, s_speed.power[0], s_speed.floor[0], false)) {
            each_done = b;
        }
        if (first_done == b) {
            /* The correct caller has the value 30 ms after the first detection. The wrong caller has no value. */
            CHECK(radar_speed_get(&first, &p, &v) && fabsf(v - 11.0f * V1_BIN_HZ / RADAR_SPEED_HZ_PER_MPS) < 0.01f);
            CHECK(!radar_speed_get(&each, &p, &v));
        }
    }
    CHECK(n_det == 4 && first_det == 3);
    CHECK((first_done - first_det) * RADAR_BLOCK_US == 30000);
    /* 3 more detections x 15 ms + 30 ms: later than the predicted impact of this club (60 ms). */
    radar_impact_params_t ip;
    uint32_t impact_us = 0;
    radar_impact_defaults(&ip);
    CHECK((each_done - first_det) * RADAR_BLOCK_US == 75000);
    CHECK(radar_speed_get(&first, &p, &v) && radar_impact_time(&ip, v, &impact_us));
    CHECK(impact_us > 30000 && impact_us < 75000);
}

static void test_impact_time(void)
{
    radar_impact_params_t p;
    uint32_t t = 1;
    radar_impact_defaults(&p);
    CHECK(radar_impact_time(&p, 10.0f, &t) && t == 74600);
    CHECK(radar_impact_time(&p, 4.0f, &t) && t == 176000);
    CHECK(radar_impact_time(&p, 29.0f, &t) && t == 30310);
    const float bad[] = { 0.0f, -10.0f, 3.99f, 29.5f, 60.0f, 60.1f, NAN, INFINITY, -INFINITY };
    for (size_t k = 0; k < sizeof(bad) / sizeof(bad[0]); k++) {
        t = 1;
        CHECK(!radar_impact_time(&p, bad[k], &t) && t == 0);
    }
    /* Wrong parameters do not divide by zero and do not overflow the result. */
    p.min_mps = -1.0f;
    CHECK(!radar_impact_time(&p, 0.0f, &t) && t == 0);
    p.max_ms = INFINITY;
    CHECK(!radar_impact_time(&p, 1e-30f, &t) && t == 0);
    p.a_ms = -500.0f;
    p.min_ms = -1000.0f;
    CHECK(!radar_impact_time(&p, 10.0f, &t) && t == 0);
    p.a_ms = NAN;
    CHECK(!radar_impact_time(&p, 10.0f, &t) && t == 0);
}

static void test_flash_select(void)
{
    const radar_flash_row_t *t = radar_flash_table;
    for (int k = 0; k < RADAR_FLASH_ROWS; k++) {
        /* 0.15.1: two rows can have the same period. A faster club never has a longer one. */
        CHECK(k == 0 || (t[k].below_mps > t[k - 1].below_mps && t[k].ball_period_us <= t[k - 1].ball_period_us &&
                         t[k].club_period_us <= t[k - 1].club_period_us));
        /* The range of docs/safety.md section 2.4: 8 ball flashes or fewer, 1500 us or more apart. */
        CHECK(t[k].ball_count <= 8 && t[k].ball_period_us >= 1500);
        /* Each row obeys the limits at the largest width and with 16 club flashes. */
        CHECK(strobe_check_sequence(t[k].ball_count, STROBE_WIDTH_MAX_US, t[k].ball_period_us) == NULL);
        CHECK(strobe_check_sequence(STROBE_COUNT_MAX, STROBE_WIDTH_MAX_US, t[k].club_period_us) == NULL);
        CHECK(t[k].ball_count * t[k].ball_period_us <= STROBE_SEQUENCE_MAX_US &&
              STROBE_COUNT_MAX * t[k].club_period_us <= STROBE_SEQUENCE_MAX_US);
    }
    /* The decision of the owner (issue #643) at each side of each limit. The club periods do not become longer. */
    static const struct { float mps; uint32_t count, ball_us, club_us; } want[] = {
        { 0.1f, 8, 8500, 5000 }, { 7.99f, 8, 8500, 5000 }, { 8.0f, 7, 4400, 5000 }, { 9.99f, 7, 4400, 5000 },
        { 10.0f, 8, 3500, 3500 }, { 14.99f, 8, 3500, 3500 }, { 15.0f, 8, 3500, 3500 }, { 24.99f, 8, 3500, 3500 },
        { 25.0f, 8, 2000, 1750 }, { 29.99f, 8, 2000, 1750 }, { 30.0f, 8, 1500, 1500 }, { 60.0f, 8, 1500, 1500 },
    };
    for (size_t k = 0; k < sizeof(want) / sizeof(want[0]); k++) {
        const radar_flash_row_t *row = radar_flash_select(want[k].mps, 20, 16, 20);
        CHECK(row != NULL && row->ball_count == want[k].count && row->ball_period_us == want[k].ball_us &&
              row->club_period_us == want[k].club_us);
    }
    for (int v = 1; v <= 600; v++) {
        const float mps = (float)v / 10.0f;
        const radar_flash_row_t *row = radar_flash_select(mps, 20, 16, 20);
        /* The club periods of 0.13.0 to 0.15.0. */
        CHECK(row != NULL && row->club_period_us <= (mps < 12.0f ? 5000u : mps < 25.0f ? 3500u : 1750u));
    }
    /* No value: the caller uses its settings. */
    const float bad[] = { 0.0f, -5.0f, 60.1f, NAN, INFINITY };
    for (size_t k = 0; k < sizeof(bad) / sizeof(bad[0]); k++) {
        CHECK(radar_flash_select(bad[k], 20, 16, 20) == NULL);
    }
    CHECK(radar_flash_select(20.0f, 0, 16, 20) == NULL && radar_flash_select(20.0f, 41, 16, 20) == NULL);
    CHECK(radar_flash_select(20.0f, 20, 17, 20) == NULL && radar_flash_select(20.0f, 20, 16, 41) == NULL);
    CHECK(radar_flash_select(20.0f, 20, 1, 0) == NULL);
    /* No club flashes (club_flash_count 0): the row, for each club width. The ball flashes and the speed count. */
    CHECK(radar_flash_select(5.0f, 20, 0, 20) == &t[0] && radar_flash_select(20.0f, 20, 0, 20) == &t[2] &&
          radar_flash_select(28.0f, 20, 0, 20) == &t[3] && radar_flash_select(40.0f, 20, 0, 20) == &t[4]);
    CHECK(radar_flash_select(20.0f, 20, 0, 0) == &t[2] && radar_flash_select(20.0f, 20, 0, 41) == &t[2]);
    CHECK(radar_flash_select(20.0f, 41, 0, 20) == NULL && radar_flash_select(60.1f, 20, 0, 20) == NULL);
}

/* 0.13.0: the plan of a shot with club_auto (club_speed()), issue #286. */
static void test_club_auto_plan(void)
{
    const int64_t T = 1000000, K = T + 31000;   /* the radar detection, the time at which the speed is known */
    settings_t s;
    club_plan_t p;
    int64_t until;
    old_defaults(&s);
    CHECK(!club_auto_applies(&s) && !club_applies(&s, TRIG_RADAR));
    s.club_auto = 1;
    CHECK(club_auto_applies(&s) && club_applies(&s, TRIG_RADAR));   /* also with club_flash_count 0 */
    CHECK(!club_applies(&s, TRIG_MIC) && !club_applies(&s, TRIG_MANUAL));
    s.radar_detector = 0;
    CHECK(!club_auto_applies(&s) && !club_applies(&s, TRIG_RADAR));
    s.club_flash_count = 4;
    s.mic_wait_ms = 150;
    club_begin(&p, &s, T, T + 40);              /* v0: as 0.12.0 */
    CHECK(!p.speed_wait && club_next(&p, T + 30000, false, false, INT64_MIN, &until) == CLUB_FLASH);
    s.radar_detector = 1;

    /* No club flash and no predicted start before the speed is known, also with short times in the settings. */
    s.club_delay_us = 0;
    s.ball_predict_us = 1000;
    club_begin(&p, &s, T, T + 40);
    CHECK(p.speed_wait && p.impact_us == INT64_MIN && p.ball_count == 8 && p.ball_period_us == 1750);
    CHECK(club_next(&p, T + 100, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + CLUB_SPEED_WAIT_US);
    CHECK(club_next(&p, T + 30900, false, false, INT64_MIN, &until) == CLUB_WAIT);
    /* An edge in this time: the ball flashes at once, with the settings. */
    CHECK(club_next(&p, T + 20010, false, true, T + 20000, &until) == CLUB_BALL);
    CHECK(club_ball_us(&p, T + 20010) == T + 20010 && p.ball_count == 8 && p.ball_period_us == 1750);
    CHECK(club_next(&p, T + 20010, true, true, T + 20000, &until) == CLUB_STOP);

    /* 12.7 m/s: the impact at 7 + 676 / 12.7 = 60.23 ms; 21.6 m/s at the impact: 8 x 3500 us, club flashes 3500 us. */
    old_defaults(&s);
    s.club_auto = 1;
    s.club_flash_count = 4;
    s.mic_wait_ms = 150;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    const int64_t P = p.impact_us;
    CHECK(P >= T + 60227 && P <= T + 60229);
    CHECK(!p.speed_wait && p.speed_mps == 12.7f && p.predict && p.predict_us == P);
    CHECK(p.period_us == 3500 && p.ball_count == 8 && p.ball_period_us == 3500);
    CHECK(p.first_us == P - 4 * 3500);
    for (int k = 0; k < 4; k++) {
        CHECK(club_next(&p, P - 14000 + 3500 * k - 1, false, false, INT64_MIN, &until) == CLUB_WAIT);
        CHECK(club_next(&p, P - 14000 + 3500 * k, false, false, INT64_MIN, &until) == CLUB_FLASH);
        club_flash_given(&p, P - 14000 + 3500 * k);
    }
    CHECK(club_next(&p, P - 100, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P);
    CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_PREDICTED && club_ball_us(&p, P) == P);
    CHECK(club_next(&p, P, false, true, P - 10, &until) == CLUB_BALL);        /* the edge has priority */
    CHECK(club_next(&p, P + 20, false, true, P + 10, &until) == CLUB_PREDICTED);

    /* 16 club flashes do not fit before the impact: they start at once. */
    s.club_flash_count = 16;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(p.first_us == K && club_next(&p, K, false, false, INT64_MIN, &until) == CLUB_FLASH);
    /* camera_sync strobe: the shutters open later than the speed is known. */
    club_begin(&p, &s, T, T + 45000);
    club_speed(&p, &s, 12.7f, K);
    CHECK(p.first_us == T + 45000 && club_ball_us(&p, K) == T + 45000);

    /* flash_count is the largest number of ball flashes. */
    s.flash_count = 3;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(p.ball_count == 3 && p.ball_period_us == 3500);
    s.flash_count = 16;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(p.ball_count == 8);
    /* 5.5 m/s: 9.35 m/s at the impact. This row has 7 ball flashes, thus fewer than flash_count. */
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 5.5f, K);
    CHECK(p.ball_count == 7 && p.ball_period_us == 4400 && p.period_us == 5000);

    /* No speed (0, not a number) or no predicted time (more than 29.4 m/s): the settings. */
    old_defaults(&s);
    s.club_auto = 1;
    s.club_flash_count = 4;
    s.mic_wait_ms = 150;
    const float none[] = { 0.0f, -1.0f, NAN, 35.0f, 3.0f };
    for (size_t k = 0; k < sizeof(none) / sizeof(none[0]); k++) {
        club_begin(&p, &s, T, T + 40);
        club_speed(&p, &s, none[k], K);
        CHECK(!p.speed_wait && p.impact_us == INT64_MIN && p.speed_mps == (none[k] > 0.0f ? none[k] : 0.0f));
        CHECK(p.period_us == 5000 && p.ball_count == 8 && p.ball_period_us == 1750);
        CHECK(p.first_us == K && p.predict && p.predict_us == T + 62000);   /* club_delay_us 30000 is in the past */
    }
    s.club_delay_us = 40000;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 0.0f, K);
    CHECK(p.first_us == T + 40000);

    /* ball_predict_us 0 switches the predicted start off. The edge still counts until the end of the wait. */
    s.ball_predict_us = 0;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(!p.predict && p.impact_us == P && p.ball_period_us == 3500);
    CHECK(club_next(&p, T + 100000, false, true, T + 99990, &until) == CLUB_BALL);
    /* An impact after mic_wait_ms: no predicted start. */
    s.ball_predict_us = 62000;
    s.mic_wait_ms = 60;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(!p.predict && p.impact_us == P);
    CHECK(club_next(&p, T + 60001, false, false, INT64_MIN, &until) == CLUB_END);

    /* mic_wait_ms ends before the speed is known. */
    s.mic_wait_ms = 20;
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, T + 100, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 20001);
    CHECK(club_next(&p, T + 20001, false, false, INT64_MIN, &until) == CLUB_END);
    CHECK(club_next(&p, T + 20001, false, true, T + 20001, &until) == CLUB_END);
    s.ball_predict_us = 10000;
    club_begin(&p, &s, T, T + 40);
    CHECK(club_next(&p, T + 10000, false, false, INT64_MIN, &until) == CLUB_WAIT);
    CHECK(club_next(&p, T + 20001, false, false, INT64_MIN, &until) == CLUB_PREDICTED);

    /* The warning for a short mic_wait_ms. CLUB_AUTO_WAIT_MS is later than the impact of the slowest possible speed. */
    old_defaults(&s);
    s.club_auto = 1;
    s.mic_wait_ms = CLUB_AUTO_WAIT_MS - 1;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_AUTO_WAIT);
    s.mic_wait_ms = CLUB_AUTO_WAIT_MS;
    CHECK(club_wait_warning(&s) == NULL);
    s.impact_margin_us = 1;                     /* the limit includes the margin */
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_AUTO_WAIT);
    s.impact_margin_us = 11000;
    s.mic_wait_ms = CLUB_AUTO_WAIT_MS + 10;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_AUTO_WAIT);
    s.mic_wait_ms = CLUB_AUTO_WAIT_MS + 11;
    CHECK(club_wait_warning(&s) == NULL);
    s.mic_wait_ms = 50;
    s.radar_detector = 0;
    CHECK(club_wait_warning(&s) == NULL);
    radar_impact_params_t ip;
    uint32_t t_us;
    radar_impact_defaults(&ip);
    CHECK(radar_impact_time(&ip, 4.5f * V1_BIN_HZ / RADAR_SPEED_HZ_PER_MPS, &t_us) && t_us <= CLUB_AUTO_WAIT_MS * 1000);
}

/* 0.13.0: the end of the wait for the speed (the radar gave no answer): shot.c calls club_speed() at speed_until_us. */
static void test_club_speed_timeout(void)
{
    const int64_t T = 1000000, E = T + CLUB_SPEED_WAIT_US;
    settings_t s;
    club_plan_t p;
    int64_t until;
    old_defaults(&s);
    s.club_auto = 1;
    s.club_flash_count = 4;
    s.mic_wait_ms = 150;
    s.impact_margin_us = 11000;                 /* not used: no predicted impact */
    club_begin(&p, &s, T, T + 40);
    CHECK(p.speed_until_us == E);
    CHECK(club_next(&p, E - 1, false, false, INT64_MIN, &until) == CLUB_WAIT && until == E);
    club_speed(&p, &s, 0.0f, p.speed_until_us);
    CHECK(!p.speed_wait && p.speed_mps == 0.0f && p.impact_us == INT64_MIN);
    CHECK(p.first_us == E && p.period_us == 5000 && p.ball_count == 8 && p.ball_period_us == 1750);
    CHECK(p.predict && p.predict_us == T + 62000);
    for (int k = 0; k < 4; k++) {
        CHECK(club_next(&p, E + 5000 * k, false, false, INT64_MIN, &until) == CLUB_FLASH);
        club_flash_given(&p, E + 5000 * k);
    }
    CHECK(club_next(&p, E + 15100, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 62000);
    CHECK(club_next(&p, T + 62000, false, false, INT64_MIN, &until) == CLUB_PREDICTED);
    /* A speed that comes only at the end of the wait is still used. */
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, p.speed_until_us);
    CHECK(p.impact_us > E && p.first_us == p.impact_us - 4 * 3500 && p.predict_us == p.impact_us + 11000);
}

/* 0.13.0: impact_margin_us moves the predicted start of the ball flashes, and nothing else. */
static void test_impact_margin(void)
{
    const int64_t T = 1000000, K = T + 31000;
    settings_t s;
    club_plan_t p;
    int64_t until;
    old_defaults(&s);
    s.club_auto = 1;
    s.club_flash_count = 16;
    s.mic_wait_ms = 150;
    s.impact_margin_us = 11000;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    const int64_t P = p.impact_us, B = P + 11000;
    CHECK(P >= T + 60227 && P <= T + 60229);
    CHECK(p.predict && p.predict_us == B && p.first_us == K && p.period_us == 3500);
    /* 16 club flashes do not fit: they come only before the predicted impact, not in the margin. */
    int given = 0;
    int64_t now = K;
    while (club_next(&p, now, false, false, INT64_MIN, &until) != CLUB_PREDICTED && given < 17 && now < B) {
        if (club_next(&p, now, false, false, INT64_MIN, &until) == CLUB_FLASH) {
            CHECK(now < P);
            club_flash_given(&p, now);
            given++;
        } else {
            now = until;
        }
    }
    CHECK(given == 9 && now == B);   /* 31.0 ms to 59.0 ms */
    CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_WAIT && until == B);
    CHECK(club_next(&p, B - 1, false, false, INT64_MIN, &until) == CLUB_WAIT && until == B);
    /* An edge between the predicted impact and the start: the ball flashes start at the edge, with the table. */
    CHECK(club_next(&p, P + 5010, false, true, P + 5000, &until) == CLUB_BALL);
    CHECK(club_next(&p, B + 10, false, true, B, &until) == CLUB_BALL);
    CHECK(club_next(&p, B + 10, false, true, B + 1, &until) == CLUB_PREDICTED);
    CHECK(p.ball_count == 8 && p.ball_period_us == 3500);

    /* The start with the margin at the end of the wait, and 1 ms later than it: then there is no predicted start, and
     * the club flashes still end before the predicted impact. */
    s.mic_wait_ms = 72;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(p.predict && p.predict_us == B);
    s.mic_wait_ms = 71;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(!p.predict && p.impact_us == P);
    p.given = 9;
    p.last_end_us = K + 8 * 3500 + 12;
    CHECK(club_next(&p, P + 100, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + 71001);
    CHECK(club_next(&p, P + 5010, false, true, P + 5000, &until) == CLUB_BALL);
    CHECK(club_next(&p, T + 71001, false, false, INT64_MIN, &until) == CLUB_END);
    /* ball_predict_us 0 also switches the start with the margin off. */
    s.mic_wait_ms = 150;
    s.ball_predict_us = 0;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 12.7f, K);
    CHECK(!p.predict);
}

/* The 19 hits of radar-detector-bench.md section 10.2: how many predicted starts come before the microphone edge. */
static void test_impact_margin_hits(void)
{
    /* The predicted time and the time of the edge after the detection, in 0.1 ms. */
    static const uint16_t hits[19][2] = {
        { 758, 865 }, { 600, 574 }, { 795, 752 }, { 604, 656 }, { 598, 640 }, { 589, 646 }, { 800, 869 },
        { 648, 638 }, { 580, 591 }, { 602, 580 }, { 547, 549 }, { 591, 605 }, { 581, 572 }, { 596, 635 },
        { 580, 559 }, { 595, 529 }, { 954, 1013 }, { 540, 589 }, { 601, 619 },
    };
    const struct { uint32_t margin_us; int early; } cases[] = { { 0, 12 }, { 5000, 5 }, { 11000, 0 } };
    const int64_t T = 1000000;
    settings_t s;
    old_defaults(&s);
    s.club_auto = 1;
    s.club_flash_count = 4;
    s.mic_wait_ms = 150;
    for (size_t c = 0; c < sizeof(cases) / sizeof(cases[0]); c++) {
        int early = 0, ball = 0;
        s.impact_margin_us = cases[c].margin_us;
        for (size_t k = 0; k < 19; k++) {
            const int64_t edge = T + 100 * (int64_t)hits[k][1];
            club_plan_t p;
            int64_t until;
            club_begin(&p, &s, T, T + 40);
            club_speed(&p, &s, 676.0f / ((float)hits[k][0] / 10.0f - 7.0f), T + 31000);
            CHECK(p.impact_us - T >= 100 * (int64_t)hits[k][0] - 2 && p.impact_us - T <= 100 * (int64_t)hits[k][0] + 2);
            const club_act_t act = club_next(&p, edge, false, true, edge, &until);
            early += act == CLUB_PREDICTED;
            ball += act == CLUB_BALL;
        }
        printf("impact_margin_us %5u: %d of 19 predicted starts before the edge\n", (unsigned)cases[c].margin_us, early);
        CHECK(early == cases[c].early && ball == 19 - early);
    }
}

/* Each speed, each width and each club count: the selected flashes obey the limits of the settings and R3, R4 and R15. */
static void test_club_auto_limits(void)
{
    settings_t s;
    club_plan_t p;
    old_defaults(&s);
    s.club_auto = 1;
    s.flash_count = STROBE_COUNT_MAX;
    s.mic_wait_ms = 150;
    uint32_t bad = 0, selected = 0;
    for (uint32_t width = STROBE_WIDTH_MIN_US; width <= STROBE_WIDTH_MAX_US; width++) {
        for (uint32_t count = 0; count <= STROBE_COUNT_MAX; count += 4) {
            s.flash_width_us = width;
            s.club_flash_count = count;
            for (float v = 4.0f; v <= 60.0f; v += 0.5f) {
                club_begin(&p, &s, 1000000, 1000040);
                club_speed(&p, &s, v, 1031000);
                if (p.impact_us == INT64_MIN) continue;
                selected++;
                bad += p.period_us < width + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US;
                bad += strobe_check_sequence(p.ball_count, width, p.ball_period_us) != NULL;
                bad += count > 0 && strobe_check_sequence(count, width, p.period_us) != NULL;
                bad += p.first_us < 1031000 || p.count + p.ball_count > STROBE_SHOT_WINDOW_MAX;
            }
        }
    }
    CHECK(bad == 0 && selected > 5000);
}

/* ---- 0.14.0, issue #546: club_auto 2, the radar curve (club_curve()) ---- */

static void curve_settings(settings_t *s)
{
    old_defaults(s);
    s->club_auto = 2;
    s->club_flash_count = 4;
    s->mic_wait_ms = 150;
}

/* The settings, the wait with no estimate, and the plan of one estimate. */
static void test_curve_plan(void)
{
    const int64_t T = 1000000;
    settings_t s;
    club_plan_t p;
    int64_t until;
    curve_settings(&s);
    CHECK(club_curve_applies(&s) && club_auto_applies(&s) && club_applies(&s, TRIG_RADAR));
    CHECK(!club_applies(&s, TRIG_MIC) && !club_applies(&s, TRIG_MANUAL));
    s.radar_detector = 0;
    CHECK(!club_curve_applies(&s) && !club_auto_applies(&s));
    s.radar_detector = 1;
    s.club_auto = 1;
    CHECK(!club_curve_applies(&s) && club_auto_applies(&s));

    /* No estimate: no club flash and no predicted start until the end of the wait. Then the settings of 0.12.0. */
    curve_settings(&s);
    club_begin(&p, &s, T, T + 40);
    CHECK(p.speed_wait && p.curve && p.speed_until_us == T + CLUB_CURVE_WAIT_US);
    CHECK(club_next(&p, T + 70000, false, false, INT64_MIN, &until) == CLUB_WAIT && until == T + CLUB_CURVE_WAIT_US);
    s.ball_predict_us = CLUB_CURVE_WAIT_US + 20000;
    s.mic_wait_ms = 200;
    club_begin(&p, &s, T, T + 40);
    club_speed(&p, &s, 0.0f, T + CLUB_CURVE_WAIT_US);
    CHECK(p.impact_us == INT64_MIN && p.period_us == 5000 && p.ball_count == 8 && p.ball_period_us == 1750);
    CHECK(p.first_us == T + CLUB_CURVE_WAIT_US && p.predict && p.predict_us == T + CLUB_CURVE_WAIT_US + 20000);
    CHECK(club_next(&p, T + CLUB_CURVE_WAIT_US, false, false, INT64_MIN, &until) == CLUB_FLASH);
    club_flash_given(&p, T + CLUB_CURVE_WAIT_US);
    CHECK(!club_edge_early(&p, T + CLUB_CURVE_WAIT_US + 1000));   /* no window without a prediction */
    CHECK(club_next(&p, T + CLUB_CURVE_WAIT_US + 1010, false, true, T + CLUB_CURVE_WAIT_US + 1000, &until) == CLUB_BALL);
    CHECK(club_next(&p, T + CLUB_CURVE_WAIT_US + 20000, false, false, INT64_MIN, &until) == CLUB_PREDICTED);
    /* An edge before the first estimate starts the ball flashes with the settings, as club_auto 1. */
    curve_settings(&s);
    club_begin(&p, &s, T, T + 40);
    CHECK(!club_edge_early(&p, T + 20000));
    CHECK(club_next(&p, T + 20010, false, true, T + 20000, &until) == CLUB_BALL && p.ball_period_us == 1750);

    /* 12.5 m/s and 50 mm: the impact 4 ms after the pass. 19.1 m/s at the impact: 8 x 3500 us, club flashes 3500 us. */
    club_begin(&p, &s, T, T + 40);
    club_curve(&p, &s, T + 60000, 12.5f, T + 40000);
    const int64_t P = T + 64000;
    CHECK(!p.speed_wait && p.impact_us == P && p.predict && p.predict_us == P && p.speed_mps == 12.5f);
    CHECK(p.period_us == 3500 && p.ball_count == 8 && p.ball_period_us == 3500);
    for (int k = 4; k >= 1; k--) {
        CHECK(club_next(&p, P - 3500 * k - 1, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P - 3500 * k);
        CHECK(club_next(&p, P - 3500 * k + 60, false, false, INT64_MIN, &until) == CLUB_FLASH);   /* a late task */
        club_flash_given(&p, P - 3500 * k + 60);
    }
    CHECK(club_next(&p, P - 3000, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P);
    CHECK(club_next(&p, P, false, false, INT64_MIN, &until) == CLUB_PREDICTED && club_ball_us(&p, P) == P);
    CHECK(club_next(&p, P, true, true, P, &until) == CLUB_STOP);

    /* The normal case of the present unit (design, section 1.1): the offset time of 50 mm. */
    const struct { float mps; int64_t us; } offset[] = { { 8.0f, 6250 }, { 10.0f, 5000 }, { 12.0f, 4167 }, { 18.0f, 2778 } };
    for (size_t k = 0; k < sizeof(offset) / sizeof(offset[0]); k++) {
        club_curve(&p, &s, T + 60000, offset[k].mps, T + 40000);
        CHECK(p.impact_us == T + 60000 + offset[k].us);
    }
    s.impact_offset_mm = 0;
    club_curve(&p, &s, T + 60000, 12.0f, T + 40000);
    CHECK(p.impact_us == T + 60000);
    s.impact_offset_mm = 400;
    club_curve(&p, &s, T + 60000, 8.0f, T + 40000);
    CHECK(p.impact_us == T + 110000);

    /* 0.16.0 (issue #690): the club hits the ball before it passes the radar. The time is to the nearest microsecond. */
    const struct { int32_t mm; float mps; int64_t us; } before[] = {
        { -110, 11.0f, -10000 }, { -110, 30.0f, -3667 }, { -32, 12.0f, -2667 }, { -35, 12.0f, -2917 }, { -300, 3.68f, -81522 },
    };
    for (size_t k = 0; k < sizeof(before) / sizeof(before[0]); k++) {
        s.impact_offset_mm = before[k].mm;
        club_curve(&p, &s, T + 90000, before[k].mps, T + 5000);
        CHECK(p.impact_us == T + 90000 + before[k].us && p.pass_us == T + 90000 && p.predict_us == p.impact_us);
    }
    /* flash_count and the margin: as club_auto 1. The margin moves only the start of the ball flashes. */
    s.impact_offset_mm = 50;
    s.impact_margin_us = 5000;
    s.flash_count = 3;
    club_begin(&p, &s, T, T + 40);
    club_curve(&p, &s, T + 60000, 12.5f, T + 40000);
    CHECK(p.impact_us == P && p.predict_us == P + 5000 && p.ball_count == 3);
    CHECK(club_next(&p, P + 100, false, false, INT64_MIN, &until) == CLUB_WAIT && until == P + 5000);   /* no club flash */
    /* ball_predict_us 0, and a start later than mic_wait_ms: no predicted start. A later estimate gives it again. */
    s.mic_wait_ms = 68;
    club_begin(&p, &s, T, T + 40);
    club_curve(&p, &s, T + 60000, 12.5f, T + 40000);
    CHECK(!p.predict && p.impact_us == P);
    club_curve(&p, &s, T + 58000, 12.5f, T + 42500);
    CHECK(p.predict && p.predict_us == P + 3000);
    s.ball_predict_us = 0;
    club_curve(&p, &s, T + 58000, 12.5f, T + 42500);
    CHECK(!p.predict && p.impact_us == P - 2000);

    /* An estimate that has no meaning changes nothing. */
    curve_settings(&s);
    club_begin(&p, &s, T, T + 40);
    const float bad[] = { 0.0f, -12.0f, NAN, INFINITY, 40.0f };
    for (size_t k = 0; k < sizeof(bad) / sizeof(bad[0]); k++) {
        club_curve(&p, &s, T + 60000, bad[k], T + 40000);
        CHECK(p.speed_wait && p.impact_us == INT64_MIN);
    }
}

/* club_auto 0 and 1 do not use the new settings and club_curve(). The tests of 0.12.0 and 0.13.0 above did not change. */
static void test_curve_off(void)
{
    const int64_t T = 1000000;
    for (uint32_t on = 0; on <= 1; on++) {
        settings_t s, s2;
        curve_settings(&s);
        s.club_auto = on;
        s2 = s;
        s2.impact_offset_mm = 400;
        s2.mic_early_us = 50000;
        club_plan_t a, b;
        club_begin(&a, &s, T, T + 40);
        club_begin(&b, &s2, T, T + 40);
        if (on) {
            club_speed(&a, &s, 12.7f, T + 31000);
            club_speed(&b, &s2, 12.7f, T + 31000);
        }
        club_curve(&b, &s2, T + 45000, 12.5f, T + 33000);
        int wrong = 0;
        for (int64_t now = T + 31000; now < T + 160000; now += 100) {
            int64_t ua, ub;
            const bool edge = (now / 100) % 7 == 0;
            const club_act_t x = club_next(&a, now, false, edge, now - 50, &ua);
            wrong += x != club_next(&b, now, false, edge, now - 50, &ub) || ua != ub || club_edge_early(&b, now);
            if (x == CLUB_FLASH) {
                club_flash_given(&a, now);
                club_flash_given(&b, now);
            }
        }
        CHECK(wrong == 0 && a.given == 4 && b.given == 4);
    }
}

typedef struct { int64_t at, pass; float mps; } curve_est_t;   /* the time at which the estimate is known; the pass time */

typedef struct {
    club_act_t act;        /* the last step */
    int64_t ball;          /* the start of the ball flashes, INT64_MIN: none */
    int64_t impact;        /* the prediction in use */
    uint32_t club, early;
    int64_t club_us[16];
    int64_t edge;          /* the edge that started the ball flashes */
    shot_record_t rec;     /* club_record(), after all the estimates; the times are of the controller */
    bool rec_one;          /* the values of the record are of one estimate: impact = pass + offset / speed */
} curve_shot_t;

#define CURVE_T INT64_C(5000000)   /* the detection of curve_shot() */

/* A model of club_flashes() in shot.c, with the hold-off of mic.c. The times are after the detection. It examines R3 and
 * R15 for each flash. late_us: the task wakes this much later. stop: the time of 'stop', INT64_MAX: none. */
static bool s_confirm = true;      /* the fit gives the same estimate again each 5 ms (0.16.0: CLUB_CURVE_STALE_US) */
static curve_shot_t curve_shot(const settings_t *s, const curve_est_t *est, size_t n_est, const int64_t *edges,
                               size_t n_edge, int64_t stop, int64_t late_us)
{
    const int64_t T = CURVE_T;
    curve_shot_t r = { .ball = INT64_MIN, .edge = INT64_MIN };
    int64_t starts[STROBE_SHOT_WINDOW_MAX], now = T + 60, listen = 0, last_end = INT64_MIN / 2, until;
    uint32_t n_starts = 0;
    size_t e = 0, m = 0;
    bool passed = false;      /* 0.15.0: a predicted impact passed */
    club_plan_t p;
    club_begin(&p, s, T, T + 60);
    for (int step = 0; step < 100000; step++) {
        passed = passed || (p.impact_us != INT64_MIN && now >= p.impact_us);
        for (; e < n_est && T + est[e].at <= now; e++) {
            club_curve(&p, s, T + est[e].pass, est[e].mps, now);
        }
        while (m < n_edge && T + edges[m] < listen) m++;          /* in the hold-off after an early edge */
        const bool edge = m < n_edge && T + edges[m] <= now;
        const int64_t edge_us = edge ? T + edges[m] : INT64_MIN;
        const bool stopped = now >= T && stop != INT64_MAX && now >= T + stop;
        if (s_confirm && e > 0) p.est_us = now;
        if (edge && !stopped && club_edge_early(&p, edge_us)) {
            r.early++;
            m++;
            listen = now + CLUB_EARLY_HOLDOFF_US;
            continue;
        }
        if (p.speed_wait && !edge && now >= p.speed_until_us) club_speed(&p, s, 0.0f, now);
        r.act = club_next(&p, now, stopped, edge, edge_us, &until);
        if (r.act == CLUB_WAIT) {
            CHECK(until > now);
            int64_t wake = until;                                 /* or an estimate, an edge or 'stop' */
            if (e < n_est && T + est[e].at < wake) wake = T + est[e].at;
            if (stop != INT64_MAX && T + stop < wake) wake = T + stop;
            for (size_t k = m; k < n_edge; k++) {
                if (T + edges[k] >= listen) {
                    if (T + edges[k] < wake) wake = T + edges[k];
                    break;
                }
            }
            now = (wake > now ? wake : now) + late_us;
            continue;
        }
        if (r.act != CLUB_FLASH) break;
        CHECK(now - last_end >= STROBE_GAP_MIN_US);
        /* No club flash at or after the predicted impact. 0.15.0: also not after one that a later estimate replaced. */
        CHECK(!passed && (p.impact_us == INT64_MIN || now < p.impact_us));
        CHECK(strobe_check_shot_flash(1, 1000, now, starts, n_starts) == NULL);
        n_starts = strobe_shot_record(starts, n_starts, 1, 1000, now + 5);
        club_flash_given(&p, now + 5);
        last_end = now + 5 + s->flash_width_us + 1;
        if (r.club < 16) r.club_us[r.club] = now - T;
        r.club++;
        now = last_end + 10;
    }
    r.impact = p.impact_us == INT64_MIN ? INT64_MIN : p.impact_us - T;
    if (r.act == CLUB_BALL || r.act == CLUB_PREDICTED) {
        const int64_t ball = club_ball_start(&p, now);
        CHECK(ball - last_end >= STROBE_GAP_MIN_US && ball - now <= STROBE_GAP_MIN_US + 50);   /* never a long delay */
        CHECK(strobe_check_shot_flash(p.ball_count, p.ball_period_us, ball, starts, n_starts) == NULL);
        r.ball = ball - T;
        if (r.act == CLUB_BALL) r.edge = edges[m];
    }
    CHECK(r.club <= s->club_flash_count);
    /* The fit continues after the ball flashes. The estimates that come now do not go into the record of the shot. */
    const club_plan_t used = p;
    if (r.ball != INT64_MIN) {
        for (; e < n_est; e++) club_curve(&p, s, T + est[e].pass, est[e].mps, T + est[e].at);
    }
    club_record(&p, &r.rec);
    CHECK(r.rec.club_pass_us == used.pass_us && r.rec.club_speed_mps == used.speed_mps
          && r.rec.impact_pred_us == used.impact_us);
    r.rec_one = used.pass_us == INT64_MIN ? r.rec.impact_pred_us == INT64_MIN
        : llabs(r.rec.impact_pred_us - r.rec.club_pass_us
                - (int64_t)((float)s->impact_offset_mm * 1000.0f / r.rec.club_speed_mps)) <= 1;
    return r;
}
#define CURVE_SHOT(s, est, edges, stop) \
    curve_shot(s, est, sizeof(est) / sizeof((est)[0]), edges, sizeof(edges) / sizeof((edges)[0]), stop, 0)
#define NO_EDGE  ((const int64_t[]){ 900000 })   /* after mic_wait_ms */

static void test_curve_shot(void)
{
    settings_t s;
    curve_shot_t r;
    curve_settings(&s);

    /* The estimate is known only 16, 8, 4 and 1 ms before the impact at 64 ms: as many club flashes as fit, the last one
     * one period (3.5 ms) before it. The ball flashes start at the edge, or at the predicted impact. */
    const struct { int64_t notice; uint32_t club; int64_t first; } late[] = {
        { 16000, 4, 50000 }, { 8000, 2, 57000 }, { 4000, 1, 60500 }, { 1000, 0, 0 },
    };
    for (size_t k = 0; k < 4; k++) {
        const curve_est_t est[] = { { 64000 - late[k].notice, 60000, 12.5f } };
        r = CURVE_SHOT(&s, est, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.ball == 64000 && r.impact == 64000);
        CHECK(r.club == late[k].club && (r.club == 0 || (r.club_us[0] == late[k].first && r.club_us[r.club - 1] == 60500)));
        const int64_t edges[] = { 63800 };
        r = CURVE_SHOT(&s, est, edges, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.ball == 63800 && r.early == 0);
        /* The slowest recorded hit (the impact at 101 ms): ball_predict_us (62 ms) does not start the ball flashes. */
        const curve_est_t slow[] = { { 101000 - late[k].notice, 97000, 12.5f } };
        if (101000 - late[k].notice <= CLUB_CURVE_WAIT_US) {
            r = CURVE_SHOT(&s, slow, NO_EDGE, INT64_MAX);
            CHECK(r.act == CLUB_PREDICTED && r.ball == 101000 && r.club == late[k].club);
        }
    }

    /* A very fast swing: 18 m/s (club period 1750 us, 2.8 ms from the pass to the impact). */
    {
        const curve_est_t few[] = { { 25000, 27000, 18.0f } }, none[] = { { 25000, 23000, 18.0f } };
        r = CURVE_SHOT(&s, few, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.ball == 29778 && r.club == 2 && r.club_us[1] == 29778 - 1750);
        r = CURVE_SHOT(&s, none, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.club == 0 && r.ball == 25778);
    }

    /* The estimate moves earlier than now: the ball flashes start at once, 400 us (R3) after a club flash. */
    {
        const curve_est_t est[] = { { 40000, 66000, 12.5f }, { 56100, 50000, 12.5f } };
        r = CURVE_SHOT(&s, est, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.club == 1 && r.club_us[0] == 56000 && r.impact == 54000);
        CHECK(r.ball == 56005 + 12 + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);
        const curve_est_t past[] = { { 45000, 30000, 12.5f } };   /* the first estimate is in the past */
        r = CURVE_SHOT(&s, past, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.club == 0 && r.ball == 45000);
    }

    /* The estimate moves during the club flashes: the flashes that remain move with it. */
    {
        const curve_est_t earlier[] = { { 40000, 60000, 12.5f }, { 52500, 58000, 12.5f } };
        r = CURVE_SHOT(&s, earlier, NO_EDGE, INT64_MAX);          /* 64 ms, then 62 ms. Given: 50.0 ms */
        CHECK(r.act == CLUB_PREDICTED && r.ball == 62000 && r.club == 3);
        CHECK(r.club_us[0] == 50000 && r.club_us[1] == 55000 && r.club_us[2] == 58500);
        const curve_est_t later[] = { { 40000, 60000, 12.5f }, { 52500, 61000, 12.5f } };
        r = CURVE_SHOT(&s, later, NO_EDGE, INT64_MAX);            /* 64 ms, then 65 ms */
        CHECK(r.act == CLUB_PREDICTED && r.ball == 65000 && r.club == 4);
        CHECK(r.club_us[1] == 54500 && r.club_us[2] == 58000 && r.club_us[3] == 61500);
        /* 0.6 ms later immediately after a flash: no second flash at almost the same position. */
        const curve_est_t small[] = { { 40000, 60000, 12.5f }, { 53600, 60600, 12.5f } };
        r = CURVE_SHOT(&s, small, NO_EDGE, INT64_MAX);
        CHECK(r.club == 4 && r.club_us[1] == 53500 && r.club_us[2] == 57600 && r.club_us[3] == 61100 && r.ball == 64600);
        /* Another row of the table: the club period changes from 3500 us to 1750 us. */
        const curve_est_t faster[] = { { 40000, 60000, 12.5f }, { 52500, 56000, 18.0f } };
        r = CURVE_SHOT(&s, faster, NO_EDGE, INT64_MAX);
        CHECK(r.club == 4 && r.ball == 58778 && r.club_us[1] == 58778 - 3 * 1750 && r.club_us[3] == 58778 - 1750);
    }

    /* Early edge, then the true edge: 7 ms is the window. */
    {
        const curve_est_t est[] = { { 40000, 60000, 12.5f } };    /* the impact at 64 ms: the window from 57 ms */
        const int64_t two[] = { 52000, 63000 };
        r = CURVE_SHOT(&s, est, two, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 1 && r.edge == 63000 && r.ball == 63000 && r.club == 4);
        const int64_t near[] = { 56999, 59100 };                  /* 1 us too early; the next edge is after the hold-off */
        r = CURVE_SHOT(&s, est, near, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 1 && r.edge == 59100);
        const int64_t limit[] = { 57000 };
        r = CURVE_SHOT(&s, est, limit, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 0 && r.edge == 57000);
        /* The many edges of one early sound are one edge (the hold-off). */
        const int64_t burst[] = { 50000, 50100, 50200, 50900, 51800, 62500 };
        r = CURVE_SHOT(&s, est, burst, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 1 && r.edge == 62500);
        /* An early edge and no true edge: the predicted impact starts the ball flashes. */
        const int64_t one[] = { 45000 };
        r = CURVE_SHOT(&s, est, one, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.early == 1 && r.ball == 64000 && r.club == 4);
        /* The same with ball_predict_us 0: no ball flash. */
        s.ball_predict_us = 0;
        r = CURVE_SHOT(&s, est, one, INT64_MAX);
        CHECK(r.act == CLUB_END && r.early == 1 && r.ball == INT64_MIN && r.club == 4);
        r = CURVE_SHOT(&s, est, two, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 1 && r.edge == 63000);
        s.ball_predict_us = 62000;
        /* The last estimate decides: an edge at 54 ms is early for 64 ms, but not for 60 ms. */
        const curve_est_t moved[] = { { 40000, 60000, 12.5f }, { 53000, 56000, 12.5f } };
        const int64_t mid[] = { 54000 };
        r = CURVE_SHOT(&s, moved, mid, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 0 && r.edge == 54000);
        /* mic_early_us 0: only an edge at or after the predicted impact. */
        s.mic_early_us = 0;
        s.impact_margin_us = 5000;
        const int64_t around[] = { 60000, 64500 };
        r = CURVE_SHOT(&s, est, around, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 1 && r.edge == 64500);
        s.mic_early_us = 7000;
        s.impact_margin_us = 0;
    }

    /* 'stop': no more flashes, also with an edge at the same time. */
    {
        const curve_est_t est[] = { { 40000, 60000, 12.5f } };
        const int64_t edges[] = { 54000 };
        r = CURVE_SHOT(&s, est, NO_EDGE, 54000);
        CHECK(r.act == CLUB_STOP && r.ball == INT64_MIN && r.club == 2);
        r = CURVE_SHOT(&s, est, edges, 54000);
        CHECK(r.act == CLUB_STOP && r.ball == INT64_MIN && r.early == 0);
        r = CURVE_SHOT(&s, est, NO_EDGE, 1000);
        CHECK(r.act == CLUB_STOP && r.club == 0);
    }

    /* No estimate: the settings from the end of the wait (140 ms). ball_predict_us (62 ms) is then in the past. */
    {
        r = curve_shot(&s, NULL, 0, NO_EDGE, 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_PREDICTED && r.ball == CLUB_CURVE_WAIT_US && r.impact == INT64_MIN && r.club == 0);
        s.mic_wait_ms = 200;
        s.ball_predict_us = 152000;
        r = curve_shot(&s, NULL, 0, NO_EDGE, 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_PREDICTED && r.ball == 152000 && r.club == 3 && r.club_us[0] == 140000);
        s.ball_predict_us = 0;
        r = curve_shot(&s, NULL, 0, NO_EDGE, 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_END && r.club == 4 && r.ball == INT64_MIN);
        s.ball_predict_us = 180000;
        /* An estimate after the end of the wait takes the plan over. */
        const curve_est_t after[] = { { 147000, 166000, 12.5f } };
        r = CURVE_SHOT(&s, after, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.ball == 170000 && r.club == 4 && r.club_us[1] == 145000);
        CHECK(r.club_us[2] == 163000 && r.club_us[3] == 166500);
        s.ball_predict_us = 62000;
        /* mic_wait_ms ends before the wait. */
        s.mic_wait_ms = 50;
        s.ball_predict_us = 0;
        r = curve_shot(&s, NULL, 0, NO_EDGE, 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_END && r.club == 0);
        s.mic_wait_ms = 150;
        s.ball_predict_us = 62000;
        const int64_t edges[] = { 30000 };
        r = curve_shot(&s, NULL, 0, edges, 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_BALL && r.ball == 30000 && r.early == 0 && r.club == 0);
    }
}

/* 0.15.0, issue #625: with impact_margin_us, the microphone corrects the start of the ball flashes. */
static void test_curve_margin(void)
{
    settings_t s;
    curve_shot_t r;
    curve_settings(&s);
    s.impact_margin_us = 5000;
    const curve_est_t est[] = { { 40000, 60000, 12.5f } };        /* the impact at 64 ms, the predicted start at 69 ms */
    /* Each edge from 7 ms before the prediction to 5 ms after it starts the ball flashes. The wait after a club flash (R3)
     * is the only delay, and there is no club flash after 60.5 ms. */
    for (int64_t t = 57000; t <= 69000; t += 50) {
        const int64_t edges[] = { t };
        r = CURVE_SHOT(&s, est, edges, INT64_MAX);
        CHECK(r.act == CLUB_BALL && r.early == 0 && r.edge == t && r.ball >= t && r.ball - t <= 440);
        CHECK(t < 61000 || (r.ball == t && r.club == 4 && r.club_us[3] == 60500));
        CHECK(r.rec.impact_pred_us == CURVE_T + 64000 && r.rec_one);      /* the record has the prediction, not the edge */
    }
    /* Out of the window: the predicted start. */
    const int64_t outside[] = { 56999, 69001 };
    for (size_t k = 0; k < 2; k++) {
        const int64_t one[] = { outside[k] };
        r = CURVE_SHOT(&s, est, one, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.ball == 69000 && r.early == (k == 0 ? 1u : 0u) && r.club == 4);
    }
    /* An estimate in the margin: it moves the predicted start, and it goes into the record. No club flash comes, although
     * the new plan has a time for one (66.5 ms): the edge at 66.6 ms starts the ball flashes with no delay. */
    s.club_flash_count = 8;
    const curve_est_t later[] = { { 58000, 60000, 12.5f }, { 65000, 66000, 12.5f } };
    const int64_t edges[] = { 66600 };
    r = CURVE_SHOT(&s, later, edges, INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.ball == 66600 && r.club == 1 && r.club_us[0] == 60500);
    CHECK(r.rec.impact_pred_us == CURVE_T + 70000 && r.rec.club_pass_us == CURVE_T + 66000 && r.rec_one);
    r = CURVE_SHOT(&s, later, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_PREDICTED && r.ball == 75000 && r.club == 1);
    /* An estimate that moves the predicted start into the past starts the ball flashes at once. The estimates after the
     * start (by the edge or by the prediction) change neither the start nor the record. */
    const curve_est_t back[] = { { 40000, 60000, 12.5f }, { 66000, 55000, 12.5f }, { 71000, 63000, 12.5f } };
    r = CURVE_SHOT(&s, back, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_PREDICTED && r.ball == 66000 && r.rec.club_pass_us == CURVE_T + 55000 && r.rec_one);
    const curve_est_t frozen[] = { { 40000, 60000, 12.5f }, { 67000, 63000, 12.5f } };
    const int64_t at[] = { 66000 };
    r = CURVE_SHOT(&s, frozen, at, INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.ball == 66000 && r.rec.club_pass_us == CURVE_T + 60000 && r.rec_one);
    /* The microphone is off: the predicted start is the prediction plus the margin. */
    s.mic_enable = 0;
    r = CURVE_SHOT(&s, est, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_PREDICTED && r.ball == 69000);
}

/* Random estimates that move, random edges, a late task: curve_shot() examines R3 and R15 and the limits of each shot.
 * Here: the ball flashes start at the first edge in the window or at the prediction in use, never later. */
static void test_curve_model(void)
{
    settings_t s;
    uint32_t rnd = 4711, shots = 0, by_edge = 0, by_time = 0, wrong = 0, last_ok = 0, last_n = 0;
#define RND(n) (rnd = rnd * 1103515245u + 12345u, (int64_t)((rnd >> 8) % (uint32_t)(n)))
    for (int k = 0; k < 20000; k++) {
        curve_settings(&s);
        s.club_flash_count = (uint32_t)RND(17);
        s.flash_width_us = 1 + (uint32_t)RND(40);
        s.flash_count = 16;
        s.impact_margin_us = (uint32_t)(k % 3) * 2500;      /* 0.15.0 */
        curve_est_t est[60];
        const int64_t first = 5000 + RND(80000);
        int64_t pass = first - 5000 + RND(60000);
        size_t n = 1 + (size_t)RND(60);
        for (size_t j = 0; j < n; j++) {
            est[j] = (curve_est_t){ first + (int64_t)j * 2500, pass, 4.0f + (float)RND(15) };
            pass += RND(3001) - 1500;
        }
        int64_t edges[2] = { 20000 + RND(120000), 0 };
        edges[1] = edges[0] + 100 + RND(30000);
        const int64_t late = RND(300);
        const curve_shot_t r = curve_shot(&s, est, n, edges, 2, INT64_MAX, late);
        shots++;
        by_edge += r.act == CLUB_BALL;
        by_time += r.act == CLUB_PREDICTED;
        wrong += r.act != CLUB_BALL && r.act != CLUB_PREDICTED && r.act != CLUB_END;
        wrong += !r.rec_one;
        if (r.act == CLUB_BALL) {
            wrong += r.ball - r.edge > late + STROBE_GAP_MIN_US + 150;
            wrong += r.impact != INT64_MIN && r.edge < r.impact - 7000;
        }
        if (r.act == CLUB_PREDICTED && r.impact != INT64_MIN && r.club > 0 && n < 3) {
            last_n++;
            last_ok += r.impact - r.club_us[r.club - 1] <= 5000 + 5000 / 4 + 300;
        }
    }
#undef RND
    printf("curve model: %u shots, %u started by an edge, %u by the prediction; the last club flash near the impact in %u of "
           "%u\n", shots, by_edge, by_time, last_ok, last_n);
    CHECK(wrong == 0 && by_edge > 1000 && by_time > 1000);
}

/* Review of PR 620, finding 1: the record has the estimate that the ball flashes used, not the last one. */
static void test_curve_record(void)
{
    settings_t s;
    curve_shot_t r;
    curve_settings(&s);
    /* The estimates in use: 60 ms and 12.5 m/s (the impact at 64 ms). The later ones say 62 ms, then 65 ms and 14 m/s. */
    const curve_est_t est[] = { { 40000, 57000, 11.0f }, { 50000, 60000, 12.5f }, { 65000, 62000, 12.0f }, { 70000, 65000, 14.0f } };
    r = CURVE_SHOT(&s, est, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_PREDICTED && r.ball == 64000 && r.rec_one);
    CHECK(r.rec.club_pass_us == CURVE_T + 60000 && r.rec.club_speed_mps == 12.5f && r.rec.impact_pred_us == CURVE_T + 64000);
    CHECK(r.rec.auto_count == 8 && r.rec.auto_period_us == 3500);
    /* The microphone edge starts the ball flashes: the same estimate. */
    const int64_t edges[] = { 62000 };
    r = CURVE_SHOT(&s, est, edges, INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.ball == 62000 && r.rec_one);
    CHECK(r.rec.club_pass_us == CURVE_T + 60000 && r.rec.club_speed_mps == 12.5f && r.rec.impact_pred_us == CURVE_T + 64000);
    /* An edge before the first estimate: the ball flashes used none, so the record has none. */
    const int64_t before[] = { 30000 };
    r = CURVE_SHOT(&s, est, before, INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.ball == 30000 && r.rec_one);
    CHECK(r.rec.club_pass_us == INT64_MIN && r.rec.club_speed_mps == 0.0f && r.rec.impact_pred_us == INT64_MIN);
    CHECK(r.rec.auto_count == 0);
    /* No ball flash: the last estimate stays. */
    s.ball_predict_us = 0;
    r = CURVE_SHOT(&s, est, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_END && r.ball == INT64_MIN && r.rec_one);
    CHECK(r.rec.club_pass_us == CURVE_T + 65000 && r.rec.club_speed_mps == 14.0f);

    /* club_auto 1: the record has the speed and the prediction as in 0.13.0, and no pass time. */
    s.club_auto = 1;
    club_plan_t p;
    shot_record_t rec = { 0 };
    club_begin(&p, &s, CURVE_T, CURVE_T + 40);
    club_speed(&p, &s, 12.7f, CURVE_T + 31000);
    club_record(&p, &rec);
    CHECK(rec.club_speed_mps == 12.7f && rec.impact_pred_us == p.impact_us && rec.club_pass_us == INT64_MIN);
    CHECK(rec.auto_count == p.ball_count && rec.auto_period_us == p.ball_period_us && rec.auto_count > 0);
}

/* 0.16.0, issue #690: an estimate at the end of the table. The prediction is possibly late, so each edge starts the ball
 * flashes, and the record has the mark. Also: the edge of an impact before the pass. */
static void test_curve_fast(void)
{
    settings_t s;
    curve_shot_t r;
    curve_settings(&s);
    s.impact_margin_us = 5000;
    const int64_t edge[] = { 25000 };           /* 20 ms before the predicted impact: outside mic_early_us */
    const curve_est_t top[] = { { 20000, 43000, RC_SPEED_RATIO * (float)RC_SPEED_MAX_MPS } };
    r = CURVE_SHOT(&s, top, edge, INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.ball - edge[0] < 440 && r.early == 0 && r.rec.club_fast);
    CHECK(r.rec.auto_count == 8 && r.rec.auto_period_us == 1500);
    const curve_est_t below[] = { { 20000, 43000, 31.0f } };
    r = CURVE_SHOT(&s, below, edge, INT64_MAX);
    CHECK(r.act == CLUB_PREDICTED && r.early == 1 && !r.rec.club_fast && r.rec.auto_period_us == 1500);
    /* The fit does not confirm the prediction any more: no estimate for more than 8 ms. Then each edge starts the flashes. */
    s_confirm = false;
    for (int k = 0; k < 2; k++) {
        const curve_est_t old[] = { { k == 0 ? 17000 : 16900, 43000, 31.0f } };
        r = CURVE_SHOT(&s, old, edge, INT64_MAX);
        CHECK(r.act == (k == 0 ? CLUB_PREDICTED : CLUB_BALL) && r.early == (k == 0 ? 1u : 0u));
    }
    /* An old estimate of a slow swing: the time from the detection gives the row (1000 mm in 32 ms: 31 m/s). At 60 ms it is
     * 16.7 m/s. A start in the window of the prediction keeps the estimate. */
    const struct { int64_t edge; uint32_t period; bool fast; } row[] = {
        { 32000, 1500, true }, { 60000, 2000, true }, { 90000, 3500, false },
    };
    for (size_t k = 0; k < 3; k++) {
        const curve_est_t slow[] = { { 13000, 90000, 9.0f } };
        r = curve_shot(&s, slow, 1, &row[k].edge, 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_BALL && r.ball == row[k].edge && r.rec.club_fast == row[k].fast);
        CHECK(r.rec.auto_period_us == row[k].period && r.rec.auto_count == 8 && r.rec.club_speed_mps == 9.0f);
    }
    /* An edge soon after the detection: 1000 mm in 20 ms is 76.5 m/s for the club, more than the table has. The last row. */
    const int64_t soon[] = { 20000, 25000, 26000 };
    for (size_t k = 0; k < 3; k++) {
        const curve_est_t slow[] = { { 11000, 90000, 3.7f } };      /* its row: 8500 us */
        r = curve_shot(&s, slow, 1, &soon[k], 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_BALL && r.ball == soon[k] && r.rec.club_fast);
        CHECK(r.rec.auto_period_us == 1500 && r.rec.auto_count == 8);
    }
    /* flash_count stays the largest number of ball flashes, also with the row of the time from the detection. */
    s.flash_count = 3;
    const curve_est_t slow[] = { { 13000, 90000, 9.0f } };
    r = CURVE_SHOT(&s, slow, ((const int64_t[]){ 32000 }), INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.rec.auto_count == 3 && r.rec.auto_period_us == 1500);
    s.flash_count = 8;
    /* 1000 mm in 70 ms is 14.3 m/s (3500 us): less than the estimate of 20 m/s (1500 us). The row of the estimate stays. */
    const curve_est_t quick[] = { { 13000, 90000, 20.0f } };
    r = CURVE_SHOT(&s, quick, ((const int64_t[]){ 70000 }), INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.rec.club_fast && r.rec.auto_count == 8 && r.rec.auto_period_us == 1500);
    s_confirm = true;
    /* A later estimate that is not at the end of the table takes the mark away. */
    const curve_est_t both[] = { { 11000, 43000, RC_SPEED_RATIO * (float)RC_SPEED_MAX_MPS }, { 16000, 43000, 25.0f } };
    r = CURVE_SHOT(&s, both, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_PREDICTED && !r.rec.club_fast);
    /* The impact 10 ms before the pass at 60 ms: the edge of the sound, 1.4 ms after it, starts the flashes. */
    const int64_t sound[] = { 51400 };
    const curve_est_t pass[] = { { 41000, 60000, 11.0f } };
    s.impact_offset_mm = -110;
    r = CURVE_SHOT(&s, pass, sound, INT64_MAX);
    CHECK(r.act == CLUB_BALL && r.ball == 51400 && r.rec.impact_pred_us == CURVE_T + 50000);
    r = CURVE_SHOT(&s, pass, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_PREDICTED && r.ball == 55000);
}

/* Review of PR 620, finding 2: an estimate with a start after mic_wait_ms does not end the shot. */
static void test_curve_temporary(void)
{
    settings_t s;
    curve_shot_t r;
    curve_settings(&s);
    s.mic_wait_ms = 190;
    s.mic_enable = 0;
    s.impact_offset_mm = 400;
    for (uint32_t count = 0; count <= 4; count += 4) {
        s.club_flash_count = count;
        /* The first one: 130 ms and 6.44 m/s, the impact at 192.1 ms. Then 60 ms and 12.5 m/s: 92 ms. */
        const curve_est_t est[] = { { 11000, 130000, 6.44f }, { 40000, 60000, 12.5f } };
        r = CURVE_SHOT(&s, est, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.ball == 92000 && r.club == count);
        /* Only the first one: the shot ends at the end of mic_wait_ms, with no ball flash. */
        r = curve_shot(&s, est, 1, NO_EDGE, 1, INT64_MAX, 0);
        CHECK(r.act == CLUB_END && r.ball == INT64_MIN && r.rec.club_pass_us == CURVE_T + 130000);
        club_plan_t p;
        int64_t until;
        club_begin(&p, &s, CURVE_T, CURVE_T + 40);
        club_curve(&p, &s, CURVE_T + 130000, 6.44f, CURVE_T + 11000);
        p.given = p.count;
        CHECK(club_next(&p, CURVE_T + 11000, false, false, INT64_MIN, &until) == CLUB_WAIT && until == CURVE_T + 190001);
        CHECK(club_next(&p, CURVE_T + 190001, false, false, INT64_MIN, &until) == CLUB_END);
        /* The same with no estimate and with settings that have no predicted start. */
        s.ball_predict_us = 195000;
        const curve_est_t late[] = { { 145000, 120000, 12.5f } };
        r = CURVE_SHOT(&s, late, NO_EDGE, INT64_MAX);
        CHECK(r.act == CLUB_PREDICTED && r.ball == 152000);
        s.ball_predict_us = 62000;
    }
    /* ball_predict_us 0 and no microphone: no estimate can give a start, so there is no wait. */
    s.ball_predict_us = 0;
    s.club_flash_count = 0;
    const curve_est_t one[] = { { 11000, 60000, 12.5f } };
    r = CURVE_SHOT(&s, one, NO_EDGE, INT64_MAX);
    CHECK(r.act == CLUB_END && r.ball == INT64_MIN);
    club_plan_t p;
    int64_t until;
    club_begin(&p, &s, CURVE_T, CURVE_T + 40);
    club_curve(&p, &s, CURVE_T + 60000, 12.5f, CURVE_T + 11000);
    CHECK(club_next(&p, CURVE_T + 11000, false, false, INT64_MIN, &until) == CLUB_END);
    /* club_auto 1 does not change: a start after mic_wait_ms and no microphone end the shot at once. */
    s.club_auto = 1;
    s.ball_predict_us = 62000;
    s.mic_wait_ms = 50;
    club_begin(&p, &s, CURVE_T, CURVE_T + 40);
    club_speed(&p, &s, 12.7f, CURVE_T + 31000);
    CHECK(!p.predict && club_next(&p, CURVE_T + 31000, false, false, INT64_MIN, &until) == CLUB_END);
}

static void test_curve_warning(void)
{
    settings_t s;
    curve_settings(&s);
    /* The limit uses the lowest speed that the fit can give. */
    CHECK(CLUB_CURVE_CMPS_MIN == 368 && fabsf(RC_SPEED_RATIO * RC_SPEED_MIN_MPS * 100.0f - CLUB_CURVE_CMPS_MIN) < 0.01f);
    CHECK(RC_SPEED_RATIO == 0.92f && strstr(CLUB_TEXT_CURVE_WAIT, " / 3.68 ") != NULL);
    s.mic_wait_ms = 173;                        /* 160 ms and 50 mm at 3.68 m/s: 173.587 ms */
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_CURVE_WAIT);
    s.mic_wait_ms = 174;
    CHECK(club_wait_warning(&s) == NULL);
    s.impact_margin_us = 414;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_CURVE_WAIT);
    s.impact_margin_us = 413;
    CHECK(club_wait_warning(&s) == NULL);
    s.impact_offset_mm = 400;                   /* 269.109 ms */
    s.mic_wait_ms = 269;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_CURVE_WAIT);
    s.mic_wait_ms = 270;
    CHECK(club_wait_warning(&s) == NULL);
    /* With no warning, the slowest estimate has its predicted start in mic_wait_ms. */
    club_plan_t p;
    club_begin(&p, &s, 0, 40);
    club_curve(&p, &s, CLUB_CURVE_PASS_MAX_MS * 1000, (float)CLUB_CURVE_CMPS_MIN / 100.0f, 11000);
    CHECK(p.predict && p.predict_us > 269000);
    s.impact_margin_us = 0;                     /* 0.16.0: a negative distance, -110 mm: 130.109 ms */
    s.impact_offset_mm = -110;
    s.mic_wait_ms = 130;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_CURVE_WAIT);
    s.mic_wait_ms = 131;
    CHECK(club_wait_warning(&s) == NULL);
    s.impact_margin_us = 891;                   /* -29891.3 us, rounded up: -29891 us. 131 ms is sufficient */
    CHECK(club_wait_warning(&s) == NULL);
    s.impact_margin_us = 892;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_CURVE_WAIT);
    s.impact_margin_us = 413;
    s.impact_offset_mm = 50;
    s.club_auto = 1;                            /* the limit and the text of 0.13.0 do not change */
    s.mic_wait_ms = 140;
    CHECK_STR(STR0(club_wait_warning(&s)), CLUB_TEXT_AUTO_WAIT);
    s.mic_wait_ms = 141;
    CHECK(club_wait_warning(&s) == NULL);
    s.club_auto = 2;
    s.radar_detector = 0;
    s.mic_wait_ms = 50;
    s.club_flash_count = 0;
    CHECK(club_wait_warning(&s) == NULL);
}

/* The path of the reader task: the detection of v1 starts the measurement, and the value comes 6 blocks later. */
static void test_radar_measure(void)
{
    settings_t s;
    radar_run_cfg_t c;
    radar_measure_t m = { 0 };
    float v = 1.0f;
    old_defaults(&s);
    radar_run_config(&s, &c);
    CHECK(!c.speed && !radar_measure_start(&m, &c) && !radar_measure_block(&m, &s_run, false, 0, false, &v) && v == 0.0f);
    s.club_auto = 1;
    s.radar_detector = 0;
    radar_run_config(&s, &c);
    CHECK(!c.speed);
    s.radar_detector = 1;
    radar_run_config(&s, &c);
    CHECK(c.speed);
    /* club_auto does not start the detector again. */
    radar_run_reset(&s_run);
    CHECK(radar_run_prepare(&s_run, &c));
    c.speed = false;
    CHECK(!radar_run_prepare(&s_run, &c));
    c.speed = true;

    /* Cases: 0: the speed. 1: two blanked blocks in the window. 2: three. 3: 1 lost block. 4: all lost.
     * 5: a start of the detector. */
    const float hz = 12.7f * RADAR_SPEED_HZ_PER_MPS;
    for (int test = 0; test < 6; test++) {
        CHECK(run_tone(&c, -hz, 5000.0f, 3) == 1);     /* the last of the 3 blocks completes the detection */
        CHECK(radar_measure_start(&m, &c));
        int blocks = 0;
        bool done = false;
        while (!done && blocks < 20) {
            blocks++;
            const bool blanked = (test == 1 && blocks >= 5) || (test == 2 && blocks >= 4);
            const uint32_t lost = test == 3 && blocks == 2 ? 1u : test == 4 ? UINT32_MAX : 0u;
            run_block(&s_v1, &c, -hz, 5000.0f, blanked);
            done = radar_measure_block(&m, &s_run, test == 5 && blocks == 3, lost, blanked, &v);
            CHECK(done || v == 0.0f);
        }
        CHECK(done && blocks == (test == 3 ? 5 : test == 4 ? 1 : test == 5 ? 3 : 6));
        if (test == 0 || test == 1 || test == 3) {
            CHECK(fabsf(v - 12.7f) < 0.3f);
            if (fabsf(v - 12.7f) >= 0.3f) printf("measure %d: %.3f\n", test, (double)v);
        } else {
            CHECK(v == 0.0f);
        }
        CHECK(!radar_measure_block(&m, &s_run, false, 0, false, &v));   /* it ended */
    }
    /* radar_direction 0: no value. */
    s.radar_direction = 0;
    radar_run_config(&s, &c);
    CHECK(run_tone(&c, -hz, 5000.0f, 3) == 1 && radar_measure_start(&m, &c));
    for (int k = 1; k <= 6; k++) {
        run_block(&s_v1, &c, -hz, 5000.0f, false);
        CHECK(radar_measure_block(&m, &s_run, false, 0, false, &v) == (k == 6) && v == 0.0f);
    }
    /* The floor: it follows the noise, and a start of the detector clears it. */
    CHECK(radar_v1_floor(&s_run.state)[40] > 0.0f);
    radar_run_reset(&s_run);
    radar_run_prepare(&s_run, &c);
    CHECK(radar_v1_floor(&s_run.state)[40] == 0.0f);
}

/* The values come from 'radar_speed_replay.py --golden', the copy in Python that runs on the recorded data. */
static void test_speed_golden(void)
{
    static const float want[3] = { 13.22307f, 23.98195f, 34.32817f };
    radar_speed_params_t p;
    radar_speed_t s;
    uint32_t x = 286;
    float v;
    radar_speed_defaults(&p);
    for (int c = 0; c < 3; c++) {
        for (int b = 0; b < 6; b++) {
            for (int k = 0; k < V1_FFT_N; k++) {
                s_speed.floor[b][k] = 1e-6f;
                s_speed.power[b][k] = (float)speed_random(&x) * 3e-11f;
            }
            for (int d = -3; d <= 3; d++) {
                s_speed.power[b][V1_FFT_N - (8 + 9 * c + b) + d] += (float)(4 - abs(d)) * 1e-5f * (float)(c + 1);
            }
        }
        speed_run(&s, &p, 6, 0);
        CHECK(radar_speed_get(&s, &p, &v) && fabsf(v - want[c]) < 1e-4f * want[c]);
        if (fabsf(v - want[c]) >= 1e-4f * want[c]) printf("speed golden %d: %.7g\n", c, (double)v);
    }
    /* Detector v1: noise, then from block 150 an approaching tone that becomes faster. */
    v1_run_t *t = &s_v1;
    v1_start(t);
    t->p.extra[V1_DIRECTION] = -1.0f;
    double phase = 0.0;
    int found = -1;
    float value = 0.0f;
    for (int b = 0; b < 170; b++) {
        int32_t q[RADAR_BLOCK_FRAMES], i[RADAR_BLOCK_FRAMES];
        for (int n = 0; n < RADAR_BLOCK_FRAMES; n++) {
            q[n] = (int32_t)(speed_random(&x) & 1023u) - 512;
            i[n] = (int32_t)(speed_random(&x) & 1023u) - 512;
            if (b >= 150) {
                phase -= 2.0 * M_PI * (1500.0 + 0.4 * ((b - 150) * RADAR_BLOCK_FRAMES + n)) / RADAR_FS_HZ;
                q[n] += (int32_t)floor(3000.0 * cos(phase) + 0.5);
                i[n] += (int32_t)floor(3000.0 * sin(phase) + 0.5);
            }
        }
        radar_detector_v1.step(&t->state, q, i, RADAR_BLOCK_FRAMES, &t->p, false, &t->r);
        if (t->r.detected && found < 0) {
            found = b;
            value = t->r.value;
        }
    }
    CHECK(found == 152 && fabsf(value - 227.0784f) < 1e-3f * 227.0784f);
    if (found != 152 || fabsf(value - 227.0784f) >= 1e-3f * 227.0784f)
        printf("v1 golden: block %d, value %.7g\n", found, (double)value);
}

int main(int argc, char **argv)
{
    s_lines = (argc > 1) ? fopen(argv[1], "w") : NULL;
    if (argc > 2 && strcmp(argv[2], "lines") == 0) {   /* only the tests that write record lines */
        test_lines();
        test_records_exact();
        test_contract_lines();
        if (s_lines != NULL) fclose(s_lines);
        return s_fail == 0 && s_lines != NULL ? 0 : 1;
    }
    test_ready_decide();
    test_ready_parse();
    test_ready_extend();
    test_check_extend();
    test_jsonw();
    test_evring();
    test_cmdreq();
    test_settings();
    test_parse_u32();
    test_chunks_det();
    test_ring();
    test_lines();
    test_link_policy();
    test_esc();
    test_watch_flash();
    test_cal_flash();
    test_cal_model();
    test_cal_request();
    test_cal_flash_plan();
    test_cal_near_watch();
    test_cal_schedule();
    test_cal_settings();
    test_radar_settings();
    test_gate();
    test_schedule();
    test_watch_settings();
    test_records_exact();
    test_contract_lines();
    test_urgent();
    test_reader();
    test_urgent_scan();
    test_drift();
    test_sort();
    test_blank_mic();
    test_blank_mic_overlap();
    test_evring_split();
    test_detector_list();
    test_detector_warmup();
    test_v0_adapter();
    test_v1_fft();
    test_v1_tones();
    test_v1_blank_reset();
    test_v1_block_length();
    test_v1_power_scale();
    test_v1_band_limits();
    test_v1_direction();
    test_v1_params();
    test_shot_budget();
    test_shot_budget_model();
    test_radar_run();
    test_radar_run_direct();
    test_curve_scale();
    test_curve_limits();
    test_curve_swings();
    test_curve_flashes();
    test_curve_lost();
    test_curve_no_signal();
    test_curve_hookup();
    test_blank_log();
    test_club_settings();
    test_club_plan();
    test_club_predict();
    test_club_warning();
    test_club_model();
    test_speed_value();
    test_speed_no_value();
    test_speed_band_edge();
    test_speed_repeated_detections();
    test_impact_time();
    test_flash_select();
    test_club_auto_plan();
    test_club_speed_timeout();
    test_impact_margin();
    test_impact_margin_hits();
    test_club_auto_limits();
    test_curve_plan();
    test_curve_off();
    test_curve_shot();
    test_curve_margin();
    test_curve_model();
    test_curve_record();
    test_curve_temporary();
    test_curve_fast();
    test_curve_warning();
    test_radar_measure();
    test_speed_golden();
    if (s_lines != NULL) fclose(s_lines);
    printf("%d checks passed, %d failed\n", s_pass, s_fail);
    return s_fail == 0 ? 0 : 1;
}
