/*
 * FlopShot strobe: pure logic. No hardware access in this file.
 */
#include "strobe_logic.h"
#include <string.h>
#include "settings.h"   /* settings_parse_u32() only: pure (settings_logic.c) */

const char *strobe_check_sequence(uint32_t count, uint32_t width_us, uint32_t period_us)
{
    /* R4: only the flashes that one shot needs. */
    if (count < 1 || count > STROBE_COUNT_MAX) {
        return "The count must be from 1 to 16.";
    }
    /* R2: firmware width range. */
    if (width_us < STROBE_WIDTH_MIN_US || width_us > STROBE_WIDTH_MAX_US) {
        return "The width must be from 1 us to 40 us.";
    }
    /* R3: at least 400 us from the end of one flash to the start of the next. Reject, do not clamp. */
    if (period_us < width_us + STROBE_GAP_MIN_US) {
        return "The period must be at least the width plus 400 us.";
    }
    if (period_us > STROBE_PERIOD_MAX_US) {
        return "The period must be 100000 us or less.";
    }
    /* No RMT refill and a short disarm wait: the whole sequence is 500 ms or less. */
    if ((uint64_t)(count - 1) * period_us + width_us > STROBE_SEQUENCE_MAX_US) {
        return "The sequence is longer than 500 ms: (count - 1) x period + width must be 500000 us or less.";
    }
    return NULL;
}

const char *strobe_check_arm_time(uint32_t seconds)
{
    /* R5: every arm has a time limit, maximum 600 s. */
    if (seconds < STROBE_ARM_MIN_S || seconds > STROBE_ARM_MAX_S) {
        return "The arm time must be from 1 s to 600 s.";
    }
    return NULL;
}

/* A refusal text of strobe_ready_parse() names these limits as literal numbers. A change of a limit stops the build
 * here: change the text with it. */
_Static_assert(STROBE_ARM_MIN_S == 1 && STROBE_ARM_MAX_S == 600, "strobe_ready_parse: the text names 1 to 600 s");

const char *strobe_ready_parse(int argc, char **argv, strobe_ready_kind_t *kind, uint32_t *seconds)
{
    int next = 2;   /* the argument after the word of the form */
    *seconds = STROBE_ARM_DEFAULT_S;
    if (argc >= 2 && strcmp(argv[1], "bench") == 0) {
        *kind = STROBE_READY_BENCH;
    } else if (argc >= 2 && strcmp(argv[1], "auto") == 0) {
        *kind = STROBE_READY_AUTO;
    } else if (argc >= 2 && strcmp(argv[1], "extend") == 0) {
        *kind = STROBE_READY_EXTEND;   /* 0.7.0, issue #50: extends a normal arm, never arms (strobe_ready_decide) */
    } else {
        *kind = STROBE_READY_NORMAL;
        next = 1;
    }
    if (argc > next + 1) {
        return "Too many arguments. Use: ready [seconds], ready bench [seconds], ready auto [seconds] "
               "or ready extend [seconds].";
    }
    if (argc == next + 1 && !settings_parse_u32(argv[next], STROBE_ARM_MIN_S, STROBE_ARM_MAX_S, seconds)) {
        return "The arm time must be a whole number of seconds from 1 to 600.";
    }
    return NULL;
}

strobe_ready_action_t strobe_ready_decide(bool seq_idle, strobe_mode_t session_mode, strobe_ready_kind_t kind,
                                          const char **why)
{
    *why = NULL;
    /* 0.7.0: only the known forms go on. A form that this function does not know never arms and never extends. */
    if (kind != STROBE_READY_NORMAL && kind != STROBE_READY_BENCH && kind != STROBE_READY_AUTO &&
        kind != STROBE_READY_EXTEND) {
        *why = "The form of the command 'ready' is not known.";
        return STROBE_READY_DO_REFUSE;
    }
    if (seq_idle) {
        if (kind == STROBE_READY_AUTO) {
            *why = "An automatic extension cannot start an arm. Use 'ready [seconds]'.";
            return STROBE_READY_DO_REFUSE;
        }
        if (kind == STROBE_READY_EXTEND) {   /* 0.7.0, issue #50: also after a fault, 'stop' or the end of the arm */
            *why = "An extend-only command cannot start an arm. Use 'ready [seconds]'.";
            return STROBE_READY_DO_REFUSE;
        }
        return STROBE_READY_DO_ARM;   /* normal arm or bench arm: a new arm session */
    }
    /* A session runs (READY, a shot or the lock-out). The bench rule comes first: any 'ready' is refused. */
    if (session_mode == STROBE_MODE_BENCH) {
        *why = "A bench arm cannot be extended.";
        return STROBE_READY_DO_REFUSE;
    }
    if (session_mode != STROBE_MODE_NORMAL) {
        *why = "The arm mode of the session is not known.";
        return STROBE_READY_DO_REFUSE;
    }
    if (kind == STROBE_READY_BENCH) {
        *why = "The arm mode cannot change. Type 'stop' first.";
        return STROBE_READY_DO_REFUSE;
    }
    return STROBE_READY_DO_EXTEND;
}

