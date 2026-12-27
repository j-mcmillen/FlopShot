/*
 * FlopShot strobe: pure logic.
 *
 * The functions in this file do not touch the hardware. They check parameters, decide about arming from a
 * measured voltage, and build the RMT symbols of a flash sequence. A later version can test them on a computer.
 * Specification: software/docs/hardware-interface.md, sections 4, 4.1 and 5.3.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hal/rmt_types.h"   /* rmt_symbol_word_t only: a plain union of two 16-bit halves */

/* RMT resolution: 10 MHz, 0.1 us per tick. */
#define STROBE_TICKS_PER_US          10u
/* Longest duration of one half of an RMT symbol (15 bits). */
#define STROBE_HALF_MAX_TICKS        32767u
/* Low time after the last flash of a sequence, before the end marker (1 us). */
#define STROBE_TAIL_TICKS            10u

/* R2: firmware range of the flash width. The hardware stops a flash at about 47 us. */
#define STROBE_WIDTH_MIN_US          1u
#define STROBE_WIDTH_MAX_US          40u
/* R3: minimum time from the end of one flash to the start of the next. */
#define STROBE_GAP_MIN_US            400u
/* Longest period (start to start) of a sequence. */
#define STROBE_PERIOD_MAX_US         100000u
/* R4: most flashes in one sequence. */
#define STROBE_COUNT_MAX             16u
/* R5: arm time limit. Each arm and each extension sets an end time of at most 600 s from now. */
#define STROBE_ARM_DEFAULT_S         30u
#define STROBE_ARM_MIN_S             1u
#define STROBE_ARM_MAX_S             600u
/* R5, controller-link.md section 7.4: the largest value of the setting auto_limit_s. */
#define STROBE_AUTO_LIMIT_MAX_S      3600u
/* R6, R7, R8: bank voltage limits in millivolts. */
#define STROBE_BANK_MAX_MV           15800
#define STROBE_BANK_NORMAL_MIN_MV    13000
#define STROBE_BANK_LOW_FAULT_MV     12000
#define STROBE_BANK_EMPTY_MV         2000
#define STROBE_BENCH_DROP_MIN_MV     1000
#define STROBE_BENCH_DROP_PERCENT    15
/* R8: a low bank voltage for longer than this is a fault. */
#define STROBE_LOW_FAULT_TIME_US     1000000

/* Longest sequence: (count - 1) x period + width, from the start of the first flash to the end of the last. */
#define STROBE_SEQUENCE_MAX_US       500000u

/* R11 (0.5.0): the start of one watch flash to the start of the next is 100 ms or more (10 per second at most). */
#define STROBE_WATCH_PERIOD_MIN_US   100000u

/* R14 (0.8.0, issue #132): calibration sequences. (a) The start of one calibration sequence to the start of the next
 * is 250 ms or more. (b) At most 16 calibration sequences start in each 60 s. */
#define STROBE_CAL_PERIOD_MIN_US     250000u
#define STROBE_CAL_WINDOW_US         60000000
#define STROBE_CAL_WINDOW_MAX        16u

/* R15 (0.10.0, issue #506): the flashes of strobe_flash() are 32 or less in each interval of 500 ms (16 for the club
 * and 16 for the ball). The interval is half-open: a flash that started exactly 500 ms ago does not count. */
#define STROBE_SHOT_WINDOW_US        500000
#define STROBE_SHOT_WINDOW_MAX       32u

/*
 * Most RMT symbols of an accepted sequence. Each flash except the last has one pulse symbol, which holds one low
 * half, then (h - 1) / 2 low-only symbols, where h is an odd number of halves, h <= gap / 32767 + 2. So one
 * flash with its gap needs at most 1 + (gap / 32767 + 1) / 2 symbols. The last flash needs 1 symbol. The sum of
 * the gaps is less than STROBE_SEQUENCE_MAX_US. Thus:
 *   symbols <= count + (sum of gaps / 32767 + (count - 1)) / 2
 * This macro is that bound, rounded up. With the values above it is 100.
 */
