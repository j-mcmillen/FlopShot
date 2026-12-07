/*
 * FlopShot: blanking of the triggers during the flashes.
 *
 * Specification: software/docs/hardware-interface.md, section 5.1 (microphone) and section 6 (radar):
 * ignore the trigger from the start of each flash to approximately 1.5 ms after it.
 *
 * Every caller of strobe_flash(), strobe_hold_test() and strobe_flash_test() calls blank_begin() immediately
 * before and blank_end_after_strobe() immediately after. The window is open-ended while the flash call runs.
 * The 1.5 ms is a FIRST VALUE. Measure the false signals on the first board (hardware-interface.md, section 7).
 *
 * Owner of the state: this module. Protection: one spinlock (portMUX), so blank_overlaps() is safe in an
 * interrupt handler on either core.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>

/* Time after the end of a flash sequence during which the triggers are blanked (first value, measure it). */
#define BLANK_AFTER_FLASH_US   1500
/* Two windows closer than this are merged, so a reader that is late cannot miss the first window. */
#define BLANK_MERGE_US         20000

/* Opens a window that starts now and has no end. Preconditions: none. */
void blank_begin(void);

/*
 * Closes the window at the end of the last strobe sequence plus BLANK_AFTER_FLASH_US. The end comes from
 * strobe_last_sequence(). If no flash was given (the call was refused), the window ends now.
 * Preconditions: blank_begin() was called before the flash call.
 */
void blank_end_after_strobe(void);

/* True if the interval [t0_us, t1_us] (esp_timer microseconds) overlaps the blanking window. ISR-safe. */
bool blank_overlaps(int64_t t0_us, int64_t t1_us);
