/*
 * FlopShot shot sequencer: one task (core 1, high priority) that runs the state machine of one shot.
 * README.md, "The shot sequence", describes the steps and the time-outs.
 *
 * States: IDLE, READY, TRIGGERED, WAIT_SHUTTER, FLASH, COLLECT, SEND, LOCKOUT.
 * The sequencer arms and flashes ONLY through strobe_arm(), strobe_disarm() and strobe_flash() (rule H1).
 * 0.4.0: the command 'ready' extends a running normal arm ONLY through strobe_extend() (section 7.4).
 *
 * Shared state: s_state and the last record are protected by one mutex (s_mx), held only for short copies.
 * Only the console moves IDLE -> READY (in the command 'ready'); every other change is made by the task.
 * Requests from other tasks and interrupt handlers come as task notification bits.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

/* Creates the task and connects the radar, the microphone and the cameras to it. Call after their init. */
esp_err_t shot_init(void);
/* Console commands: ready (0.4.0: also the extensions of section 7.4), stop, trig, shot, radar. */
void shot_register_commands(void);
/* True if the sequencer is IDLE (the console uses it to refuse strobe test commands during a session). */
bool shot_is_idle(void);

/*
 * 0.4.0 (controller-link.md sections 7.5 and 7.6), for the dump:
 * shot_state_v2(): "idle", "ready", "shot" (TRIGGERED to SEND) or "lockout".
 * shot_ignored(): the ignored triggers with from_us <= t < to_us, oldest first, at most max (the newest are kept):
 *   time and source (link_src_t). Returns the count.
 * shot_starts(): the numbers of the shots that started (trigger_us) in the window, oldest first, at most max.
 * The last two keep 64 entries each. Only one task calls them (the dump task).
 */
const char *shot_state_v2(void);
uint32_t shot_ignored(int64_t from_us, int64_t to_us, int64_t *us, uint32_t *src, uint32_t max);
uint32_t shot_starts(int64_t from_us, int64_t to_us, uint32_t *ids, uint32_t max);
