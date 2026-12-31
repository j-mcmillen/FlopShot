/*
 * FlopShot shot sequencer: one task (core 1, high priority) that runs the state machine of one shot.
 * README.md, "The shot sequence", describes the steps and the time-outs.
 *
 * States: IDLE, READY, TRIGGERED, WAIT_SHUTTER, FLASH, COLLECT, SEND, LOCKOUT.
 * The sequencer arms and flashes ONLY through strobe_arm(), strobe_disarm() and strobe_flash() (rule H1).
 * 0.4.0: the command 'ready' extends a running normal arm ONLY through strobe_extend() (section 7.4).
 * 0.7.0: 'ready extend' only extends. It never starts an arm session (section 10).
 * 0.5.0: the watch frames give a watch flash ONLY through strobe_watch_flash() (R11, section 8.2). The ball gate
 * (R12) and the watch frames (R13) are in this module; their decisions are in watch_logic.c.
 * 0.8.0: the calibration frames give their flashes ONLY through strobe_cal_flash() (R14, section 11.2). The decision
 * of the command 'calframes' is in cal_logic.c.
 *
 * 0.12.0: the club flashes of a shot that the radar started, before the impact. Each of them is one call of
 * strobe_flash() with one flash. The first microphone edge stops them and starts the ball flashes. With no edge
 * until ball_predict_us after the detection, the ball flashes start at that time. The decisions are in club_logic.c.
 * 0.13.0: with club_auto 1, the club speed from the radar gives the times of these flashes.
 *
 * Shared state: s_state and the last record are protected by one mutex (s_mx), held only for short copies.
 * Only the console moves IDLE -> READY (in the command 'ready'); every other change is made by the task.
 * Requests from other tasks and interrupt handlers come as task notification bits.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "cmdreq.h"

/* Creates the task and connects the radar, the microphone and the cameras to it. Call after their init. */
esp_err_t shot_init(void);
/* Console commands: ready (0.4.0: also the extensions of section 7.4), stop, trig, shot, radar, ball (0.5.0), calframes
 * (0.8.0). */
void shot_register_commands(void);
/* True if the sequencer is IDLE (the console uses it to refuse strobe test commands during a session). */
bool shot_is_idle(void);
/* 0.15.0: true from the trigger of a shot to its last record (TRIGGERED to SEND). False in IDLE, READY and LOCKOUT. A shot
 * uses the one copy of the settings that it takes at its start (before TRIGGERED). */
bool shot_is_active(void);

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

/*
 * 0.5.0 (controller-link.md section 8):
 * shot_gated(): the gated triggers with from_us <= t < to_us, oldest first, at most max (the newest are kept):
 *   time and source (link_src_t: radar, mic, manual). The ring keeps 64. Only the dump task calls it.
 * shot_on_disarm(): the command 'disarm' calls it after strobe_disarm(): R12 closes the gate, the watch frames
 *   stop at once, and the sequencer goes to IDLE.
 * shot_urgent(): for cmd_wait() (cmdline.h): a 'stop' or 'disarm' line that arrived while a command waits.
 * shot_print_ball(): the gate, the watch frames and the counts (commands 'ball' and 'status').
 */
uint32_t shot_gated(int64_t from_us, int64_t to_us, int64_t *us, uint32_t *src, uint32_t max);
void shot_on_disarm(void);
void shot_urgent(cmdreq_urgent_t kind);
void shot_print_ball(void);