const char *strobe_check_extend(bool armed, strobe_mode_t mode, bool user, uint32_t seconds, int64_t now_us,
                                int64_t last_user_us, uint32_t auto_limit_s)
{
    /* An extension never starts an arm: only a running arm gets a new end time. */
    if (!armed) {
        return "The strobe is not armed.";
    }
    if (mode == STROBE_MODE_BENCH) {
        return "A bench arm cannot be extended.";
    }
    if (mode != STROBE_MODE_NORMAL) {
        return "The arm mode is not known.";
    }
    /* R5: the new arm time is 1 s to 600 s from now. */
    const char *why = strobe_check_arm_time(seconds);
    if (why != NULL) {
        return why;
    }
    if (user) {
        return NULL;
    }
    if (auto_limit_s == 0) {
        return "The automatic extension is off (auto_limit_s is 0).";
    }
    if (auto_limit_s > STROBE_AUTO_LIMIT_MAX_S) {
        return "auto_limit_s is more than 3600 s.";
    }
    /* Refused if the last user extension (or the start of the session) is more than auto_limit_s ago. */
    if (now_us < last_user_us || now_us - last_user_us > (int64_t)auto_limit_s * 1000000) {
        return "The last user extension is more than auto_limit_s ago. Push a key, or type 'ready [seconds]'.";
    }
    /* Review F6: the automatic extension ends at last_user_us + auto_limit_s. If less than 1 s (the shortest arm
     * time, R5) remains to that end, refuse: an accepted extension must give at least 1 s. */
    if (last_user_us + (int64_t)auto_limit_s * 1000000 - now_us < (int64_t)STROBE_ARM_MIN_S * 1000000) {
        return "The automatic extension ends less than 1 s from now (auto_limit_s after the last user "
               "extension). Push a key, or type 'ready [seconds]'.";
    }
    return NULL;
}

const char *strobe_check_watch_flash(bool armed, strobe_mode_t mode, bool seq_running, uint32_t width_us,
                                     int64_t now_us, bool any_pulse, int64_t last_end_us, bool any_watch,
                                     int64_t last_watch_us)
{
    /* R4, R11: only while armed. */
    if (!armed) {
        return "The strobe is not armed.";
    }
    /* R11: only in a normal arm, never in bench arm. */
    if (mode != STROBE_MODE_NORMAL) {
        return "A watch flash is permitted only in a normal arm.";
    }
    /* One flash at a time: no other sequence may run. */
    if (seq_running) {
        return "A flash sequence is in progress.";
    }
    /* R11, R2: 1 us to 40 us. */
    if (width_us < STROBE_WIDTH_MIN_US || width_us > STROBE_WIDTH_MAX_US) {
        return "The watch flash width must be from 1 us to 40 us.";
    }
    /* R3: 400 us or more from the end of the last flash of any kind. */
    if (any_pulse && (now_us < last_end_us || now_us - last_end_us < (int64_t)STROBE_GAP_MIN_US)) {
        return "Less than 400 us passed since the end of the last flash.";
    }
    /* R11: 100 ms or more from the start of the last watch flash (a time that goes back is refused). */
    if (any_watch && (now_us < last_watch_us || now_us - last_watch_us < (int64_t)STROBE_WATCH_PERIOD_MIN_US)) {
        return "Less than 100 ms passed since the start of the last watch flash.";
    }
    return NULL;
}

uint32_t strobe_cal_in_window(const int64_t *cal_start_us, uint32_t cal_n, int64_t now_us)
{
    uint32_t n = 0;
    for (uint32_t k = 0; k < cal_n; k++) {
        /* A start time after now (a time that goes back) also counts: never a new budget from a clock error. */
        if (now_us - cal_start_us[k] < (int64_t)STROBE_CAL_WINDOW_US) {
            n++;
        }
    }
    return n;
}

