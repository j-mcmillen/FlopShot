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
/* R5: arm time limit. */
#define STROBE_ARM_DEFAULT_S         30u
#define STROBE_ARM_MIN_S             1u
#define STROBE_ARM_MAX_S             600u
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
