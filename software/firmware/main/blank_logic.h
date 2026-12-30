/*
 * FlopShot: blanking of the microphone during the flashes, pure logic (0.6.0, issue #162).
 * No hardware access, no lock, no allocation, no floating point. test/run_host_tests.sh tests it on a computer.
 * blank.c holds one blank_mic_t under its spinlock and calls these functions.
 *
 * Specification: software/docs/hardware-interface.md, section 5.1, and controller-link.md, section 9.
 *
 * Two forms of a blank window for the microphone:
 * - Whole form (as 0.5.0): from blank_begin() to the end of the last flash plus after_us. The watch flash, the hold
 *   test, the flash test and the console command 'flash' use it. While the flash call runs, the end is open.
 * - Per-flash form (0.6.0, the flashes of a shot): the microphone is blanked only near each flash k of the
 *   sequence:
 *       [lo_us + k x period_us - BLANK_GUARD_US, hi_us + k x period_us + width_us + after_us]
 *   lo_us is the earliest start of the first flash and hi_us the latest start. Between these intervals the
 *   microphone is not blanked. If after_us is longer than the gap between two flashes, the intervals overlap, and
 *   the microphone is blanked for the whole sequence.
 *
 * Where lo_us and hi_us come from (strobe.c, strobe_flash()):
 * - strobe_flash() calls blank_seq_start() after all its checks and immediately before transmit_locked(). That
 *   function reads esp_timer: this is lo_us. The RMT cannot start before this time, so the real start of the first
 *   flash is lo_us or later. The time from the call of strobe_flash() to this point is NOT used: it includes the
 *   wait for the mutex of the strobe module (the monitor holds it for one bank measurement of 16 ADC samples, and
 *   it can wait for the ADC lock of the bank task), thus some hundreds of microseconds or more.
 * - From lo_us to the real start: xSemaphoreTake() with no wait, rmt_transmit() (the copy encoder writes at most
 *   STROBE_SYMBOLS_MAX symbols into the RMT memory, then the channel starts). Estimate: 10 us to 50 us. Interrupts
 *   and the esp_timer task (priority 22, above the sequencer) can add some tens of microseconds.
 *   BLANK_SLACK_US (200 us) is the time that the per-flash form permits for this. During the sequence,
 *   hi_us = lo_us + BLANK_SLACK_US.
 * - After the sequence, blank_end_after_strobe() gets the start estimate of strobe.c (the RMT end interrupt time
 *   minus the programmed duration). The interrupt latency makes this estimate late, never early, so the real start
 *   is between lo_us and the estimate. hi_us becomes the larger of lo_us + BLANK_SLACK_US and the estimate. Thus
 *   the end of the last interval is always correct, also for a late start.
 * - If the estimate is more than BLANK_SLACK_US after lo_us, the real start was possibly later than the slack
 *   permits. Then the decisions during the sequence were possibly wrong (a false edge in a gap is possibly an
 *   accepted event). blank_mic_finish() returns true, and the firmware counts it (blank_late_count(), console
 *   'status'). A late estimate can also come from the latency of the end interrupt alone, so the count is
 *   conservative.
 * - The intervals of the flashes after the first come from the RMT clock (0.1 us ticks). The RMT clock and esp_timer
 *   come from the same crystal, so they do not drift. BLANK_GUARD_US (20 us) is a margin for the rounding of the two
 *   clocks only. A flash cannot cause an edge before it starts, and the interrupt handler reads the time after the
 *   edge.
 * These values are FIRST VALUES. No person measured them. Measure the start latency on the first board
 * (hardware-interface.md, section 7).
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "strobe_logic.h"

/* Time before the planned start of each flash (per-flash form). First value. */
#define BLANK_GUARD_US            20
/* Latest start of the first flash after lo_us that the per-flash form permits during the sequence. First value. */
#define BLANK_SLACK_US            200
/* The setting mic_blank_after_us: default and range. 0.6.1: the default is 0 (0.6.0: 1500, the value of 0.5.0).
 * First value, measure it. */
#define BLANK_MIC_AFTER_DEFAULT_US 0u
#define BLANK_MIC_AFTER_MAX_US     20000u