const char *strobe_check_cal_flash(bool armed, strobe_mode_t mode, bool seq_running, uint32_t count,
                                   uint32_t width_us, uint32_t period_us, int64_t now_us, bool any_pulse,
                                   int64_t last_end_us, const int64_t *cal_start_us, uint32_t cal_n)
{
    /* R4, R14: only while armed. */
    if (!armed) {
        return "The strobe is not armed.";
    }
    /* R14: only in a normal arm, never in bench arm. */
    if (mode != STROBE_MODE_NORMAL) {
        return "A calibration frame is permitted only in a normal arm.";
    }
    if (seq_running) {
        return "A flash sequence is in progress.";
    }
    /* R2, R3 in the sequence, R4: the limits of each flash sequence. */
    const char *why = strobe_check_sequence(count, width_us, period_us);
    if (why != NULL) {
        return why;
    }
    /* R3: 400 us or more from the end of the last flash of any kind. */
    if (any_pulse && (now_us < last_end_us || now_us - last_end_us < (int64_t)STROBE_GAP_MIN_US)) {
        return "Less than 400 us passed since the end of the last flash.";
    }
    /* R14 (a): 250 ms or more from the start of the last calibration sequence (a time that goes back is refused). */
    if (cal_n > 0 && (now_us < cal_start_us[cal_n - 1] ||
                      now_us - cal_start_us[cal_n - 1] < (int64_t)STROBE_CAL_PERIOD_MIN_US)) {
        return "Less than 250 ms passed since the start of the last calibration frame.";
    }
    /* R14 (b): at most 16 sequences in each 60 s. */
    if (strobe_cal_in_window(cal_start_us, cal_n, now_us) >= STROBE_CAL_WINDOW_MAX) {
        return "16 calibration frames were given in the last 60 s. Wait, then try again.";
    }
    return NULL;
}

uint32_t strobe_shot_in_window(const int64_t *shot_start_us, uint32_t shot_n, int64_t now_us)
{
    uint32_t n = 0;
    for (uint32_t k = 0; k < shot_n; k++) {
        /* A start time after now (a time that goes back) also counts: never a new budget from a clock error. */
        if (now_us - shot_start_us[k] < (int64_t)STROBE_SHOT_WINDOW_US) {
            n++;
        }
    }
    return n;
}

/* The refusal text of strobe_check_shot_flash() names these limits. strobe_check_shot_flash() counts all the flashes
 * of the sequence in one interval, so the longest sequence must not be longer than the interval. */
_Static_assert(STROBE_SHOT_WINDOW_MAX == 32 && STROBE_SHOT_WINDOW_US == 500000,
               "strobe_check_shot_flash, and 'status' in main.c: the texts name 32 flashes in 500 ms");
_Static_assert(STROBE_SEQUENCE_MAX_US <= STROBE_SHOT_WINDOW_US, "R15: one sequence is in one interval");
_Static_assert(STROBE_COUNT_MAX <= STROBE_SHOT_WINDOW_MAX, "R15: one sequence alone never breaks the rule");

const char *strobe_check_shot_flash(uint32_t count, uint32_t period_us, int64_t now_us,
                                    const int64_t *shot_start_us, uint32_t shot_n)
{
    static const char REFUSED[] = "More than 32 shot flashes in 500 ms are not permitted. Wait, then try again.";
    /* This also limits the loop for a count that strobe_check_sequence() did not see. */
    if (count > STROBE_SHOT_WINDOW_MAX) {
        return REFUSED;
    }
    for (uint32_t k = 0; k < count; k++) {
        /* The interval that ends at the start of flash k: the flashes before the sequence, and flashes 0 to k. */
        int64_t start_us = now_us + (int64_t)k * period_us;
        if (strobe_shot_in_window(shot_start_us, shot_n, start_us) + k + 1 > STROBE_SHOT_WINDOW_MAX) {
            return REFUSED;
        }
    }
    return NULL;
}

uint32_t strobe_shot_record(int64_t *shot_start_us, uint32_t shot_n, uint32_t count, uint32_t period_us,
                            int64_t first_us)
{
    for (uint32_t k = 0; k < count; k++) {
        if (shot_n == STROBE_SHOT_WINDOW_MAX) {
            memmove(&shot_start_us[0], &shot_start_us[1], (STROBE_SHOT_WINDOW_MAX - 1) * sizeof(shot_start_us[0]));
            shot_n--;
        }
        shot_start_us[shot_n++] = first_us + (int64_t)k * period_us;
    }
    return shot_n;
}

const char *strobe_check_arm(strobe_mode_t mode, int bank_mv)
{
    /* R6, R7: above 15.8 V arming is refused in every mode. */
    if (bank_mv > STROBE_BANK_MAX_MV) {
        return "The bank voltage is above 15.8 V, so arming is not permitted in any mode.";
    }
    if (mode == STROBE_MODE_NORMAL) {
        /* R6: normal arm needs 13.0 V to 15.8 V. */
        if (bank_mv < STROBE_BANK_NORMAL_MIN_MV) {
            return "The bank voltage is below 13.0 V, so normal arm is not permitted.";
        }
        return NULL;
    }
    if (mode == STROBE_MODE_BENCH) {
        /* R7: bench arm at any bank voltage up to 15.8 V. */
        return NULL;
    }
    return "The arm mode is not known.";
}