#define STROBE_SYMBOLS_MAX \
    (STROBE_COUNT_MAX + \
     ((STROBE_SEQUENCE_MAX_US * STROBE_TICKS_PER_US + STROBE_HALF_MAX_TICKS - 1) / STROBE_HALF_MAX_TICKS + \
      (STROBE_COUNT_MAX - 1) + 1) / 2)

typedef enum {
    STROBE_MODE_NONE = 0,
    STROBE_MODE_NORMAL,
    STROBE_MODE_BENCH,
} strobe_mode_t;

/* The four forms of the command 'ready' (controller-link.md section 7.4; 0.7.0: section 10). */
typedef enum {
    STROBE_READY_NORMAL = 0,   /* ready [seconds] */
    STROBE_READY_BENCH,        /* ready bench [seconds] */
    STROBE_READY_AUTO,         /* ready auto [seconds] */
    STROBE_READY_EXTEND,       /* ready extend [seconds] */
} strobe_ready_kind_t;

/* What the command 'ready' does. */
typedef enum {
    STROBE_READY_DO_ARM = 0,   /* start an arm session (strobe_arm) */
    STROBE_READY_DO_EXTEND,    /* extend the running arm session (strobe_extend) */
    STROBE_READY_DO_REFUSE,
} strobe_ready_action_t;

/*
 * Checks the parameters of a flash sequence (R2, R3 inside the sequence, R4), and the total length:
 * (count - 1) x period + width must be STROBE_SEQUENCE_MAX_US or less.
 * Preconditions: none.
 * Returns NULL if the parameters are correct, otherwise one plain sentence that gives the reason.
 */
const char *strobe_check_sequence(uint32_t count, uint32_t width_us, uint32_t period_us);

/*
 * Checks an arm time in seconds (R5).
 * Preconditions: none.
 * Returns NULL if the time is correct, otherwise the reason.
 */
const char *strobe_check_arm_time(uint32_t seconds);

/*
 * The arguments of the command 'ready' (controller-link.md sections 7.4 and 10.1). It reads the arguments and does
 * nothing: strobe_ready_decide() gives the decision.
 * argv[0] is the command word. argv[1] can be the word of the form ('bench', 'auto' or 'extend', in exactly this
 * spelling). Any other argv[1] is the arm time of the normal form.
 * *kind and *seconds are always written. *seconds is from 1 to 600; with no arm time it is STROBE_ARM_DEFAULT_S.
 * Returns NULL if the arguments are correct, otherwise the reason. After a reason, do not use *kind and *seconds.
 * Preconditions: argv has argc texts; kind and seconds are not NULL.
 */
const char *strobe_ready_parse(int argc, char **argv, strobe_ready_kind_t *kind, uint32_t *seconds);

/*
 * R5, controller-link.md section 7.4, the table: the decision for the command 'ready'.
 * seq_idle: the sequencer is IDLE. session_mode: the mode of the running arm session (NORMAL or BENCH); it is not
 * used when seq_idle is true. kind: the form of the command.
 * 0.7.0 (issue #50): STROBE_READY_EXTEND is a user extension only. Its result is never STROBE_READY_DO_ARM. A kind
 * that is not a value of strobe_ready_kind_t is refused in every state.
 * Returns the action. For STROBE_READY_DO_REFUSE, *why is the reason; otherwise *why is NULL.
 * Preconditions: why is not NULL.
 */
strobe_ready_action_t strobe_ready_decide(bool seq_idle, strobe_mode_t session_mode, strobe_ready_kind_t kind,
                                          const char **why);

/*
 * R5, controller-link.md section 7.4: the check of one extension of the arm time.
 * armed: the strobe is armed and its arm time has not ended. mode: the arm mode. user: true for a user extension
 * ('ready [seconds]' or 'ready extend [seconds]'), false for an automatic extension ('ready auto [seconds]').
 * seconds: the new arm time from now. now_us: the time now. last_user_us: the time of the last user extension, or
 * of the start of the arm session. auto_limit_s: the setting auto_limit_s (0 disables the automatic extension).
 * Returns NULL if the extension is permitted, otherwise the reason. The caller then sets the end of the arm time
 * to now_us + seconds (never more than 600 s from now), and for a user extension last_user_us = now_us.
 * An automatic extension is refused if less than 1 s remains to last_user_us + auto_limit_s (review F6).
 * Preconditions: none.
 */