/* Results of blank_mic_check(): not blanked, or the interval that blanks the time. */
#define BLANK_MIC_NO      UINT32_MAX
/* 0 to STROBE_COUNT_MAX - 1: the interval of flash k (per-flash form). */
#define BLANK_MIC_WHOLE   STROBE_COUNT_MAX          /* the whole form, or the time before lo_us while the call runs */
#define BLANK_MIC_TAIL    (STROBE_COUNT_MAX + 1u)   /* the end of the blank of the window before (blank_mic_begin) */

typedef struct {
    int64_t from_us;      /* blank_begin(); INT64_MAX: no window since start-up */
    int64_t until_us;     /* whole form: end of the last flash; INT64_MAX: the flash call runs */
    int64_t tail_us;      /* the window before ends its blank at this time; INT64_MIN: no tail */
    bool plan;            /* per-flash form */
    int64_t lo_us;        /* per-flash form: earliest start of the first flash */
    int64_t hi_us;        /* per-flash form: latest start of the first flash */
    uint32_t count;       /* per-flash form: 1 to STROBE_COUNT_MAX */
    uint32_t width_us;
    uint32_t period_us;   /* start to start; no effect for one flash */
    uint32_t after_us;    /* the setting mic_blank_after_us of this window */
} blank_mic_t;

/*
 * Decision for one microphone edge at time t (esp_timer). O(1): one 32-bit division at most, 32-bit products, no
 * loop, no floating point. Inline, so that the interrupt handler (IRAM) can use it. Both ends of each interval are blanked.
 * Returns BLANK_MIC_NO, a flash index k (per-flash form), BLANK_MIC_WHOLE or BLANK_MIC_TAIL.
 * Preconditions: b was set by the functions below (blank_mic_init() first).
 */
static inline __attribute__((always_inline)) uint32_t blank_mic_check(const blank_mic_t *b, int64_t t)
{
    if (b->from_us == INT64_MAX || t < b->from_us) {
        return t <= b->tail_us ? BLANK_MIC_TAIL : BLANK_MIC_NO;
    }
    uint32_t key = BLANK_MIC_NO;
    if (!b->plan) {
        if (b->until_us == INT64_MAX || t <= b->until_us + (int64_t)b->after_us) {
            key = BLANK_MIC_WHOLE;
        }
    } else if (t >= b->lo_us - BLANK_GUARD_US) {
        /* The intervals have the same length: span. Interval k starts at offset k x period from base. Among the
         * intervals that started at t, interval k (the last one) ends last. So only k is examined. */
        int64_t d = t - (b->lo_us - BLANK_GUARD_US);
        int64_t span = (b->hi_us - b->lo_us) + BLANK_GUARD_US + (int64_t)b->width_us + (int64_t)b->after_us;
        /* The products below are 32-bit: blank_mic_plan() accepts only sequences of strobe_check_sequence() (count
         * 16 or less, period 100000 us or less), so (count - 1) x period <= 1500000. No 64-bit multiplication or
         * division in the interrupt handler. */
        uint32_t n = b->count;
        int64_t last = (n > 1u) ? (int64_t)((n - 1u) * b->period_us) : 0;
        uint32_t k;
        if (d >= last) {
            k = (n > 1u) ? n - 1u : 0u;
        } else {
            /* 0 <= d < last <= 15 x 100000 us: the 32-bit division is exact. period_us > 0 here (last > 0). */
            k = (uint32_t)d / b->period_us;
        }
        if (d - (int64_t)(k * b->period_us) <= span) {
            key = k;
        }
    }
    /* Before lo_us (the time between blank_begin() and the start of the RMT) a flash cannot occur: not blanked by
     * this window. */
    if (key == BLANK_MIC_NO && t <= b->tail_us) {
        key = BLANK_MIC_TAIL;
    }
    return key;
}

/*
 * 0.14.0 (issue #546): the starts of the last flashes, for the curve fit of the radar (radar_curve.h), which repairs the
 * samples near each flash and does not drop the block. blank.c holds one blank_log_t under its spinlock.
 */
#define BLANK_LOG_N   16

typedef struct {
    int64_t start_us[BLANK_LOG_N];      /* the first flash of a sequence */
    uint32_t period_us[BLANK_LOG_N];
    uint32_t count[BLANK_LOG_N];        /* 0: no entry */
    uint32_t n;                         /* the index of the next entry */
} blank_log_t;