int strobe_low_limit_mv(strobe_mode_t mode, int recorded_mv)
{
    if (mode == STROBE_MODE_NORMAL) {
        /* R8: normal arm, fault below 12.0 V for more than 1 s. */
        return STROBE_BANK_LOW_FAULT_MV;
    }
    if (mode == STROBE_MODE_BENCH && recorded_mv >= STROBE_BANK_EMPTY_MV) {
        /* R8, section 4.1: fault below recorded - max(1.0 V, 15 % of recorded) for more than 1 s. */
        int drop = recorded_mv * STROBE_BENCH_DROP_PERCENT / 100;
        if (drop < STROBE_BENCH_DROP_MIN_MV) {
            drop = STROBE_BENCH_DROP_MIN_MV;
        }
        return recorded_mv - drop;
    }
    /* R8: bench arm with an empty bank (recorded below 2.0 V): no low-voltage check. */
    return -1;
}

int strobe_bank_mv_from_pin_mv(int pin_mv)
{
    /* pin = 0.130 x bank, so bank = pin x 1000 / 130, rounded. */
    return (int)(((int64_t)pin_mv * 1000 + 65) / 130);
}

uint32_t strobe_sequence_duration_us(uint32_t count, uint32_t width_us, uint32_t period_us)
{
    return (count - 1) * period_us + width_us + STROBE_TAIL_TICKS / STROBE_TICKS_PER_US;
}

static rmt_symbol_word_t symbol(uint32_t level0, uint32_t ticks0, uint32_t level1, uint32_t ticks1)
{
    rmt_symbol_word_t s = { .level0 = level0, .duration0 = ticks0, .level1 = level1, .duration1 = ticks1 };
    return s;
}

/*
 * Puts one pulse of high_ticks, then low_ticks low. The low time is spread evenly over an odd number of halves,
 * so that every half is at least low_ticks / 31 ticks and never zero. Returns the number of symbols, or 0 if
 * there is no room.
 */
static size_t put_pulse(rmt_symbol_word_t *out, size_t room, uint32_t high_ticks, uint32_t low_ticks)
{
    uint32_t halves = (low_ticks + STROBE_HALF_MAX_TICKS - 1) / STROBE_HALF_MAX_TICKS;
    if (halves % 2 == 0) {
        halves++;   /* the pulse symbol holds one low half; the low-only symbols hold two each */
    }
    size_t needed = 1 + (halves - 1) / 2;
    if (needed > room) {
        return 0;
    }
    uint32_t base = low_ticks / halves;
    uint32_t extra = low_ticks % halves;   /* the first 'extra' halves get one more tick */
    uint32_t h[2];
    uint32_t half_index = 0;
    out[0] = symbol(1, high_ticks, 0, base + (half_index++ < extra ? 1 : 0));
    for (size_t i = 1; i < needed; i++) {
        h[0] = base + (half_index++ < extra ? 1 : 0);
        h[1] = base + (half_index++ < extra ? 1 : 0);
        out[i] = symbol(0, h[0], 0, h[1]);
    }
    return needed;
}

size_t strobe_build_sequence(uint32_t count, uint32_t width_us, uint32_t period_us,
                             rmt_symbol_word_t *out, size_t max)
{
    if (strobe_check_sequence(count, width_us, period_us) != NULL || out == NULL) {
        return 0;
    }
    if (max > STROBE_SYMBOLS_MAX) {
        max = STROBE_SYMBOLS_MAX;   /* never more than the RMT memory holds without a refill */
    }
    uint32_t high = width_us * STROBE_TICKS_PER_US;           /* at most 400 ticks (R2) */
    uint32_t gap = (period_us - width_us) * STROBE_TICKS_PER_US;   /* at least 4000 ticks (R3) */
    size_t n = 0;
    for (uint32_t i = 0; i < count; i++) {
        uint32_t low = (i + 1 < count) ? gap : STROBE_TAIL_TICKS;
        size_t put = put_pulse(&out[n], max - n, high, low);
        if (put == 0) {
            return 0;
        }
        n += put;
    }
    return n;
}

uint32_t strobe_granted_s(int64_t left_us)
{
    if (left_us <= 0) {
        return 0;
    }
    /* Rounded up, as 'status' (seconds left): the strobe never stays armed longer than the value says. */
    return (uint32_t)((left_us + 999999) / 1000000);
}

int64_t strobe_extend_deadline_us(bool user, uint32_t seconds, int64_t now_us, int64_t last_user_us,
                                  uint32_t auto_limit_s)
{
    int64_t end = now_us + (int64_t)seconds * 1000000;
    if (!user) {
        int64_t cap = last_user_us + (int64_t)auto_limit_s * 1000000;
        if (end > cap) {
            end = cap;
        }
    }
    return end;
}