const char *strobe_check_extend(bool armed, strobe_mode_t mode, bool user, uint32_t seconds, int64_t now_us,
                                int64_t last_user_us, uint32_t auto_limit_s);

/*
 * The arm time in whole seconds that an extension gave (the 'seconds' of the 'state' record), from the time that
 * remains to the end of the arm time. Rounded up, so the strobe never stays armed longer than the value says
 * (the end is at most 999999 us earlier). 0 if no time remains. Review F6.
 */
uint32_t strobe_granted_s(int64_t left_us);

/*
 * New end of the arm time for an extension that strobe_check_extend() permitted.
 * User extension: now + seconds. Automatic extension: now + seconds, but never later than
 * last_user_us + auto_limit_s. Thus the strobe stays armed for a maximum of auto_limit_s after the last
 * user extension (or the start of the session) when only automatic extensions follow.
 */
int64_t strobe_extend_deadline_us(bool user, uint32_t seconds, int64_t now_us, int64_t last_user_us,
                                  uint32_t auto_limit_s);

/*
 * R11 (0.5.0, controller-link.md section 8.2): the decision for one watch flash. Pure: strobe_watch_flash()
 * (strobe.c) calls it under the mutex with the state of the module.
 * armed: the strobe is armed and its arm time has not ended. mode: the arm mode (only NORMAL is permitted).
 * seq_running: a transmission of the RMT is in progress (it must be false). width_us: 1 us to 40 us.
 * now_us: the time now; the watch flash starts at this time or later.
 * any_pulse, last_end_us: the end of the last pulse of any kind (R3: 400 us or more to the start of this flash).
 * any_watch, last_watch_us: the start of the last watch flash (R11: 100 ms or more to the start of this flash).
 * Returns NULL if the watch flash is permitted, otherwise the reason.
 * Preconditions: none.
 */
const char *strobe_check_watch_flash(bool armed, strobe_mode_t mode, bool seq_running, uint32_t width_us,
                                     int64_t now_us, bool any_pulse, int64_t last_end_us, bool any_watch,
                                     int64_t last_watch_us);

/*
 * R14 (b) (0.8.0, controller-link.md section 11.2): the number of calibration sequences that started less than 60 s
 * before now_us. A start time after now_us (a time that goes back) counts.
 * Preconditions: cal_start_us has cal_n values (it is not used if cal_n is 0).
 */
uint32_t strobe_cal_in_window(const int64_t *cal_start_us, uint32_t cal_n, int64_t now_us);

/*
 * R14 (0.8.0, controller-link.md section 11.2): the decision for one calibration sequence (the flashes of one
 * calibration frame). Pure: strobe_cal_flash() (strobe.c) calls it under the mutex with the state of the module.
 * armed: the strobe is armed and its arm time has not ended. mode: the arm mode (only NORMAL is permitted).
 * seq_running: a transmission of the RMT is in progress (it must be false).
 * count, width_us, period_us: as strobe_check_sequence() (R2, R3, R4).
 * now_us: the time now; the first flash starts at this time or later.
 * any_pulse, last_end_us: the end of the last pulse of any kind (R3: 400 us or more to the first flash).
 * cal_start_us: the start times of the last cal_n calibration sequences, the newest LAST. cal_n: 0 to
 * STROBE_CAL_WINDOW_MAX. Keep the newest STROBE_CAL_WINDOW_MAX times: older times cannot change the decision.
 * Returns NULL if the sequence is permitted, otherwise the reason. The function never arms and never extends an arm.
 * Preconditions: cal_start_us has cal_n values (it is not used if cal_n is 0).
 */
const char *strobe_check_cal_flash(bool armed, strobe_mode_t mode, bool seq_running, uint32_t count,
                                   uint32_t width_us, uint32_t period_us, int64_t now_us, bool any_pulse,
                                   int64_t last_end_us, const int64_t *cal_start_us, uint32_t cal_n);

