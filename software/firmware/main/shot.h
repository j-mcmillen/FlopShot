/*
 * FlopShot shot sequencer: one task (core 1, high priority) that runs the state machine of one shot.
 * README.md, "The shot sequence", describes the steps and the time-outs.
 *
 * States: IDLE, READY, TRIGGERED, WAIT_SHUTTER, FLASH, COLLECT, SEND, LOCKOUT.
 * The sequencer arms and flashes ONLY through strobe_arm(), strobe_disarm() and strobe_flash() (rule H1).
 *
 * Shared state: s_state and the last record are protected by one mutex (s_mx), held only for short copies.
 * Only the console moves IDLE -> READY (in the command 'ready'); every other change is made by the task.
 * Requests from other tasks and interrupt handlers come as task notification bits.
 */
#pragma once
#include <stdbool.h>
#include "esp_err.h"

/* Creates the task and connects the radar, the microphone and the cameras to it. Call after their init. */
esp_err_t shot_init(void);
/* Console commands: ready, stop, trig, shot, radar. */
void shot_register_commands(void);
/* True if the sequencer is IDLE (the console uses it to refuse strobe test commands during a session). */
bool shot_is_idle(void);
