/*
 * FlopShot: machine records to the computer (link protocol version 1).
 * Specification: software/docs/controller-link.md.
 *
 * Same USB port as the console. Each record is one line: '@', one JSON object, newline. An empty line comes
 * before each record, so that the '@' is at the start of a line also after a console prompt.
 * Every line is shorter than LINK_LINE_MAX characters.
 *
 * Owner of the line buffer: this module. Protection: one mutex (s_lock), taken for one line at a time. The line
 * is written with one write() call; the VFS of the USB Serial/JTAG port holds its own lock for the whole call,
 * so console text cannot come inside a record line.
 * Wait: the mutex is taken with a time-out (LINK_LOCK_WAIT_MS). If the time-out ends, the line is dropped and
 * counted. Thus a caller (for example the strobe monitor task) never waits for long.
 */
#pragma once
#include <stdint.h>
#include <stdbool.h>
#include "esp_err.h"
#include "shot_record.h"

#define LINK_PROTO          1
#define LINK_LINE_MAX       4000
#define LINK_LOCK_WAIT_MS   200
/* Radar samples per chunk: 4 characters per sample and channel, so 450 samples need 3600 characters. */
#define LINK_RADAR_CHUNK    450

esp_err_t link_init(void);
void link_hello(const char *fw_version);
void link_state_ready(const char *mode, uint32_t seconds);
void link_state_idle(const char *reason);
void link_fault(const char *text);
/* The shot record, the radar chunks and the end record. q and i hold rec->radar_n samples (can be NULL if 0). */
void link_shot(const shot_record_t *rec, const int32_t *q, const int32_t *i);
/* Lines dropped because the lock was busy or the line was too long. */
uint32_t link_dropped(void);
