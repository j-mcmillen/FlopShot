/*
 * FlopShot: the missed-shot dump (0.4.0, controller-link.md section 7.6).
 *
 * Command 'dump [seconds]' (1 to 10, default 10). The console task checks the command, records the request
 * (request number, time of the command, sequencer state, settings) and sends the ack record. Then the dump task
 * sends 'dump', the 'dump_radar' records (oldest data first), the 'dump_det' records, 'dump_gated' (0.5.0) and
 * 'dump_end'.
 *
 * - The dump task has a low priority (DUMP_TASK_PRIO), below the console. 'stop' and 'disarm' run in the
 *   console task, and the sequencer, the radar reader and the strobe monitor continue during a dump.
 * - The dump task makes each line in its own buffer, without the link lock. It takes the lock only to write the
 *   line, and after each line it waits while other records wait for the lock (link_bulk_pause).
 * - One dump at a time: a second 'dump' is refused until 'dump_end'.
 * - The dump stops, with 'dump_end' 'complete' false, if the strobe monitor reports a fault, if new radar data
 *   overwrites data that the dump did not send, if one line takes more than DUMP_STALL_MS to write, or if the
 *   link lock stays busy for DUMP_LOCK_WAIT_MS.
 */
#pragma once
#include "esp_err.h"

#define DUMP_SECONDS_MAX       10
#define DUMP_SECONDS_DEFAULT   10
#define DUMP_STALL_MS          500    /* first value (section 7.6); must stay below LINK_LOCK_WAIT_MS (dump.c) */
#define DUMP_LOCK_WAIT_MS      2000
#define DUMP_DATA_WAIT_MS      300    /* longest wait for the radar data up to the time of the command */
#define DUMP_TASK_PRIO         2

/* Allocates the buffers and starts the dump task. */
esp_err_t dump_init(void);
/* Console command 'dump'. */
void dump_register_command(void);