/*
 * R15 (0.10.0, issue #506): the number of flashes of strobe_flash() that started less than 500 ms before now_us. A
 * start time after now_us (a time that goes back) counts.
 * Preconditions: shot_start_us has shot_n values (it is not used if shot_n is 0).
 */
uint32_t strobe_shot_in_window(const int64_t *shot_start_us, uint32_t shot_n, int64_t now_us);

/*
 * R15 (0.10.0, issue #506): the decision for one sequence of strobe_flash(). Pure: strobe_flash() (strobe.c) calls it
 * under the mutex with the state of the module, after strobe_check_sequence() and the check of R3.
 * count, period_us: the sequence, which strobe_check_sequence() accepted. Such a sequence is 500 ms or less, so all
 * its flashes are in one interval. now_us: the time now; the first flash starts at this time or later.
 * shot_start_us: the start times of the last shot_n flashes of strobe_flash(), as strobe_shot_record() keeps them.
 * For each flash of the sequence, the function counts the flashes in the 500 ms that end at the start of this flash:
 * the flashes before the sequence, and the flashes of the sequence up to this one. If one of these counts is more
 * than 32, the function refuses the sequence as a whole.
 * Watch flashes (R11) and calibration flashes (R14) are not in shot_start_us: they have their own rules.
 * Returns NULL if the sequence is permitted, otherwise the reason.
 * Preconditions: shot_start_us has shot_n values (it is not used if shot_n is 0).
 */
const char *strobe_check_shot_flash(uint32_t count, uint32_t period_us, int64_t now_us,
                                    const int64_t *shot_start_us, uint32_t shot_n);

/*
 * R15: adds the start times of a sequence (first_us + k x period_us) to the list, the newest last. The list keeps the
 * newest STROBE_SHOT_WINDOW_MAX times: older times cannot change the decision.
 * Preconditions: shot_start_us has room for STROBE_SHOT_WINDOW_MAX values; shot_n is STROBE_SHOT_WINDOW_MAX or less.
 * Returns the new number of times in the list.
 */
uint32_t strobe_shot_record(int64_t *shot_start_us, uint32_t shot_n, uint32_t count, uint32_t period_us,
                            int64_t first_us);

/*
 * The arm decision from a measured bank voltage (R6, R7).
 * Preconditions: bank_mv is the mean of many ADC samples, converted to the bank voltage.
 * Returns NULL if arming is permitted in this mode, otherwise the reason.
 */
const char *strobe_check_arm(strobe_mode_t mode, int bank_mv);

/*
 * The low-voltage fault limit while armed (R8).
 * Preconditions: mode is NORMAL or BENCH. recorded_mv is the bank voltage recorded at the start of the arm.
 * Returns the limit in millivolts: a bank voltage below it for more than 1 s is a fault.
 * Returns -1 if there is no low-voltage check (bench arm with an empty bank, or mode NONE).
 */
int strobe_low_limit_mv(strobe_mode_t mode, int recorded_mv);

/*
 * Converts the voltage at GPIO10 to the bank voltage (pin = 0.130 x bank).
 * Preconditions: pin_mv >= 0.
 */
int strobe_bank_mv_from_pin_mv(int pin_mv);

/*
 * Builds the RMT symbols of a flash sequence: count pulses of width_us, start to start period_us,
 * then STROBE_TAIL_TICKS low. The first level of the sequence is the first pulse (high).
 * No half has a duration of zero (zero is the RMT end marker).
 * Preconditions: out has room for max symbols.
 * Returns the number of symbols, or 0 if strobe_check_sequence() refuses the parameters, out is too small, or the
 * sequence needs more than STROBE_SYMBOLS_MAX symbols (this cannot happen for an accepted sequence).
 * This function cannot make a pulse longer than STROBE_WIDTH_MAX_US (R2).
 */
size_t strobe_build_sequence(uint32_t count, uint32_t width_us, uint32_t period_us,
                             rmt_symbol_word_t *out, size_t max);

/* Total time of a sequence from the start of the first pulse to the end of the tail, in microseconds. */
uint32_t strobe_sequence_duration_us(uint32_t count, uint32_t width_us, uint32_t period_us);
