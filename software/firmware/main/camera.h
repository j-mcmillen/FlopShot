/*
 * FlopShot cameras: the two trigger outputs and the two shutter (strobe) inputs.
 * Specification: software/docs/hardware-interface.md, section 5.2.
 *
 * Triggers: GPIO17 (camera A) and GPIO11 (camera B). Both rise with ONE write to the GPIO output set register,
 * so they rise at the same instant. Idle level low. Maximum drive strength. This module is the only writer of
 * these two pins after camera_init().
 *
 * Shutters: GPIO15 (camera A) and GPIO16 (camera B), inputs with no internal pull (the board has the pull-up
 * resistors). MCPWM capture group 1 (group 0 is the strobe self test) gives a hardware timestamp of every edge
 * (80 MHz capture clock). A software capture relates the capture clock to esp_timer (camera_calibrate()).
 *
 * Shared state: the edge lists are written by the capture interrupt while the window is open and read by the
 * sequencer after camera_window_close(). The open/close and the copy use a spinlock.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "shot_record.h"

esp_err_t camera_init(void);

/* The task to notify when a shutter opens: bit_a for camera A, bit_b for camera B (eSetBits). */
void camera_set_notify(TaskHandle_t task, uint32_t bit_a, uint32_t bit_b);

/*
 * Relates the capture clock to esp_timer. The capture clock is 32 bits at 80 MHz: it wraps after 53 s, so the
 * sequencer calls this at least every 10 s while READY. Preconditions: window closed. Takes some microseconds.
 */
esp_err_t camera_calibrate(void);

/* Clears the edge lists and opens the capture window. open_level: 0 or 1 (setting shutter_open_level). */
void camera_window_open(uint32_t open_level);
/* Copies the edges, with the open and close times, into a and b. The window stays open. Sequencer task only. */
void camera_window_read(shot_shutter_t *a, shot_shutter_t *b);
/* Closes the window and copies the edges, with the open and close times, into a and b. Sequencer task only. */
void camera_window_close(shot_shutter_t *a, shot_shutter_t *b);

/*
 * Both trigger pins high with one register write; they go low after high_us (esp_timer one-shot callback).
 * Returns the esp_timer time read immediately before the write.
 */
int64_t camera_trigger(uint32_t high_us);
/* Both trigger pins low now. */
void camera_idle(void);
