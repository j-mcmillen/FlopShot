/*
 * FlopShot shot sequencer: pure checks. No hardware access.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "shot_record.h"

/*
 * True if every flash [start, start + width_us] lies between the open time and the close time of BOTH cameras
 * (hardware-interface.md, section 5.2, last rule). False if there was no flash, or if a camera has no open or
 * no close time. Note: the close edge comes some tens of microseconds late (section 5.2), so this check is
 * slightly generous at the end of the exposure; the flash times are late by the interrupt latency (strobe.c).
 */
bool shot_flashes_in_exposure(const shot_record_t *r);

/* Latest of the two open times, or INT64_MIN if a camera has no open time. */
int64_t shot_both_open_us(const shot_record_t *r);