void blank_log_add(blank_log_t *l, int64_t start_us, uint32_t count, uint32_t period_us);
/* The starts of all flashes in [from_us, to_us), relative to base_us, in increasing sequence, at most max. Return: the
 * number of them. The span must be 1 s or less. */
size_t blank_log_find(const blank_log_t *l, int64_t from_us, int64_t to_us, int64_t base_us, int32_t *out, size_t max);

/* No window. */
void blank_mic_init(blank_mic_t *b);

/*
 * blank_begin(): a new window at now_us, whole form, open end. after_us: the setting mic_blank_after_us (values above
 * BLANK_MIC_AFTER_MAX_US are used as BLANK_MIC_AFTER_MAX_US). If the blank of the window before continues after
 * now_us, its end becomes the tail of the new window.
 */
void blank_mic_begin(blank_mic_t *b, int64_t now_us, uint32_t after_us);

/*
 * blank_seq_start(): the per-flash form for the open window. anchor_us: the time immediately before the RMT
 * starts (lo_us). Returns false and changes nothing if no window is open (the end of the window is not open), if
 * the window already has a plan, or if the parameters are not an accepted sequence (strobe_check_sequence()).
 */
bool blank_mic_plan(blank_mic_t *b, int64_t anchor_us, uint32_t count, uint32_t width_us, uint32_t period_us);

/*
 * blank_end_after_strobe(): the end of the flash call. any, start_us, end_us: strobe_last_sequence() (estimates of
 * the start of the first pulse and the end of the last pulse of the last transmission). now_us: the time now.
 * - Per-flash form, and the last transmission is this sequence (any and start_us >= lo_us): hi_us becomes the
 *   larger of hi_us and start_us. Returns true if start_us is more than BLANK_SLACK_US after lo_us.
 * - Per-flash form, but no new transmission (the transmission failed after the anchor): the window changes to the
 *   whole form with the end now_us (a conservative blank: the pin possibly had a pulse).
 * - Whole form: the end is end_us if the last transmission is in this window (end_us >= from_us), else now_us
 *   (the call was refused). As 0.5.0.
 * Returns false in all cases except the first.
 */
bool blank_mic_finish(blank_mic_t *b, bool any, int64_t start_us, int64_t end_us, int64_t now_us);

/* 0.6.1: true while the window has an open end: blank_mic_begin() was called and blank_mic_finish() was not called
 * after it. False if there is no window. */
bool blank_mic_open(const blank_mic_t *b);

/*
 * 0.6.1: blank_end_after_strobe() (the end of each flash call, with mic_blank 0 or 1). Calls blank_mic_finish() only
 * if the window has an open end (blank_mic_open()), and returns its result (true: count a late start). A window that
 * is already finished does not change: its blank ends as planned, and the result is false.
 * Why: the end of a flash call does not know if its call opened the window (mic_blank 1) or not (mic_blank 0), and
 * two flash calls can overlap (for example a shot and the console command 'flash'). An open end always has a call
 * that runs, and one end is sufficient to close it. Two overlapping calls, the ends in either order:
 * - mic_blank 1, then 0, or 0, then 1: the first end finishes the window of the call with mic_blank 1; the second end
 *   does not change it. (Without this rule, the microphone stayed blanked with no end after the order 1, then 0.)
 * - 1, then 1: the first end finishes the window of the second blank_begin(); the second end does not change it.
 * - 0, then 0: the window of an earlier call (if any) is already finished; no end changes it.
 * Thus the first end of two overlapping calls can close the window while the other call still runs, as in 0.6.0
 * (which called blank_mic_finish() at each end). Unlike 0.6.0, the second end does not finish the window again: that
 * moved the end of a finished window and could count a late start of the wrong call.
 * The per-flash form: blank.c sets the plan only while its window is open (blank_mic_plan() refuses a finished
 * window), so the rule is the same for both forms.
 */
bool blank_mic_end_call(blank_mic_t *b, bool any, int64_t start_us, int64_t end_us, int64_t now_us);

/*
 * End of the blank of the window (the last time that blank_mic_check() blanks for this window): per-flash form
 * hi_us + (count - 1) x period_us + width_us + after_us; whole form until_us + after_us; INT64_MAX while the flash
 * call runs (whole form); INT64_MIN if there is no window. The tail is not included.
 */
int64_t blank_mic_end_us(const blank_mic_t *b);
